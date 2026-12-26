# 用户态读缓存的双架构性能复测

12 月 26 日在同一台机器顺序运行三套实现，保留 621 份文件。这里的默认配置是单收据槽。双客户端实验用不同文件。配对提交的结果见[单独实验](../proj7-pair-speed-1225/README.md)，不计入本表。

| 版本 | 根盘与增长标记 | 路径标记 | 提交 |
|---|---|---|---|
| 北航 HandsoMeOS | buaa | before | `41290d31543e3e092c146d0bfd266f3ea16b30ce` |
| 文件服务加入逻辑读缓存之前 | team | inline | `4cd1984c1f3c985ad0f539f046e1cd825eecb30a` |
| 受测源码 | candidate | cache | `e841c4da0854b19acc23e07c4ff2af32af2b1867` |

生产树为 `9e0814274628148b13955f10a084cd14a4cc44b6`。测量程序所在提交为 `c60f392`。标签来自通用跑分脚本，含义按上表解释。

## 怎样读数字

Intel Core i7-14650HX，x86-64 Linux 容器，QEMU 8.2.2，3 个虚拟核，磁盘 `cache=directsync`。进程允许使用宿主逻辑 CPU 4、6、8、10、12、14。各组串行，每个架构内使用一致的应用、用户库与初始盘，三版本六种顺序各运行一次。每轮先计算受测吞吐除以同轮参照吞吐再减一，取六个比值的中位数。根盘表中的 `rate_change_pct` 是两个中位数的比率，下面统一采用 `paired_vs_buaa_pct`。计时包含主机与来宾间同步。可判断本机负载上的表现，六轮不足以估计任意机器或真实硬件的收益。

### 根盘读写

[原始分组摘要](root.csv)来自 252 个样本。热读复用 16 KiB 文件，计时段内设备读取为零。冷读为新盘启动后顺序读 128 KiB。覆写检查末笔收据，并用普通内核同盘重启，逐字检查两份目标文件和未覆盖区域。双客户端共用 256 次 4 B 覆写的总工作量。速率为六轮中位数。

| 负载 | RISC-V 速率 | 相对北航 | LoongArch 速率 | 相对北航 |
|---|---:|---:|---:|---:|
| 冷读 1 KiB | 1.540 MiB/s | +15.61% | 2.398 MiB/s | −24.23% |
| 热读 512 B | 5.151 MiB/s | +63.88% | 9.046 MiB/s | +1.92% |
| 热读 1 KiB | 9.529 MiB/s | +79.69% | 17.138 MiB/s | +14.37% |
| 热读 1 KiB，双客户端 | 8.898 MiB/s | +68.86% | 16.215 MiB/s | +9.09% |
| 覆写 4 B | 335.57 次/s | +35.35% | 217.39 次/s | −5.95% |
| 覆写 4 B，双客户端 | 331.82 次/s | +35.01% | 208.61 次/s | −52.16% |
| 覆写 1 KiB | 281.96 次/s | +36.29% | 197.27 次/s | −5.59% |

对照 `4cd1984`，生产差异只有用户态文件服务。两个架构的 1 KiB 单、双客户端热读均为 6/6 对提高。独立的[单核计数和反例](../proj7-readcache-1226/README.md)显示，反复读取 2 KiB 时，三卷均保留文件服务回复，重读时已无需再向内核取块。计数构建未参加计时。这里的热文件正好与 16 KiB 缓存预算相同，另做[工作集大小对照](../proj7-window-1226/README.md)。

冷读相对 `4cd1984` 的中位数变化是 −1.38% 和 −3.61%，仅 3/6 和 2/6 对提高。LoongArch 4 B 双客户端覆写在六轮里均慢于北航，设备写请求中位数为 1,536 对 770。RISC-V 对应为 1,536 对 1,532，六轮吞吐均高于北航。并发提交的合并程度因平台而异，默认单收据仍然逐笔确认。

相对 `4cd1984`，1 KiB 双客户端热读吞吐变化为 +45.58% 和 +49.28%，4 B 双客户端覆写为 +2.74% 和 +0.11%。设备计数不足以分离调度、IPC、缓存和收据各自的耗时。

### 打开同一条热路径

