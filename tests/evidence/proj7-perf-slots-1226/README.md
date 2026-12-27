# 进程表扫描优化的双架构性能复测

12 月 26 日在同一台机器顺序运行三套实现，保留 618 份文件。这里的默认配置是单收据槽。双客户端实验用不同文件。配对提交的结果见[单独实验](../proj7-pair-speed-1225/README.md)，不计入本表。

| 版本 | 根盘与增长标记 | 路径标记 | 提交 |
|---|---|---|---|
| 北航 HandsoMeOS | buaa | before | `41290d31543e3e092c146d0bfd266f3ea16b30ce` |
| 跳过空进程槽之前 | team | inline | `2f35705a05ab12e5d2aeeffa84e55cddb57cca50` |
| 受测源码 | candidate | cache | `4cd1984c1f3c985ad0f539f046e1cd825eecb30a` |

生产树为 `e83a288670b84dc1c0f13a01659acb09eaf15291`。测量程序所在提交为 `1496e95`。标签来自通用跑分脚本，含义按上表解释。

## 怎样读数字

Intel Core i7-14650HX，x86-64 Linux 容器，QEMU 8.2.2，3 个虚拟核，磁盘 `cache=directsync`。进程允许使用宿主逻辑 CPU 4、6、8、10、12、14。各组串行，每个架构内使用一致的应用、用户库与初始盘，三版本六种顺序各运行一次。每轮先计算受测吞吐除以同轮参照吞吐再减一，取六个比值的中位数。根盘表中的 `rate_change_pct` 是两个中位数的比率，下面统一采用 `paired_vs_buaa_pct`。计时包含主机与来宾间同步。可判断本机负载上的表现，六轮不足以估计任意机器或真实硬件的收益。

### 根盘读写

[原始分组摘要](root.csv)来自 252 个样本。热读复用 16 KiB 文件，计时段内设备读取为零。冷读为新盘启动后顺序读 128 KiB。覆写检查末笔收据，并用普通内核同盘重启，逐字检查两份目标文件和未覆盖区域。双客户端共用 256 次 4 B 覆写的总工作量。速率为六轮中位数。

| 负载 | RISC-V 速率 | 相对北航 | LoongArch 速率 | 相对北航 |
|---|---:|---:|---:|---:|
| 冷读 1 KiB | 1.512 MiB/s | +16.08% | 2.675 MiB/s | −17.98% |
| 热读 512 B | 3.227 MiB/s | +8.70% | 5.910 MiB/s | −32.91% |
| 热读 1 KiB | 6.258 MiB/s | +22.86% | 11.406 MiB/s | −24.05% |
| 热读 1 KiB，双客户端 | 5.977 MiB/s | +17.83% | 11.064 MiB/s | −26.00% |
| 覆写 4 B | 354.40 次/s | +41.52% | 163.57 次/s | −2.81% |
| 覆写 4 B，双客户端 | 347.79 次/s | +41.10% | 161.94 次/s | −52.67% |
| 覆写 1 KiB | 302.46 次/s | +35.32% | 149.51 次/s | −3.36% |

相同用户程序、相同文件服务代码，生产差异只在进程槽扫描。双客户端 1 KiB 热读相对直接对照在两种架构均为 6/6。独立的[单核计数构建](../proj7-slots-1226/README.md)使用 128 次服务回复，进程锁获取次数中位数减少 74.01% 和 81.16%。该构建没有参加吞吐计时。RISC-V 冷读有一对慢于修改前 25.04%，改善未覆盖每一轮。

LoongArch 双客户端 4 B 覆写在六轮里都落后于北航，设备写入次数中位数为 1,536 对 770。RISC-V 对应为 1,536 对 1,526，吞吐在六轮中的五轮高于北航。并发事务能否合并影响设备写次数。当前默认收据槽要逐笔确认，减少空槽扫描仍然要支付这部分成本。

相对 `2f35705`，1 KiB 双客户端热读吞吐变化为 +55.99% 和 +20.96%，4 B 双客户端覆写为 +38.37% 和 +1.60%。设备计数不足以分离调度、IPC、缓存和收据各自的耗时。

### 打开同一条热路径

每架构 216 批，每批 1,024 次打开，双客户端时每人 512 次，验证其执行区间重叠。两架构合计 442,368 次。每批检查设备计数不变，逐次打开取来宾计时器差值，排序后第 1,014 个样本为 P99。批次吞吐含打开、关闭与同步。深度 6 指卷根以下五级目录加文件名。测量版只替换了测试所用的 `uptime` 计时入口，来宾时钟数仅在同一架构内比较。单卷分位点见 [RISC-V 结果](depth-riscv.txt)及 [LoongArch 结果](depth-loongarch.txt)。原始批次见 [RISC-V 表](depth-riscv.csv)与 [LoongArch 表](depth-loongarch.csv)。

