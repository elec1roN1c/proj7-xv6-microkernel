# 双服务读取集成后的完整回归

2026-12-07 北京时间 16:52:18 至 17:14:38，从 `11f4e2750b58f491bc21b8ee03574edccdafe65e` 的干净源码运行 `make verify-all`。历时 22 分 20 秒。命令输出 `verify-all: ALL GREEN`，命令与容器退出码均为 0。[完整命令输出（gzip）](verify-all.txt.gz)

| 验收 | RISC-V | LoongArch |
| --- | --- | --- |
| 兼容性矩阵 | 11/11 | 11/11 |
| 块服务 | 三种文件系统签名正确，空闲换代后重读成功 | 三种文件系统签名正确，空闲换代后重读成功 |
| 完整 `usertests`，三核 | 69 项，`ALL TESTS PASSED` | 69 项，`ALL TESTS PASSED` |

两种架构在同一轮中按仓库默认顺序执行。块服务 PID 均从 5 变为 10，换代前后读到相同的根盘超级块签名。LoongArch 的容量探测仍返回 0。普通内核的完整回归覆盖上述用例。冷读中两层服务对应到同一文件数据块的定向证据见[读取验收](../README.md)。[RISC-V 块服务](riscv-block.txt) · [LoongArch 块服务](loongarch-block.txt) · [RISC-V 完整 usertests](riscv-usertests.txt) · [LoongArch 完整 usertests](loongarch-usertests.txt)

在装有项目基线开发镜像的 Linux 或 WSL 环境中，从能访问该提交的仓库根目录执行。本次本地镜像 ID 为 `sha256:cb8dcc0527b23f13dcd6532539cb8369340dc193bd3a83a24a2d09d26170bcc8`。

```sh
work=$(mktemp -d)
git archive 11f4e2750b58f491bc21b8ee03574edccdafe65e | tar -x -C "$work"
docker run --rm -v "$work:/work" -w /work proj7-xv6-dev:baseline make verify-all
```
