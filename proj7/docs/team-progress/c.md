# C · 驱动与验证

## 2026-12-17 · 在 8a279d0 补齐 A 要求的双架构独立证据

按 A 对 PR #25 的第二轮复核，从 `a-three-way-1217` 的 `8a279d0`（合并我方
`ff9ffe7`）重新独立跑了两端，不开 `--preview`，未改判定器：

- `tests/ext2_user_map/run.py` + `tests/integration/check_ext2_boundary.py`：
  RISC-V 与 LoongArch 均 `ordinary PASS`、`cold PASS`、`PASS inode=15`。
  保留 `cold.txt`、`ext2.img`、`ext2.sha256`、`check-ext2-boundary.txt`
  （`tests/evidence/proj7-c-ext2-route-proof/a8-map-{riscv,loongarch}/`）。
  快照 SHA-256：RISC-V `350d2666…62d2`，LoongArch `dfb59b29…745d`。
- `tests/exec_route/run.py`：两端均 `exec route PASS`；保留 `kernel-exec.log`
  原始串口、同轮 `elf.ext2` 与 `elf.ext2.sha256`
  （`a8-exec-{riscv,loongarch}/`）。实际停机分区 `elf.ext2` SHA-256：
  RISC-V `f3214594…7f22`，LoongArch `042894c4…7a49`。

