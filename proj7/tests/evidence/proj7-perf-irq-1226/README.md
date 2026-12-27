# 八核中断修复后的双架构性能复测

12 月 26 日在同一台机器顺序运行三套实现，保留 619 份文件。这里的默认配置是单收据槽。双客户端实验用不同文件。配对提交的结果见[单独实验](../proj7-pair-speed-1225/README.md)，不计入本表。

| 版本 | 根盘与增长标记 | 路径标记 | 提交 |
|---|---|---|---|
| 北航 HandsoMeOS | buaa | before | `41290d31543e3e092c146d0bfd266f3ea16b30ce` |
| 压紧映像与复用暂存页之前 | team | inline | `641c6330369895ecdefd38256eba862221b4a33a` |
| 受测源码 | candidate | cache | `2f35705a05ab12e5d2aeeffa84e55cddb57cca50` |

生产树为 `8100b498f155f659d26da74527205b28fbaa1383`。测量程序所在提交为 `09325fa`。标签来自通用跑分脚本，含义按上表解释。

## 怎样读数字

Intel Core i7-14650HX，x86-64 Linux 容器，QEMU 8.2.2，3 个虚拟核，磁盘 `cache=directsync`。进程允许使用宿主逻辑 CPU 4、6、8、10、12、14。各组串行，每个架构内使用一致的应用、用户库与初始盘，三版本六种顺序各运行一次。每轮先计算受测吞吐除以同轮参照吞吐再减一，取六个比值的中位数。根盘表中的 `rate_change_pct` 是两个中位数的比率，下面统一采用 `paired_vs_buaa_pct`。计时包含主机与来宾间同步。可判断本机负载上的表现，六轮不足以估计任意机器或真实硬件的收益。

### 根盘读写

[原始分组摘要](root.csv)来自 252 个样本。热读复用 16 KiB 文件，计时段内设备读取为零。冷读为新盘启动后顺序读 128 KiB。覆写检查末笔收据，并用普通内核同盘重启，逐字检查两份目标文件和未覆盖区域。双客户端共用 256 次 4 B 覆写的总工作量。速率为六轮中位数。

| 负载 | RISC-V 速率 | 相对北航 | LoongArch 速率 | 相对北航 |
|---|---:|---:|---:|---:|
| 冷读 1 KiB | 1.204 MiB/s | −8.30% | 2.341 MiB/s | −26.88% |
| 热读 512 B | 2.633 MiB/s | −9.97% | 5.304 MiB/s | −38.78% |
| 热读 1 KiB | 5.095 MiB/s | +1.89% | 10.134 MiB/s | −28.50% |
| 热读 1 KiB，双客户端 | 3.910 MiB/s | −21.51% | 8.765 MiB/s | −40.52% |
| 覆写 4 B | 240.65 次/s | +2.89% | 210.77 次/s | −8.38% |
| 覆写 4 B，双客户端 | 238.56 次/s | +0.88% | 201.14 次/s | −56.86% |
| 覆写 1 KiB | 195.19 次/s | +2.95% | 189.47 次/s | −9.57% |

LoongArch 双客户端 4 B 覆写六轮均落后。北航每批设备写入中位数 770 次，本项目 1,536 次。RISC-V 对应为 1,532 和 1,536 次。北航可以合并重叠事务，单槽需要完成本笔确认才能复用。两个架构的双客户端热读均落后北航 6 轮，计时段中没有设备读写。

相对 `641c633`，1 KiB 双客户端热读吞吐变化为 −0.61% 和 +2.10%，4 B 双客户端覆写为 +0.54% 和 −1.59%。设备计数不足以分离调度、IPC、缓存和收据各自的耗时。

### 打开同一条热路径

