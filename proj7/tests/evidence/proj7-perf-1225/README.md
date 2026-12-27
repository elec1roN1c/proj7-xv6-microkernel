# 双架构三版本性能对照 · 第一轮

| 标记 | 根盘和增长表 | 路径表 | 提交 |
|---|---|---|---|
| 北航基线 | buaa | before | `41290d3` |
| 团队较早的目录优化版 | team | inline | `5af9fab` |
| 三卷迁移和满盘修复后 | candidate | cache | `7e21bcc` |

本轮生产树为 `f27650e373b4ca916dd0cbed389e5ad62017b841`，早于忙循环检测和四块日志合并。使用同一台 i7-14650HX、同一容器、QEMU 3 vCPU 和 directsync。顺序运行，进程限定在宿主逻辑 CPU 4、6、8、10、12、14。每架构、每类负载使用同一北航用户程序和初始镜像，每组从相同字节的副本开始。每个版本在每个顺序位置出现两次，六轮覆盖三个版本的所有排列。吞吐变化按同轮候选速率与参照速率之比减一，再取中位数。单项只有六对，不能据此推断普遍优势。

- [根盘读写](root.csv)共有 252 行原始样本。冷热读、4 B 和 1 KiB 覆写按负载分列。速率包含应用内的工作和主机计时边界。每次写后核对最后一条收据与普通内核重启读回。单次均摊耗时不能用作尾延迟。北航 LoongArch 第六轮一次在进入 shell 前超时，保留原日志，确认磁盘散列不变后重启。没有舍弃已开始的测量。
- [RISC-V](depth-riscv.csv) 和 [LoongArch](depth-loongarch.csv) 分别 216 批，每批 1,024 次打开。计时阶段无设备读写。两进程组每人 512 次并检验两个循环区间交集。打开耗时取来宾时钟差值，P99 为排序第 1,014 个值。表中报六批分位值的中位数。总吞吐含关闭、读时钟和同步。仅在计时内核包装 `uptime`，架构之间不比较原始时钟数。短批次和失败原因保存在 `diagnostic/`，不混入正式统计。
- [增长写入](growth.csv)共 216 个文件。每次开机轮换三卷和两种请求大小，先确认名称不存在，再分开计新建打开、增长写入及关闭。每个文件写 128 KiB，模式含卷、轮次、请求大小和 32 位字位置。停机后离线检查 36 组三卷快照、ext2 一致性和每个字节。随后同盘重启由来宾复读至 EOF，再核对整盘散列。每批只有一次创建，计时含来宾与主机握手。写放大按设备写入字节除以应用写入字节计算。
- 归档保存 `perf14.log` 中首次短批次失败，以及修订后的 `depth17.log`。六轮正式目录对照以 `depth/` 为准。

## 主要结果

| 同轮速率变化，相对北航 | RISC-V | LoongArch |
|---|---:|---:|
| 根盘热读 1 KiB，双客户端 | −21.0% | −38.8% |
| 根盘覆写 4 B，双客户端 | +3.1% | −52.8% |
| 根盘增长，4 KiB 请求 | −43.9% | −56.0% |
| ext2 增长，4 KiB 请求 | +6.5% | −5.3% |
| FAT32 增长，4 KiB 请求 | +2.3% | −7.7% |
| 三卷六级目录双客户端打开，18 对合并 | +474.6% | +301.0% |

服务版热目录命中避免了逐目录项重读。相对 `5af9fab`，六级目录双客户端的 P99 分别高 5.0% 和 8.5%。根盘对每块增长提交日志和收据，4 KiB 应用请求在服务边界拆开，同一 128 KiB 文件要发 1,637 次设备写入，北航为 756 次。双客户端 4 B 覆写时，LoongArch 北航组通常能共享事务，我们的单槽版独立确认每笔。数据揭示的额外成本需要单独优化。[日志合并的直接验证](../proj7-redo-1225/README.md)另外统计。

## 离线复查

在 Linux 容器和仓库根目录下执行。核对 659 份原始记录的散列并重算摘要。需要 Python 3.12、e2fsprogs。

```sh
set -eu
p=tests/evidence/proj7-perf-1225
echo "d5283bdc1ea6840c2ee14953821ba0e283b0e76662cbcf26fea735fec27c3501  $p/measurements.tar.xz" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p/measurements.tar.xz" "$d"
(cd "$d" && sha256sum --quiet -c SHA256SUMS)
python3 tests/baseline_compare/analyze.py "$d/root" > "$d/replay.csv"
cmp "$p/root.csv" "$d/replay.csv"
python3 tests/baseline_compare/analyze_growth.py "$d/growth" > "$d/growth.csv"
cmp "$p/growth.csv" "$d/growth.csv"
for a in riscv loongarch; do
  python3 tests/ext2_lookup/replay_depth.py "$d/depth/$a" > "$d/$a.txt"
  cmp "$d/$a.txt" "$d/depth/$a/replay.txt"
done
```

## 重新采样

保留三个固定提交的完整 Git 历史。选择本机可用的六个逻辑 CPU，并在所有阶段保持一致。采样期间不并行运行其他 QEMU 套件。

```sh
set -eu
d=$(mktemp -d)
mask=4,6,8,10,12,14
for a in riscv loongarch; do
  taskset -c "$mask" python3 tests/baseline_compare/run.py "$a" "$d/root/$a" --lookup-base --candidate 7e21bcc
done
for a in loongarch riscv; do
  taskset -c "$mask" python3 tests/ext2_lookup/depth.py "$a" 41290d3 5af9fab 7e21bcc "$d/depth/$a"
done
for a in riscv loongarch; do
  taskset -c "$mask" python3 tests/baseline_compare/growth.py "$a" 7e21bcc "$d/growth/$a"
done
```
