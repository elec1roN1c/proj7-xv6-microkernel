# A · 内核、IPC 与联调

## 2026-12-15 · 单客户端分段计时与独立扇区确认

**保留默认配置。** `1837589` 为根文件系统增加了可选的 `PROJ7_SECTOR_ACK`。两张收据仍分别确认、同步完成。每笔 ACK 从 1,024 B 缩到 512 B，一组双写从 10 KiB 降为 9 KiB，仍需 8 次设备写。单客户端 256 次覆写减少 128 KiB，仍需 1,536 次设备写。

上轮 RISC-V 单客户端吞吐下降 10.3%。单独交替复跑 `96b45bb` 和 `6c0be5e` 各 12 批后，RISC-V 变化 +0.6%，LoongArch +1.1%，未复现稳定回退。另测 6 轮，两端进入写入队列的占比均低于 0.1%。从通知设备到块服务确认中断的时间分别占 66.7% 和 86.5%，其中包含调度。

`6c0be5e` 整块 ACK 与 `1837589` 扇区 ACK 同机轮换 8 轮，每批 256 次 4 B 覆写。表中为相对整块 ACK 的变化。

| 架构 | 客户端 | 每批写入量（KiB） | 吞吐 | P95 | P99 |
| --- | ---: | ---: | ---: | ---: | ---: |
| LoongArch | 1 | 1792 → 1664 | +0.4% | −1.0% | +15.3% |
| LoongArch | 2 | 1280 → 1152 | +0.3% | +1.1% | +6.1% |
| RISC-V | 1 | 1792 → 1664 | −1.0% | −0.5% | −9.9% |
| RISC-V | 2 | 1284 → 1156 | +3.0% | +0.7% | +13.5% |

单独复查 12 轮，每个架构每版各 3,072 次单客户端写入。LoongArch 的批次 P99 中位数下降 1.8%，汇总 P99 升高 20.4%。RISC-V 两项分别下降 4.7%、8.9%。两端均只有 6/12 批次 P99 更低，暂不认定尾延迟稳定改善。

双架构各通过旧版合并 19 项、扇区确认合并 23 项、独立双槽 7 项。四个新增故障点分别在两笔 ACK 通知设备后和完成未回复时终止块服务，重试、写入偏移、两张收据与冷启动复读均通过。两端默认和实验配置的总集成都通过，完整 usertests 每端每配置均为 69 项通过，默认版 `run_all.sh` 22/22。