关键偏移核对（两架构一致）：`274429+3` 为迁移范围内 `op=4` 逻辑读，
服务经 inode 15/间接块 167 选中物理块 169，因前序 `zeros()` 已把该块读入
缓存，本片无设备完成（`io=[]`）；`274432+5` 越过 274432 边界，内核仍映射
`route map 9 15 274432 172 0`，`op=2` 读物理块 172 且发生冷读设备完成
（`io=[172]`）；`274437+1` 同样 `op=2` 读块 172，为缓存命中（`io=[]`）。
详细记录与复跑命令见[证据 README](../../tests/evidence/proj7-c-ext2-route-proof/README.md#9-2026-12-17-在-8a279d0-上的独立双架构证据)。

本机 `github.com` git 协议暂不可达，`8a279d0` 提交对象与缺失 blob 按 GitHub
API 取回后在本地复原并校验 SHA 一致。

## 2026-12-17 · 按 A 复审修正模式分流与顺序校验

A 的复审指出：`check_ext2_read_route.py` 的 `old_mode` 未参与分流，默认入口
误收旧版、`--old` 误收 v1。已复现并修正：

- 改用 argparse：默认强制 v1（`fs_received == "4"`、必须有 `route read`）；
  `--old` 只接受历史记录并拒绝 `route read`。
- 增加校验：重开 inode 与服务请求 inode 一致；`route fs` 收件与 `route read`
  四参数逐项一致且恰好一条；目标块完成恰好一次且位于请求之后。
- 单元测试加入 8 种模式组合（双架构 × 基线/v1 × 默认/`--old`）及 3 类新反例
  （错重开 inode、错收件、完成早于交付），全部通过。

对应 A 集成分支 `338e8fc` 的严格分流；A 对 #24 的 `959c996` 已修正
`run_waiting.py` 中合并后的探针命令。PR #25 现含本次修订。修订后在 `3a03e5c` 上双架构端到端复跑：`backend_route --create-exits` 与 `exec_route` 均 PASS（证据 `v1fix-*`）。

## 2026-12-16 · 按 A 的 #25 反馈修订并在联调候选验证

按 A 在 [PR #25](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/25)
的反馈修了三处旧字段假设，并显式区分历史与 v1 判据：

- 覆写检查：dev==2 要求 1 条 v1 读，按快照取块，并要求覆写阶段首行为合法
  `route map` 写映射（核对合法写映射）；覆盖内核加 `--wrap=ext2_file_read_block`。
- ELF：trace 增加 `elf token`；校验 token 唯一/高位，ext2 要求 op 4、dev=2，
  并按快照解析块集合与冷启动块完成一致。
- create-exit：按 A 的判据校验首写块、换代后 `route fs ... 4 inode 0 8` 与
  `route read` token；历史回放路径保留。`check_ext2_read_route.py` 默认只按 v1，
  历史证据显式 `--old`。

在 A+B 联调候选 `3a03e5c` 上双架构实跑：`backend_route --create-exits` 与
`exec_route` 均通过（RISC-V/LoongArch）。证据在
`tests/evidence/proj7-c-ext2-route-proof/v1-*`。

## 2026-12-16 · LoongArch 基线、v1 判定器与反例单测

- **LoongArch 基线**：与 RISC-V 一致，`route map 9 15 0 164`、
  `route fs 6 9 2 164 0 8`、`check_ext2_read_route.py` 通过；接收后退出用例
  `ext2 exit baseline: PASS (loongarch)`。快照 `kernel-route-ext2-cold.ext2.gz`
  可由独立解析器得到 inode 15 偏移 0 → 块 164。
- **v1 判定器**：`tests/service/check_ext2_read_route.py` 按旧版/新版自动判：
  可见 `route read`（op 4，四参数 + token）时要求迁移范围内 `route map` 零命中、
  服务选块与快照一致、EOF 零请求零 I/O；否则保持旧版两条事件检查。旧版双架构
  基线仍通过。
- **判定器兼容**：`check_create_route.py` 接受 ext2 读 `fs_received` 为 4 或 2；
  `check_overwrite_route.py` 用 ext2 快照解析 v1 读的物理块；`exec_route/trace.c`
  打印第 4 参数、`run.py` 校验 op 4 的绝对偏移、EXT2DEV 与内核映射零命中。
  旧版 `exec_route`（RISC-V）回归通过，见 `exec-old-riscv/`。
- **反例单测**：`tests/service/test_check_ext2_read_route.py` 用基线快照与合成
  v1 trace 验证五种拒绝：错目标块、漏掉接收记录、旧 PID、迁移范围内核映射命中、
  旧 op 2。仍待真实 op 4 候选上的端到端反例。

## 2026-12-16 · 独立复验 B 的 ext2 映射边界测试

在 `origin/b-ext2-user-map`（`9f712b8`）独立运行 B 的预览入口，候选
`38f13ca`，RISC-V 与 LoongArch 均 `RUN=0 / TRACE=0`；`test_trace.py` 对
原始 trace 与“删去 inode/间接表记录、改错目标块”三类反例分别接受/拒绝。
证据在 `tests/evidence/proj7-c-ext2-route-proof/bmap-verify-*`。这是 B 的
预览（临时发送端），不是 A 的正式 op 4 发送端。

## 2026-12-16 · 接口确认（ext2 逻辑读 v1）

- 确认文档提交：`2d5310e`（`docs/proj7-ext2-logical-read.md`）。
- 测试入口：`tests/backend_route/run.py`（`--arch riscv|loongarch`，
  `--create-exits`）、`tests/service/check_ext2_read_route.py`、
  `tests/service/check_create_route.py`、`tests/service/check_overwrite_route.py`、
  `tests/exec_route/run.py`。
- 本分支已加：`route map`（旧内核映射探针）、`route read`（op 4 四参数与
  token）、ext2 冷读分区快照 `<kernel>-ext2-cold.ext2`。
- 疑问/阻塞：A 的共享头文件 `SVC_FS_READ_EXT2_LOGICAL = 4` 尚未推送，main
  仍只有 op 2；B 的 `b-ext2-user-map` 用 `--preview` 临时发送端预验。
  C 的 v1 判据按文档先写，待 A 的提交落地后在同一候选上验证。

## 2026-12-16 · 个人贡献与 AI 使用记录

| 日期、分支与提交 | 本人做了什么，为什么 | 基线与 AI 来源 | 本人运行的命令、架构和原始证据 | 同伴复核与遗留问题 |
| --- | --- | --- | --- | --- |
| 2026-12-12–15，`c-console-full`，`cb6d1c7` / `0f2560a` / `2170d14` / `80517e3`，PR #18 | 我负责 C 的控制台服务化：让 `SVC_CONSOLE` 通过 `dev_map` 拥有 UART，输入、行编辑回显和输出都在服务内完成；内核只保留输出环形缓冲、`console_input` 行注入和 panic/早期启动的同步兜底。我按 A 的复审意见补了四个故障点和独立写模式，并发现退出时本地缓冲会丢字节，改为逐字节从环形缓冲取数；随后补了输出在途退出和等待输入换代的验收 | 基于 `b88b9d2`。AI 用于接口对照、测试清单整理和脚本检查；方案取舍、代码审阅、命令执行和结果核对由我负责，关键提示词待补到 AI 说明 | `make verify-all` 全绿（22/22、双架构 block/console 专项、双架构完整 usertests）；`tests/console_svc/run.sh`、`run_inflight.py`、`run_waitread.py` 双架构通过；证据 `tests/evidence/proj7-c-console-full/` | 待 A 联测与独立复跑；我还要能现场讲清环形缓冲丢失唤醒、LoongArch UART 边沿不屏蔽、逐字节排空和 FIFO 限制 |
| 2026-12-16，`c-ext2-route-proof`，`fe061bd` / `f8092d6` / `ff2ebd2` / `fc52a58` / `76600f1` / `4fd0c41` / `d58ee0a` | 我在 `46e9207` 上先抓旧版 ext2 冷读与“服务接收后退出”的双架构基线，先写新旧判据；加 `ext2_file_read_block` 的旧路径探针，写 v1 判定器（op 4、四参数、迁移范围内核映射零命中、服务选块与独立快照一致）和五类反例单测；更新 `check_create_route.py`、`check_overwrite_route.py`、`exec_route` 以兼容 op 4；并独立复跑 B 的 `b-ext2-user-map` 预览 | 基线 `46e9207`（`2d5310e` 同源码）；接口文档 `2d5310e`。AI 用于整理判据、生成检查脚本与反例草稿；我负责运行、核对和结论 | 双架构 `tests/backend_route/run.py`、`run_exit_baseline.py` 与 `check_ext2_read_route.py`；旧版 `route map 9 15 0 164`、`route fs 6 9 2 164 0 8`；`exec_route` 旧版 RISC-V 通过；B 预览双架构 `RUN=0 / TRACE=0`；证据 `tests/evidence/proj7-c-ext2-route-proof/` | 新版 `op=4` 端到端、真实反例和双架构联合验收仍等 A 的共享头文件；个人复核与现场讲解待补 |

**AI 使用补充**　上述两轮的测试脚本、检查脚本和文档初稿有 AI 辅助整理，具体工具、提示词、采纳与修改范围按团队要求在 `docs/contest/ai_usage.md` 和答辩材料中补全；本页只记录我实际负责的方案、运行和证据。

## 2026-12-16 · 独立复验 B 的 ext2 映射边界测试

在 `origin/b-ext2-user-map`（`9f712b8`）独立运行 B 的预览入口，候选
`38f13ca`，RISC-V 与 LoongArch 均 `RUN=0 / TRACE=0`；`test_trace.py` 对
原始 trace 与“删去 inode/间接表记录、改错目标块”三类反例分别接受/拒绝。
证据在 `tests/evidence/proj7-c-ext2-route-proof/bmap-verify-*`。这是 B 的
预览（临时发送端），不是 A 的正式 op 4 发送端。

## 2026-12-16 · 接口确认（ext2 逻辑读 v1）

- 确认文档提交：`2d5310e`（`docs/proj7-ext2-logical-read.md`）。
- 测试入口：`tests/backend_route/run.py`（`--arch riscv|loongarch`，
  `--create-exits`）、`tests/service/check_ext2_read_route.py`、
  `tests/service/check_create_route.py`、`tests/service/check_overwrite_route.py`、
  `tests/exec_route/run.py`。
- 本分支已加：`route map`（旧内核映射探针）、`route read`（op 4 四参数与
  token）、ext2 冷读分区快照 `<kernel>-ext2-cold.ext2`。
- 疑问/阻塞：A 的共享头文件 `SVC_FS_READ_EXT2_LOGICAL = 4` 尚未推送，main
  仍只有 op 2；B 的 `b-ext2-user-map` 用 `--preview` 临时发送端预验。
  C 的 v1 判据按文档先写，待 A 的提交落地后在同一候选上验证。

## 2026-12-16 · ext2 路由证明基线（46e9207）

在 `c-ext2-route-proof` 分支先记录旧版证据，尚未改生产代码。

**旧版 ext2 冷读**（`tests/backend_route/run.py 46e9207`，RISC-V）：应用 9 →
文件服务 6 → 块服务 5；`route fs 6 9 2 164 0 8`，即 `op=2`、块 164；块服务
完成 `dev 2 block 164 ok=1`。内核映射位置在 `file.c:read_service_file()` 的
ext2 分支，发 IPC 前调用 `ext2_file_read_block`。

**旧版接收后退出**：测试副本让首笔 ext2 读在 `svcfs` 收到后退出，内核重试
到新代；`cat /mnt/hello.c` 内容完整，`svcfs` 两代就绪。串口与复跑脚本在
[证据目录](../../tests/evidence/proj7-c-ext2-route-proof/README.md)。

**新旧判据（先写后验）**：旧版迁移范围内 `ext2_file_read_block` 命中且
`op=2`；新版应为零命中、`op=4 [inum, offset, len, 2]`，越界片（offset ≥
274432）仍命中旧路径作正对照。A 的共享头文件尚未推送，新版判据待接入。

## 2026-12-15 · 下一步由 C 本人负责独立验证与驱动演示

**个人待办 · 分支 `c-ext2-route-proof` · A 复核**

- [x] 12 月 16 日亲自在 `46e9207` 获取一笔 ext2 冷读和一次接收后退出的串口，标注调用者、文件服务、块服务、映射位置和换代 PID。记录本人贡献及 AI 使用。在看新版输出前先写清新旧版各自应在哪里通过或失败。
  （双架构基线、贡献与 AI 记录、先写判据均已完成，见下方 12-16 记录；本人复核与讲解仍待补。）
- [ ] 17–19 日亲写只用于测试的旧路径调用探针和反例。负责 `tests/backend_route/`、`tests/service/check_*_route.py` 及 `tests/exec_route/` 中受接口影响的判据。已迁移读路径调用内核旧映射必须报错，旧版命中、新版不命中。两架构核对服务得到的块、冷读完成块和应用数据。故意改错目标块、漏掉接收记录、改用旧 PID，三项均须被拒绝。保留 #22 的创建、首写换代与覆写检查。独立复验 B 的边界测试。
- [ ] 20–21 日在候选上亲自跑[块服务](../../tests/block_svc/README.md)和[控制台](../../tests/console_svc/README.md)。每端 4 处读故障和 4 处写故障全部通过，错误写入对照按预期失败。阻塞输入换代后读者收到正确字节，输出中断时 `KILLNOW`、`RECOVERED` 各一次，独立任务计数 64，shell 可继续使用。解释哪些保证依赖设备完成语义。
- [ ] 22–24 日负责同机对照与本队视频。分开记录默认版和实验版，单、双客户端各至少 5 轮，吞吐和延迟分别测，不跨轮比较。视频用真实串口展示新旧 PID、换代前后的独立任务和跨架构结果。把原始记录交 A，链接交 B 验证。

[共同验收条件、排期与记录模板](next.md) · [#22 复审基准](../../tests/evidence/proj7-a-pr22-1215/README.md)

## 2026-12-13 · 等待输入期间控制台换代

补充 A 要求的“等待输入期间退出、等待者返回”：`consoletest waitread` 在前台杀死控制台
服务，子进程阻塞在 `read(0)`；换代就绪后输入一行，等待者返回完整
`HELLO_INPUT`。另一子场景由 `consoletest inflight` 覆盖输出在途退出与独立计数。

双架构结果：旧/新 PID 均为 4→10，等待者均返回 `HELLO_INPUT`。串口在
[证据目录](../../tests/evidence/proj7-c-console-full/README.md)。

```sh
python3 tests/console_svc/run_waitread.py /tmp/c-wait-rv --arch riscv
python3 tests/console_svc/run_waitread.py /tmp/c-wait-la --arch loongarch
```

## 2026-12-13 · 控制台输出在途退出与字节核对

按 issue #11 追加要求补充在途退出验收：测试构建的 `svcconsole` 写出
`KILLNOW` 前两个字节后退出，剩余字节留在内核环形缓冲，由新代恰好补写
一次；`consoletest inflight` 另用管道让独立子进程计数 64 次，验证停机期间其他
任务继续运行。

过程中发现并修复一个真实恢复缺陷：服务原先一次从环形缓冲读 64 字节到
本地再逐字节写，退出时本地剩余字节会丢失。现改为每次只从内核取 1 字节，
退出后未写出的字节仍在缓冲中。

结果：RISC-V 与 LoongArch 均 `KILLNOW` 出现 1 次、`RECOVERED` 1 次、
计数 64、旧/新 PID 4→10。串口在
[证据目录](../../tests/evidence/proj7-c-console-full/README.md)。

**复跑**

```sh
python3 tests/console_svc/run_inflight.py /tmp/c-inflight-rv --arch riscv
python3 tests/console_svc/run_inflight.py /tmp/c-inflight-la --arch loongarch
```

## 2026-12-12 · 控制台完整用户态（issue #11）

`SVC_CONSOLE` 现在真正拥有 UART：读取输入、行编辑与回显、向 UART 写输出
都在服务内完成。内核只保留输出环形缓冲 `klog` 与 `console_readlog`、
`console_input` 行注入、`^P` 控制，以及 panic/早期启动的同步直写。

**接口/系统调用**　新增 `console_readlog`（45）、`console_input`（46）、
`console_ctrl`（47）；控制台服务用 `dev_map(DEV_CONSOLE)` 映射 UART 窗口。
`dev_info` 增加 `mmio_off`，因为 16550 在 LoongArch 的物理地址
`0x1fe001e0` 不在页首，页粒度映射必须带上页内偏移。
`kernel/console.c` 的 `printf` 在服务就绪后写入环形缓冲（满则丢弃并计数），
用户 `write()` 在缓冲满时等待；服务死亡时内核屏蔽 UART 中断、保留缓冲。

**验证**　新增 `tests/console_svc`（`make console_svc` /
`make loongarch_console_svc`，已加入 `verify-all`）。双架构覆盖：

- 输入经服务进入行缓冲并输出；
- 退格与 `^U` 整行删除在服务端编辑回显；
- 杀死控制台服务、监管器换代后输入输出继续；
- 普通进程不能 `dev_map` 控制台、读缓冲、注入输入或发控制键。

RISC-V 与 LoongArch 均通过，原始串口在
[证据目录](../../tests/evidence/proj7-c-console-full/README.md)。

**边界**　panic 与用户态输出可能交织；服务停机期间输入受 16550 FIFO 限制，
缓冲满时内核输出丢弃（有计数）。

**AI 使用**　本轮由 Claude Code 按 issue #11 设计并实现，双架构 QEMU 验证；
人工复核待补。

## 2026-12-10 · PR #8 复审修订

A 复审发现写场景的判定盲点：如果第二个窗口的旧写和新代写都不改变临时块，
盘上残留第一窗口的数据仍会被判 PASS。已按复审意见修订：

- 故障点拆为四个：真正的发布前（`a->idx` 前进前）、索引已发布但未 `dev_kick`、
  `dev_kick` 后、设备状态为 0 完成并 `dev_ack` 后回复前；
- 写场景每个窗口使用独立模式 `0xa5+point+i`，并在写入前检查盘面不得已经是
  该窗口的预期模式；
- 完成窗口只有设备状态为 0 才计入成功；非零状态单独记录并判失败。

结果：RISC-V / LoongArch 各 8 个场景（读 4 + 写 4）全部通过。负对照把点 2
的旧写和新代写都替换成读 scratch 块，双架构都在点 2 正确失败。串口、负对照
和复跑命令在[证据目录](../../tests/evidence/proj7-c-block-inflight/README.md)。
候选为 `c-block-inflight` 分支本次修订提交；A 将以正常设备与模拟漏写两组
结果复审。

## 2026-12-09 · 块请求在途时的服务换代（读 + 写，双架构）

已认领 issue #5。在最新主线（PR #3 合入后的块服务）上验证了“块请求在途时
终止服务、监管器拉起替换代、新代重读同一已知块”的完整路径。

**故障点**　测试构建的 `svcblock` 支持 `SVC_BLOCK_ARM`，在下列位置退出：
`dev_kick` 之前（请求未提交）、`dev_kick` 之后（设备在途）、完成回收后
`ipc_reply` 之前（回复丢失）。注入只发生在临时源码副本；生产 `svcblock`
不实现 ARM，写准入检查保持 PR #3 的状态。

**结果**　两个架构各完成六个场景（读 3 + 写 3），全部通过：

| 架构 | 读：点 1/2/3 old→new | 读回 | 写：点 1/2/3 old→new | 写后读 |
|---|---|---|---|---|
| RISC-V | 5→9 / 9→10 / 10→11 | magic `0x10203040` | 11→12 / 12→13 / 13→14 | 块 65535 逐字节一致 |
| LoongArch | 5→9 / 9→10 / 10→11 | magic `0x10203040` | 11→12 / 12→13 / 13→14 | 块 65535 逐字节一致 |

读场景每次等待新代 READY 后直接读 `ROOTDEV` 块 1；写场景把在途写按“未知”
处理，新代重新写 `FAT32DEV` 块 65535 并读回校验。设备复位完成前旧 DMA 的
保留由 A 的 `51fa658` 处理，本轮未观察到复位未完成就初始化新队列。

**候选与复跑**　候选为 `c-block-inflight` 分支上本页所在提交。串口与判定器
输出在[证据目录](../../tests/evidence/proj7-c-block-inflight/README.md)。
复跑：

```sh
python3 tests/block_svc/run_inflight.py /tmp/proj7-c-inflight-riscv --arch riscv
python3 tests/block_svc/run_inflight.py /tmp/proj7-c-inflight-loongarch --arch loongarch
```

**边界**　这是直接块客户端的验收，不经过内核 VFS；正式 `SVC_FS` 写入与
收据/STATUS 语义仍由 B 的服务验收。写入场景不宣称断电崩溃一致性。

**下一步**　请 A 在固定 SHA 上独立复验；C 继续把在途换代接入正式文件服务
的写路径，并补性能对照。

**AI 使用**　本轮由 Claude Code 阅读 issue #5 与 PR #3 修正，设计三个在途
故障点、`blkinflight` 客户端和临时源码注入脚本，并在双架构 QEMU 上执行；
人工复验与 A 的独立复跑待补。

## 2026-12-08 · A 发给 C 的阶段交接

用户态块读、空闲重启及集成版的 LoongArch 完整 `usertests` 均已通过。请接续验证块请求在途时的换代，先交 RISC-V 一笔真实读取的故障点、候选 SHA、原始串口和同块重读结果，再扩展到写入及 LoongArch。请在任务中回复认领或阻塞点，后续在本页记录实际进展。[指派给 newpeoplecoming 的任务及验收条件](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/5)

**给 C 的提醒**　请在下方按日期更新，最新一条放在最上面。首次更新时，请补上驱动这边最近通过的测试、正在做的任务，以及下一个可以交给 B 验证的接口或样例。[可引用的 B/C 联调记录](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/b1697e4043b5abb271a6c1b5bb63d0d3aaa327e6/docs/proj7-integration.md)

## 2026-12-05 · 双架构用户态块服务与重启验收

**已完成**　`SVC_BLOCK` 在两个架构上拥有真实 virtio-blk：服务自己映射 MMIO、
初始化队列、提交描述符、回收 used ring；内核只保留映射、中断路由、门铃和
死亡复位。RISC-V 走 virtio-mmio，LoongArch 走 virtio-pci。内核现有 VFS 的
块 I/O 已经改经 `kipc_guarded` 进入该服务，`fsinit` 和 `/init` 的首次读盘
就走在用户态块服务上。服务空闲被杀死后，监管器拉起新代，同一块可再次读出。

**接口（给 B）**　块请求四条参数：`[0]` 逻辑设备（`ROOTDEV`/`EXT2DEV`/
`FAT32DEV`），`[1]` 块号（1 KiB 单位），`[2]` 计数（当前必须为 1），
`[3]` 调用方请求号；读用 `IPC_FROM_SERVER` 附件，写用 `IPC_TO_SERVER`，
长度均为 `BSIZE`。回复 `args[0]=0` 表示设备完成且状态字节为 0，负值表示
已证明的设备错误；服务死亡导致 IPC 失败时，写结果必须按“未知”处理，不能
当成成功或失败。读写都以 1 KiB 为单位，跨块请求拆成多条。

**验证**　RISC-V：`blkprobe` 直读三后端超级块（xv6 `0x10203040`、ext2
`0xEF53`、fat32 `0xAA55`）通过；`blkfault` 空闲杀死服务并在换代后重读
通过；`usertests -q`（CPUS=3）与完整 `usertests` 均 `ALL TESTS PASSED`。
LoongArch：`blkprobe` 通过，基线 `usertests -q` 通过；完整 `usertests`
复跑中。新增 `tests/block_svc/`（`make block_svc` /
`make loongarch_block_svc`），并纳入 `make verify-all`。

**下一步**　1) 完成 LoongArch 完整 `usertests`；2) 把阻塞点从“空闲重启”
推进到“提交前/完成后回复前”三个窗口；3) 控制台从发送服务推进到完整
TX/RX 用户态；4) 与 B 用同一组文件断言联测正式 `SVC_FS`；5) 采集内核
直读 vs 用户块服务的单块延迟与吞吐。

