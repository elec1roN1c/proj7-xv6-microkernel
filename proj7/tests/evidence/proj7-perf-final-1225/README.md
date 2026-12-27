# 冻结源码的性能复测

12 月 25 日在同一台机器顺序运行三套实现，保留 625 份文件。这里的默认配置是单收据槽。双客户端实验用不同文件。配对提交的结果见[单独实验](../proj7-pair-speed-1225/README.md)，不计入本表。

| 版本 | 根盘与增长标记 | 路径标记 | 提交 |
|---|---|---|---|
| 北航 HandsoMeOS | buaa | before | `41290d31543e3e092c146d0bfd266f3ea16b30ce` |
| 压紧映像与复用暂存页之前 | team | inline | `641c6330369895ecdefd38256eba862221b4a33a` |
| 受测源码 | candidate | cache | `1946821e2a0b63f17efbd330130913dc3db1ec9a` |

生产树为 `a6198699cedcbcc65e69cc4dc77ea66f5da827c0`。测量程序用 `db3aed5`，分析程序 `2fd14a1` 给根盘表增加两列逐轮比值，归档同时保留初始表。标签来自通用跑分脚本，含义按上表解释。

## 怎样读数字

Intel Core i7-14650HX，x86-64 Linux 容器，QEMU 8.2.2，3 个虚拟核，磁盘 `cache=directsync`。进程允许使用宿主逻辑 CPU 4、6、8、10、12、14。各组串行，每个架构内使用一致的应用、用户库与初始盘，三版本六种顺序各运行一次。每轮先计算受测吞吐除以同轮参照吞吐再减一，取六个比值的中位数。根盘表中的 `rate_change_pct` 是两个中位数的比率，下面统一采用 `paired_vs_buaa_pct`。计时包含主机与来宾间同步。可判断本机负载上的表现，六轮不足以估计任意机器或真实硬件的收益。

### 根盘读写

[原始分组摘要](root.csv)来自 252 个样本。热读复用 16 KiB 文件，计时段内设备读取为零。冷读为新盘启动后顺序读 128 KiB。覆写检查末笔收据，并用普通内核同盘重启，逐字检查两份目标文件和未覆盖区域。双客户端共用 256 次 4 B 覆写的总工作量。速率为六轮中位数。

| 负载 | RISC-V 速率 | 相对北航 | LoongArch 速率 | 相对北航 |
|---|---:|---:|---:|---:|
| 冷读 1 KiB | 1.233 MiB/s | −9.55% | 2.264 MiB/s | −17.90% |
| 热读 512 B | 2.602 MiB/s | −10.68% | 5.013 MiB/s | −38.87% |
| 热读 1 KiB | 4.918 MiB/s | −2.04% | 9.932 MiB/s | −29.70% |
| 热读 1 KiB，双客户端 | 3.841 MiB/s | −22.87% | 8.413 MiB/s | −40.05% |
| 覆写 4 B | 260.23 次/s | +4.24% | 195.38 次/s | −11.26% |
| 覆写 4 B，双客户端 | 256.75 次/s | +2.59% | 196.79 次/s | −53.74% |
| 覆写 1 KiB | 213.50 次/s | +0.72% | 187.44 次/s | −6.67% |

LoongArch 双客户端 4 B 覆写六轮均落后。北航每批设备写入中位数 770 次，本项目 1,536 次。RISC-V 对应为 1,520 和 1,536 次。北航可以合并重叠事务，单槽必须完成本笔确认才能复用。单凭设备计数无法分离调度、IPC、缓存和收据各自的耗时。双客户端热读仍有差距，即使计时内设备 I/O 为零。相对 `641c633`，热读 1 KiB 双客户端吞吐变化为 −1.36% 和 +5.61%，4 B 双客户端覆写为 −0.23% 和 −1.48%。

### 打开同一条热路径

每架构 216 批，每批 1,024 次打开，双客户端时每人 512 次，验证其执行区间重叠。两架构合计 442,368 次。每批检查设备计数不变，逐次打开取来宾计时器差值，排序后第 1,014 个样本为 P99。批次吞吐含打开、关闭与同步。深度 6 指卷根以下五级目录加文件名。测量版只替换了测试所用的 `uptime` 计时入口，来宾时钟数仅在同一架构内比较。单卷分位点见 [RISC-V 结果](depth-riscv.txt)及 [LoongArch 结果](depth-loongarch.txt)。原始批次见 [RISC-V 表](depth-riscv.csv)与 [LoongArch 表](depth-loongarch.csv)。