[实验结果与日志](../../tests/evidence/proj7-a-sector-ack-1215/README.md) · [复跑命令](../../tests/integration/README.md#单客户端分段计时与扇区确认)

**下一步**　优先在 LoongArch 把设备通知至确认拆成通知到中断、中断到块服务唤醒、唤醒到确认三段，将慢请求与 P99 对齐。先量化每次同步等待的固定成本，再决定优化唤醒还是提交路径。保留独立确认与故障重试，复跑双架构验收后再考虑修改默认配置。

## 2026-12-15 · 三块日志合并与单客户端复查

`670a75b` 在双客户端合并版本中把连续的三块重做日志交给块服务一次写完。发布日志头、回写、清头和两次 ACK 保持原顺序。每组设备请求 10 → 8，写入量仍为 10 KiB。默认单槽版不变。

- 双架构各 19 项恢复验收通过。新增设备通知后退出、设备完成但回复前退出，以及回写后清空日志头前断电。默认和合并版总集成都通过，合并版每端完整 usertests 69 项通过。
- 四个版本在同机轮换 8 轮，256 批主对照全部冷启动校验。LoongArch 北航原版两次启动超时发生在应用命令之前，磁盘哈希未变才重启，保留日志。下表仅比较本轮实测的上版合并 `96b45bb` 和新版，负载为两个客户端共 256 次 4 B 覆写。

| 架构 | 设备写/批 | 吞吐（次/秒） | 吞吐变化 | P99 变化 |
| --- | ---: | ---: | ---: | ---: |
| LoongArch | 1280 → 1024 | 203.2 → 257.1 | +26.5% | −20.0% |
| RISC-V | 1282 → 1028 | 266.9 → 318.1 | +19.2% | −29.1% |

LoongArch 相对同轮北航原版仍慢 35.4%。RISC-V 单客户端吞吐下降 10.3%。 主对照单客户端 P99 相对上版在 LoongArch、RISC-V 分别升高 8.8%、29.8%。额外的 12 轮交替复查中，两端各版本单独测 3072 次，P99 中位数分别变化 +0.7%、−3.8%。单客户端尾延迟没有稳定改善，保留默认单槽构建。

[性能表、复查结果和原始记录](../../tests/evidence/proj7-a-redo-1215/README.md) · [复跑命令](../../tests/integration/README.md#合并三块重做日志)

**下一步**　优先给单客户端拆分计时，区分排队、块服务往返、设备完成和 ACK。先定位 RISC-V 单客户端吞吐下降原因。LoongArch 再评估减少确认写入量的可行性，保留每个请求独立确认和断电恢复能力。

## 2026-12-15 · 两个真实客户端合并提交

`e138fac` 将相邻写票中、不同文件的两笔块内覆写放进一次日志提交。两个进程各有请求号、结果和 ACK。独立构建需同时打开 `PROJ7_DUAL_RECEIPTS` 和 `PROJ7_PAIR_WRITES`。默认单槽保持不变，共享偏移仍串行。

- RISC-V 和 LoongArch 各通过 16 项专项。提交前退出两笔均失败，日志头发布前断电均不生效，发布后断电均重放。丢回复或只确认一笔后换服务，两个客户端均能完成。双槽未确认时重启拒绝新写，仅第一槽确认时，两位新写者串行复用第一槽。共享偏移第一笔未提交时，第二笔从原偏移开始。
- 默认和合并版均通过双架构总集成。合并版每端 69 项完整用户测试通过。六轮同机 4 B 覆写中，双客户端吞吐中位数从单槽到合并版分别为 RISC-V 263.2 → 300.3 次/秒（+14.1%）、LoongArch 229.8 → 272.0 次/秒（+18.3%）。对北航原版分别为 +25.8% 和 −45.9%。LoongArch 前两次北航原版启动超时，两组未完成的实验单列，最终结果取完整六轮。
- 相对单槽，双客户端 P99 在两端分别下降 9.3% 和 31.4%。单客户端 RISC-V P99 上升 8.9%，LoongArch 吞吐下降 2.6%，暂不切换默认构建。

[实测、失败记录和原始数据](../../tests/evidence/proj7-a-client-pair-1215/README.md) · [复跑](../../tests/integration/README.md#真实双客户端合并提交)

**下一步**　先拆分 LoongArch 每批 1,280 次设备写与北航 770 次的差额，量出日志、回写、独立 ACK 和服务往返各占多少。单独复核单客户端 P99。优化后用相同负载复跑，并重过两端 16 项恢复验收，再决定是否默认启用。

## 2026-12-15 · 双收据槽独立查询、确认与复用

`fd5f5a2` 通过 RISC-V 和 LoongArch 验收。按上一阶段计划，`PROJ7_DUAL_RECEIPTS` 在独立构建中打开第二槽。默认仍为单槽，写入仍按票号逐笔执行。恢复入口只供内核调用，测试内核另接专用适配器，普通应用接口不变。

- 两张待确认收据共存时，第三笔覆写被拒绝，设备写为零。先确认任一槽都只改该槽的状态字节，后续覆写只复用已确认槽。文件服务换代后重复 ACK、再次启动后迟到的旧 ACK 都没有写盘。
- 活跃请求允许同一打开文件的别名恢复。另行 open 同一 inode 不能代确认。拒绝 ACK 后仍保留引用，成功后只释放一次，偏移不重复推进。旧槽复用后，新请求尚未确认时，旧 ACK 同样不能改变新收据。
- 启动时扫描两槽最大有效文件键。上轮双槽盘与单槽内核组合会复用 `8589934593`，本次双槽构建分配 `12884901889`，另一笔待确认记录保持不变。旧单槽盘对照通过。

每架构 7 项专项、14 项存储实验通过。默认与双槽构建各跑双架构总集成，四组均通过，含每组 14 项排队写者场景和 69 项完整用户测试。6 个错误实现均被宿主测试拒绝。[验证记录与原始证据](../../tests/evidence/proj7-a-dual-receipts-1215/README.md) · [复跑](../../tests/integration/README.md#双收据槽验收)

**下一步**　先让两个不同文件的真实写者在独立版本中共同提交，保留各自的请求号、回复和 ACK。覆盖提交前、发布后丢回复、只确认一笔时的服务退出。共享偏移保留串行对照，证明前一笔失败不会留下偏移空洞后再放开。恢复验收通过后再做同机六轮吞吐和尾延迟对照。本轮不报告合并提交的应用提速。

## 2026-12-14 · 双写者恢复验收与双收据实验

以 `33b0dbb` 的生产源码为准。RISC-V、LoongArch 各通过 14 个双写者用例。两进程分别写 4 B 和 3 B，覆盖不同文件及共享偏移。24 次文件服务退出分别落在第一个或第二个写者的提交前、提交后回复前、ACK 落盘后回复前。核对排队票号、请求号、返回值、别名偏移、切断盘与最终盘。两端带 `--ack --two-writers` 的总集成通过。

隔离的日志内核每端另测 14 例。两笔写入一起发布、分别 ACK，换序确认也保留另一笔待确认结果。两个不同文件的设备写从 12 次减到 10 次，共用同一数据块时减到 7 次。只统计设备 I/O，未测应用提速。单槽强行合并时，两份数据都可见，第一张收据却丢失。

**暂不启用线上合并。** 用单槽内核启动实验双槽镜像时，第二张待确认收据与新请求都使用了 `8589934593`。临时补丁取两个有效键的最大值后，新号变为 `12884901889`。补丁只验证编号初始化。正式服务仍按单槽逐笔提交，主线盘面和用户接口未改。[结果与证据](../../tests/evidence/proj7-a-two-writers-1214/README.md) · [复跑](../../tests/integration/README.md#双写者与合并提交实验)

**下一步**　先用隔离版本实现按请求号查两个槽，验证 ACK 乱序、重复 ACK、两槽均待确认时拒绝覆盖，以及不同代服务恢复同一请求。旧盘单槽读取必须继续通过。再接入两名真实调用者，单独处理共享偏移的先后依赖。恢复通过后才在同机比较应用吞吐和尾延迟。

## 2026-12-14 · 根盘热读与双写者排队

`bba654e` 让无写者排队的最后一个读者跳过进程表扫描。`2d80a00` 为对齐的整字数据增加向前复制路径，反向重叠仍按字节处理。32 次热读的文件 IPC、服务端取块和应用让出 CPU 次数保持 32、72、32，根盘读写门唤醒从 32 次降到零。重复构建和移位对照仍无法确定此前 LoongArch 小幅回退的唯一原因。

同机六轮，单端 512 B 热读较 `c0db93b` 在 RISC-V 和 LoongArch 提高 32.1%、26.8%，单端 1 KiB 提高 26.0%、24.6%，四组均六轮全胜。双端 1 KiB 提高 14.1%、19.8%。LoongArch 首批第二轮北航启动超时，保留失败批次后整组重跑。写入没有一致提速。

LoongArch 双端四字节为 227.3 笔/秒，较北航低 49.9%。本版 256 笔需 1,536 次设备写，等候时间约为写门持有时间的 100.5%。北航另测三批均为 128 次提交、770 次设备写。RISC-V 北航同场设备写中位数 1,528 次，合并程度随调度变化。

双架构三后端、两处 ACK 退出、日志恢复、22 个常规套件、每端 69 项完整用户测试和 20 轮代理通过。宿主 12,288 项复制对照通过，交接测试拒绝空唤醒和两种漏唤醒。[实测、回归与复跑](../../tests/evidence/proj7-a-read-gate-1214/README.md) · [答辩展示](../proj7-defense/performance-main.html)

**下一步**　A 先写双写者恢复验收，用单槽主线建立对照。覆盖不同文件和共享文件偏移，分别在提交前、提交后回复前、仅一笔确认后退出服务。按请求号核对两笔结果、重启盘面和别名偏移，要求无重复、无误认、无提前成功。独立试验通过前保持主线逐笔提交。

## 2026-12-14 · 独立 ACK 单块写回

`209eadb` 相对上版 `a15bec4`，保留原 WRITE 日志、独立 ACK、单写者和共享偏移结算。双端 ACK 往返原占写门持有时间约 44%，其中等块写占 RISC-V 的 89.6% 和 LoongArch 的 96.3%。确认前在独占区复核完整收据，只改一个状态字节，同步写回一块。重复 ACK 不写盘。每 256 笔设备写从 2,304 降至 1,536 次，写量从 2.5 降至 1.75 MiB。

同盘无插桩六轮，四字节单端、双端较上版在 RISC-V 提高 34.8%、31.8%，LoongArch 提高 41.6%、48.8%。1 KiB 单端覆写提高 37.6%、40.1%。六组写各 6/6 轮更快。双端四字节仍比同场北航低 4.9%、55.1%。LoongArch 首次在北航种子盘启动超时，保留失败日志并整组重跑。

两端各通过 ACK 提交前和设备完成后块服务退出，核对切断镜像、在线重试和别名 EOF。还通过三后端总集成、22 个常规套件、各 69 项完整用户测试、20 轮代理及恢复回归。依赖扇区原子写和设备完成语义，尚未验证物理掉电。[复测与证据](../../tests/evidence/proj7-a-ack-1214/README.md) · [答辩展示](../proj7-defense/performance-main.html)

**下一步**　LoongArch 单端 512 B 热读在六轮同场、八轮交替复测分别低 3.2%、3.4%。先固定应用与镜像，交替比较相同源码重复构建和 ACK 改动，检查内核布局、请求数、复制与调度。再针对双端写入对比写门排队及设备请求数。保持收据逐笔可查，未验证恢复前不合并不同写者的提交。

## 2026-12-14 · 端点缓冲与接收扫描

`b5890c7` 采用独立暂存区和在途调用链表，用户附件仍限 1 KiB。同步发送两块日志时借用提交快照。双架构 `ipc.o` 静态占用由 136,224 降至 71,720 字节。接收仍选最早请求，反转比较符的临时内核在两端均触发顺序断言。

与上次主线 `43846a9` 同场六轮相比，1 KiB 单端热读在 RISC-V、LoongArch 分别提高 10.2%、4.2%，均 6/6 轮更快。双端各提高 3.4%。四字节覆写的单端、双端相对上次主线分别变化 −2.3%、+0.2% 和 +2.2%、−1.9%。相对合并写前 `be807a4` 仍分别提高 7.8%、10.8% 和 9.3%、11.0%。LoongArch 两条慢样本保留。本场未计时北航内核。

另以仅分离缓冲的 `c03dd2e` 为对照，八轮交替测试中，缩短扫描对单端 1 KiB 热读仅有 +0.7%、+0.3% 的变化，RISC-V 双端低 2.9%。不能将整版增益归因于链表。

两版各通过 22 个常规套件、每架构 69 项完整用户测试、20 轮代理、三后端总集成与故障恢复。检查了换代重试完整两块和日志头发布前任一半落盘的重启结果。[隔离实验、实测与原始日志](../../tests/evidence/proj7-a-ipc-layout-1214/README.md) · [答辩页](../proj7-defense/performance-main.html)

**下一步**　在 `b5890c7` 上重新分段计时，先量出单端、双端 ACK 的绝对耗时，再区分 IPC 往返和收据持久化。保留独立确认、结果未知和共享偏移只结算一次的语义。候选需通过提交前、提交后、确认后退出及同盘重启，再看无插桩吞吐。

## 2026-12-14 · 四字节覆写与日志合并写

`a866c47` 相对 `be807a4`，两个相邻的重做日志块合成一次请求，完成后再写日志头。保留单写者准入、独立 ACK、收据格式和换代重试。每 256 笔设备写由 2,560 次降至 2,304 次，写入量仍为 2.5 MiB。六轮中位数，RISC-V 单、双端分别提升 10.9%、9.8%，LoongArch 提升 11.8%、9.4%，四组各 6/6 轮更快。与同场北航相比，双端仍低 27.6%、68.0%。LoongArch 首次在北航启动阶段超时，保留失败批次并整组重跑。两批设备计时差异较大。

22 个常规套件、每端 69 个完整用户测试、双架构总集成、20 轮代理和日志恢复通过。验证新代重试完整两块，日志头未发布时任一块单独落盘都不会改变重启结果。[报告与数据](../../tests/evidence/proj7-a-redo-pair-1214/README.md) · [答辩展示](../proj7-defense/performance-main.html)

**代价与下一步**　64 个 IPC 端点额外占用 64 KiB，日志及服务缓冲另增 3 KiB。额外八轮只读测试中，单端 1 KiB 热读分别低 4.1% 和 1.2%。先用临时构建隔离端点布局与缓冲大小，检查能否降低读取代价，再评估 ACK 开销。保留双架构无插桩对照和恢复验证。

## 2026-12-14 · 用户态 printf 优化与双架构回归

`a90d30d` 在单次 printf / fprintf 内按 32 字节组批，返回前写完尾部，保留控制台等待与服务换代保护。对照 `cb571d2`，同一内核、同一盘、同一应用目标文件。每次打印 64 字节、共 4 KiB，六轮宿主耗时中位数在 RISC-V 从 1,615.28 降至 709.39 ms（−56.1%），LoongArch 从 605.03 降至 226.95 ms（−62.5%）。两端六轮均更快。逐字调用没有明确收益。共 72 批逐字节核对通过。[报告及复跑](../../tests/evidence/proj7-a-printf-1214/README.md) · [离线答辩图表](../proj7-defense/performance-main.html)

首轮 LoongArch 在 writebig 耗尽根盘。仅移除镜像内 usertests 的调试信息，保留宿主 .o，空闲块由 244 增至 388。重跑 22/22，完整 usertests 各 69 项通过。两端的短提示输入、重定向、等待者、在途退出、连续 10 次控制台换代、20 轮代理、启动门和总集成通过。84 条文件路径与上次一致，14 条装载记录仅 ELF 字节数增加。短写、零进展与写失败用宿主模拟验证。

**下一步**　优先分解双客户端四字节覆写的排队、日志提交和收据确认耗时。先做临时观测构建，保留无插桩对照，再复核单端 RISC-V 的六轮差距。任何优化都要通过收据和故障窗口重启校验。

## 2026-12-14 · 合并后主线双架构性能复测

受测 `317eafe`，与正式验收 `da80eea` 同一 src。北航 `41290d3`、改锁后 `c9e1654` 和主线同机交错六轮。252 条根盘样本、108 次写后重启通过。14 组吞吐中位数相对改锁后版本变化 −3.5% 至 +4.7%。单端 1 KiB 热读在 RISC-V、LoongArch 上分别为 3.820、8.160 MiB/s，较北航低 20.7%、41.4%。LoongArch 双端四字节覆写为 124.3 笔/秒，较北航低 70.9%。

控制台另与等待前 `664d1c0` 比较，108 批均逐字节核验。主线每次写 1 B 输出 4 KiB，宿主耗时分别增加 118.8%、126.5%。在主线把 1 B 改为 32 B，耗时降低 56.3%、62.5%。这是应用负载对照，尚未改动生产 printf。已更新[实测报告与归档](../../tests/evidence/proj7-a-main-perf-1214/README.md)、[离线图表](../proj7-defense/performance-main.html)和[答辩问答](../proj7-defense/questions.md)。

**下一步**　优先验证用户库 printf 在单次调用内按 32 B 组批，返回前刷完，复测提示符、短写、输入等待和输出换代。文件侧拆分小写排队、提交及确认成本，保留收据。对 RISC-V 单端四字节六轮均慢的现象追加复跑。

## 2026-12-14 · 正式复审 B、C 与合并后总验收

**合并**　先审 [#19](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/19)（FAT32 已有范围覆写，`46357f6`），再将 [#20](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/20) 从 B 分支改到 main，按新合并树复验后合入（创建、首写，`f4d3f4d`）。[#18](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/18) 连同等待输入修复 `9df7ad5` 一起进入 `664d1c0`。

**主线复跑与修复**　#18 原版两端都能回显新代启动时的输入，但读者超时。先声明就绪再处理接收队列后，读者取到完整行。合并后 RISC-V 启动门又观测到写完立即换代时首字母丢失，`bc2d4e3` 让普通控制台写等待服务再次取数，`da80eea` 在确认接管后打印换代诊断，避免日志交错。两端各连续 10 轮换代均逐行通过。输出可能多等一次调度，尚未量化。任意时刻掉电或缓冲溢出不在本项承诺内。

**最终验收**　`da80eea`，src `995d163`。双架构 22/22，完整 usertests 各 69/69。每端 42 行文件表、7 行 ELF 表、12 次创建及首写期间服务退出、8 次块设备在途故障、根盘收据三窗口和日志换代三窗口通过。原来每端缺少服务接收的 7 项现均有记录。启动门、IPC、各 20 轮代理和控制台输入、输出换代通过。[复审范围、运行命令及串口归档](../../tests/evidence/proj7-a-integration-1214/README.md)

**下一步**　固定新主线，重新测同机双架构性能和控制台写入等待，更新答辩图表及演示。上次热读提升的数据仅对应 `c9e1654`，不能直接当作此次合并后成绩。B 的创建、首写和挂载卷覆写仍没有根盘已有块的跨启动收据。

## 2026-12-14 · P0 热读优化与联合验收

**结果**　`c9e1654` 用等待计数跳过无等待者的睡眠锁唤醒。单端每读 16 KiB 仍有 16 次文件服务请求、36 次缓存块复制，睡眠锁唤醒从 52 次减至 0。双端观察到等待者恢复。与同场重测的 `3f6103e` 相比，1 KiB 热读 24 对全部超过 20% 目标。

| 架构 | 单端 MiB/s | 双端合计 MiB/s | 单端较北航 |
| --- | ---: | ---: | ---: |
| RISC-V | 2.022 → 3.498（+73.0%） | 2.205 → 3.554（+61.2%） | −18.6% |
| LoongArch | 4.266 → 6.070（+42.3%） | 3.923 → 5.844（+49.0%） | −45.8% |

**验收**　252 个样本，108 次写后重启。LoongArch 首次北航重启超时，保留失败记录后重跑整组。A 独立版 22/22 套件、两端各 69 项完整用户测试、块服务、服务/IPC、各 20 轮代理和总集成通过。修复验收补丁错位和追踪串口交错后，与 #18、#19、#20 临时合并的版本也通过双架构总集成。每端文件服务缺失记录从 7 项降至 0，控制台输入换代通过。联调与性能样本分开归档。[实测与回归原始记录](../../tests/evidence/proj7-a-hot-read/README.md) · [复跑步骤](../../tests/baseline_compare/README.md) · [答辩稿](../proj7-defense/README.md)

**下一步**　先复审 #18、#19 和依赖 #19 的 #20，合入后从真实主线重跑双架构并冻结演示版本。性能侧先测最后一个读者退出时的读写准入唤醒，复验写者排队及故障恢复。LoongArch 双端四字节覆写仍较北航低 71.3%，保留确认收据再分析提交开销。

## 2026-12-13 · 北航原版双架构性能对照

以北航 `41290d3` 和本队 `3f6103e` 为正式对照，另用临时内核文件路径诊断。两端 7 种负载各 6 轮，覆盖三版全部执行顺序。同架构共享应用与初始盘，固定 30 个 1 KiB 缓存块、三核 QEMU 和宿主 CPU 集合。正式对照 84 组，本队每次均慢于原版。共保存 252 个样本，108 次写后重启校验通过。[测量方法](../../tests/baseline_compare/README.md) · [结果、原始 CSV 与设备计数](../../tests/evidence/proj7-buaa-compare/README.md) · [答辩图表](../proj7-defense/performance.html)

| 负载 | RISC-V 吞吐变化 | LoongArch 吞吐变化 |
| --- | ---: | ---: |
| 冷读 1 KiB，单端 | −28.2% | −47.7% |
| 热读 1 KiB，单端 | −53.2% | −62.7% |
| 四字节覆写，单端 | −43.9% | −48.6% |
| 四字节覆写，双端合计 | −44.9% | −72.9% |

热读设备 I/O 为零，优先检查逐块 IPC、inode 与间接块查询、数据复制。四字节单端每笔设备写从 6 次增至 10 次，包含独立收据确认。诊断版写入缺少该恢复保证，只用于定位。双架构 exec 用例已复跑，未修改生产内核。

**下一步**　A 在独立试验中固定 1 KiB 读长，测量映射查询和数据复制次数，复测修改、截断、重挂载和服务换代。收据合并只作后续试验，须保留三个故障窗口与共享偏移语义。[B #17](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/17) 和 [C #11](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/11) 的候选验收继续按既定排期进行。

**AI 协作**　按“开始做北航原版与我们当前版本的双架构性能对照，保证测试条件公平，分析性能开销及优化空间，跑完更新A的进度文档和答辩材料并同步到GitHub”，Codex 实现同盘测量、核对样本与串口并更新讲稿。统计脚本已用缺样本、镜像不匹配、收据状态改变三类负对照验证。

## 2026-12-13 · 总集成首轮与三人答辩排练

**已派单**　[B #17](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/17) 已指派 Ririko2，完成 FAT32 已有块覆写和三后端创建、首次写入。[C #11](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/11#issuecomment-7671615656) 由 newpeoplecoming 负责，已追加普通交互、编辑回显、在途退出和字节核对要求。北京时间 12 月 14 日 20:00 前交 RISC-V 首版，16 日 20:00 前交双架构候选，17 日由 A 集成。以上为组内目标，尚未收到两人确认。

**已完成**　`6034be8` 将 A 原测试与 B 三窗口补丁整理到主线。[总集成入口](../../tests/integration/README.md) 已在只含一个提交的干净检出上复跑，两个架构各三种文件服务退出和三种块服务退出均通过。提交前返回 -1 并读回 head!，提交后或确认后丢失回复返回 4 并读回 headtail!。旧版负对照在 /init 缺少文件服务接收时按预期失败。

同一生产树 `b88b9d2` 分组回归 22/22，完整用户测试各 69/69，A 的代理用例各 20/20，块服务在途读写各 8/8，控制台输出和文件读取中断恢复通过。[原始证据](../../tests/evidence/proj7-a-integration-1213/README.md) 留存每端 42 行普通文件与 7 行装载结果，前后两轮表格一致。每端仍有 7 个操作未观察到文件服务接收，控制台输入等待恢复未验收。

**答辩准备**　[三人讲稿和短版流程](../proj7-defense/README.md)、[评委问答](../proj7-defense/questions.md)、[离线回放](../proj7-defense/replay.html) 已就绪。回放来自 6034be8 六次真实运行，展示时标注实测回放。AI 协作任务原文为“给B、C派发下一阶段的任务，明确需要完成的内容和验收标准，然后开始推进我这边的总集成和答辩材料准备工作。” Codex 复跑、归档和编写材料，尚待全队盲复现。

**下一步**　A 收到 B、C 候选后分别验证旧版失败、新版通过。对 B 逐项核查缺失接收、目标设备和冷读数据，对 C 检查独立计数、字节差异与等待者返回。共同版本重新跑总集成和完整回归，更新回放与讲稿，未通过项继续保留。

## 2026-12-13 · 写者排队、程序装载和故障恢复联合验收

[#15](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/15) 已合入 `8a4d710`，解除此前的性能暂缓。与 [#16](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/16) 组成的版本通过本阶段 A 的独立验收。[原始串口、全部样本、复跑方法及合并后对照](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/98c9cb380c5b890f3a59b455ae36e346e3af717c/tests/evidence/proj7-a-fifo-recheck/README.md)。

- **排队与取消**　两架构共 2,560 笔双客户端覆写，已排队写者的最大越序从 127 降至 0。三个写者共享偏移并取消中间写者 10/10，另加同时等待的 exec 10/10。按序保证限于已取号写者，持续写入时没有读者等待上限。
- **服务换代**　两架构 × 三后端 × 每端 20 次，装载 ELF 段途中终止文件服务，120/120 由新 PID 接收同一请求且程序正确输出。两架构的服务、IPC、各 20 轮代理测试、写者交接、迟到完成、文件与块服务联合换代均通过。
- **回归**　`255851c` 分组实跑 22/22、两端块服务、完整用户测试各 69/69。合入后比对 src、tests 两棵树，再从 `8a4d710` 重建，两架构各 7 行 ELF 表、42 行普通文件表逐字节一致，取消与 exec 交叉再过 10/10。

固定 CPU 集合，分别对比 `bd070f8` 和 `255851c`，每格 5 对，单位为每秒成功四字节覆写次数的中位数。40 个样本共 10,240 笔写，末笔收据及同盘重启校验全部通过。

| 架构 | 单客户端 | 双客户端合计 |
| --- | --- | --- |
| RISC-V | 138.60 → 139.11（+0.37%） | 138.15 → 140.83（+1.94%） |
| LoongArch | 120.54 → 124.50（+3.29%） | 118.27 → 122.44（+3.53%） |

独立 QMP 复查 RISC-V 单端各 10 对。旧组合 -2.18%，新组合 +1.44%，每个样本 2,560 次设备块写。早期 -10.2% 未稳定重现，原因未定，合入依据是写者按序和恢复正确性。

**下一步**　B 提交 FAT32 已有块覆写及三后端创建、首写后，A 按现有 42 行表逐项核对应用、文件服务接收与块完成，另测换代和冷启动。C 在 [#11](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/11) 交付控制台输入与换代后，A 联测等待输入、输出期间退出、独立任务进展及新代交互。目前普通输出已有用户服务，完整输入恢复尚未验收。这两项仍影响整队全路径验收。

## 2026-12-13 · ELF 装载与中途换代

[#16](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/16) 合入 `bd070f8`。根盘、ext2、FAT32 的 ELF 文件头、程序头和段内容已由正式文件服务读取。路径解析、挂载卷块映射、ELF 解释与建页表保留在内核。两架构均验证 /init 和三份冷启动程序，段读取途中共 6 次服务换代，全部由新 PID 接收同一请求并执行成功。缺失文件与损坏 ELF 返回失败后仍可写读。旧版 `b4ccb16` 在两架构均被检测出 /init 缺少服务请求。

生产代码 `d5f50c3` 分组实跑 22/22、双架构块服务、完整用户测试各 69/69，另测启动门、读写换代和迟到完成。合入后核对源码树并重跑 exec 专项。[复现步骤、双架构文件表与串口](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/d8854bfd3f6fa241b088585e4514aa68b0fdd043/tests/evidence/proj7-a-exec-service/README.md)。

**下一步**　以该版本为对照，复查 #15 写者排队、取消、收据顺序与吞吐，组合版本重复执行三后端装载换代并复跑全套。B 的创建、首写和 FAT32 覆写，C 的常规控制台仍待联调。

## 2026-12-13 · 三后端普通文件冷读与已有块覆写

按 [#14](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/14)、[#12](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/12)、[#13](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/13) 顺序合入 `7141cc4`。每一步都核对远端合并结果的完整 Git 树。组合版本 `make verify-all` 通过 22/22，两架构块服务均通过，完整 usertests 各 69/69。挂载卷执行、忙卸载及重挂载已逐项核对。合入后另跑双架构三后端、ext2 写入退出窗口、inode 持久化，两张 42 行表与合入前一致。[验收表和完整回归](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/565ac60d9e9582c24c8a5cbc7270c042379d0584/tests/evidence/proj7-a-dec13/README.md)

- **A**　跳过未变化的 xv6 磁盘 inode 写入，保留持久收据和 ACK，每笔已有块覆写从 12 降到 10 次块写。[专项工具](https://github.com/elec1roN1c/proj7-xv6-microkernel/tree/851b8f76ef02bc944ca524ccae6e5cd2b9fd8e9e/tests/inode_update) 复验硬链接、间接块、截断再生长和长度未变时的块地址更新。静态栈帧增加 80 字节，本负载采样未变栈前缀最小 2152 字节。范围仅限实测路径。
- **B**　[#10](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/10) 已验收关闭。三后端普通文件冷读均由文件服务向块服务取数据。FAT32 设备 3 块 1041，非对齐跨簇读和共享偏移通过。ext2 设备 2 块 164 的已有块覆写正常返回 4，写前服务退出返回 -1，块写成功后回复前退出返回 4。尚无整机断电后查询 ext2 原请求的持久收据。
- **C**　[#11](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/11) 仍以普通控制台输入、编辑回显和输出换代为交付目标。

### A 的写者排队试验

[#15](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/15) 的候选 `cecd2b7` 已推送，暂缓合入。两个独立文件各写 128 笔时，原写门允许后来者先于排队者连续获得写权限。候选保留单条持久收据，用序号按到达顺序放行写者。两端共 2,560 笔带探针写入，最大越序从 127 降到 0。另从普通内核设备记录得到每轮单一客户端最长连续提交从 128 降至 1。三写者共享偏移、取消中间写者后，10/10 轮最终内容正确。没有改变写优先规则，尚未保证持续写入下的读者等待上界。

排队候选也通过 22/22、双架构块服务及每架构 69/69。无探针的 80 个样本共 20,480 笔写，重启、收据和内容均通过。双客户端吞吐中位数变化为 RISC-V -0.1%、LoongArch -1.0%。RISC-V 单客户端 10 对均慢于基线，两组中位数分别为 136.4 和 122.5 次/秒，降幅 10.2%。追加计时未发现单客户端排队等待增加，原因尚未定位。[公平性、回归、吞吐、分段计时和复跑方法](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/fe91469b7a4f6a43e44564807c837f3c70f853ef/tests/evidence/proj7-a-writer-fifo/README.md)

**下一步**　A 先在固定 CPU 调度条件下复查 RISC-V 无竞争写入和设备延迟，保留 `7141cc4` 作为生产基线。同时对接 B 优先补 FAT32 已有块覆写和三后端首写，A 核验从挂载卷执行程序时 ELF 的实际读取路径。当前创建、首写和 `exec` 装载仍由内核处理。C 交付后由 A 联测等待输入和输出期间服务换代。

## 2026-12-12 · 合并后全量回归通过，四字节覆写试验完成

主线 `725e624` 与独立试验分支 [a-inode-log-trial](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/b00b14db98b540ec0ffec4a3639aff128fcdc175) 均通过 `make verify-all`。每版 22/22 套件、双架构块服务测试、每架构 69/69 项完整 usertests 全部通过。主线 `7d77631` 发布的三后端脚本也已从干净检出复跑，结果与合并时的两张表一致。[主线三后端及全量回归](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/142ede611725dabd144a771b69034efff23860b7/tests/evidence/proj7-a-ext2-integration/README.md) · [性能对照、收据和恢复证据](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/142ede611725dabd144a771b69034efff23860b7/tests/evidence/proj7-a-inode-log-trial/README.md)

两组全量回归结束后，同机交替测量已有块四字节覆写，每组五轮。下表为每秒成功写入次数的中位数。共 10,240 笔写，40 次重启、末笔已确认收据和内容校验通过，试验分支在 20 组配对中全部领先。

| 架构 | 客户端 | 主线 | 试验分支 | 增幅 |
| --- | ---: | ---: | ---: | ---: |
| RISC-V | 1 | 120.7 | 142.6 | 18.2% |
| RISC-V | 2 | 119.7 | 142.3 | 18.9% |
| LoongArch | 1 | 98.3 | 117.0 | 19.0% |
| LoongArch | 2 | 97.7 | 116.2 | 18.9% |

**试验边界**　主线两段服务交换耗时中，独占日志提交占 91.8%–96.9%。`b00b14d` 比较完整磁盘 inode，跳过未变化的记录，保留独立 ACK。每笔覆写从 12 次块写降至 10 次。两版双架构的设备记录共核对 2,048 次收据更新。文件服务三个故障窗口、块服务三个换代窗口、原写者退出与迟到完成均通过。该改动尚未合并，涉及公共 `iupdate`，创建后首写在本次夹具多读了一次日志块。双客户端总吞吐仍受根盘写门限制。

**下一步**　A 单独复审目录、截断及新块分配时 inode 的持久化与栈开销，再决定是否合入优化。并行等待 B [#10](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/10) 的 FAT32 冷读，按设备 3 对齐请求和块回复。C [#11](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/11) 交付控制台分支后复验输入等待、输出期间换代和 shell 可用性。

## 2026-12-12 · #9 合入，双架构三后端验收

[#9](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/9) 复审通过，已合入 `725e624`。A 验收脚本现可直接在主线运行，见[复跑说明](../../tests/backend_route/README.md)。双架构共 24 次启动，普通与观测内核的应用结果一致，两张表各 42 行，逐列相同。[验收表、内核剩余职责和串口](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/e54e51ab3cc7179b1891957a6f67973db065e9c4/tests/evidence/proj7-a-ext2-integration/README.md)

- ext2 冷读 `NEXTDATA`，应用 9 → 文件服务 6 → 块服务 5，设备 2 第 164 块。热读收到文件请求但命中缓存。两端 EOF 返回 0，无额外请求和块 I/O。四种 EOF 异常记录均被拒绝。
- xv6 已有块覆写收到 WRITE 和 ACK，完成 12 次块写。两端合计 6 个块服务换代窗口、2 次无故障对照均通过，另有两次漏写对照按预期检出。创建、首写、路径和偏移管理仍在内核。FAT32 读取与 ext2 覆写尚未经过文件服务。
- [#4](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/4) 已完成关闭。B 按 [#10](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/10) 先交 FAT32 普通文件读取，再交 ext2 已有块覆写。C 按 [#11](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/11) 交付控制台输入、编辑回显、输出及换代恢复。

**下一步**　A 复核合并后的全量回归，独立评估跳过未变化 inode 日志记录对四字节覆写的影响。保留 WRITE、ACK 和故障恢复语义。

## 2026-12-10 · #8 合入主线，文件写入与块服务换代联合验收通过

#8 已合入 `43591c1`。A 新增联合验收入口 `tests/file_block_handoff/run.py`，已推至主线，并在干净检出 `ee4f3fe` 用两种架构复跑。[主线测试与复跑命令](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/ee4f3fe7cc5dc6ef0dc913bd486e4834e97eaf05/tests/file_block_handoff/README.md)

- 普通应用通过文件描述符覆写 4 字节。RISC-V、LoongArch 在日志数据、提交日志头、收据写回三个真实块写窗口分别换代，每个窗口每架构 20 次。120 次故障与 40 次无故障对照均通过。在线恢复后 WRITE/ACK 请求号一致，应用返回 4，共享别名读出 `DATA` 和 EOF，普通内核冷启动得到 `NEXTDATA` 及匹配的已确认收据。另从切断时的盘面恢复，日志数据窗口得到旧内容，后两个窗口得到已提交内容。
- 同一主线另做 120 次文件服务换代。提交前 40 次均返回 -1，别名从偏移 4 追加；WRITE 提交后与 ACK 落盘后共 80 次均返回 4，别名从偏移 8 追加。已核对两类测试的原始串口、盘面及重启结果。[完整证据](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/0e39fc1f8e03f5e60c70c9e1bbb654aa773ef6e6/tests/evidence/proj7-a-main-joint/README.md)
- 主线 `make verify-all` 通过 22/22 套件，两架构块服务测试及各 69/69 项完整 usertests 通过。直接块换代、漏写对照和双客户端读取亦已复验。[全量回归输出](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/0e39fc1f8e03f5e60c70c9e1bbb654aa773ef6e6/tests/evidence/proj7-a-main-joint/full-regression.txt)

**交接**　#5 已附证据并按完成关闭。B 的 ext2 分支头 `3042863` 与合并后主线在本地组合，冷读与双架构联合换代通过。待 B 提交独立 PR 后，A 对照已验生产代码核对最终提交。FAT32 普通文件的用户态服务迁移仍由 B 推进。[#5 联测交付](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/5#issuecomment-7578574534)

## 2026-12-10 · #6 已合入主线，#8 修订已独立复验并批准

**根盘单块写入**　#6 通过 GitHub 合入 `main`，合并提交 `f43ba42` 的生产源码树与已批准的 `937599e` 相同。合并后在双架构复跑原写者退出交接、别名读 EOF 与同盘重启，通过。ext2 分支 `3042863` 与该主线可无冲突合并，预期合并结果的生产代码与已验候选一致。已通知 B 发起独立 PR。[合并记录](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/6) · [B 的交接](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/4#issuecomment-7578276289)

**块服务换代**　C 提交 `c8255ce` 后，A 已在 GitHub 批准 #8。RISC-V 和 LoongArch 各四个读窗口、四个写窗口全部通过。模拟漏写后，两架构均在点 2 检出旧数据，首字节为 166，本轮预期 167。点 1、2 已区分索引发布与设备通知；点 4 核对设备成功状态。另在与新主线组合的本地合并结果上复跑全部 16 项正常场景和双架构根盘写入交接，均通过。[正式评审](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/8#pullrequestreview-6275368090) · [原始串口及复跑步骤](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/c599ed26795bb07ac8297f21138b9a395404ff66/tests/evidence/proj7-a-c8-revision/README.md)

**下一步**　#8 已具备合并条件。C 按 #5 牵头在生产文件写入期间切断块服务，与 B 按同一请求号核对应用返回值、收据和同盘重启后的字节。B 的 ext2 读路径待独立 PR 到达后核对最终提交。

## 2026-12-10 · B 的根盘写入复审通过，ext2 普通文件冷读验收通过

**根盘写入**　A 已在 GitHub 批准 PR #6 的最终提交 `937599e`。与 `f77ba73` 完整回归所用生产源码一致。这次在最终提交重新跑了双架构原写者退出、晚完成与别名 EOF、六个故障窗口和八个双客户端读取用例，均通过。[PR #6 正式评审](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/6#pullrequestreview-6275273040)

**ext2 普通文件读取**　A 验收了 `b-ext2-read` 分支头 `3042863`，其生产代码与 `2031b2d` 相同。三核 RISC-V 冷读取得 `NEXTDATA`，随后 EOF；文件服务接收 READ，块服务完成设备 2 的块 164 读取。旧版本在同一服务路径判定下如期失败。RISC-V 与 LoongArch 的 ext2 专项、服务回归，以及包含两个空洞的 4,185 字节文件跨块读和共享偏移检查均通过。目录、创建和写入仍由内核后端处理。[三后端对照表、双架构串口与复跑命令](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/32e2cd3577a00017606a090a8038a7e9c8c93477/tests/evidence/proj7-a-b6-ext2-review/README.md)

**下一步**　#6 已具备合并条件；B 将 ext2 数据读单独提 PR，标明对 #6 的依赖。建议 EOF 判定额外断言目标盘块写和其他设备 I/O 均为零，本次实测两项都是零。C 的 #8 仍在已审 `7cfb9f6`，收到新提交后 A 再复审其漏写对照。[B 的验收交接](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/4#issuecomment-7578109665) · [C 的待修项](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/8#pullrequestreview-6275200368)

## 2026-12-10 · C 的 PR #8 复审

A 从 `7cfb9f69` 在 RISC-V 和 LoongArch 重新跑完三读三写，共 12 项通过。普通构建的完整 usertests 每架构 69/69。新增漏写对照揭示了原判定的盲点：让第二个窗口的旧写和新代写均不改变临时块，盘上仍有第一窗口的数据，两架构都报 PASS。将新代数据改为各窗口独立的模式，同一对照两架构均在点 2 正确报错；移除模拟故障后两架构均通过。[四组实验、补丁与串口](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/d77ff91c73ef9f9781bc119ea0ef89ac85e96507/tests/evidence/proj7-a-pr8-review/README.md)

**复审结论与下一步**　A 已向 #8 提交修改请求。C 需修正写入判定，把“索引已发布、尚未通知”与真正的发布前窗口区分开，并明确点 3 对设备完成状态的要求。待 C 回传修订 SHA 后，A 以正常设备与模拟漏写两组结果复审。B、C 的生产文件写联测可并行。[正式评审与行内意见](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/8#pullrequestreview-6275200368)

## 2026-12-10 · B 写入修订复审及 C 块服务换代独立验收

| 交付 | A 的实测与处理 |
| --- | --- |
| B 的收据交接 | `fa53fc1` 在 RISC-V、LoongArch 的六个原写入故障场景和八个双客户端读场景均通过。原写者退出后，另一文件首次写返回未知，原收据和文件内容保留。别名随后从偏移 8 追加，另一文件可以再用自己的请求 ID 更新。普通内核同盘重启校验通过。 |
| B 新发现的共享偏移问题 | 两个架构均复现。原写者退出与服务完成写入重叠时，盘上是 `headLATE`，共享 `dup` 别名本应到达 EOF，实际又读出一个 `L`。A 将偏移结算移到最后一次等待之后，两个架构均返回 EOF。修补 `f77ba73` 以 B 分支为目标提交，原 PR 已请求修改。[修补 PR #7](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/7) · [PR #6 正式复审](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/6#pullrequestreview-6272036163) |
| 三后端路径 | RISC-V 原候选与修补各 42 行记录逐列一致。xv6 已有块覆写经 WRITE、ACK 完成 12 次块写。xv6 创建和空文件首写，以及本轮 ext2、FAT32 的文件操作仍缺文件服务接管证据。[共享偏移日志和两份三后端验收表](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/b0190a359b6d361f24ddb32142ca7be145c6455b/tests/evidence/proj7-a-pr6-revision/README.md) |
| C 的在途块服务换代 | `7cfb9f6` 的原版双架构 12 项通过。A 补验 6 个读场景，旧设备复位状态 0 先于新代映射和就绪，整块 1,024 字节与宿主镜像一致。原版写场景覆盖直接块接口和临时块。[两架构串口、复跑命令](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/fc51fc02f54c8f3f3ed753e6963f9a162497ae68/tests/evidence/proj7-a-c-inflight/README.md) |

**全量回归**　原候选 `fa53fc1` 和修补 `f77ba73` 各自在独立环境完整跑完 `make verify-all`，退出码均为 0。两版各通过 22/22 套件，两种架构均通过块服务测试和完整 usertests（每架构 69/69）。A 核对每一项的名称与 OK，并确认两版参与核对的 219 个源码、测试及构建文件与各自 Git 对象一致。原候选仍能在新增的共享偏移用例复现问题，修补通过同一用例。[两版完整日志与复跑说明](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/93fa99c9e2af12483ba8e7095881abd7902b3b0c/tests/evidence/proj7-a-pr6-revision/README.md)

**下一步**　B 审阅修补 PR #7 并更新 #6。A 收到新的候选提交后核对与已测代码的差异，再复审 #6。C 从已验提交发起块服务 PR，随后与 B 联测生产文件写入时发生块服务换代，记录应用返回值、原收据和重启盘面。B 的 ext2 用户态文件路径交付后，A 使用同一份三后端表验收。[C 的任务交接](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/5#issuecomment-7571189193)

## 2026-12-08 · RISC-V 三后端创建、写入、关闭和重开验收

A 分别从主线 `00a9ff3`、B 候选 `67aa833` 导出源码，给 xv6、ext2、FAT32 各准备独立磁盘。三核 RISC-V 上六组应用验收全部通过。每组用普通内核和带探针的内核各运行一次新建及同盘重启，共 24 次启动。新建文件写入 8 字节 `seedDATA` 后关闭、重开、逐字节核对，随后覆写前四字节，冷启动重开均读到 `NEXTDATA` 和 EOF。[14 个操作阶段的验收表、84 行原始记录及串口](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/779a43ff97aa831a682f47cf53363f02c89ddc23/tests/evidence/proj7-a-backend-route/README.md)

| 后端 | 文件服务实收请求 | 目标设备的块服务完成记录 |
| --- | --- | --- |
| xv6 根盘 | 两版本热读、冷读均收到 READ。B 的已有块覆写另收到 WRITE 和 ACK。创建与空文件首写均未收到请求。 | 新建后首写为 2 读、8 写。已有块覆写主线 6 写，B 经文件服务发起 12 写。冷读 2 读。 |
| ext2 | 两版本在创建、写入、关闭、重开及读回阶段均未收到请求。 | 创建 2 读、5 写，首写 2 读、6 写。重启后打开 2 读，随后读数据 1 读。 |
| FAT32 | 两版本在上述阶段均未收到请求。 | 创建 3 读、4 写，首写 2 写。重启后打开 1 读，随后读数据 1 读。 |

本轮所有关闭均返回 0，关闭期间无文件服务请求和新的目标盘块完成回包。ext2、FAT32 的热读也无新块 I/O，同盘冷读提供了独立对照。

**下一步**　B 继续处理 PR #6 的收据修订。三后端迁移建议先用独立提交接入 ext2 普通文件的一条真实服务路径。A 在该提交上复跑本表，要求原有内容、返回值及冷读校验继续通过，并在目标阶段看到文件服务收到请求、目标盘记录匹配的块 I/O。随后用同一判据扩展到 FAT32。xv6 新建及首次分配数据块的写入继续单列。

## 2026-12-08 · PR #6 审阅与 WRITE、ACK 分段计时

A 已审阅 B 的 `67aa833`，在 PR #6 提交了修改请求。代码审查发现两条现有服务退出用例未覆盖的恢复路径。其一，原写者在提交后、ACK 完成前退出，或查询结果仍未知时，请求上下文会被清空，后续写可覆盖待确认收据，持有同一打开文件的进程无法沿原请求号结清。其二，`resolve_write` 会把 magic 无效的非空槽按未提交处理。B 需区分空槽、有效旧记录和证据不足，并保留仍有争议的请求。另记录一项并发影响。带 `O_TRUNC` 的打开在解析路径前进入根盘写门，挂载文件系统上的截断也可能等待根盘写入。[PR 修改请求与源码位置](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/6#pullrequestreview-6242464696)

A 使用同一份四字节负载，在双架构、单和双客户端上各跑五轮，每轮 256 笔写。全部 5,120 笔成功，20 次同盘重启通过。RISC-V 的 WRITE 每笔约 5.32–5.40 毫秒，ACK 约 2.70–2.77 毫秒。LoongArch 分别约 5.84–6.18 和 2.99–3.07 毫秒。每笔 WRITE 提交一次三块事务，每笔 ACK 提交一次单块事务。ACK 占两段合计耗时的 33.7%–34.0%，两段内的日志提交合计占 91.6%–96.8%。分母不含等待根盘写门的时间。上轮普通内核的设备写记录也证实了两类事务次数及块数。[逐组计时、串口、收据和复跑命令](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/b200450c70161190198f061b387f40144ae38df0/tests/evidence/proj7-a-write-benchmark/phase-profile/README.md)

**下一步**　B 在 PR #6 更新修订 SHA。A 先验证原写者退出后别名能按原请求结清，另一文件的写入只在收据可覆盖后进行，并检查无效收据返回未知。再复跑双架构原有三个故障窗口及共享偏移用例，审阅实际改动。性能优化另行对照本轮计时和上轮无探针吞吐。

## 2026-12-08 · 主线与 B 正式写入的四字节覆写性能对照

A 在同一台机器上比较主线 `ef7393c` 与 B 的 PR #6 候选 `67aa833`。每种架构、客户端数、版本各跑五轮，两个版本在同轮相邻测量，轮换先后顺序。40 个计时样本共完成 10,240 次四字节覆写，40 次同盘重启均核对了两个文件的内容、未写区和 EOF。[实验条件、原始样本、串口及复跑命令](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/18733f1b6f25fb475090563aa350387ef3da00da/tests/evidence/proj7-a-write-benchmark/formal-comparison/README.md)

| 架构 | 客户端 | 主线中位数（次写/秒） | B 中位数（次写/秒） | 降幅 |
| --- | ---: | ---: | ---: | ---: |
| RISC-V | 1 | 256.6 | 123.5 | 51.9% |
| RISC-V | 2 | 265.4 | 126.0 | 52.5% |
| LoongArch | 1 | 225.8 | 110.4 | 51.1% |
| LoongArch | 2 | 217.7 | 110.3 | 49.3% |

B 的 20 个计时样本均留下与最后一次覆写的 inode、序号、偏移和字节数吻合的已确认收据，主线的 20 个收据槽均为零。另在双架构各重放一次双客户端负载，记录设备写入，每个客户端的 128 笔请求均逐笔出现已提交及已 ACK 的盘面收据。重放耗时单独记录。两种架构下，增加到两个客户端都没有明显提高 B 的总吞吐。

**下一步**　A 先审阅已提交的 [B 的 PR #6](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/6)，重点核对共享偏移、收据覆盖时机和并发写入的串行范围。性能排查沿用这组负载，分别计量 WRITE 与 ACK 两段的耗时和日志提交次数，以定位约一半的吞吐损失。若调整提交或锁策略，先复跑双架构三个故障窗口，再用本轮基线对照。

## 2026-12-08 · B 的正式单块写入通过 A 的故障窗口验收

A 从 B 的生产提交 `d9b7481` 独立构建。先在 RISC-V 使用原版验收工具重跑“事务已提交、WRITE 回复前退出”，再按照交接提交 `f8db5d2` 复跑 RISC-V 和 LoongArch 的三个故障窗口，六项全部通过。两架构另各跑一次普通双客户端读取和三次读取换代，八次启动均通过。[双架构串口、停点盘、重启盘及校验和](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/3b94e0d88bc162c596fee1b2ef3957b17ac24228/tests/evidence/proj7-a-formal-write/first-candidate/README.md)

| 退出时机 | 原写入返回 | 退出时磁盘 | 同一打开文件的别名追加一次，再重启 |
| --- | ---: | --- | --- |
| 提交前 | -1 | `head`，无收据 | 从偏移 4 写，读回 `head!` |
| 提交后、WRITE 回复前 | 4 | `headtail`，原请求收据待 ACK | 从偏移 8 写，读回 `headtail!` |
| ACK 落盘、回复前 | 4 | `headtail`，原请求收据已 ACK | 从偏移 8 写，读回 `headtail!` |

提交后丢回复时，两架构的停点盘在字节偏移 1088 均保留请求 4294967297 的收据。替换文件服务按原请求号查询并确认结果。主线 `2e2c893` 上的日志断电与实验写服务换代对照也已复跑，正式写入口在该旧基线上报告 `NOT REACHED`。[主线对照记录](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/9fd7f257f95c0c5ab32c7d655c0ffde44a65f358/tests/evidence/proj7-a-formal-write/integrated-controls/README.md)

**完整回归**　A 从同一生产提交干净导出，顺序跑完 `make verify-all`，用时 22 分 52 秒。兼容性矩阵 22/22，双架构块服务探测和空闲换代通过，三核完整 `usertests` 各 69/69。[输出、双架构串口与复跑命令](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/1ddb612171409b44632cf0cd1ce348cc3fc460bf/tests/evidence/proj7-a-formal-write/full-regression/README.md)

**下一步**　已在任务单请 B 从 `b-filesystem-write` 提 PR。A 收到后先比对待合入的生产代码与已测提交，再审阅写入恢复和并发处理。等待 PR 期间，A 可在同宿主比较主线和候选的四字节覆写吞吐，分别跑单客户端和双客户端，核对被测写入经过正式服务。C 继续交付块请求在途时的服务换代候选，提供固定提交、复位完成和新代重读同一已知块的串口记录。[B 的任务单](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/4) · [C 的任务单](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/5)

## 2026-12-08 · 双客户端在主线文件服务换代后恢复

A 对主线 `131bba4` 独立运行两架构共八次启动。两次普通对照、六次故障验收均通过。旧文件服务 PID 6 退出时一笔读取已投递、另一笔排队，替换服务 PID 11 接手，两位客户端均从各自的 `dup` 别名读到正确的后四字节，原描述符随后读到 EOF。第二轮交换客户端顺序，同样通过。[完整串口与复跑命令](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/8d7696e2b5414cb6d91b5897d6e60c13a4b6093a/tests/evidence/proj7-a-pairread/integrated-main/README.md)

**下一步**　B 已收到正式单块写入及收据任务，C 已收到在途块请求换代任务。首份候选到达后，A 对固定 SHA 独立复验。B 的首个判据是成功回复前的原盘数据和收据属于同一请求，恢复后的共享偏移只推进一次。C 的首个判据是设备确认复位后，新代能重读已知块。[B 的交付任务](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/4) · [C 的交付任务](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/5)

## 2026-12-07 · PR #3 修复完成，读取基线已合入 main

PR #3 已合并为 `9ae702e`。块服务在接收写载荷前检查内核来源、按逻辑设备长度校验块号，并在调用方撤销后继续服务。设备回复复位成功之前，内核保留旧 DMA 队列。快速轮询超时后改为按时钟节拍等待；永久无响应时块 I/O 将等待设备。[PR 与复审记录](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/3)

A 已核对合并提交的生产源码与被测 `ba0c66c` 一致。两种架构的普通文件冷读与热读、IPC 取消测试和延迟复位后换代均通过；写权限、边界与失效回复使用真实服务循环及内存替身另行核验。完整回归用时 22 分 33 秒，兼容性矩阵 22/22，两种架构的块服务测试通过，完整三核 `usertests` 各 69/69。[复跑方法、串口和完整输出](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/43693771e38acec8dbc4c1367bc2544455379414/tests/evidence/proj7-pr3-fixes/README.md)

**下一步**　B 从新的主线基线开发普通文件的正式单块写入，交付 SHA、持久收据位置和字段。A 可先用已有双客户端读恢复用例复验该基线；写入候选到达后优先在 RISC-V 核对提交后、回复前退出时的原请求收据、数据、共享偏移与同盘重启，再复验 LoongArch。C 可并行验证块请求在途时的服务换代。

## 2026-12-07 · 双服务读取集成通过完整回归

A 从 `11f4e27` 导出干净源码，在基线容器中运行 `make verify-all`，北京时间 16:52:18 至 17:14:38，退出码 0。兼容性矩阵 22/22，双架构的块服务探测与空闲重启均通过，完整 `usertests` 在 RISC-V 与 LoongArch 上各 69/69。已上传完整命令输出和四份来宾串口。[本轮验收记录与复跑命令](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/57ae4d156c6d0823f62a7a5b576b3f0002dcd042/tests/evidence/proj7-a-read-path/full-regression/README.md)

**下一步**　建议将 `a-read-block-integration` 提交主线审阅，作为 B、C 共用的读取联调基线。写恢复待 B 提交正式单块写和收据布局后单独验收，首测 RISC-V 的“事务已提交、成功回复尚未送达”窗口。

## 2026-12-07 · B 的文件读取与 C 的块服务已在双架构联通

A 在独立分支 `a-read-block-integration` 合并了 `1314167` 和 `c0e5830`。RISC-V 与 LoongArch 的普通 `cat` 都经文件服务读回预置的 62 字节。两架构的文件服务 PID 均为 6，块服务 PID 均为 5。宿主从原始镜像独立查到 inode 44 的数据块分别为 1494 和 1666，与首次读取期间块服务成功回复的块号一致。立即重读仍经过文件服务，目标数据块命中缓存。普通内核的 `service` 和 `block_svc` 在两个架构均通过。[复跑方法及双架构串口](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/11f4e2750b58f491bc21b8ee03574edccdafe65e/tests/evidence/proj7-a-read-path/README.md)

**交接与下一步**　集成分支使用系统调用 43 对应 `fs_read_block`，C 的设备调用保留 38–42。B、C 联调时请从同一集成提交重建内核和服务程序。A 下一步在固定集成提交跑完整 `make verify-all`，记录或定位失败项，再决定是否合入主线。正式单块写候选到达后，另验收提交后、回复前退出时的文件数据、持久收据与共享偏移。

## 2026-12-07 · 独立复验 C 的用户态块服务

A 从 `c0e5830` 为每种架构单独导出干净源码，在基线开发容器中执行 `bash tests/block_svc/run.sh riscv` 和 `bash tests/block_svc/run.sh loongarch`。两边的 `blkprobe` 均读出 xv6、ext2、FAT32 的预期签名。两次 `blkfault` 都观察到服务 PID 从 5 换为 9，新服务重读根盘超级块成功。LoongArch 的容量探测返回 0，当前 PCI 实现的 `capacity()` 固定返回 0。本轮验证覆盖空闲重启，LoongArch 完整 `usertests` 与块请求在途时的换代另行验收。[双架构复验串口](https://github.com/elec1roN1c/proj7-xv6-microkernel/tree/4a92b9e060c686eafa1c11f201bc09cc23dbdb0c/tests/evidence/proj7-c-block-recheck)

**下一步**　B 的正式单块写候选尚待交付。A 可先在独立集成分支对接 B 已交付的文件读取与 C 的块服务。`git merge-tree` 检查 B 的 `1314167` 与 C 的 `c0e5830` 已报出 12 个冲突文件，优先核对服务号、系统调用号和启动顺序，再验证普通文件读取在同次启动中经过两个用户态服务。

## 2026-12-04 · 单客户端与双客户端的根盘小写入基线

A 在固定提交 `1314167` 的普通内核上测量了块内四字节覆写。每个样本总量固定为 256 次。单客户端写一个文件，双客户端同时起跑并各写独立文件。两种架构、两种负载各五轮，5120 次写入均返回 4。每个样本在同一磁盘上重新启动，逐字核对两个文件的已写数据、未触及区域和 EOF，20 次全部通过。[固定提交、原始 CSV、串口与复跑方法](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/0d3f689a40bb43f0a5f724c08b5ce128b5f1f63a/tests/evidence/proj7-a-write-benchmark/README.md)

按单、双客户端顺序，RISC-V 的总吞吐中位数为每秒 269.9、251.9 次写入，LoongArch 为 223.2、230.0。宿主计时包含工作进程创建和回收，两种负载的耗时范围在各架构均有重叠。

**下一步**　B 提供正式单块写入提交和收据布局后，A 先在 RISC-V 验收“提交后、回复前退出”的数据、收据与共享偏移，再在 LoongArch 复验。确认性能用例的块内覆写也进入正式服务后，在同一宿主上用本夹具复测基线和候选，比较开销。

## 2026-12-04 · 写回复放行前核盘

A 把停点磁盘的重启检查提前到原应用仍在等待写回复时。在 RISC-V 和 LoongArch 各用普通内核启动快照副本。测试服务收到偏移 4 的四字节 `tail`，准备对请求 `4294967298` 回复成功 4 字节，但副本重启只读到 `head`。两个架构都在放行旧服务前以退出码 1 检出数据不符。普通写、别名追加和同盘重启对照均通过。复跑补丁、串口及两份已校验的压缩原盘已归档。[测例和原始证据](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/fffc91681139d9f7a5633e1cfa1cca9a5523dd21/tests/evidence/proj7-a-formal-write/premature-reply/README.md)

**当前状态与下一步**　同轮用 B 的原始提交 `1314167` 在两架构复跑，正式文件服务均未收到目标 WRITE，退出码为 2。待 B 提供正式单块写入提交、收据位置和字段后，A 先在 RISC-V 截住成功回复，核对停点副本的 `headtail`、EOF 和原盘同一请求号的收据。随后让旧服务退出，核对替换服务的 STATUS/ACK，以及 `dup` 在偏移 8 追加后同盘重启能否读回 `headtail!`。通过后在 LoongArch 复验。C 可继续并行推进块读取。

## 2026-12-04 · 根盘读基准独立复现，双客户端读恢复通过

从 `1314167` 的干净检出顺序运行两种架构，每架构五对，40 个样本均与来宾串口对应。按 512 B、1024 B 顺序，用户态文件服务相对内核直读的配对耗时中位数在 RISC-V 为 2.11、1.75 倍，LoongArch 为 2.28、2.00 倍。两种架构都复现了 1024 B 的相对开销较低。此结果适用于本次单进程、热缓存顺序读取。A 与 B 使用的宿主 CPU 和 RISC-V GCC 版本不同。[独立计时、两套环境与逐轮记录](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/815b10114e60249b0ca040d25d6f6324a22b1d12/tests/evidence/proj7-a-read-benchmark-recheck/README.md)

**双客户端故障验收**　RISC-V 和 LoongArch 的普通内核对照各通过一次，故障各通过三轮。每次都在同一把 IPC 锁下观察到一笔根盘读取已投递、另一客户端对不同 inode 的读取仍在旧服务队列中，然后让旧服务退出。替换服务分别完成两个客户端的读取，各自通过 `dup` 从偏移 4 读到正确的后四字节，再从原描述符读到 EOF。第二轮交换客户端创建次序，两份文件都实际经历了“已投递”和“排队中”两种状态。[八次启动的串口、反例及复跑命令](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/58aec20fed97769eb8cf5c792058baf2a266a73c/tests/evidence/proj7-a-pairread/README.md)

**下一步**　B 的 `1314167` 交付读取基准，生产源码仍与 `cf1935d` 相同。B 发布正式单块写入提交并给出持久收据的位置和字段后，A 先在 RISC-V 的“已提交、回复前退出”窗口比对原请求号、盘上数据与收据，再核对替换服务的 STATUS/ACK、别名偏移和同盘重启。C 的用户态块读可继续并行。

## 2026-12-04 · 已核对 B 的根盘读基准，下一步复现与并发读取验收

A 对照了 B 的 `1314167` 和 `cf1935d`，两个提交的生产源码树相同。新提交交付的是读取基准、原始数据和运行器。两份 CSV 各有 20 个计时样本，对应串口各有 20 条通过记录。按同一轮的用户态耗时除以内核直读耗时，再取五对的中位数：RISC-V 的 512 B、1024 B 分别为 2.00、1.64 倍，LoongArch 分别为 2.35、1.94 倍。以上是对 B 已归档的单客户端热缓存数据的复算，A 的独立 QEMU 计时尚待执行。[B 的实验条件、原始记录与复跑方法](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/1314167b01c09b8a266067aae64c6af5747d1de0/docs/proj7-b-read-benchmark.md)

**下一步**　先在固定提交的独立检出中顺序复跑两架构读基准，记录工具链、原始时间和配对结果。若正式写候选尚未到达，再用两个普通客户端分别读取不同 inode，确认旧服务退出时一笔已投递、另一笔已排队，替换服务恢复后逐一核对内容及后续读取的偏移。若 B 先交付正式单块 WRITE 和收据布局，A 优先验收提交后丢回复的窗口；C 可并行推进已知磁盘块的读取。

## 2026-12-03 · 等待根盘读取期间，独立用户进程仍能响应

**已完成**　A 在固定生产源码 `cf1935d` 上增加了读取隔离验收。RISC-V 和 LoongArch 均观察到相同顺序：应用 PID 7 仍在等待四字节读取，旧文件服务 PID 5 的回复被扣住，独立用户态探针 PID 2 对宿主新发的两个随机数逐次应答，计数从 1 增至 2。放行后监管器拉起 PID 8，替换服务接手同一 inode、偏移和长度的读取。随后从最终盘和故障点盘副本重启，分别读到 `headtail!` 和 `head`。[双架构原始串口与复跑命令](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/6cbf40cadaf27b5329c9c9295786858eaf3f15f3/tests/evidence/proj7-a-formal-write/read-isolation/README.md)

**反例**　在临时测试副本让探针漏掉第二次回复，两架构都等到超时，退出 1，旧文件服务仍未放行。另对两份成功串口各做五次提前、延后或重放应答的改动，十个反例全部被拒绝。[RISC-V 超时现场](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/6cbf40cadaf27b5329c9c9295786858eaf3f15f3/tests/evidence/proj7-a-formal-write/read-isolation/riscv-silent.txt) · [LoongArch 超时现场](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/6cbf40cadaf27b5329c9c9295786858eaf3f15f3/tests/evidence/proj7-a-formal-write/read-isolation/loongarch-silent.txt)

**下一步**　完整验收再次确认两架构的目标普通文件 WRITE 送达数均为 0。本轮证据覆盖读回复被扣住的窗口。B 提供正式单块写入的提交和持久收据布局后，A 将先在 RISC-V 的“写事务已提交、回复尚未送达”窗口验证独立进程响应，并核对原请求收据、恢复后的共享偏移和同盘重启结果。

## 2026-12-03 · 普通写入双架构验收与 B 的交接

**试合并回归已收尾**　12 月 3 日 07:54（北京时间），主线 `9e0b990` 与 A 分支 `37a2b45` 的本地试合并跑完 `make verify-all`，命令和容器均以 0 退出。回归矩阵 22/22，RISC-V 和 LoongArch 完整 `usertests` 各 69/69。被测生产源码与 B 的 `cf1935d` 相同。[最终输出、双架构完整日志与核验命令](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/3f912df5e692c29bb77d62ac320b079217d9223b/tests/evidence/proj7-a-formal-write/integration-replay/README.md)

**队友可复核的材料**　十份故障窗口磁盘已逐份解压核对大小和 SHA-256，并已上传验收分支。另已补齐三轮服务换代、普通写入和同盘重启的脚本，按文档命令从干净检出在两个架构复跑通过。[磁盘与校验清单](https://github.com/elec1roN1c/proj7-xv6-microkernel/tree/3f912df5e692c29bb77d62ac320b079217d9223b/tests/evidence/proj7-a-formal-write/snapshots) · [短测复跑方法](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/3f912df5e692c29bb77d62ac320b079217d9223b/tests/evidence/proj7-a-formal-write/same-boot/README.md)

**当前结果**　用 A 的验收程序 `37a2b45` 从 B 的固定提交 `cf1935d` 导出生产源码并重新构建。RISC-V 和 LoongArch 的普通写入都返回 4，`dup` 追加后同盘重启读到 `headtail!`。正式文件服务两边都收到夹具的读请求，四字节 `tail` 写入期间收到的目标 WRITE 均为 0。因此“正式文件服务已提交写入、回复丢失后恢复”仍待接入。[本轮两架构命令、结果和退出码](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/223319d0ceea91dda04d864ce675ddce20bdb535/tests/evidence/proj7-a-formal-write/regression/candidate-check.txt)

**连续运行**　两个普通内核各完成 26 轮服务重启和普通写入，首末轮相隔 75 分钟。环境中断，原长测缺少末轮和原盘重启记录。另用新盘各做三轮，并从各自刚写过的盘重启，两架构均读回 `headtail!`。[逐轮时间、服务 PID、退出状态与补验串口](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/223319d0ceea91dda04d864ce675ddce20bdb535/tests/evidence/proj7-a-formal-write/same-boot/README.md)

**接手条件**　B 提供正式根盘普通文件单块 WRITE 的提交 SHA，并注明收据存放位置和字段布局。A 先在 RISC-V 运行 `--candidate <SHA>`，在原服务提交后、回复前截取磁盘，按同一请求号核对数据与收据。随后验证监管器换代、原请求 STATUS/ACK、偏移 8 的别名写入和同盘重启，再在 LoongArch 复验。当前验收沿用内核块后端，C 可继续独立推进块服务。[候选复跑入口](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/223319d0ceea91dda04d864ce675ddce20bdb535/tests/evidence/proj7-a-formal-write/README.md)

## 2026-12-03 · 已验证观测工具能识别真实服务换代

A 在两架构各做 20 轮三核对照。每轮在正式 `SVC_FS` 即将回复四字节读取时让旧服务退出，监督进程批准重启，新服务重试同一 inode、同一偏移的读取；同轮另用全新磁盘观测普通写。40 轮都捕获了真实读取恢复，目标普通写均未派发给文件服务，普通内核重启后文件正确。串口和逐轮 PID 已推送；这 40 轮是读取故障对照。[双架构结果与逐轮 PID](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/03ea54d23249adb80bf1bc3ff262bcc00985725b/tests/evidence/proj7-a-formal-write/README.md)

**盘面检查**　现已能在原服务回复前保留磁盘，并用普通内核从副本启动。在两架构的读取故障点，快照为 `head`；在现有内核写已完成、别名尚未追加时，快照为 `headtail`；继续运行后均为 `headtail!`。正式写候选到达后，可直接检查这个时间点的数据与收据。[四份快照的散列、数据和串口](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/c3edc5cc0e45914eba861648f8125ad54bbcea18/tests/evidence/proj7-a-formal-write/window-snapshots.txt)

**实验收据**　在 B 的实验服务里，A 直接记录旧进程收到的请求号 `0x100000002`，并在旧进程退出前停止 QEMU。事务前磁盘保留 `head` 和上一条收据；提交后和 ACK 两窗已经有 `headtail` 和本笔收据。此时六份盘的第二槽都为空。两次干净构建的六行读数一致。[原始请求号、盘面与复跑命令](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/4b40c90bd133642dec50aa1092a596c48cd4f29d/tests/evidence/proj7-a-formal-write/experimental-cuts/README.md)

**普通构建回归**　独立运行 `make verify-all`，22/22 通过，双架构完整 `usertests` 各 69/69。默认镜像和内核均未引入 A 的测试程序或观测符号。[回归与构建隔离记录](https://github.com/elec1roN1c/proj7-xv6-microkernel/tree/0e74f9c6a9262f6335a4cfc002c94514242ea7ea/tests/evidence/proj7-a-formal-write/regression)

**内核兜底反例**　在临时测试候选中，正式服务收到 WRITE 并明确拒绝，随后内核完成写入。两架构都得到返回值 4 和最终文件 `headtail!`，验收工具都正确报错，并指出拒绝该请求的服务 PID 和请求号。这能区分“写未送达”“送达后被拒绝”和“服务恢复通过”。[反例串口与测试补丁](https://github.com/elec1roN1c/proj7-xv6-microkernel/tree/31d0df108aeebe68268dd63b1bbd92552171ea82/tests/evidence/proj7-a-formal-write/rejected-write)

**别名写入**　现在要求替换服务在偏移 8 收到 `!` 并对同一请求回复 1。两架构的对照都记录到新服务 PID 8 成功回复；删去回复、换错服务或重复回复都会被判定器拒绝。此对照中的数据仍由基线内核落盘，正式写事务等待 B 的候选。[双架构别名收发记录与复跑方法](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/37a2b45a36f995a91ced24afabd7ac7c8d0d3a3d/tests/evidence/proj7-a-formal-write/alias-reply/README.md)

**下一步**　A 继续同一启动的服务恢复长测。B 给出正式写候选 SHA 后，A 在自己的分支使用 `--candidate <SHA>` 验收；此入口在两个架构都已验证，只从候选导出生产源码，不需要切换 B 的分支。首次联调应同时看到目标 WRITE、原请求号的 STATUS、ACK、监管器批准以及故障点的盘面。C 的块服务可并行开发。[候选复跑命令与当前块后端](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/8132100269103bb20fe9a12692804bdd34210349/tests/evidence/proj7-a-formal-write/README.md)

## 2026-12-03 · 已能区分普通写成功和正式文件服务收到写入

A 在 `a-fs-write-acceptance` 上提交了普通文件的 `write/dup` 用例和文件服务观测代码。以 `cf1935d` 为基准，两种架构共八次启动，普通写返回 4，别名追加后重启读到 `headtail!`。两边都捕获了正式 `SVC_FS` 对同一 inode 的读请求，目标 WRITE 送达数为 0。由此将普通文件行为记为通过，正式写恢复记为待接入。[实测串口、退出码与复跑命令](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/fcf70ef670b7271bc0e3f3e88ff52bf7a5b5b308/tests/evidence/proj7-a-formal-write/README.md)

**下一步**　A 用已经接通的正式读取路径验证观测内核能确实触发在途服务退出、监管换代和重试。B 提交正式单块写入口后，A 再在同一提交运行写恢复检查。现有验收可以使用基线内核块缓存，当前无需等待 C 的用户态块驱动。

## 2026-12-03 · 双架构六例独立复验通过

已审阅并合并 B 的进度文档。随后从固定提交 `cf1935d` 重新编译并复跑三个写入故障窗口，RISC-V 和 LoongArch 均为 3/3。实验内核触发故障后，每例都用普通内核重启同一份磁盘。宿主独立解析六份镜像，核对了文件和两条收据。提交前退出得到 `head!`，别名写入偏移为 4；提交后未回复 WRITE 或 ACK 时得到 `headtail!`，偏移为 8。本轮验证的是实验写入和正式服务读回。下一项要验证普通应用经正式 `SVC_FS` 写入后由监管器恢复。[PR #2](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/2) · [六例结果、独立读盘和复跑方法](../../tests/evidence/proj7-a-cf1935d-recovery/README.md)

### 接下来两小时 · RISC-V 单块写入

本阶段以“事务已提交、WRITE 尚未回复”作为第一个正式服务验收窗口。A 负责测试和证据，B 负责正式文件服务的写入与收据，C 并行推进块接口。下面是建议分工，B、C 的实际进度由本人记录。

| 用时 | 分工与验收 |
| --- | --- |
| 0–15 分钟 | 三人选定基于 `cf1935d` 的联调提交。A、B 对齐退出位置、请求号和预期偏移；B、C 写清设备标识、块号单位、失败返回值，以及“写完”是否保证持久化。 |
| 15–75 分钟 | A 准备普通文件描述符的 `write/dup` 用例和记录服务 PID、请求号的办法。B 先接入 xv6 根盘已有文件的一笔单块写入，并让数据和收据同事务提交。C 在自己的分支交付块调用样例，优先用 RISC-V 读回一个内容已知的块。 |
| 75–105 分钟 | A、B 先验证普通写入确实经过正式 `SVC_FS`。若路径已通，在落盘后、回复前终止该服务，由监管器拉起替换进程。原写入应返回 4，`dup` 从偏移 8 写入 `!`，重启读到 `headtail!`。记录请求号、新旧 PID 和收据。C 的块路径单列验收，记录本轮实际使用的后端。 |
| 105–120 分钟 | A 保存提交、命令和串口，B、C 各自更新进度页。如果故障窗口尚未打通，归档已跑通的最远一步、首个失败点和接手人。单窗通过后，再扩到提交前、ACK 丢失和 LoongArch。 |

## 2026-12-02 · 已独立复验 B 的日志事务

在 B 的 `fcea9b3` 上复验了 xv6 根盘的数据和收据能否一起恢复。RISC-V 和 LoongArch 各测三个断电窗口，合计 6/6 通过。提交前停机，两者保留旧值；提交后、安装前停机，两者一起恢复新值；故意拆为两笔事务时，观察到新数据配旧收据。第二轮直接读取 18 个磁盘快照时点，核对了日志头指向的数据块。两个架构的普通内核可装载字节也分别与主线基准一致。[复验报告与原始输出](../../tests/evidence/proj7-b-journal-recheck/README.md)

此前 A 的主线回归为 22/22，双架构完整 `usertests` 各 69/69，代理故障用例各连续 20 轮。对应代码为 `0db5a5d`，验收记录归档于 `664e5dd`。[内核与 IPC 验收记录](../proj7-a.md)

### 下一步 · 独立复跑文件服务退出用例

B 的 `08ae8b3` 已将原定的 `head/tail/!` 场景接入 A 的文件代理。A 从该提交的干净工作树运行以下命令，输出写入尚未创建的目录。现有实验自带磁盘和测试服务，可以先于 C 的块驱动进行。[被测实现和运行说明](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/08ae8b3d4fac4244a575a09c77ea81423e6ec9c3/docs/proj7-b-journal.md)

```sh
python3 tests/journal/run.py riscv /tmp/proj7-ab-riscv --service-recovery
python3 tests/journal/run.py loongarch /tmp/proj7-ab-loongarch --service-recovery
```

| 旧服务退出时机 | 原应用写 `tail` 的返回值 | `dup` 别名写 `!` 的偏移 | 重启后读盘 |
| --- | --- | --- | --- |
| 写入事务开始前 | `-1` | 4 | `head!` |
| 已提交，尚未回复 WRITE | `4` | 8 | `headtail!` |
| 已收到 ACK，尚未回复 ACK | `4` | 8 | `headtail!` |

**验收**　两个架构共六例均通过。核对替换服务收到的请求顺序、重启后的文件内容及两条磁盘收据，确认旧 `WRITE(tail)` 没有重放、共享偏移只结算一次。A 归档被测提交、运行命令和六例输出；若有差异，把首个失败窗口及日志交给 B。通过后，A、B 再用同一组断言验收由监管器拉起的正式 `SVC_FS`。[B 的进度](b.md)