每架构 216 批，每批 1,024 次打开，双客户端时每人 512 次，验证其执行区间重叠。两架构合计 442,368 次。每批检查设备计数不变，逐次打开取来宾计时器差值，排序后第 1,014 个样本为 P99。批次吞吐含打开、关闭与同步。深度 6 指卷根以下五级目录加文件名。测量版只替换了测试所用的 `uptime` 计时入口，来宾时钟数仅在同一架构内比较。单卷分位点见 [RISC-V 结果](depth-riscv.txt)及 [LoongArch 结果](depth-loongarch.txt)。原始批次见 [RISC-V 表](depth-riscv.csv)与 [LoongArch 表](depth-loongarch.csv)。

| 相对北航，三卷各六轮共 18 对 | RISC-V 吞吐 | RISC-V P99 | LoongArch 吞吐 | LoongArch P99 |
|---|---:|---:|---:|---:|
| 深度 1，单客户端 | +632.8% | −86.5% | +452.3% | −81.4% |
| 深度 6，单客户端 | +359.0% | −76.0% | +249.7% | −68.7% |
| 深度 1，双客户端 | +561.6% | −70.0% | +410.0% | −61.0% |
| 深度 6，双客户端 | +450.6% | −98.4% | +278.6% | −44.2% |

对照已包含目录优化的 `641c633`，深层双客户端吞吐变化为 −1.6% 和 +2.2%，P99 变化为 +7.0% 和 −3.6%。RISC-V 北航深层双客户端的 P99 常达到约 104 万个来宾时钟单位。不同架构的时钟值不可直接比较，结果不宜外推到冷路径。本轮改动针对的是在高编号虚拟核上恢复中断的正确性，测量用三核，不单独归因于该改动。[八核逐项实验](../proj7-irq-1226/README.md)另列。

### 三卷增长

[增长表](growth.csv)记录 216 个文件。每个文件从零增长到 128 KiB，分开计量创建和写入至关闭，下表取后者。每轮轮换卷与请求大小。逐字验证 36 组三卷快照、检查 ext2，再用原盘重启读到 EOF 并校验散列。

| 卷与请求大小 | RISC-V 相对北航 | 胜出轮次 | LoongArch 相对北航 | 胜出轮次 |
|---|---:|---:|---:|---:|
| xv6，512 B | −0.23% | 3/6 | −15.06% | 0/6 |
| xv6，4 KiB | +76.12% | 6/6 | +48.02% | 6/6 |
| ext2，512 B | +13.72% | 6/6 | +0.75% | 4/6 |
| ext2，4 KiB | +3.00% | 6/6 | −7.33% | 0/6 |
| FAT32，512 B | +19.91% | 6/6 | +4.71% | 4/6 |
| FAT32，4 KiB | +0.07% | 3/6 | −9.27% | 0/6 |

xv6 4 KiB 分次增长时，两架构设备写次数均为 431，写出 626 KiB，北航为 756 次、756 KiB。按页追加把同一次调用纳入一笔事务。相对已包含此优化的上一版，吞吐变化为 −1.66% 和 −3.67%。512 B 增长不符合按页条件，设备写请求为 2,150 次，写出 2,789 KiB，北航为 2,024 次和 2,024 KiB。结论随请求粒度改变。

### 异常记录

LoongArch 有 1 次在打印 hart 启动信息后、进入 init 前超时。仅在落盘散列不变时重新启动，保留运行总日志及下列串口。

- `root/loongarch/5-3-buaa.reboot.boot-timeout-1.log`

未舍弃任何已经开始计时的样本。该现象只描述本次环境。

## 离线复算

在开发容器、项目根目录下执行。无需仓库历史，预留 500 MiB。脚本复算两个架构的摘要、原始时钟排序和增长盘检查，核对 619 项散列。

```sh
set -eu
p=tests/evidence/proj7-perf-irq-1226
echo "538d0cba29ee13bdf35b10c38da9d0f56f8dc20d8177da807f26cc303ee6f08f  $p/dual.tar.xz" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p/dual.tar.xz" "$d"
(cd "$d" && sha256sum --quiet -c SHA256SUMS)
test "$(tail -1 "$d/run.log")" = EXIT:0
test "$(find "$d" -name '*boot-timeout*' | wc -l)" -eq 1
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
rev=2f35705a05ab12e5d2aeeffa84e55cddb57cca50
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
