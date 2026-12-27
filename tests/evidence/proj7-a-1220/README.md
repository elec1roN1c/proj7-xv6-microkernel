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

## 目录名随请求传递

[集成、对照日志与计时原始记录](inline20.tar.gz) 和 [分项回归](inline20-regression.tar.gz) 在不同目录解包，分别运行 `sha256sum -c inline20.sha256` 和 `sha256sum -c manifest.sha256`。在前一个目录运行 `python3 paired20.py` 可从两轮原始 CSV 复核版本、样本数、计时顺序、串口、块设备计数和下表。

**改动**　`71a77f7` 的查询操作 6、7、8 沿用 48 字节 IPC 消息。前两个参数为父目录和大小，后 16 字节按两个小端架构编码 2 字节设备号和 14 字节名字，不满部分填零。服务核对设备后取出名字，再恢复四个完整回复字段。内核仍检查回复者、操作码、父目录、大小、设备和结果范围。每个普通分量省一次 ipc_data，仍需一次同步往返。通用 IPC、写事务、锁顺序与目录缓存策略未改。内核与嵌入的服务必须成套构建，不支持混搭旧查询协议。

**路径验证**　增加测试专用探针，拒绝另取名字的 ipc_data，保留普通文件数据传输。禁止内核旧目录扫描的探针同时启用。主线等价生产源码 `7fb14e2` 两端普通镜像通过，探针镜像在 /README 触发 lookup denied attachment 8。优化版两端普通及探针镜像均通过。主机测试按字节独立打包，核对第 14 个字符、错设备、完整回复及零次附件传输。冷启复验和换代检查仍使用相同文件内容与目录结果。

**计时方法**　对照为已合入的 `0c15ea9`，候选为 `71a77f7`。每种架构单核 QEMU，两轮独立构建，每轮六对，轮换三种路径顺序和版本先后。同一轮同一架构共用一份应用和初始磁盘，每个版本独立启动。单批预热且前后读回校验，计时区间只包含 2048 次只读打开和关闭及首尾同步。设备操作数均无增量。下表单位为每批均摊微秒，取各版本 12 批中位数。降幅为两组中位数之差除以主线中位数。另列同轮配对降幅的中位数和胜出次数，保留慢批。

| 架构 | 卷 | 主线 | 优化版 | 中位数降幅 | 配对降幅中位数 | 更快批次 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| RISC-V | xv6 | 317.16 | 295.25 | 6.91% | 8.00% | 12/12 |
| RISC-V | ext2 | 534.29 | 512.07 | 4.16% | 4.38% | 8/12 |
| RISC-V | fat32 | 504.05 | 456.49 | 9.44% | 7.29% | 11/12 |
| LoongArch | xv6 | 136.25 | 125.93 | 7.58% | 8.75% | 12/12 |
| LoongArch | ext2 | 251.29 | 247.35 | 1.57% | 1.90% | 7/12 |
| LoongArch | fat32 | 237.57 | 196.99 | 17.08% | 11.52% | 9/12 |

两端总集成与分项回归全通过。两端各通过完整用户测试 69/69，SMP 的 keep、full、verify 各为 4、2、4 次。两轮共 72 对中 59 对更快，根盘两端合计 24 对全部更快。LoongArch ext2 第一轮中位数下降 7.37%，第二轮反向上升 6.29%，两轮合计 7/12 对更快，此路径收益不稳定。

两轮各 36 对，全部 144 个计时批次均保留。该指标覆盖单核 QEMU 的重复只读打开和关闭。它不能代表冷盘、并发负载、应用整体吞吐或真实硬件的尾延迟。两轮之间重建初始盘，单轮内控制镜像和程序一致。复跑时在优化分支使用下面的命令，需保留两个历史提交。旧版负对照单独执行，预期在拒绝目录附件时失败。

```sh
set -eu
out=$(mktemp -d)
python3 tests/runner/test_prompt.py
cc -Wall -Werror -fno-builtin -Isrc -fsanitize=undefined,bounds -fno-sanitize-recover=all tests/ext2_user_map/service.c -o "$out/service"
"$out/service"
for arch in riscv loongarch; do
  python3 tests/integration/run.py "$arch" 71a77f7 "$out/$arch" --ack --two-writers
  python3 tests/service/test_fat32_read_route.py "$out/$arch/files"
done
for round in inlinetime inlinetime2; do
  for arch in riscv loongarch; do
    python3 tests/ext2_lookup/bench.py "$arch" 0c15ea9 71a77f7 "$out/$round/$arch"
  done
done
```

### LoongArch ext2 单独加测

看到第二轮方向变化后另做一次单卷试验，提前固定 12 对，交替先后次序，每批从 2048 增加到 4096 次。24 批均无设备操作增量，11/12 对更快。中位数从 241.79 降至 215.88 微秒，降幅 10.72%，同轮配对降幅中位数 9.02%。本次路径、批长和测量安排与三卷轮换不同，单列结果，不替换前两轮或合并计算。

[加测记录与脚本](ext2repeat.tar.gz) 解包后运行 `sha256sum -c manifest.sha256`。复跑时从优化分支仓库根目录使用空目录，避免改动解压的原始样本。

```sh
out=$(mktemp -d)
tar xzf tests/evidence/proj7-a-1220/ext2repeat.tar.gz -C "$out" repeat.py
PYTHONPATH=tests/ext2_lookup python3 "$out/repeat.py"
```
