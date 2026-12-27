# 文件服务与块设备容量修正后的双架构性能复测

12 月 26 日在同一台机器顺序运行三套实现，保留 618 份文件。这里的默认配置是单收据槽。双客户端实验用不同文件。配对提交的结果见[单独实验](../proj7-pair-speed-1225/README.md)，不计入本表。

| 版本 | 根盘与增长标记 | 路径标记 | 提交 |
|---|---|---|---|
| 北航 HandsoMeOS | buaa | before | `41290d31543e3e092c146d0bfd266f3ea16b30ce` |
| 文件服务加入逻辑读缓存之前 | team | inline | `4cd1984c1f3c985ad0f539f046e1cd825eecb30a` |
| 受测源码 | candidate | cache | `f38e7a30bad5d0681e4477ad3fe373318f2774b1` |

生产树为 `8dfcd83e027f9dddb8770f3500335a6181cda429`。测量程序所在提交为 `dd7f98b`。团队对照与受测版之间包含读缓存、挂载检查、服务编译优化和块设备容量读取，不能据此拆分单一改动的收益。标签来自通用跑分脚本，含义按上表解释。

## 怎样读数字

Intel Core i7-14650HX，x86-64 Linux 容器，QEMU 8.2.2，3 个虚拟核，磁盘 `cache=directsync`。进程允许使用宿主逻辑 CPU 4、6、8、10、12、14。各组串行，每个架构内使用一致的应用、用户库与初始盘，三版本六种顺序各运行一次。每轮先计算受测吞吐除以同轮参照吞吐再减一，取六个比值的中位数。根盘表中的 `rate_change_pct` 是两个中位数的比率，下面统一采用 `paired_vs_buaa_pct`。计时包含主机与来宾间同步。可判断本机负载上的表现，六轮不足以估计任意机器或真实硬件的收益。

### 根盘读写

[原始分组摘要](root.csv)来自 252 个样本。热读复用 16 KiB 文件，计时段内设备读取为零。冷读为新盘启动后顺序读 128 KiB。覆写检查末笔收据，并用普通内核同盘重启，逐字检查两份目标文件和未覆盖区域。双客户端共用 256 次 4 B 覆写的总工作量。速率为六轮中位数。

| 负载 | RISC-V 速率 | 相对北航 | LoongArch 速率 | 相对北航 |
|---|---:|---:|---:|---:|
| 冷读 1 KiB | 1.403 MiB/s | +6.75% | 2.554 MiB/s | −11.14% |
| 热读 512 B | 4.944 MiB/s | +66.93% | 9.129 MiB/s | +5.18% |
| 热读 1 KiB | 8.994 MiB/s | +84.64% | 17.515 MiB/s | +19.75% |
| 热读 1 KiB，双客户端 | 8.681 MiB/s | +72.17% | 16.200 MiB/s | +8.86% |
| 覆写 4 B | 323.74 次/s | +33.37% | 92.07 次/s | −1.46% |
| 覆写 4 B，双客户端 | 313.03 次/s | +35.12% | 92.60 次/s | −50.72% |
| 覆写 1 KiB | 257.76 次/s | +32.50% | 87.37 次/s | −4.81% |

LoongArch 两个客户端覆写不同文件时，256 次 4 B 写产生 1,536 笔设备写，北航中位数为 770 笔。本版六轮吞吐全部落后。RISC-V 对照为 1,536 和 1,530 笔，本版六轮有五轮更快。一次写需要记录完成状态并持久确认，北航并发请求有时能共用提交。LoongArch 的 1 KiB 单客户端冷读也比北航低 11.14%。

相对 `4cd1984`，1 KiB 双客户端热读吞吐变化为 +46.06% 和 +52.10%，4 B 双客户端覆写为 +1.07% 和 +1.90%。设备计数不足以分离调度、IPC、缓存和收据各自的耗时。

### 打开同一条热路径

每架构 216 批，每批 1,024 次打开，双客户端时每人 512 次，验证其执行区间重叠。两架构合计 442,368 次。每批检查设备计数不变，逐次打开取来宾计时器差值，排序后第 1,014 个样本为 P99。批次吞吐含打开、关闭与同步。深度 6 指卷根以下五级目录加文件名。测量版只替换了测试所用的 `uptime` 计时入口，来宾时钟数仅在同一架构内比较。单卷分位点见 [RISC-V 结果](depth-riscv.txt)及 [LoongArch 结果](depth-loongarch.txt)。原始批次见 [RISC-V 表](depth-riscv.csv)与 [LoongArch 表](depth-loongarch.csv)。

