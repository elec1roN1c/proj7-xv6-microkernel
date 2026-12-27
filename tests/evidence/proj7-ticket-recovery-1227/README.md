# 普通内核跨重启双收据验证

**要验证的问题**　两次写入已经产生结果，但应用或文件服务没能一起收到回复。机器从同一块盘启动后，应用能否分别查回两笔结果，先释放任意一槽，并且不把旧确认用在新写入上？

- [应用演示和接口约定](../../../docs/proj7-request-recovery.md) · [内核实现](../../../src/kernel/fswrite.c) · [应用检查](../../integration/ticketcheck.c) · [故障采集](../../integration/ticket_cases.py)
- 生产版本 [`88ee6b1`](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/88ee6b1fa75fe6f622a7aea90a719f253a95de87)，`src` 树 `eb80c7ab7acc5bd522c1e9f2532d0999263c75bb`。上版 [`e5afa35`](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/e5afa351acf58fb78ecb63f2f673886a4b832403)，`src` 树 `3fb5da21d3c6694f6d0bf45bff9da9b78d7c85fd`。两者都由不可变提交导出。
- 首批公开接口与两场性能采集脚本固定到 [`c90d6fe`](https://github.com/elec1roN1c/proj7-xv6-microkernel/tree/c90d6fe0a8bb40f16852f43cd8e2344b08383454/tests)。默认、整块和三扇区的总回归与原配对测试沿用现有脚本。脚本与文档更新未改变生产树。新功能只在双槽构建启用，原比赛交付版仍独立。

## 正确性结论与证据

| 验证 | 观测 | 解包后的定位 |
| --- | --- | --- |
| 跨启动编号复用 | 旧版四组均依次产生 `8589934593`、`4294967298`、`8589934593`，原文件和原范围发生碰撞。新版四组第三笔均为 `12884901889` | `tickets/*-{before,current}/id` |
| 保存和领取 | 两个架构 × 两种宽度，每组 62 次普通内核启动、340 条命令。合计 248 次启动，1,360 条命令。重启后从新打开的文件取回完整身份、状态和结果 | `tickets/*-current/{reserve,write,claim}*` |
| 并发和隔离 | 两个请求同时提交各写一次。两进程抢同一笔只提交一次。两个槽同属一个文件时按标签分别找回。槽满时第三笔受保护写被拒 | `write*.log`、`same*.log`、`claim*.log` |
| 日志切点 | 每组先预留、取消、再次预留、提交，分别停在重做块就绪、日志头发布和安装完成，共 12 份。另取服务替换前后 5 份。合计 68 份切点镜像 | `cuts/run.log`、`cuts/io.json`、`cut-*.json` |
| 原自动配对路径 | 每组正常双客户端产生两张待确认收据。分别用合写前的实际快照，以及仅收据扇区完成、仅日志头扇区完成两个构造，各先确认 0 或 1，共 24 组 | `pair/confirm.img`、`pair/receipt-only.img`、`pair/clear-only.img` |
| 升级旧记录 | 在预置新用户程序的盘上用旧内核真实生成两个无标签的待确认结果，再用普通新内核启动，两种顺序共 8 组 | `upgrade/pair`、`old-confirm*.log` |
| 复用与拒绝 | 同槽、同 inode、同偏移、同长度下，直接提交过期 ID 被拒，盘面不变。删除并重用 inode 后不继承旧记录。每组另拒绝 5 种异常表 | `*-late.log`、`retire.log`、`bad-*.log` |
| 调用者退出 | 四组各在写入受理前、受理后进入事务前、写入已提交但回复未交付、确认已完成但回复未交付四个位置结束调用者。重启分别找回预留、已提交、已提交、已确认 | `edges/*/{before,active,commit,ack}.serial` 及 `recover-*.json` |
| 发号上限 | 构造仅剩两个可分配键的盘。通过普通接口发完两键，取消一笔，另一笔跨启动提交和确认。仍有可用槽时拒绝再分配 | `edges/*/{limit,limit-write,limit-ack,no-wrap}.log` |
| 复用中断 | 一槽仍有待领取结果时，另一槽先确认再换新请求。两槽分别做第一次复用，检查预留和提交各三个日志切点。四组共 48 次冷启动 | `edges/*/{left,right}/*.img`、`edges/*/{left,right}-*.json` |
| 完整用户程序 | 双槽基础配置及两种合写宽度，各在两端跑同盘三次重启。核对首次确认、重复确认、迟到确认和取消 | `cli/*/boot-*.log` |
| 原有覆盖 | 272 个配对或共享描述符用例，28 个独立槽用例，24 个旧测试接口恢复组合，16 个客户端退出用例 | `cases`、`slots`、`cancel` |
| 双架构回归 | 默认、整块与三扇区各 30/30 套，均含两端各 69 个上游用例。三个配置各跑两架构总集成 | `matrix`、`wide`、`narrow`、`riscv`、`loongarch`、`integration` |
| 文件模型 | 三扇区版两端、三个种子、1/3/8 核共 18 组，三卷 55,296 步，162 次服务替换 | `model` |

上述包含关系不能直接相加。62 次是每组公开接口用例的启动数，覆盖恢复盘与构造反例，不含采集插桩、旧 ID 对照、完整镜像演练、旧测试接口和离线复读。控制台出现两次同样的汇总是实跑后再做一次离线复核。

### 为什么结果可复核

1. **持久化边界**　预留和取消只更新收据表。提交把文件块和成功收据放进同一事务。日志头发布前重启能找回前态，发布后重启得到新态。完整身份不依赖服务 PID，查询或重复确认不写盘。
2. **回复丢失**　每组在正式写入前、提交后、确认后分别让文件服务退出。新进程用原 ID 查询，分别观察到 −2 和 4。前者经应用再次查明仍为预留后才提交。后者仅领取结果。确认回包丢失后，服务可重试 ACK，设备增量为 0。
3. **独立确认**　对停机根卷作逐字节比较。首次独立 ACK 只改变第 `1024+68+32×slot` 字节的状态。整块和三扇区配置分别同步写 1,024 或 512 B。重复和迟到确认不产生写入。查回的编号来自应用输出，重新提交的输入不能靠猜测编号通过。
4. **内核边界**　停在事务内部与精确丢回包使用临时插桩副本。真正处理恢复请求的程序运行在插桩前的普通 `kernel/kernel` 上，检查符号、编译选项、串口命令、设备计数、日志清零、文件分配及重启前后根卷。不会用旧的私有日志测试调用替代生产入口。
5. **证据限制**　QEMU 使用三个虚拟核和 `cache=directsync`，模拟器重新启动及按完整扇区拼接快照均有记录。不等价于真机断电试验。标签用于关联请求，不提供用户间授权。没有对 ext2、FAT32 宣称同等双槽语义。

### 进程退出、编号耗尽和复用中断

[补测](../../integration/ticket_exit.py)使用 `checks` 中已验过的预留盘和已提交盘。临时内核仅负责在指定边界让调用者退出。串口须出现同一个 PID 和操作号的脱离记录，已受理的请求须等日志完成安装才能返回 shell。普通内核重启后校验整个根卷。四处退出对应设备写入次数为 0、5、5、1。预留状态可以补交一次，其余只领取或确认。已确认位置再确认不写盘。

上限用例仅把发号键和反码设为 `0xfffffffd` 与 `2`。真实发放的最后两个 ID 为 `18446744065119617025` 与 `18446744069414584321`，最大标签为 `4294967295`。最后一次启动仍能看到已确认的结果 3，给另一个文件预留返回失败，整卷没有变化。没有实际循环分配四十多亿次。

**一槽在用，另一槽更换请求**　从未插桩的 `claim0`、`claim1` 中取出恰好一槽已确认的盘，目标文件、偏移和长度保持不变。在临时内核上重新预留、提交，分别在日志就绪、日志头发布、块已安装时停机取盘。每份快照都与无故障记录推演出的对应状态逐字节核对。再用正常内核开机，检查另一笔仍可领取。只补交仍处于预留状态的写入，提交后整卷应与原无故障记录相同。旧 ID 直接确认失败，新请求确认之后另一笔仍可独立查回和确认。

| 补测 | 普通内核启动 | 应用命令 |
| --- | ---: | ---: |
| 四处进程退出和发号上限 | 32 | 72 |
| 一槽复用时中断，另一槽待确认 | 48 | 424 |
| 补测小计 | 80 | 496 |
| 前述 248 次公开接口测试加补测 | **328** | **1,856** |

每个架构、每种宽度的补测都为 20 次启动、124 条命令。只计最后归档的一次实跑。临时插桩采集和离线回放不重复计入。`edges.tar.xz` 内有 380 个原始文件。

## 性能对照

先看两个不同问题。**升级前后的普通写**使用同一个基准程序，分别装载前后两版内核。**主动预留的成本**固定新版内核和用户程序，把普通写换成保存身份、提交、按身份领取、独立确认四次系统调用。普通写只自动管理两条收据，不保存调用方的业务标签。两场数据不能交叉相除。

- 同一台主机，Linux ext4 上的独立工作盘，QEMU 8.2.2，3 个虚拟核，`cache=directsync`，宿主 CPU 集合 `4,6,8,10,12,14`。架构和不同批次按顺序运行。每批复制对应的原始镜像，预置两个 64 KiB 文件，单客户端写 256 次或两客户端分别写 128 次，每次顺序覆写 4 B。计时从就绪后放行至应用报告完成。每批额外核对原始卷的变化、日志清零、收据及设备统计，再在同一工作盘冷启动复读。
- 每个阶段分别遍历四个对照项的全部 24 种次序，单双客户端交替。连续四轮内，每个对照项在每个位置各出现一次。表中速率是 24 个批次吞吐的中位数。同轮变化先算每对的 `100 × (新 / 旧 − 1)`，再取中位数，因此可与两列中位数之间的比值不同。胜场按新版本更快计。下表从三位小数的 CSV 四舍五入到两位。
- 旧版和新版分别用两种确认宽度。表中**整块**对应 `oldwide → fused`，**三扇区**对应 `oldnarrow → narrow`。自动写的吞吐使用普通内核，尾延迟与队列各使用独立的计数构建。普通内核按可载入段摘要与上述故障测试对齐。计时刻度只在同一架构、同一计数方案内比较。
- 首场先跑 LoongArch，再跑 RISC-V，另按相同顺序跑显式成本。复测将两组的架构顺序均反转，保留全部轮次。每场普通写 2 架构 × 3 阶段 × 2 客户端数 × 4 配置 × 24 轮，共 1,152 批。每场另测 384 批显式成本。两场共 **3,072 批、786,432 笔 4 B 覆写**。此处不重复计算离线回放。

### 普通写吞吐

| 架构 | 客户端 | 配置 | 首轮旧 → 新，次/秒 | 首轮同轮变化（胜） | 复测旧 → 新，次/秒 | 复测同轮变化（胜） |
| --- | --- | --- | --- | --- | --- | --- |
| LoongArch | 1 | 整块 | 154.77 → 152.08 | +2.04% (15/24) | 87.90 → 91.80 | +2.15% (17/24) |
| LoongArch | 1 | 三扇区 | 154.48 → 152.48 | -0.41% (11/24) | 90.14 → 93.18 | +2.26% (14/24) |
| LoongArch | 2 | 整块 | 299.94 → 311.59 | -0.30% (12/24) | 184.18 → 182.35 | -0.61% (8/24) |
| LoongArch | 2 | 三扇区 | 290.62 → 296.03 | +2.47% (15/24) | 180.88 → 182.51 | +1.54% (14/24) |
| RISC-V | 1 | 整块 | 229.00 → 230.34 | -0.50% (11/24) | 282.36 → 281.09 | -2.99% (6/24) |
| RISC-V | 1 | 三扇区 | 235.30 → 238.39 | -0.56% (12/24) | 284.46 → 279.06 | +0.55% (13/24) |
| RISC-V | 2 | 整块 | 406.57 → 413.79 | +3.93% (17/24) | 533.28 → 544.36 | +0.60% (13/24) |
| RISC-V | 2 | 三扇区 | 417.93 → 425.63 | +5.20% (15/24) | 556.14 → 518.18 | -1.94% (11/24) |

三扇区双客户端每 256 笔的设备写入次数中位数在前后版本间相同，LoongArch 为 768，RISC-V 为 774。LoongArch 两次同轮吞吐略升，但新版绝对吞吐从首场 296.03 变为复测 182.51。RISC-V 的同轮变化由正转负。可以确认保持了普通写的设备开销，无法据此承诺稳定提速。

### 尾延迟

“全部调用 P99”把每组 6,144 次调用合并排序，取第 6,083 项。批次 P99 则取每 256 次的第 254 项，再看同轮相对变化的中位数。前者更容易受少数慢批次影响。两个口径都使用从 1 开始的排名。计时单位是各自架构内的时钟刻度，越低越好。

| 架构 | 客户端 | 配置 | 首轮全部调用 P99，旧 → 新 | 首轮批次 P99 | 复测全部调用 P99，旧 → 新 | 复测批次 P99 |
| --- | --- | --- | --- | --- | --- | --- |
| LoongArch | 1 | 整块 | 2217805 → 2347163 | +6.53% | 2160628 → 2032343 | -7.06% |
| LoongArch | 1 | 三扇区 | 2408820 → 2219057 | -10.77% | 2829475 → 2161280 | -1.67% |
| LoongArch | 2 | 整块 | 2344423 → 1999976 | +0.21% | 2186973 → 2397516 | -4.59% |
| LoongArch | 2 | 三扇区 | 2125854 → 2160589 | -0.39% | 2068103 → 2129523 | +3.22% |
| RISC-V | 1 | 整块 | 110999 → 113444 | +7.31% | 72269 → 74278 | -1.51% |
| RISC-V | 1 | 三扇区 | 113800 → 108763 | +2.77% | 79410 → 77339 | -3.80% |
| RISC-V | 2 | 整块 | 160496 → 135480 | -4.28% | 79098 → 87303 | +9.03% |
| RISC-V | 2 | 三扇区 | 146058 → 151724 | -4.99% | 84512 → 79746 | -1.98% |

重点看 LoongArch 三扇区双客户端。全量 P99 两场约增加 1.6% 和 3.0%，批次差异在零附近变动。单客户端同一配置两场的全量 P99 都下降。RISC-V 三扇区双客户端首场的批次 P99 降低 4.99%，但把所有调用放在一起的 P99 仍增大，复测时全量 P99 又降低。因此保留两种口径，不把局部改善外推到所有写入。

**主机波动**　把每四轮单独统计，每批的 QEMU 累计写入时间除以该批设备写次数，再取四批的中位数。LoongArch 双客户端三扇区普通写的吞吐阶段，两版共 12 个分组，首场约 602 至 1,031 微秒/次，复测约 1,510 至 1,819 微秒/次。两场间的绝对吞吐不能直接归因于内核改动。详见 [blocks.csv](blocks.csv) 的 `reference_write_us` 与 `candidate_write_us`。

### 排队与确认

下表是同轮相对变化，负值表示时间减少。排队包含配对客户端等待另一端提交的时间。确认覆盖文件服务的状态查询和确认 RPC。块写是确认时等待块服务的部分，已包含在确认中，三列不能相加。队列版有额外打点，不能直接推导普通吞吐。

| 架构 | 客户端 | 配置 | 首轮排队 | 首轮确认 | 首轮块写 | 复测排队 | 复测确认 | 复测块写 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| LoongArch | 1 | 整块 | -1.67% | -2.25% | -2.59% | +1.42% | -1.37% | -1.44% |
| LoongArch | 1 | 三扇区 | -8.93% | -0.34% | -1.11% | -9.30% | -1.01% | -1.52% |
| LoongArch | 2 | 整块 | +3.51% | -0.39% | -0.71% | -2.12% | +0.84% | +0.86% |
| LoongArch | 2 | 三扇区 | +3.87% | +3.71% | +3.48% | -0.56% | +0.60% | +0.63% |
| RISC-V | 1 | 整块 | +19.46% | -0.02% | -0.40% | +18.06% | -1.02% | -1.24% |
| RISC-V | 1 | 三扇区 | +9.69% | +3.73% | +4.61% | +7.09% | -0.47% | -0.98% |
| RISC-V | 2 | 整块 | -0.76% | +0.58% | +1.42% | +1.35% | +2.98% | +4.14% |
| RISC-V | 2 | 三扇区 | +5.72% | +1.34% | +2.07% | +0.01% | -0.64% | +0.04% |

LoongArch 三扇区双客户端的确认写中位数是 128 次、192 KiB，RISC-V 为 129 次、191.5 KiB。前者通常配成 128 对。后者通常配成 127 对，剩余两笔各独立确认 512 B。每个架构的两场数据都保持这个中位数。RISC-V 整块单客户端的排队相对增幅较大，但这个阶段的等待中位数仅约 16 至 30 刻度，持有写入权的时间约 3 万至 3.8 万刻度，不能把约 18% 的排队变化解释成整体慢了 18%。

### 显式保存业务身份的代价

两端使用 [同一客户端](../../baseline_compare/pairbench.c) 和相同构建。新版普通写可以将两人合入一个事务。显式写要先落盘保存标签，两个请求独立提交，应用读出结果后才确认。本表只对比吞吐和设备开销，未给显式写测 P99。

| 架构 | 客户端 | 配置 | 首轮普通 → 显式，次/秒 | 首轮变化 | 复测普通 → 显式，次/秒 | 复测变化 | 显式每批 KiB |
| --- | --- | --- | --- | --- | --- | --- | --- |
| LoongArch | 1 | 整块 | 82.55 → 48.98 | -40.27% | 86.88 → 51.99 | -39.59% | 2816 |
| LoongArch | 1 | 三扇区 | 80.72 → 49.35 | -38.92% | 82.94 → 51.65 | -38.95% | 2688 |
| LoongArch | 2 | 整块 | 165.97 → 48.88 | -69.96% | 172.05 → 49.96 | -70.52% | 2816 |
| LoongArch | 2 | 三扇区 | 169.40 → 50.60 | -69.94% | 175.01 → 50.65 | -70.19% | 2688 |
| RISC-V | 1 | 整块 | 238.57 → 133.22 | -41.97% | 318.53 → 188.42 | -40.69% | 2816 |
| RISC-V | 1 | 三扇区 | 239.73 → 146.24 | -40.24% | 323.28 → 194.43 | -39.67% | 2688 |
| RISC-V | 2 | 整块 | 471.74 → 147.46 | -68.07% | 583.98 → 191.57 | -66.38% | 2816 |
| RISC-V | 2 | 三扇区 | 432.97 → 139.79 | -66.70% | 567.43 → 190.82 | -66.56% | 2688 |

三扇区下，显式跟踪相对同一新版内核的普通写，单客户端两场下降约 39% 至 40%，双客户端在 LoongArch 下降约 70%，在 RISC-V 下降约 67%。绝对速率会随设备负载波动，但额外事务的代价在两架构、两场中都很明显。

- 一笔显式覆写的设备账单为预留 4 次共 4 KiB、提交 5 次共 6 KiB、领取 0 次、首次确认 1 次。全批固定 2,560 次。确认从 1,024 B 降到 512 B，每批少写 128 KiB，次数相同。预留保证应用在没收到写入回复或编号时仍有记录可找。
- 需要按业务标签跨重启追踪的写入才使用显式协议。普通吞吐优先的请求可以保留自动路径。后续若合并显式提交，仍须先分别持久化身份，只合并两个已校验的数据事务，逐笔保留应用确认权。

[首次普通写](results.csv) · [首次配对变化](comparisons.csv) · [复测普通写](repeat-results.csv) · [复测配对变化](repeat-comparisons.csv) · [首轮显式成本](cost.csv) · [复测显式成本](repeat-cost.csv) · [四轮分组](blocks.csv)

### 一次超时和原盘复跑

第二场最后一组 LoongArch 成本测试曾在第 19 轮、第 151 批停下。单客户端三扇区 `pairbench ticket 4 1` 已打印 `READY`，20 秒内没有打印完成标记。那一时段还观察到其他容器活动。该批缺少结束时的设备计数，**无法判定是宿主等待还是来宾停滞**。没有把这笔记成成功、零耗时或固定 20 秒，也没有延长原脚本的时限。

- [中断组原始资料](interrupted.tar.xz)含全部 150 个完成批次、失败控制台、完成批次的设备增量及构建信息。已完成的批次逐个核对串口、两槽、设备计数及冷启动。只统计其中可配对的三扇区结果，单客户端 18 对变化中位数 −40.28%，双客户端 19 对 −70.28%。这两组只作旁证。
- 等其他容器退出后，按相同脚本从第 1 批重新跑完整 192 批，原位置正常结束，用时 5.54 秒。第二场主表使用这次完整采集。两场正式数据合计 3,072 批，每批都有冷启动验证，未触发启动重试。
- [诊断脚本](../../baseline_compare/ticket_timeout.py)用中断组的原始种子盘、相同装载内容、相同 CPU 集合单独重跑 8 批。耗时 4.94 至 8.63 秒，每批 2,560 次写入并通过重启读回。未复现不等于查明了原因。原 150 批、超时现场和另 8 批均单独归档，不重复进入主表。

## 从归档离线复查

[独立复验日志](reproduction.log.gz)保留了从 [f389e09](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/f389e09b2310fd236ace3d162cf9c3df61f8772e) 两份干净副本运行的控制台。第一份从归档重算功能结果和七张表，第二份按下节的故障采集步骤从源码重新生成四组现场。两次使用同一生产树。新采集的 328 次普通内核启动只用来复验，表中不加倍。早期的 `replay.log.gz` 只含首批功能复核。

在 [开发容器](../../../README.md) 仓库根目录执行，使用 Python 3.12、GNU tar、sha256sum 和现有文件系统检查工具。请在支持稀疏文件的临时目录预留约 4 GiB。逻辑镜像长度合计约 31 GiB，新建的稀疏文件实际占用约 2.7 GiB。不要把几千个镜像直接解到 Windows 桌面。根卷专项只保留前 2,000 KiB，不能当作三卷交付盘使用。

```bash
set -eu -o pipefail
export PYTHONDONTWRITEBYTECODE=1
d=tests/evidence/proj7-ticket-recovery-1227
(cd "$d" && sha256sum -c SHA256SUMS)
work=$(mktemp -d)
echo "$work"
base="$work/checks"
mkdir "$base"
python3 -c 'import lzma,shutil,sys;shutil.copyfileobj(lzma.open(sys.argv[1]),sys.stdout.buffer)' \
  "$d/checks.tar.xz" | tar -xf - -C "$base"
cmp "$d/version" "$base/version"
bash tests/release/replay.sh "$base"
python3 tests/integration/replay_ack.py "$base"
python3 tests/integration/test_ack_replay.py "$base"
python3 tests/integration/replay_tickets.py "$base"
python3 tests/fs_model/audit.py --full "$base/model/riscv" "$base/model/loongarch"
python3 tests/fs_model/test_audit.py "$base/model/riscv/14029-8"
edges="$work/edges"
mkdir "$edges"
python3 -c 'import lzma,shutil,sys;shutil.copyfileobj(lzma.open(sys.argv[1]),sys.stdout.buffer)' \
  "$d/edges.tar.xz" | tar -xf - -C "$edges"
(cd "$edges" && sha256sum --quiet -c SHA256SUMS)
python3 tests/integration/ticket_exit.py "$base" "$edges" --replay
```

`replay.sh` 先按内部清单检查每个文件。其后几项对原始设备计数、日志、回复、冷启动盘和外部文件模型逐项复算。`rejected` 表示验证器正确识别了故意改变的副本。`tickets/*-current/roots` 中的镜像按内容摘要去重，`*.json` 给出每条命令前后的观测。

### 离线重算性能表

沿用上一步的 `d`、`work`、`base`。首场 `performance.tar.xz` 保存普通写对照和显式请求成本，复测 `repeat.tar.xz` 交换架构顺序后独立重跑两组对照。两个包都带内部清单。中断组和同盘复跑由 `interrupted.tar.xz` 单独保存。下列命令先核对记录中的脚本，再核对性能与故障恢复的内核装载内容、全部计数、两次的执行条件及七张表。复核用当前证据目录所在提交，需保留采集时的脚本内容。

```bash
perf="$work/performance"
mkdir -p "$perf/repeat"
for name in performance repeat; do
  dir="$perf"
  if [ "$name" = repeat ]; then dir="$perf/repeat"; fi
  python3 -c 'import lzma,shutil,sys;shutil.copyfileobj(lzma.open(sys.argv[1]),sys.stdout.buffer)' \
    "$d/$name.tar.xz" | tar -xf - -C "$dir"
  cmp "$d/version" "$dir/version"
  (cd "$dir" && sha256sum --quiet -c SHA256SUMS)
  for log in "$dir"/{bench,cost}/*/runner.log; do
    grep -qx 'runner c90d6fe0a8bb40f16852f43cd8e2344b08383454' "$log"
    grep -E '^[0-9a-f]{64}  tests/' "$log" | sha256sum --quiet -c -
  done
  python3 tests/baseline_compare/verify_ack_queue.py "$dir" "$work/$name-out" --tickets
  python3 tests/baseline_compare/ticket_cost.py replay "$dir" "$base" "$work/$name-out/cost.csv"
done
python3 tests/baseline_compare/ticket_stability.py "$perf" "$work/performance-out/blocks.csv"
cmp "$d/blocks.csv" "$work/performance-out/blocks.csv"
for item in results comparisons cost; do
  cmp "$d/$item.csv" "$work/performance-out/$item.csv"
  cmp "$d/repeat-$item.csv" "$work/repeat-out/$item.csv"
done
bad="$work/interrupted"
mkdir "$bad"
python3 -c 'import lzma,shutil,sys;shutil.copyfileobj(lzma.open(sys.argv[1]),sys.stdout.buffer)' \
  "$d/interrupted.tar.xz" | tar -xf - -C "$bad"
cmp "$d/version" "$bad/version"
(cd "$bad" && sha256sum --quiet -c SHA256SUMS)
python3 tests/baseline_compare/ticket_timeout.py "$bad" "$bad/diagnostic"
```

## 重新采集故障用例

需有本仓库完整 Git 历史，包含旧版和生产版。每次用一个新目录。建议逐组在一次性容器的临时目录里跑，将必要结果打包后再退出。

```bash
set -eu -o pipefail
cd "$(git rev-parse --show-toplevel)"
pin=$(head -1 tests/evidence/proj7-ticket-recovery-1227/version)
prior=e5afa351acf58fb78ecb63f2f673886a4b832403
dest=$(mktemp -d)
echo "$dest"
git rev-parse "$pin" "$pin:src" > "$dest/version"
for arch in riscv loongarch; do
  for mode in wide narrow; do
    opt=()
    if [ "$mode" = narrow ]; then opt=(--sector-ack); fi
    for rev in "$prior" "$pin"; do
      tag=current
      if [ "$rev" = "$prior" ]; then tag=before; fi
      out="$dest/tickets/$arch-$mode-$tag"
      python3 tests/integration/run_tickets.py "$arch" "$rev" "$out" "${opt[@]}"
      python3 tests/integration/run_tickets.py "$arch" "$rev" "$out" "${opt[@]}" --replay
    done
  done
done
python3 tests/integration/ticket_exit.py "$dest" "$dest/edges"
python3 tests/integration/ticket_exit.py "$dest" "$dest/edges" --replay
```

[原配对与总集成的复跑说明](../proj7-ack-queue-1227/README.md)中沿用六种配对参数和三套构建，改用本页 `version` 首行的生产号。各目录分别生成，不能从别的提交复制通过记录。总集成默认配置加 `--ack --two-writers`，两种合写配置各加 `--ack`。模型使用三扇区配置。

## 重新计时

在仓库完整克隆中运行。将 `TMPDIR` 放在 Linux ext4 上，确保没有其他编译和 QEMU 任务。使用相同的 CPU 列表跑完两种架构。复跑时可根据机器拓扑调整，不能把内存盘结果混进本组。建议记录宿主负载，重复实验的绝对值会有波动。

```bash
set -eu -o pipefail
unset CPPFLAGS
d=tests/evidence/proj7-ticket-recovery-1227
rev=$(head -1 "$d/version")
out=$(mktemp -d)
test "$(stat -f -c %T "$out")" = ext2/ext3
echo "$out"
mkdir -p "$out/bench" "$out/cost" "$out/disks" "$out/repeat/bench" "$out/repeat/cost"
cp "$d/version" "$out/version"
cp "$out/version" "$out/repeat/version"
export TMPDIR="$out/disks"
mask=4,6,8,10,12,14
for kind in bench cost repeat/bench repeat/cost; do
  arches=(loongarch riscv)
  if [[ "$kind" = repeat/* ]]; then arches=(riscv loongarch); fi
  for arch in "${arches[@]}"; do
    dir="$out/$kind/$arch"
    {
      printf 'filesystem %s\n' "$(stat -f -c %T "$TMPDIR")"
      printf 'pin %s source %s\n' "$rev" "$(git rev-parse "$rev:src")"
      printf 'runner %s\n' "$(git rev-parse HEAD)"
      sha256sum tests/baseline_compare/{ack_queue.py,run.py,run_pair.py,pairbench.c,write_phases.py} tests/journal/run.py
      if [ "${kind##*/}" = bench ]; then
        taskset -c "$mask" python3 -u tests/baseline_compare/ack_queue.py "$arch" "$rev" "$dir" --tickets
      else
        sha256sum tests/baseline_compare/{ticket_cost.py,verify_ack_queue.py} tests/release/footprint.py
        taskset -c "$mask" python3 -u tests/baseline_compare/ticket_cost.py run "$arch" "$rev" "$dir"
      fi
      echo EXIT:0
    } 2>&1 | tee "$out/$kind-$arch.log"
    cp "$out/$kind-$arch.log" "$dir/runner.log"
  done
done
python3 tests/baseline_compare/verify_ack_queue.py "$out" "$out/derived" --tickets
python3 tests/baseline_compare/verify_ack_queue.py "$out/repeat" "$out/derived/repeat" --tickets
python3 tests/baseline_compare/ticket_cost.py replay "$out" "$base" "$out/derived/cost.csv"
python3 tests/baseline_compare/ticket_cost.py replay "$out/repeat" "$base" "$out/derived/repeat/cost.csv"
python3 tests/baseline_compare/ticket_stability.py "$out" "$out/derived/blocks.csv"
```

显式成本复核使用前面解包的故障证据 `base`，也可将 `base` 换成重新采集的 `dest`。重做超时位置的 8 批诊断时，保留解包后的 `bad`，运行 `taskset -c "$mask" python3 tests/baseline_compare/ticket_timeout.py "$bad" "$out/diag" --rerun`。若工具链不同，可能生成不同的可装载代码。此时需要在同一环境重新收集并复核对应的故障结果，不能用另一份内核的摘要填充记录。
