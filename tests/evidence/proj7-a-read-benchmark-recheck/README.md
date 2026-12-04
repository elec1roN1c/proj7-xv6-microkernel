# A 独立复跑根盘读取基准

2026 年 12 月 4 日北京时间 08:06:14–08:09:53，从 B 的干净提交 `1314167` 运行原脚本。RISC-V 完成后再启动 LoongArch，两边退出码均为 0。每架构五对启动，交替交换 `vfs` 和 `svcfs` 的运行顺序。两个构建共用初始镜像，QEMU 三核、`cache=directsync`，来宾扫描同一份 16 KiB 热缓存文件。每次先校验文件内容和 EOF，再计时完整扫描 1000 遍。[B 的方法、对照和原始数据](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/1314167b01c09b8a266067aae64c6af5747d1de0/docs/proj7-b-read-benchmark.md)

| 架构 | 请求大小 | VFS 秒数中位 | svcfs 秒数中位 | A 配对耗时倍数中位（最小–最大） | B 配对中位 |
| --- | ---: | ---: | ---: | ---: | ---: |
| RISC-V | 512 B | 5.75 | 11.76 | 2.11（2.00–2.31） | 2.00 |
| RISC-V | 1024 B | 3.93 | 6.98 | 1.75（1.70–1.95） | 1.64 |
| LoongArch | 512 B | 2.10 | 4.91 | 2.28（1.95–2.52） | 2.35 |
| LoongArch | 1024 B | 1.45 | 2.89 | 2.00（1.78–2.08） | 1.94 |

每个倍数取本轮同一请求大小的 `svcfs.host_seconds / vfs.host_seconds`，末两列再对各自的五对取中位数。20 份 QEMU 启动日志共 40 条计时通过标记，与 CSV 中对应架构、轮次和路径的请求大小、扫描次数、每次字节数和来宾时钟读数逐项相符。本次也观察到两架构 1024 B 请求的相对耗时低于 512 B。该观察限于单客户端的热缓存顺序读取。[RISC-V 数据](riscv.csv) · [LoongArch 数据](loongarch.csv) · [20 份原始串口及两份构建日志](guest-logs.tar.gz)

A 使用 i7-14650HX、RISC-V GCC 13.2.0；B 记录的是 i9-14900HX、RISC-V GCC 11.1.0。两边 QEMU 均为 8.2.2，LoongArch GCC 均为 14.2.0。跨机器比较采用各自的配对比值，本实验测量的是完整读取路径，未单独拆分 IPC、调度和文件系统耗时。[A 的环境、起止时间和退出码](environment.txt)

在项目开发容器中，从包含 Git 历史的固定 `1314167` 干净检出执行。输出目录保存逐轮宿主计时、来宾时钟值和串口。

```bash
set -eu
test "$(git rev-parse HEAD)" = 1314167b01c09b8a266067aae64c6af5747d1de0
out=$(mktemp -d)
for arch in riscv loongarch; do
  python3 tests/read_benchmark/run.py "$arch" "$out/$arch" --pairs 5
done
```

本次复验由 Codex 按队内 A 的计划独立执行，队员可沿用上述命令进行人工复核。
