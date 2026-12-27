# A · 12 月 17 日三方复审与双架构集成

## 下午复验 · 8a279d0

[三方检出](https://github.com/elec1roN1c/proj7-xv6-microkernel/tree/8a279d0d058a3c703b0f85dfd7cecb39ca172829) 包含 #23 `3d5239b`、#25 `ff9ffe7`、#24 `959c996` 及 #26 `5e29d51`。与上午相比，B 加强了 `run.py`、`test_trace.py`，探针和链接规则与上午相同。C 的两个判定器文件与上午集成修订相同。`src` 树未变。下午跑的是双端三方集成及专项回放。

- [队员原始记录回放](replay-bc.txt) 先验 B 的 27 项清单，再用 B 和 A 的检查器分别重放快照，C 的默认模式和 `--old` 互斥，双端 `v1fix` 记录通过四项路由检查。
- [A 复跑证据包](rerun-bc.tar.gz) 解包后运行 `sha256sum -c manifest.sha256`，295 项均通过。`check.txt` 记录分区哈希和路由行数。`map/ext2.img` 在冷启动前写入对应哈希，其他分区的归档哈希在跑完后计算。保留 `exec/kernel-exec.log`、`files` 原始串口、独立分区及路由表，省略整盘运行副本和编译日志。
- 三核 QEMU，两端各通过 11 个普通读用例和 ELF 失败重试、14 个双写场景、三后端创建换代、ACK 前后恢复。各自从串口重建的 42 行与 `files/routes.csv` 一致。每端 `exec/routes.csv` 7 项。两端各拒绝 B 的 16 个反例和 A 的 5 个反例，部分场景重叠。
- 两端均在 274429 处 op 4 取块 169，274432 处 op 2 取块 172 并读盘，274437 处 op 2 命中缓存。[B 通过技术复审](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/23#pullrequestreview-6386669620)。[C 的模式问题已修复，独立证据待补](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/25#pullrequestreview-6386681189)。C 的 `fixture_sha256` 取自初始整盘，`v1fix-exec-*` 未含原始串口。A 的这次归档与 C 的交付分开记录。

在项目开发容器中检出 `8a279d0`，于仓库根目录运行以下命令。

```sh
set -eu
unset CPPFLAGS
out=$(mktemp -d)
echo "$out"
sha=$(git rev-parse HEAD)
python3 tests/service/test_check_ext2_read_route.py
python3 tests/backend_route/test_create_exits.py -v
for arch in riscv loongarch; do
  python3 tests/integration/run.py "$arch" "$sha" "$out/$arch" --ack --two-writers
  (cd "$out/$arch/map" && sha256sum -c ext2.sha256)
  python3 tests/evidence/proj7-a-review-1217/negative.py "$out/$arch/map"
done
```

## 上午复验 · 8bb9e61

**集成检出 [8bb9e61](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/8bb9e61489290c6968fa5e618fa6df348cc10e3e)** 使用默认配置和 `proj7-xv6-dev:baseline`。RISC-V、LoongArch 均在三核 QEMU 上跑通 `--ack --two-writers`。主线仍为 `2d5310e`。本轮结果针对集成分支，不能直接当作原始 PR 已全部通过。

## 完整回归

[完整回归包](verify.tar.gz) 包含总输出 `verify.txt`、提交及源码树标识 `versions.txt` 和 30 份测试日志。解包后运行 `sha256sum -c verify.sha256`，实测 32 项全部一致。

从 `cc35435` 导出的干净目录运行 `make verify-all`，基础回归合计 22/22，含两端各 1 MiB 持久化读回。两端块服务和控制台全部通过。RISC-V、LoongArch 完整 `usertests` 各 69 个不同用例全部通过，含最后 6 个慢测试。汇总输出以 `verify-all: ALL GREEN` 结束。

在项目开发容器的仓库根目录可复现这一轮。

```sh
full=$(mktemp -d)
git archive cc35435 | tar -x -C "$full"
(cd "$full" && make verify-all)
```

核对 `cc35435` 到 `8bb9e61` 的差异，生产源码、构建入口和完整回归所用脚本均未变化。`make verify-all` 不覆盖下文的三方集成专项，后者在加强测试的 `8bb9e61` 单独执行。

## 复审及取舍

- [B 的 #23](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/23#pullrequestreview-6383483977) 固定 `9f712b8`，与 [A 的 #26](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/26) `fed04fb` 一起启用 op 4。正式请求、宿主服务分发和三类反例均通过。原探针只打印 op 4，无法单独证明越过 268 KiB 后的取块。已要求 B 补证据并独立复跑 A 的专项。未开 `--preview`。
- [C 的 #24](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/24) 从 `80517e3` 快进到 `959c996`。保留两份记录和主线 usertests 构建选项。跟随 C 的程序合并，修正 `run_waiting.py` 的命令、进程名和注入源文件。GitHub 已显示无冲突。[独立检出记录](console.tar.gz)与三方版本均通过三种控制台测试。只有 `run_waiting.py` 用内核标记证明读者在换代前已经等待读取。
- [C 的 #25](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/25#pullrequestreview-6383489892) 固定 `5638545`。覆写、ELF 及创建换代在真实输出上通过。但 `old_mode` 未参与分流，两端均[误收不匹配的模式](mode-before.txt)。A 在集成分支以 `338e8fc` 改为默认强制 v1，`--old` 只验旧版，并关联重开 inode、服务收件与数据块完成顺序。[两端各四种组合与 8 类反例](mode-after.txt)通过。C 原分支仍需独立修订。
- 首轮 `cc35435` 的 [RISC-V](riscv.txt)、[LoongArch](loongarch.txt)、[宿主检查](unit.txt)作为修正前对照保留。到 `8bb9e61` 只改测试与记录，`src` 树均为 `f05811bec3e36414ab877d3b7043b646869ffc62`。相对北航 `41290d3` 的 `src` 为 62 个文件，+6006/−128，含构建及测试。相对 `2d5310e` 的内核仅 `file.c` 和 `svc.h` 两个文件，+9/−4。行数不代表人工原创量。

## 同版本实测

[集成证据包](joint.tar.gz) 中 `riscv.txt`、`loongarch.txt`、`unit.txt` 和 `console.txt` 为汇总输出。各架构目录含服务串口、独立分区、文件与 ELF 的路由表。冷启动前在写入轮停机后从同一镜像截取分区，结束后统一生成归档清单。未归档整盘运行副本和编译日志。解包后 `sha256sum -c manifest.sha256` 应得到 301 项 OK。

| 检查 | RISC-V | LoongArch |
| --- | --- | --- |
| A 的错误回复、缺附件与 ELF 失败重试 | 12/12 | 12/12 |
| B 的普通读、冷读、换代、打开后删除 | 通过，拒绝 3 类反例 | 通过，拒绝 3 类反例 |
| 三后端文件操作与创建换代 | 42 行，三卷均通过 | 42 行，三卷均通过 |
| ELF 路由 | 7 行，挂载 ext2 冷读 2993 字节，4 次块完成 | 7 行，挂载 ext2 冷读 5212 字节，6 次块完成 |
| 根盘三个窗口与双写者 | 3 个窗口，14 项通过 | 3 个窗口，14 项通过 |
| ext2、FAT32 覆写与块服务交接 | 每卷 4 项，交接含 ACK 前后通过 | 每卷 4 项，交接含 ACK 前后通过 |
| 输出中途退出、已阻塞读者、换代后新输入 | 3/3 | 3/3 |

### 文件边界、缓存与设备证据

两端的 `map/cold.txt` 中，`mapread` 从 inode 15 读到 `LASTmore`，共享别名接续读取，短读后到 EOF。探针观察服务收到的请求、`fs_read_block` 的成功返回、服务到块驱动的成功回复及内核映射尝试。用 `debugfs` 从快照读取 inode 和目标块，按外层 token 关联。块号仅描述本轮。

| 偏移和片长 | 服务请求 | 取块和完成情况 |
| --- | --- | --- |
| 0 + 4、4 + 1017 | 两次 op 4 | 两次取 164，首次实际完成一次，第二次缓存命中 |
| 2048 + 1024、13312 + 1024 | 两次 op 4 | 直接和间接空洞。仅读元数据，后者另取表 167，无数据块读取 |
| 274429 + 3 | op 4，inode 15 | 取表 167、块 169，缓存命中。迁移范围没有内核读映射 |
| 274432 + 5、274437 + 1 | 两次 op 2，块 172 | 两次内核映射，块内偏移 0、5。第一次读盘，第二次命中缓存 |

[反例回放](negative.py)对每端分别删冷读完成、提前映射、删保留映射、更改片长、删目标取块，均按预期失败。`negatives.txt` 按 RISC-V、LoongArch 顺序记录。此项只证明受控夹具的映射边界，不代表大偏移或写映射已经迁出。

## 复跑

在含完整历史的临时检出切到 `8bb9e61`，使用项目开发镜像，留足镜像空间。控制台脚本另用同版独立检出，以免共享构建文件。

```sh
set -eu
unset CPPFLAGS
out=$(mktemp -d)
echo "$out"
sha=$(git rev-parse HEAD)
cc -Wall -Werror -fno-builtin -Isrc tests/ext2_user_map/service.c -o "$out/service"
"$out/service"
python3 tests/integration/test_fs_write_trace.py
python3 tests/backend_route/test_create_exits.py -v
python3 tests/service/test_check_ext2_read_route.py
for a in riscv loongarch; do
  python3 tests/integration/run.py "$a" "$sha" "$out/$a" --ack --two-writers
  (cd "$out/$a/map" && sha256sum -c ext2.sha256)
done
```

在包含本记录的分支可另跑 `python3 tests/evidence/proj7-a-review-1217/negative.py "$out/riscv/map"`，另一个架构同理。控制台按[专项命令](../../console_svc/README.md)分别运行 `run_inflight.py`、`run_waiting.py`、`run_waitread.py`。

本轮代码审查、合并冲突处理、增补检查和复验由 Codex（GPT-6）执行。A 的指令见[进度页](../../../docs/team-progress/a.md)。尚未替代 B、C 独立复核、个人贡献核实或冻结后的 120 次根盘实验。