| 相对北航，三卷各六轮共 18 对 | RISC-V 吞吐 | RISC-V P99 | LoongArch 吞吐 | LoongArch P99 |
|---|---:|---:|---:|---:|
| 深度 1，单客户端 | +1176.6% | −92.4% | +674.5% | −86.8% |
| 深度 6，单客户端 | +646.1% | −84.2% | +367.7% | −74.4% |
| 深度 1，双客户端 | +1149.5% | −93.6% | +652.2% | −71.9% |
| 深度 6，双客户端 | +690.0% | −99.0% | +369.8% | −62.4% |

对照已包含目录优化的 `4cd1984`，深层双客户端吞吐变化为 −1.6% 和 −0.4%，P99 变化为 +3.4% 和 +2.9%。与北航相差较大，是因为同一小组路径被反复打开，计时期间没有设备请求。与团队对照相比，两架构的深层双客户端吞吐略低，P99 略有增加。不同架构上的原始时钟不能直接比较。

### 三卷增长

[增长表](growth.csv)记录 216 个文件。每个文件从零增长到 128 KiB，分开计量创建和写入至关闭，下表取后者。每轮轮换卷与请求大小。逐字验证 36 组三卷快照、检查 ext2，再用原盘重启读到 EOF 并校验散列。

| 卷与请求大小 | RISC-V 相对北航 | 胜出轮次 | LoongArch 相对北航 | 胜出轮次 |
|---|---:|---:|---:|---:|
| xv6，512 B | +36.21% | 6/6 | −10.32% | 1/6 |
| xv6，4 KiB | +130.23% | 6/6 | +56.70% | 6/6 |
| ext2，512 B | +45.44% | 6/6 | −0.45% | 3/6 |
| ext2，4 KiB | +36.64% | 6/6 | −14.07% | 2/6 |
| FAT32，512 B | +53.49% | 6/6 | +0.94% | 4/6 |
| FAT32，4 KiB | +33.25% | 6/6 | −3.39% | 3/6 |

xv6 4 KiB 分次增长时，两架构设备写次数均为 431，写出 626 KiB，北航为 756 次、756 KiB。按页追加把同一次调用纳入一笔事务。相对已包含此优化的缓存前版本，吞吐变化为 −2.02% 和 +1.57%。512 B 增长不符合按页条件，设备写请求为 2,150 次，写出 2,789 KiB，北航为 2,024 次和 2,024 KiB。结论随请求粒度改变。

### 异常记录

本轮未出现需重试的启动超时。

未舍弃任何已经开始计时的样本。该现象只描述本次环境。

## 离线复算

在开发容器、项目根目录下执行。无需仓库历史，预留 500 MiB。脚本复算两个架构的摘要、原始时钟排序和增长盘检查，核对 618 项散列。

```sh
set -eu
p=tests/evidence/proj7-perf-geometry-1226
echo "a3bc83b9fe59e239b34fa8e64b568a4762a430171b7e9442ad2bbce0e7a88b5e  $p/dual.tar.xz" | sha256sum -c -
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
rev=f38e7a30bad5d0681e4477ad3fe373318f2774b1
for a in riscv loongarch; do
  taskset -c "$mask" python3 tests/baseline_compare/run.py "$a" "$d/root/$a" --before-cache --candidate "$rev"
done
for a in loongarch riscv; do
  taskset -c "$mask" python3 tests/ext2_lookup/depth.py "$a" 41290d3 4cd1984 "$rev" "$d/depth/$a"
  python3 tests/ext2_lookup/replay_depth.py "$d/depth/$a"
done
for a in riscv loongarch; do
  taskset -c "$mask" python3 tests/baseline_compare/growth.py "$a" "$rev" "$d/growth/$a" --before-cache
done
python3 tests/baseline_compare/analyze.py "$d/root"
python3 tests/baseline_compare/analyze_growth.py "$d/growth"
```