每架构 216 批，每批 1,024 次打开，双客户端时每人 512 次，验证其执行区间重叠。两架构合计 442,368 次。每批检查设备计数不变，逐次打开取来宾计时器差值，排序后第 1,014 个样本为 P99。批次吞吐含打开、关闭与同步。深度 6 指卷根以下五级目录加文件名。测量版只替换了测试所用的 `uptime` 计时入口，来宾时钟数仅在同一架构内比较。单卷分位点见 [RISC-V 结果](depth-riscv.txt)及 [LoongArch 结果](depth-loongarch.txt)。原始批次见 [RISC-V 表](depth-riscv.csv)与 [LoongArch 表](depth-loongarch.csv)。

| 相对北航，三卷各六轮共 18 对 | RISC-V 吞吐 | RISC-V P99 | LoongArch 吞吐 | LoongArch P99 |
|---|---:|---:|---:|---:|
| 深度 1，单客户端 | +1149.4% | −92.1% | +677.1% | −86.2% |
| 深度 6，单客户端 | +640.3% | −84.7% | +370.7% | −75.2% |
| 深度 1，双客户端 | +1130.7% | −93.7% | +656.3% | −74.2% |
| 深度 6，双客户端 | +702.2% | −99.0% | +388.0% | −51.6% |

对照已包含目录优化的 `4cd1984`，深层双客户端吞吐变化为 −0.9% 和 +2.9%，P99 变化为 −3.0% 和 −3.8%。两架构的深层双客户端吞吐仅有 5/18 和 14/18 对提高，P99 各有 10/18 对降低。单客户端深度 6 的 P99 分别变化 −1.6% 和 −1.2%。这些差值未呈现跨平台、跨目录负载的一致加速。北航 RISC-V 深层双客户端 P99 的个别值特别高，会放大相对降幅。

### 三卷增长

[增长表](growth.csv)记录 216 个文件。每个文件从零增长到 128 KiB，分开计量创建和写入至关闭，下表取后者。每轮轮换卷与请求大小。逐字验证 36 组三卷快照、检查 ext2，再用原盘重启读到 EOF 并校验散列。

| 卷与请求大小 | RISC-V 相对北航 | 胜出轮次 | LoongArch 相对北航 | 胜出轮次 |
|---|---:|---:|---:|---:|
| xv6，512 B | +29.27% | 6/6 | −10.22% | 0/6 |
| xv6，4 KiB | +117.87% | 6/6 | +50.51% | 6/6 |
| ext2，512 B | +36.78% | 6/6 | +9.02% | 5/6 |
| ext2，4 KiB | +31.38% | 6/6 | +2.98% | 5/6 |
| FAT32，512 B | +52.66% | 6/6 | +12.16% | 5/6 |
| FAT32，4 KiB | +32.99% | 6/6 | −2.62% | 1/6 |

xv6 4 KiB 分次增长时，两架构设备写次数均为 431，写出 626 KiB，北航为 756 次、756 KiB。按页追加把同一次调用纳入一笔事务。相对已包含此优化的上一版，吞吐变化为 −1.85% 和 −9.86%。512 B 增长不符合按页条件，设备写请求为 2,150 次，写出 2,789 KiB，北航为 2,024 次和 2,024 KiB。结论随请求粒度改变。

### 异常记录

LoongArch 有 3 次在打印 hart 启动信息后、进入 init 前超时。仅在落盘散列不变时重新启动，保留运行总日志及下列串口。

- `depth/loongarch/5-before.boot-timeout-1.log`
- `root/loongarch/2-1-buaa.boot-timeout-1.log`
- `root/loongarch/6-3-buaa.boot-timeout-1.log`

未舍弃任何已经开始计时的样本。该现象只描述本次环境。

## 离线复算

在开发容器、项目根目录下执行。无需仓库历史，预留 500 MiB。脚本复算两个架构的摘要、原始时钟排序和增长盘检查，核对 621 项散列。

```sh
set -eu
p=tests/evidence/proj7-perf-readcache-1226
echo "eb73708165377665a1e9631d73687620ec7a20b78f4627b3b1cfc1a12741f4e0  $p/dual.tar.xz" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p/dual.tar.xz" "$d"
(cd "$d" && sha256sum --quiet -c SHA256SUMS)
test "$(tail -1 "$d/run.log")" = EXIT:0
test "$(find "$d" -name '*boot-timeout*' | wc -l)" -eq 3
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
rev=e841c4da0854b19acc23e07c4ff2af32af2b1867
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
