# A · 2026-12-16 ext2 逻辑读验收

**受测候选 [3a03e5c](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/3a03e5c4bbc69fefb30bf24ce5e83c5d2790ef9a)** 包含 A 的共享头 `d34b18f`、发送端 `6c152c9` 与 B 的草稿 [#23](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/23) `9f712b8`。候选独立于主线。默认编译选项，开发镜像 `proj7-xv6-dev:baseline`，不使用临时发送端。

[原始归档](sender.tar.gz) · [A 的命令和判据](../../ext2_read_contract/README.md)

| 验收 | RISC-V | LoongArch |
| --- | --- | --- |
| A 的回复与换代 | 10/10，2 次换代，12 个不同 token | 10/10，2 次换代，12 个不同 token |
| 仅比较前三个参数的负对照 | 第 4 例失败 | 第 4 例失败 |
| B 的正式发送端复跑 | 普通与冷启动通过，3 个反例被拒绝 | 普通与冷启动通过，3 个反例被拒绝 |
| 根盘提交前、提交后、ACK 后及排队双写者 | 3 个窗口、14 项通过 | 3 个窗口、14 项通过 |
| ext2 和 FAT32 覆写、块服务交接 | 每卷 4 项，含 ACK 故障的块服务检查通过 | 每卷 4 项，含 ACK 故障的块服务检查通过 |

归档内 `a1-*` 为 A 的串口和版本，`red/only.diff` 是仅用于隔离副本的故意退化，`red/*/serial.txt` 记录拒绝位置。`b-*` 含 B 夹具的分区快照、哈希和串口，`b.txt` 为两端复跑输出。`check-*/all.txt` 是按[集成入口](../../integration/run.py)分别执行根盘三窗口、排队写者、双卷覆写和块交接的输出，不计作完整三方集成，也不计入 B 的 120 轮恢复实验。

在包含 B 测试脚本的联调分支，按下列命令复验选块和重放。

```sh
set -eu
unset CPPFLAGS
out=$(mktemp -d)
echo "$out"
for arch in riscv loongarch; do
  python3 tests/ext2_user_map/run.py "$arch" 3a03e5c "$out/$arch"
  python3 tests/ext2_user_map/test_trace.py "$out/$arch"
  (cd "$out/$arch" && sha256sum -c ext2.sha256)
done
```
