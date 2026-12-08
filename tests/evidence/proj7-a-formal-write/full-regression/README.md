# B 正式单块写入候选的完整回归

A 从生产提交 `d9b7481fa2215e92df8b72738a73238ab47ecb80` 用 `git archive` 导出干净源码，在 WSL2 的基线开发容器顺序运行 `make verify-all`。北京时间 2026-12-08 17:01:24 开始，17:24:16 结束，用时 22 分 52 秒，退出码 0。镜像 `proj7-xv6-dev:baseline` 的本地 ID 为 `sha256:cb8dcc0527b23f13dcd6532539cb8369340dc193bd3a83a24a2d09d26170bcc8`。[完整命令输出](verify-all.txt.gz)

| 检查 | RISC-V | LoongArch |
| --- | --- | --- |
| 兼容性矩阵，共 22 项 | 11/11 | 11/11 |
| 块服务探测、空闲换代及重读 | [通过](block-riscv.txt.gz) | [通过](block-loongarch.txt.gz) |
| 三核完整 `usertests` | [69/69](usertests-riscv.txt.gz) | [69/69](usertests-loongarch.txt.gz) |

每个架构均在原始串口中核对了 69 个测试名称、每项的 `OK` 和末行 `ALL TESTS PASSED`。两架构的持久化测试在本次连续执行中均一次通过。正式写入的六个故障窗口与八次双客户端读取在独立构建中验收，见[停点盘、串口与数据核对](../first-candidate/README.md)。

在有本仓库对象和上述镜像的 Linux 或 WSL 中复跑：

```sh
candidate=d9b7481fa2215e92df8b72738a73238ab47ecb80
out=$(mktemp -d)
git archive "$candidate" | tar -xf - -C "$out"
docker run --rm -e HOME=/tmp -v "$out:/work" -w /work proj7-xv6-dev:baseline make verify-all
```
