# 4 B 覆写 · 同一版本三种配置与北航原版

本轮只比较 **xv6 已有块内覆写**。北航为 `41290d3`，另三种构建同为 `b1e33ef`。每种架构每个阶段共用北航生成的同一应用和磁盘起点，均为 3 个虚拟核、directsync、相同宿主 CPU 集。用两组平衡的四轮顺序交错运行，每个内核在每一顺位出现两次。无主动凑对等待。两客户端写不同文件，共 256 次操作。吞吐来自未插计时探针的构建。延迟来自同源另编的计时构建，计 `filewrite` 入口到返回的硬件计数差，跨架构不比较绝对数值。

## 实测结果

每格是 8 轮吞吐中位数，单位为次/秒。最后两列是双客户端每批的设备写请求数和写入量中位数。底层设备计数来自 QMP。

| 架构 | 版本 | 1 客户端 | 2 客户端 | 写请求 | KiB |
|---|---|---:|---:|---:|---:|
| RISC-V | 北航 | 271.76 | 269.22 | 1528 | 1528 |
| RISC-V | 默认单槽 | 276.98 | 269.47 | 1536 | 1792 |
| RISC-V | 配对、整块确认 | 274.81 | 376.32 | 1028 | 1284 |
| RISC-V | 配对、半块确认 | 269.23 | 372.89 | 1028 | 1156 |
| LoongArch | 北航 | 240.55 | 475.47 | 770 | 770 |
| LoongArch | 默认单槽 | 208.48 | 213.26 | 1536 | 1792 |
| LoongArch | 配对、整块确认 | 208.40 | 307.49 | 1024 | 1280 |
| LoongArch | 配对、半块确认 | 210.97 | 305.17 | 1024 | 1152 |

- 对默认配置，整块确认配对的双客户端吞吐先按轮相除再取中位数，RISC-V 高 39.04%，LoongArch 高 44.18%，两边 8 轮均胜。两个架构的单客户端变化为 +0.27% 与 −0.27%，各胜 4 轮。
- 对北航，同一配对配置的双客户端结果为 +39.02% 与 −35.32%。北航在 LoongArch 上仅需约 770 次设备写。对本实验的 128 对完整配对，本项目仍需 1024 次，其中 256 次用于两个客户端各自确认。设备计数可以解释部分差距，不能单独证明全部原因。
- 每次完整配对比各写一次节省 4 次请求和 4 KiB，整块与半块确认的请求次数相同。每批约 127 或 128 对，由总写入字节和操作数两条公式交叉验证，另有第二槽真实请求号、字节数、ACK 状态及重启复读佐证。该配对率只适用于本负载。

## 单客户端尾部复测

另编两种配对内核，交替前后顺序，12 轮每种各 3,072 次。下表为各轮 P99 的中位数和合并样本 P99。两项均用最近秩计算，越小越好。

| 架构 | 整块中位 P99 | 半块中位 P99 | 整块合并 P99 | 半块合并 P99 |
|---|---:|---:|---:|---:|
| RISC-V | 64221 | 75028 | 66793 | 78130 |
| LoongArch | 1882848 | 1906188.5 | 1945913 | 1923085 |

半块节省了字节数，在 RISC-V 复测中两种尾部统计都高约 17%。LoongArch 两个统计量方向不同。首轮和尾部复测的绝对耗时有明显波动，两个阶段分别构建，只做各阶段内部的比较。没有稳定的吞吐收益支持默认启用半块确认。选择默认单槽的另外原因是[双槽跨重启决策的限制](../proj7-paired-1225/README.md)。

[完整 RISC-V 表](riscv.csv) · [完整 LoongArch 表](loongarch.csv) · [尾部表](tail.csv)。表中 `buaa / team / previous / candidate` 依次对应原版、单槽、配对整块、配对半块。

## 复核与重建

658 份已校验记录含 256 个主试验批次和 48 个追加尾部批次的控制台、复读、计数器与构建信息。共 77,824 次覆写。每个主试验批次都记录两槽原始字节，追加复测由实跑脚本检查收据，额外保存延迟序列和计数。离线程序检查轮序、配置、收据字段、吞吐计算、尾部样本及重启读取。

```sh
set -eu
p=tests/evidence/proj7-pair-speed-1225
echo "37a53355978ac4f4c1e8b9808f28140d2d1306ab5a060d0d414f3beb42911b6b  $p/dual.tar.xz" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p/dual.tar.xz" "$d"
(cd "$d" && sha256sum --quiet -c SHA256SUMS)
python3 tests/baseline_compare/analyze_matched.py "$d" > "$d/check.csv"
cmp "$d/check.csv" "$p/tail.csv"
for a in riscv loongarch; do cmp "$d/$a/summary.csv" "$p/$a.csv"; done
```

在带历史的仓库中串行重建。调整为本机可用的同一组 CPU。

```sh
set -eu
d=$(mktemp -d)
for a in riscv loongarch; do
  taskset -c 4,6,8,10,12,14 python3 tests/baseline_compare/run_pair.py "$a" b1e33ef "$d/$a" --matched
  python3 tests/baseline_compare/analyze_redo.py "$d/$a" --matched > "$d/$a/summary.csv"
done
for a in riscv loongarch; do
  taskset -c 4,6,8,10,12,14 python3 tests/baseline_compare/recheck_tail.py "$a" b1e33ef "$d/tail-$a" --matched
done
python3 tests/baseline_compare/analyze_matched.py "$d"
```
