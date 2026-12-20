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

## 统一候选

集成基于 `7fb14e2`，包含 #23 的 `3d5239b`、#24 的 `959c996`、#25 的 `5b8c60b`、#26 的 `5e29d51` 及 A 的 `13dd158`。原主线 `2d5310e` 是共同祖先。生产源码树 `1fdeaf252e0640cf54bedd624c33e2701eaad58a`。默认构建，双架构三核 QEMU 集成，开启 ACK 和双写者验证。未使用预览发送端。

[总集成与失败现场](unified20.tar.gz) 在独立目录解包并运行 `sha256sum -c unified20.sha256`。[分项回归](unified20-regression.tar.gz) 解包后执行 `sha256sum -c manifest.sha256`。归档包括串口、检查结果和指定停机分区，省略完整运行盘。每端检查 42 条应用路由、7 条 ELF 路由、39 条目录回复及 87 组错误记录。两端分别只读检查三个 ext2 分区。另有根盘收据、ACK、双写者、首次分配冲突、创建和写入服务退出测试。

回归按独立导出目录执行 22 个基线和挂载测试、两端完整用户测试、块服务、控制台服务和服务专项。完整用户测试按架构分容器。合计 30 项，未把分项回归表述为整条 make verify-all 命令。两端的 SMP 用例采用修订后的 `fed126e`，其余沿用 `7fb14e2` 结果。两者生产内容一致。

### SMP 复现及修复

首次 RISC-V 在第 12 条命令后等待，取回串口时主动中止，未计通过。旧测试加实时输出复现三次，两次完整通过，另一次出现相同等待，取回串口时中止。见 smp20-evidence 下的原始日志和过程记录。两次等待均为 full 成功、新提示符、两次 keep 成功，最后一行没有提示符。旧判据要求提示符位于输出末尾。只修测试程序，保留原并发顺序和超时要求，按当批新提示符及后台完成数判定，另查全程成功次数。两端复跑 22 条命令都通过。

按下面的步骤在开发容器复查。完整用户测试与其他 QEMU 作业分开运行。

```sh
set -eu
python3 tests/runner/test_prompt.py
out=$(mktemp -d)
for a in riscv loongarch; do
  python3 tests/integration/run.py "$a" 7fb14e2 "$out/$a" --ack --two-writers
  python3 tests/service/test_fat32_read_route.py "$out/$a/files"
done
make smp && make run
make loongarch_smp && make run
```