| 相对北航，三卷各六轮共 18 对 | RISC-V 吞吐 | RISC-V P99 | LoongArch 吞吐 | LoongArch P99 |
|---|---:|---:|---:|---:|
| 深度 1，单客户端 | +1146.0% | −91.6% | +685.1% | −86.6% |
| 深度 6，单客户端 | +642.7% | −83.5% | +387.8% | −76.4% |
| 深度 1，双客户端 | +1125.1% | −90.8% | +668.7% | −75.7% |
| 深度 6，双客户端 | +709.7% | −98.8% | +397.0% | −56.9% |

对照已包含目录优化的 `2f35705`，深层双客户端吞吐变化为 +47.2% 和 +23.0%，P99 变化为 −26.4% 和 −20.6%。双客户端六层热路径相对直接对照的吞吐，两架构均有 18/18 对提高。P99 分别有 17/18 和 18/18 对降低。单客户端深层 P99 也分别下降 34.0% 和 21.6%。北航 RISC-V 双客户端深层组的 P99 接近 104 万个原始时钟单位。这会放大相对北航的降幅，不能外推至冷路径或实机。

### 三卷增长

[增长表](growth.csv)记录 216 个文件。每个文件从零增长到 128 KiB，分开计量创建和写入至关闭，下表取后者。每轮轮换卷与请求大小。逐字验证 36 组三卷快照、检查 ext2，再用原盘重启读到 EOF 并校验散列。

| 卷与请求大小 | RISC-V 相对北航 | 胜出轮次 | LoongArch 相对北航 | 胜出轮次 |
|---|---:|---:|---:|---:|
| xv6，512 B | +23.25% | 6/6 | −13.20% | 0/6 |
| xv6，4 KiB | +115.81% | 6/6 | +60.83% | 6/6 |
| ext2，512 B | +39.41% | 6/6 | +5.23% | 4/6 |
| ext2，4 KiB | +25.70% | 6/6 | +0.67% | 3/6 |
| FAT32，512 B | +47.54% | 6/6 | +10.34% | 6/6 |
| FAT32，4 KiB | +28.13% | 6/6 | −0.84% | 2/6 |

xv6 4 KiB 分次增长时，两架构设备写次数均为 431，写出 626 KiB，北航为 756 次、756 KiB。按页追加把同一次调用纳入一笔事务。相对已包含此优化的上一版，吞吐变化为 +25.32% 和 +8.12%。512 B 增长不符合按页条件，设备写请求为 2,150 次，写出 2,789 KiB，北航为 2,024 次和 2,024 KiB。结论随请求粒度改变。

### 异常记录

本轮未出现需重试的启动超时。

未舍弃任何已经开始计时的样本。该现象只描述本次环境。

## 离线复算

在开发容器、项目根目录下执行。无需仓库历史，预留 500 MiB。脚本复算两个架构的摘要、原始时钟排序和增长盘检查，核对 618 项散列。

```sh
set -eu
p=tests/evidence/proj7-perf-slots-1226
echo "d230af3b46b536c1bc2bd6cf5dc8d9624a56889234ea8381f6705b6f19c4847d  $p/dual.tar.xz" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p/dual.tar.xz" "$d"
(cd "$d" && sha256sum --quiet -c SHA256SUMS)
test "$(tail -1 "$d/run.log")" = EXIT:0
test "$(find "$d" -name '*boot-timeout*' | wc -l)" -eq 0
python3 tests/baseline_compare/analyze.py "$d/root" > "$d/recalc.csv"
cmp "$p/root.csv" "$d/recalc.csv"
python3 tests/baseline_compare/verify_run.py "$d"
python3 tests/baseline_compare/analyze_growth.py "$d/growth" > "$d/recalc-growth.csv"
cmp "$p/growth.csv" "$d/recalc-growth.csv"
for a in riscv loongarch; do
  python3 tests/ext2_lookup/replay_depth.py "$d/depth/$a" > "$d/$a.txt"
  cmp "$d/$a.txt" "$d/depth/$a/replay.txt"
  sed 's/[[:space:]]*$//' "$d/$a.txt" | cmp - "$p/depth-$a.txt"
  sed 's/[[:space:]]*$//' "$d/depth/$a/samples.csv" | cmp - "$p/depth-$a.csv"
done
```

## 同机重跑

仅在含三个版本的完整克隆中进行。使用本机可用的 CPU 编号替换示例列表。不要并行启动其他 QEMU。输出目录使用 Linux 原生文件系统。

```sh
set -eu
d=$(mktemp -d)
mask=4,6,8,10,12,14
rev=4cd1984c1f3c985ad0f539f046e1cd825eecb30a
for a in riscv loongarch; do
  taskset -c "$mask" python3 tests/baseline_compare/run.py "$a" "$d/root/$a" --before-slots --candidate "$rev"
done
for a in loongarch riscv; do
  taskset -c "$mask" python3 tests/ext2_lookup/depth.py "$a" 41290d3 2f35705 "$rev" "$d/depth/$a"
  python3 tests/ext2_lookup/replay_depth.py "$d/depth/$a"
done
for a in riscv loongarch; do
  taskset -c "$mask" python3 tests/baseline_compare/growth.py "$a" "$rev" "$d/growth/$a" --before-slots
done
python3 tests/baseline_compare/analyze.py "$d/root"
python3 tests/baseline_compare/analyze_growth.py "$d/growth"
```
