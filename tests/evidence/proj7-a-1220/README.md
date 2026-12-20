# A · 12 月 20 日统一候选

## C 的 #25 复审

C 的 `5b8c60b` 只增加文档和证据。原 a8-map 两端的 ext2.img 被 *.img 忽略，只有原始串口、校验值和判定输出。原件未恢复，无法验证当时分区的字节内容。保留 C 的记录，另附 [A 同版本复跑包](review25.tar.gz)。新快照仅与本轮串口配套，不能拿去验证 C 的旧摘要。

在 `8a279d0` 上使用同提交的测试，三核 QEMU，不启用 preview。两个架构的普通读、冷读、换代、边界、错误轨迹拒绝和 exec 均通过。A 的分区 SHA-256 为 RISC-V `c1a6d8c4cf95746aca96e1fe81eb40bb3c25fb8b68ff95f39d6e2a69bec257d4`、LoongArch `0596ae0a7ca75ee73a3c20477138384186b57b3e31d5a6af888f88a16b56773d`。两端与 C 的映射事件、边界行顺序一致。C 的 elf.ext2 原件均通过校验。由原件提取 /go，重放每端 6 条应用 ELF 路径，两次实验每端 7 行 CSV 一致。旧版 274432 起走 op 2，统一候选改走 op 4，两个版本的验收判据不同。

在含完整 Git 历史的开发容器仓库根目录执行以下命令重放旧版证据。旧测试与新快照解压在临时目录中。

```sh
set -eu
repo=$PWD
out=$(mktemp -d)
git archive 8a279d0 tests/exec_route tests/service tests/journal tests/integration tests/ext2_user_map | tar -x -C "$out"
tar xzf tests/evidence/proj7-a-1220/review25.tar.gz -C "$out"
cd "$out"
sha256sum -c manifest.sha256
PYTHONPATH=tests python3 replay.py "$repo/tests/evidence/proj7-c-ext2-route-proof" .
for a in riscv loongarch; do
  python3 tests/integration/check_ext2_boundary.py "map-$a"
  python3 tests/ext2_user_map/test_trace.py "map-$a"
done
```