**AI 使用**　本轮由 Claude Code 阅读仓库、设计并实现设备窗口/DMA 竞技场/
中断屏蔽与双架构块服务，随后用双架构 QEMU 回归和故障注入验证；提示要点
为“内核只保留 map/route/reset，服务真正拥有队列；重启必须复位设备并清空
DMA；LoongArch 的 INTx 丢失要有用户态兜底”。人工复核与后续修改记录待补。

## 2026-12-02 · 用户态控制台发送服务可重启

首条交接由 A 按 `c-console` 分支的提交和日志整理，后续由 C 更新本页。

**分支自测通过**　`c6a5f96` 让普通应用的控制台 `write` 经 IPC 进入用户态 `svcconsole`。分支记录覆盖 RISC-V 和 LoongArch：服务换代后立即发送 95 字节成功；旧服务已输出 8 字节后退出，首块写入返回 `-1`，串口只出现一次旧前缀，新服务可继续发送。普通构建全量回归 22/22，完整 `usertests` 两架构各 69/69。UART 寄存器访问、中断、输入编辑及启动和 panic 输出仍由内核负责。[实现与验收说明](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/c6a5f963052a28985bd997b0b144aa3839914e14/docs/proj7-service-lifecycle.md#控制台发送服务) · [分支测试记录](https://github.com/elec1roN1c/proj7-xv6-microkernel/tree/c6a5f963052a28985bd997b0b144aa3839914e14/tests/evidence/proj7-c-console)

**建议下一步**　按团队方案优先打通 `SVC_BLOCK` 的一笔真实块读，让 B 有可以对接的入口。先在 RISC-V 让用户态服务向 virtio 提交请求并回收完成项，读出一个内容已知的磁盘块，再在 LoongArch 的 PCI 路径重复。验收记录附上磁盘块号、预期和实际内容，以及同一请求从 IPC 到队列完成的日志。[团队实施方案](../proj7-plan.md)

**需要配合**　C 向 B 交付设备标识、块号单位、读写结果和最小调用样例，与 A 确认中断通知、复位与旧队列回收约定。A 复跑 B 当前的代理实验可独立进行。[A 的验收计划](a.md) · [B 的接口需求](b.md)
