# B · 文件系统与恢复

## 2026-12-17 · #23 正式发送端交叉复验和 268 KiB 边界

按 [A 的复审意见](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/23#pullrequestreview-6383483977)，从 `a-three-way-1217` 单独检出 [cc35435](https://github.com/elec1roN1c/proj7-xv6-microkernel/tree/cc35435)，三核 QEMU 使用正式发送端，全程未启用 `--preview`。B 的测试修订为 `86e114a`，沿用 A 在 `8bb9e61` 增加的探针和链接选项。两次集成提交的 `src` 树相同，均为 `f05811bec3e36414ab877d3b7043b646869ffc62`。

| 架构与原始串口 | A 的回复和换代测试 | B 的普通读、冷读与换代 | 停机后、冷启动前 ext2 分区 SHA-256 |
| --- | --- | --- | --- |
| [RISC-V](../../tests/evidence/proj7-b-ext2-review-1217/riscv.txt) | 12/12，PID 6 → 11 → 12 | 通过，PID 6 → 10 | `16128ee906d7851c89c85debf3e1e6bc88a7ffca76ca618625d06b4581c178bc` |
| [LoongArch](../../tests/evidence/proj7-b-ext2-review-1217/loongarch.txt) | 12/12，PID 6 → 11 → 12 | 通过，PID 6 → 10 | `35bb48db2f98b01c394ee30395759230ec11907a49aa39878a12cf977f53de77` |

A 的前 11 项检查普通读，另 1 项检查 ELF 收到错误设备号后拒绝执行、重试成功。B 的跨块读在第二片换代，别名从 12293 读到 `next`。原检查删掉 274432 的映射仍会通过。现按同轮快照校验操作码 4 的末片、操作码 2 的两次映射、取块和冷读完成。两端均拒绝 B 的 16 个反例，也通过 A 的边界检查并拒绝其 5 个反例。

[复跑命令与判据](../../tests/ext2_user_map/README.md) · [原始输出、分区及校验清单](../../tests/evidence/proj7-b-ext2-review-1217/evidence.tar.gz)

本轮由 Codex Desktop（GPT-6）按“对方又发布了，看一下并完成”和上述复审意见补充断言、执行测试并整理记录。B 本人复核和最终候选的 120 次根盘故障实验待单独记录。

## 2026-12-16 · ext2 读映射的自动化预验

`b-ext2-user-map` 从 `2d5310e` 起步，按该提交的[接口 v1](../proj7-ext2-logical-read.md)核对。实现与夹具为 `38f13ca`。[复跑入口和跨块实例](../../tests/ext2_user_map/README.md) · [两端原始证据](../../tests/evidence/proj7-b-ext2-user-map/evidence.tar.gz)

- **读写依赖。** [普通读与 ELF](../../src/kernel/file.c#L197) 目前由内核调用 [ext2_file_read_block](../../src/kernel/ext2.c#L972) 和 [ext2_bmap](../../src/kernel/ext2.c#L548)，向文件服务发操作码 2。v1 改为前 268 KiB 由 [svcfs](../../src/user/svcfs.c) 从磁盘 inode 选块，大偏移保留 2。[已有块覆写](../../src/kernel/file.c#L357) 仍要内核映射。路径、挂载、目录、分配和元数据写入仍在内核。
- **测试。** 两端以临时发送端读回 `DIRind01`，服务换代只重发后 5 字节，别名从 12293 读回 `next`。快照独立给出直接块 166、一级间接表 167、表项 0 指向的块 168。默认配置双端集成通过。用同一组 #22 测试回放 `a439f00`，旧检查漏掉 6 个身份或偏移反例和 2 个挂载卷错块反例，合并后的检查全部拒绝。
- **联调待办。** 待 A 提供共享头和发送端提交，在同一候选去掉 `--preview` 复跑，复验异常回复和重试。C 独立核对旧映射命中和实际设备完成。最终候选的 120 次根盘实验另计。

### 贡献来源核对

| 范围 | 已有记录 | 本人待核实 |
| --- | --- | --- |
| 根盘读写与恢复 | [读取](../proj7-b-read.md)、[代理实验](../proj7-b-journal.md)、[写入](../proj7-b-write.md) 记录了 Codex 起草、团队收据协议和既有 IPC | 本人方案选择、改动和复验记录 |
| 挂载卷读写与创建 | [ext2 读](../proj7-b-ext2-read.md)、[ext2 写](../proj7-b-ext2-overwrite.md)、[FAT32 读](../proj7-b-fat32-read.md)、[FAT32 写](../proj7-b-fat32-overwrite.md)、[创建与首写](../proj7-b-create-first-write.md) 记录了 AI 使用，复用北航 VFS 和卷格式实现 | 按提交核实设计和人工修改范围 |
| 本次读映射 | Codex Desktop（GPT-6，具体构建号未提供）按“有问题的你完善好”和接口 v1 生成本轮代码、夹具及记录，自动执行测试。盘面布局对照北航 ext2 实现，复用项目块缓存与 IPC | 本人独立实现、对照测试、接口确认和讲解待记录，C 待复核 |

本轮新增内容均为 AI 起草。此前各轮没有可核对的人工修改比例，待按实际差异和原始记录补充。以下个人任务保持待办。

## 2026-12-15 · #22 已合入，下一步由 B 本人负责 ext2 读映射

**个人待办 · 分支 `b-ext2-user-map` · C 复核**

- [ ] 12 月 16 日亲自对照 `src/kernel/ext2.c`、`src/user/svcfs.c`，用实际文件说明第 12 个直接块和第一个间接块如何定位，核对 A 的读请求约定。记录本人贡献和 AI 使用，独立回放 [#22 的失败案例](../../tests/evidence/proj7-a-pr22-1215/README.md)。
- [ ] 17–19 日亲自实现 `src/user/svcfs.c` 的 ext2 普通文件块定位，亲写跨块夹具和预期字节对照。先覆盖直接块和一级间接块。两端核对非对齐跨界数据、空洞读零、EOF 和换代后共享偏移。给出服务读取元数据并确定目标块的证据。保留原有写入、较大文件和 ELF 行为，说明未迁移范围。与 C 使用不同测试文件，公共观察器由 C 维护。
- [ ] 20–21 日亲自复跑 A 的异常回复测试，在同一候选上复测根盘三窗口。每端每窗口 20 次，共 120 次有效命中。提交前退出预期 `-1 / 偏移 4 / head!`，提交后未回复、ACK 后未回复均为 `4 / 偏移 8 / headtail!`。按请求号核对目标写有效提交分别 0、1、1 次，保留切断快照、重启内容和失败分类。每轮用独立目录，避免复用旧证据。
- [ ] 22–24 日整理恢复保证和边界，录制根盘故障演示，核验 C 的视频链接。

[共同验收条件、排期与记录模板](next.md) · [三窗口运行器](../../tests/integration/run_fs_write.py) · [盘面判定器](../../tests/service/audit_root_write.py)

## 2026-12-14 · #17 已合入，补齐总集成中的文件服务检查

A 已依次合入 [#19](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/19) 和 [#20](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/20)，合并提交分别为 `46357f6`、`f4d3f4d`。[主线验收](../../tests/evidence/proj7-a-integration-1214/README.md) 中两架构的 9 个创建、首写和覆写阶段都收到了文件服务请求。

B 从 `317eafe` 复跑时发现，旧总入口在缺少全部 6 项创建、首写记录时仍会返回成功。现已把三后端检查、创建和首写换代、FAT32 覆写退出纳入总入口。两架构各 42 行文件表与 A 一致，24 次创建及首写换代通过。旧版 `adafbea` 在第一处缺失时退出码为 1。[复跑步骤](../../tests/integration/README.md) · [正反对照和回归结果](../../tests/evidence/proj7-b-merged-fs/README.md)

下一步按[团队计划](../proj7-plan.md)在选定的答辩版本上复测根盘写入恢复。每种架构的三个窗口各需 20 次有效命中，逐轮核对返回值、有效提交次数、共享偏移和重启内容，另列失败、超时、未命中。创建、首写和挂载卷覆写仍依赖本次启动内的完成状态。

## 2026-12-14 · xv6、ext2、FAT32 创建与首写

[任务 #17](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/17) 第二步从 [PR #19](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/19) 的 `adafbea` 继续，生产候选 `a38df7b`。两架构三后端都能从文件服务收到创建和首写请求，目标卷块写成功，覆写前、后分别重启验证 `seedDATA`、`NEXTDATA` 和 EOF。另通过 24 次创建及首写时的服务退出。兼容性 22/22，完整 usertests 各 69/69，根盘恢复、exec、块服务换代和挂载盘覆写复验通过。[设计与证据](../proj7-b-create-first-write.md)

创建保留内核父目录解析，首写首个 1 KiB 通过服务，分配与日志仍在内核。

## 2026-12-13 · FAT32 已有范围覆写

[任务 #17](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/17) 第一步候选 `062b2fc` 从 `490ce24` 开发，复用写门，未改 IPC、监管和排队规则。两架构通过四字节覆写、非连续簇、别名偏移和两个退出窗口。兼容性 22/22，完整 usertests 各 69/69。[操作范围、复跑命令、退出结果和串口](../proj7-b-fat32-overwrite.md)

上轮 #12、#13 已合入，#10 已关闭。本轮下一项是三后端创建和首写。

## 2026-12-12 · FAT32 普通文件冷读

`b-fat32-read` 的生产候选 `045b162` 在 RISC-V 和 LoongArch 上均验证冷启动读回 `NEXTDATA`，SVC_FS 收到读请求，SVC_BLOCK 完成设备 3 的对应数据块读取。非对齐跨三个簇、`dup` 共享偏移和 EOF 无 I/O 均通过。FAT32 专项、服务回归及三后端对照均通过。[复跑命令与串口](../proj7-b-fat32-read.md)

[PR #9](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/9) 已合入主线 `725e624`，[Issue #4](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/4) 已关闭。按 [Issue #10](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/10) 将 FAT32 冷读和 ext2 已有块覆写分支分别交 A 审阅。

`b-ext2-write` 的独立生产候选 `43ae20c` 已在两种架构验证四字节覆写、写前文件服务退出、设备确认后回复前退出。共享偏移、重开和冷启动读回均通过。当前等 A 验收两个候选及合并后的全量回归。[覆写判据与证据](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/b-ext2-write/docs/proj7-b-ext2-overwrite.md)

## 2026-12-10 · 根盘写入复审、ext2 冷读与 C 联测

- `b-filesystem-write` 已纳入 PR #7，生产候选 `f77ba73dbbcbc8e8bb3e3ae4b8080a47becdb649`。原写者退出后服务晚完成，RISC-V 和 LoongArch 的 `dup` 别名均立即读到 EOF，同盘冷启动读回 `headLATE`。原有三个文件服务故障窗口在两个架构均通过。A 对该生产候选的完整回归为 22/22，两个架构的 `usertests` 各 69/69。[PR #6](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/6) · [A 的复验记录](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/93fa99c9e2af12483ba8e7095881abd7902b3b0c/tests/evidence/proj7-a-pr6-revision/README.md)
- `b-ext2-read` 的生产候选为 `2031b2dec45543cc99f5833d034417d43d7f14fd`。RISC-V 冷启动后，应用重开并读到 `NEXTDATA`，下一次读取返回 EOF。串口记录 SVC_FS 收到 READ，SVC_BLOCK 完成设备 2 上的数据块 164 读取。两架构 ext2 专项通过。[串口与复跑命令](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/b-ext2-read/docs/proj7-b-ext2-read.md)
- C 的联测采用 RISC-V 根盘已有块的四字节覆写。无故障对照记录了请求 `4294967297`、持久收据与同盘冷启动数据。[对照结果与联测判据](../proj7-b-c-write-handoff.md)

**当前状态**　PR #6 已合入主线 `f43ba421`。A 已独立验收 ext2 冷读，`b-ext2-read` 单独提 PR 待审。B/C 的根盘四字节覆写联测在两架构共完成 120 次块服务换代和 40 次无故障对照，全部通过，Issue #5 已关闭。[ext2 验收](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/4#issuecomment-7578109665) · [联测结果](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/5#issuecomment-7578574534)

## 2026-12-08 · PR #6 审阅修订

待确认写入可跨调用者恢复，收据在原请求结清前保留。无法验证的盘面记录返回未知。宿主测试和两架构的三个原有服务故障窗口均通过。两架构另验证了原写者退出、另一文件等待结清、别名沿用原请求号的顺序。修订版待 A 独立复验。[`PR #6`](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/6) · [设计与验证](../proj7-b-write.md#pr-6-审阅后的验证)

## 2026-12-08 · 正式根盘单块写入通过 A 的独立验收

独立分支 `b-filesystem-write` 从主线 `2e2c893` 开始。生产源码候选 `d9b7481` 将普通文件描述符上位于一个已有块内的写入派发给注册的 SVC_FS。数据、inode 和同一请求的收据在一笔日志事务中完成提交。收据位于根盘块 1 的偏移 64，长度 32 字节。

RISC-V 和 LoongArch 均通过提交前、已提交但 WRITE 尚未回复、ACK 尚未回复三个退出窗口。已提交的原写入返回 4，别名从偏移 8 写入一次 `!`，同盘重启读到 `headtail!`。提交前退出时原写入返回 -1，别名从偏移 4 写入一次 `!`，重启读到 `head!`。两架构的双客户端在途读取也通过复验。

A 从 `d9b7481` 独立构建，双架构的六个写入故障用例和八次双客户端读取全部通过。A 另从同一提交干净导出运行 `make verify-all`，用时 22 分 52 秒，退出码 0。兼容性矩阵 22/22，两个架构的块服务探测和空闲换代通过，三核完整 `usertests` 各 69/69，两边持久化测试一次通过。[故障窗口独立验收](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/3b94e0d88bc162c596fee1b2ef3957b17ac24228/tests/evidence/proj7-a-formal-write/first-candidate/README.md) · [完整回归](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/1ddb612171409b44632cf0cd1ce348cc3fc460bf/tests/evidence/proj7-a-formal-write/full-regression/README.md)

**下一步**　提交 `b-filesystem-write` 到 `main` 的 PR，由 A 核对生产源码和审阅恢复逻辑。C 的块服务在途换代继续按原分工推进。[Issue #4](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/4) · [写入计划、收据字段、复跑命令与串口](../proj7-b-write.md)

## 2026-12-02 · 根盘普通文件读取已接入用户态服务

- **读取已通过双架构验收。** `b-filesystem-read` 的 `6a63e03` 将 xv6 根盘普通文件的 `read()` 接到用户态 `SVC_FS`。在 RISC-V 和 LoongArch 上，分别在一次 `read()` 跨入间接块、服务尚未回复时终止服务。替换进程接手后读回正确内容，原描述符也从 `dup` 共享的正确偏移继续读取。兼容性回归 22/22，完整 `usertests` 两边各 69/69。[实现、复现命令和串口日志](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/6a63e03957f849ffd9250994c5f60103276fe27f/docs/proj7-b-read.md)
- **写入恢复已通过实验验证。** `b-c-integration` 在两个架构分别完成 60 次，覆盖事务开始前、已提交但 WRITE 未回复、收到 ACK 但未回复三个窗口。实验由测试进程更换服务，通过测试专用内核调用提交事务。正式 `SVC_FS` 目前处理根盘普通文件读取，路径解析、写入、日志、挂载和 ext2/FAT32 后端仍在内核。[双架构联调及每轮结果](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/b1697e4043b5abb271a6c1b5bb63d0d3aaa327e6/docs/proj7-integration.md)

**当前任务。** 把持久收据的 `WRITE/STATUS/ACK` 接入正式 `SVC_FS`，让监管器拉起的替换服务在报告就绪后能查到原请求结果。先验证 xv6 根盘上一笔落在单块内的小写入。

**下一次验收。** 由普通应用写入 `head`，再写 `tail` 时分别注入三个窗口，随后从 `dup` 共享描述符写 `!`。两个架构各测三例。事务开始前退出时，`write("tail", 4)` 返回 `-1`，别名从偏移 4 写入，重启后文件为 `head!`。其余窗口返回 `4`，别名从偏移 8 写入，重启后文件为 `headtail!`。串口记录旧服务退出、替换服务 PID 和就绪顺序，并核对旧 `WRITE` 没有重发。[现有故障用例与预期](a.md)

**需要配合。** 请 A 在同一提交复跑三组窗口，并一起核对服务换代后原请求号和共享偏移的结算。请 C 提供最小块读写调用样例，明确设备标识、块号单位、失败返回值及写入完成的含义，方便 B 用同一组断言联测实际驱动。[C 的进度](c.md)

本次根盘读取的实现、测试和说明由 Codex 辅助起草，人工复验按实际结果补录。[AI 使用说明](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/6a63e03957f849ffd9250994c5f60103276fe27f/docs/proj7-b-read.md)

## 2026-12-02 · 文件代理已接入磁盘收据实验

首条交接由 A 按 `b-filesystem` 分支的提交和日志整理，后续由 B 更新本页。

- **已独立复验**　`fcea9b3` 验证 xv6 根盘文件数据与完成记录在同一日志事务中恢复。A 在双架构复现了三个断电窗口，并直接检查磁盘镜像。[复验报告](../../tests/evidence/proj7-b-journal-recheck/README.md)
- **分支自测通过，待 A 独立复跑**　`08ae8b3` 增加文件服务退出实验。应用经 A 的代理写 `tail`，再从 `dup` 别名写 `!`。分支日志覆盖双架构、三个退出窗口及重启读盘。当前由测试协调进程更换服务，事务通过测试专用内核调用执行。[实验说明与两个架构的日志](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/08ae8b3d4fac4244a575a09c77ea81423e6ec9c3/docs/proj7-b-journal.md)

**建议下一步**　A 先[独立复跑六例](a.md)。按团队方案，B 可将持久收据查询和重启后的恢复接入正式用户态 `SVC_FS`。正式服务由监管器拉起，完成日志回放和根挂载后再报告就绪。验收沿用三个窗口的返回值、共享偏移和重启读盘结果，同时保存新旧服务 PID 与就绪顺序。[服务生命周期](../proj7-service-lifecycle.md)

**需要配合**　A 提供监管与代理对接，C 提供可实际读写的块设备接口。B、C 先约定设备标识、块号单位和失败返回值，这样 B 能用同一组文件内容断言替换磁盘后端。[C 的进度](c.md)