| 相对北航，三卷各六轮共 18 对 | RISC-V 吞吐 | RISC-V P99 | LoongArch 吞吐 | LoongArch P99 |
|---|---:|---:|---:|---:|
| 深度 1，单客户端 | +621.4% | −85.9% | +415.1% | −79.8% |
| 深度 6，单客户端 | +357.8% | −75.6% | +238.9% | −66.5% |
| 深度 1，双客户端 | +569.4% | −87.3% | +364.4% | −52.3% |
| 深度 6，双客户端 | +465.9% | −98.4% | +274.0% | −43.5% |

这些负载重复命中相同路径。RISC-V 北航深层双客户端组的 P99 常达到约 104 万个时钟单位，不能把这一长尾外推到所有路径。相对已含目录优化的 `641c633`，深层双客户端吞吐变化仅为 −0.2% 和 −0.6%，P99 为 −0.2% 和 −4.3%。LoongArch 浅层双客户端相对上一版吞吐下降 8.1%，P99 增加 11.2%。本次映像与 IPC 改动的主要证据是[静态内存和耗尽条件下的正确性](../proj7-ipc-1225/README.md)。

### 三卷增长

[增长表](growth.csv)记录 216 个文件。每个文件从零增长到 128 KiB，分开计量创建和写入至关闭，下表取后者。每轮轮换卷与请求大小。逐字验证 36 组三卷快照、检查 ext2，再用原盘重启读到 EOF 并校验散列。

| 卷与请求大小 | RISC-V 相对北航 | 胜出轮次 | LoongArch 相对北航 | 胜出轮次 |
|---|---:|---:|---:|---:|
| xv6，512 B | +1.04% | 3/6 | −14.33% | 0/6 |
| xv6，4 KiB | +80.84% | 6/6 | +46.37% | 6/6 |
| ext2，512 B | +14.12% | 6/6 | +0.27% | 4/6 |
| ext2，4 KiB | +5.90% | 4/6 | −6.72% | 1/6 |
| FAT32，512 B | +18.18% | 6/6 | +3.51% | 5/6 |
| FAT32，4 KiB | −0.31% | 3/6 | −5.04% | 1/6 |

xv6 4 KiB 的设备写次数为 431，写出 626 KiB，北航分别为 756 和 756 KiB。按页追加把同一次调用纳入一笔事务。两架构相对上一版的吞吐变动为 +3.78% 和 −1.66%，上一版已包含此优化。512 B 增长不符合按页条件，设备写请求为 2,150 次，写出 2,789 KiB，北航为 2,024 次和 2,024 KiB。结论随请求粒度改变。

### 异常记录

北航 LoongArch 有 5 次在打印 hart 启动信息后、进入 init 前超时。根盘组在第 1、2、6 轮复读启动及第 4 轮计时前启动各一次，增长组第 1 轮复读启动一次。仅在落盘散列不变时重新启动。归档保留 `*.boot-timeout-1.log` 和运行总日志。未舍弃任何已经开始计时的样本。该现象只描述本次环境。

## 离线复算

在开发容器、项目根目录下执行。无需仓库历史，预留 500 MiB。脚本复算两个架构的摘要、原始时钟排序和增长盘检查，核对 625 项散列。

```sh
set -eu
p=tests/evidence/proj7-perf-final-1225
echo "8270602698df5173105ad7f6e8fa783b62e2d7073b562051e03ec1224ef6769b  $p/dual.tar.xz" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p/dual.tar.xz" "$d"
(cd "$d" && sha256sum --quiet -c SHA256SUMS)
test "$(tail -1 "$d/run.log")" = EXIT:0
test "$(find "$d" -name '*boot-timeout*' | wc -l)" -eq 5
python3 tests/baseline_compare/analyze.py "$d/root" > "$d/recalc.csv"
cmp "$p/root.csv" "$d/recalc.csv"
cut -d, -f1-17 "$d/recalc.csv" | cmp - "$d/root-initial.csv"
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
rev=1946821e2a0b63f17efbd330130913dc3db1ec9a
for a in riscv loongarch; do
  taskset -c "$mask" python3 tests/baseline_compare/run.py "$a" "$d/root/$a" --before-memory --candidate "$rev"
done
for a in loongarch riscv; do
  taskset -c "$mask" python3 tests/ext2_lookup/depth.py "$a" 41290d3 641c633 "$rev" "$d/depth/$a"
  python3 tests/ext2_lookup/replay_depth.py "$d/depth/$a"
done
for a in riscv loongarch; do
  taskset -c "$mask" python3 tests/baseline_compare/growth.py "$a" "$rev" "$d/growth/$a" --before-memory
done
python3 tests/baseline_compare/analyze.py "$d/root"
python3 tests/baseline_compare/analyze_growth.py "$d/growth"
```
