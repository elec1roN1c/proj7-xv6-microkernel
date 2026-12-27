# 重做合并后的三卷增长性能

对照组为北航 `41290d3`、合并前 `7e21bcc`，候选为 `ae90287`。三者在相同的一台机器上使用同一组 6 个宿主逻辑 CPU，QEMU 3 核、directsync、北航编译的同一应用和初始镜像。每轮轮换工作负载顺序，三种版本的 6 种顺序各用一次。以下百分比先按轮配对再取中位数，吞吐越大越好。计时区间从放行写入到关闭完成，排除创建、复读和重启。写请求数为 QMP 计数器差值。

| 架构 | 根盘单次写入 | 每文件设备写请求，前 → 后 | 数据写放大，前后相同 | 相对 7e21bcc | 对北航 |
|---|---:|---:|---:|---:|---:|
| RISC-V | 512 B | 2789 → 2150 | 21.79 倍 | +20.4% | +2.8% |
| RISC-V | 4096 B | 1637 → 1254 | 12.79 倍 | +22.9% | −32.0% |
| LoongArch | 512 B | 2789 → 2150 | 21.79 倍 | +22.4% | −14.7% |
| LoongArch | 4096 B | 1637 → 1254 | 12.79 倍 | +24.3% | −38.6% |

根盘每种条件对上一版 6 轮全胜。每次增长到 128 KiB，逐块确认仍有明显成本。ext2 与 FAT32 相对上一版的配对中位数在 −4.72% 到 +1.81% 之间，各项只胜 2 或 3 轮，证据不足以主张提速。完整结果见 [summary.csv](summary.csv)。候选还包括服务用户态停滞检测和来源声明，因此这里报告整版实测。单次事务的差别见[冷启动及计数对照](../proj7-redo-1225/README.md)。

## 从磁盘证据重算

以下操作核对 301 份文件的 SHA-256，校验 36 套三卷分区、216 个独立文件及重启读回，并重算全表。Python 3.12 和 e2fsprogs 可直接在项目开发容器中使用。

```sh
set -eu
p=tests/evidence/proj7-redo-growth-1225
echo "4e5db693f04a3b3e4686fdfeafdb7b2bec43b1bd079e6fda731a34f0061f296c  $p/dual.tar.xz" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p/dual.tar.xz" "$d"
(cd "$d" && sha256sum --quiet -c SHA256SUMS)
python3 tests/baseline_compare/analyze_growth.py "$d" > "$d/check.csv"
cmp "$d/check.csv" "$p/summary.csv"
```

## 从头运行

在保留历史的仓库中运行，避免其他 QEMU 实例同时争用 CPU 或磁盘。请根据实际宿主选同一组可用 CPU。下方为本次机器的选择。

```sh
set -eu
d=$(mktemp -d)
for a in riscv loongarch; do
  taskset -c 4,6,8,10,12,14 python3 tests/baseline_compare/growth.py "$a" ae90287 "$d/$a" --before-redo
done
python3 tests/baseline_compare/analyze_growth.py "$d"
```
