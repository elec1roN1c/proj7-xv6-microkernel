# 双客户端 4 B 覆写与同步确认

本页对应分支 `a-loongarch-ack-1226` 的 [实测源码提交 5b4b7c5](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/5b4b7c509d709a9fa18ec31f5d9918fd6224b4d6)，源码树 `3fb5da21d3c6694f6d0bf45bff9da9b78d7c85fd`。分支从 [662491a](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/662491ad9baadaebcb4db7e83a3528fb56170f5c) 切出。主线和[原交付版](../proj7-acceptance-1226/README.md)独立保留。

## 结论

**LoongArch 上，主要收益来自合并两次确认，再把清日志头并入同一次设备写。** 对已经配成一对的两笔写入，原来要单独清一次日志头，再分别确认两笔。现在能用一次同步设备请求完成这三步，并省去第二笔的独立状态查询。两笔合计的设备写从 8 次降至 6 次，按三扇区写出时从 10 KiB 降至 8.5 KiB。文件服务仍核对两份独立收据。没有新增聚合等待时间，也没有提前向应用返回成功。

以下是十配置独立复测的结果。参照是分支起点 `662491a` 已有的双客户端配对整块确认（pair），对照目标为三扇区合写（narrow）。每批总计 256 笔 4 B 覆写。相对变化逐轮计算后取中位数，吞吐量按每批整体计时另取中位数。

| 架构 | 原配对 → 三扇区合写（次/秒） | 同轮吞吐变化 | 更快轮数 | 排队耗时 | 确认往返 | 每批设备写次数 | 批内 P99 变化 |
|---|---:|---:|---:|---:|---:|---:|---:|
| LoongArch | 346.6 → 471.3 | +31.89% | 20/20 | −23.57% | −48.03% | 1,024 → 768 | −18.89% |
| RISC-V | 487.1 → 645.7 | +31.82% | 19/20 | −24.08% | −45.55% | 1,028 → 774 | −11.62% |

- **为什么排队变短**　LoongArch 上，后加入者轮到自己后占用写入权的时间从约 79,553 降到 201 ticks。前一个调用在一次确认中核对两笔结果，后一个调用无需再单发 STATUS 与 ACK。发起者（含落单的写入）的排队时间从约 80,681 降到 2,409 ticks。加入者仍需等待前一笔完成两人的 I/O，等待时间从 495,918 降到 445,766 ticks。因此平均排队的下降幅度小于确认往返的下降幅度。
- **两种宽度怎么选**　与整块合写相比，三扇区合写每对少传 512 B，设备请求数相同。复测中 LoongArch 同轮吞吐仅多 0.88%，RISC-V 少 2.39%。要降低写入量可以用三扇区版。两种方案的吞吐很接近，不能把三成收益全部归给减少字节数。
- **如何看单客户端和北航对照**　按 LoongArch、RISC-V 排列，三扇区单客户端相对旧配对的吞吐变化分别为 +0.73%、−0.93%。相对北航，双客户端的同轮变化分别为 −5.14%、+147.04%。北航不提供本项目的确认协议。两种架构的设备请求数量也不同。没有证据说明单客户端稳定变快，或两端都超过北航。
- **是否可以替换交付版**　当前分支需要显式编译开关。服务进程退出、客户端退出与整机重启有不同的恢复边界。特别是重启后两个收据槽都处于待确认状态时，普通构建还不能自动替原应用确认。保留原交付版和默认配置。

[设备成本与恢复边界](#为什么能少写) · [测量口径](#测量口径) · [各步收益](#哪一步贡献最大) · [十配置复测](#十配置复测) · [补充实验](#设备波动与补充验证) · [离线复查](#离线复查) · [重新实跑](#重新实跑)

## 为什么能少写

场景限定在 xv6 根卷两个已分配的不同文件上，本次每个客户端每次覆写 4 B。已有写者持有根卷写入权时，只有紧跟它的下一个票号可以递交数据。两笔写入必须能在各自已有块内完成，不允许分配新块。不专门等待第二个客户端。共享描述符、同一 inode、扩容、跨界和未通过验证的目标不进入这条合并路径。

1. [内核保存请求](../../../src/kernel/fswrite.c)时固定文件引用和数据副本。文件服务选择两个实际块，内核复核范围与落点。两份数据和 COMMITTED 收据由同一笔日志发布。
2. [文件服务](../../../src/user/svcfs.c)收到联合确认，在同一份超级块快照上核对两个 ID、inode、区间、状态与结果。内核再核对发起者、附件已读、在途请求以及缓冲区中的收据。成功路径省去一次单独 STATUS。丢失原始 WRITE 回复仍须查询。联合确认被拒绝时退回逐笔确认。
3. [日志](../../../src/kernel/log.c)在两份数据和收据都写到最终位置后，暂时保留已发布的日志头。根卷 1 号块是超级块，2 号块是日志头。确认时[块服务](../../../src/user/svcblock.c)用一次同步请求写出相邻区域。整块版写 2,048 B，三扇区版写 1,536 B，其中夹在中间的扇区保持原值。其他事务抢先提交时，先清掉旧日志头，才允许重写日志槽位。
4. 设备完成、服务返回并核验成功后，后一个调用才会按其票号结算自己的文件偏移。重复确认同一结果不会重写状态。未确认的收据不能被新请求覆盖。

### 每两笔成功写入的设备成本

| 方案 | 日志数据、发布与安装 | 单独清日志头 | 确认请求（含可能合入的日志头） | 总写次数 | 总写入量 |
|---|---:|---:|---:|---:|---:|
| 单槽串行 | 8 | 2 | 2 × 1,024 B | 12 | 14 KiB |
| 原配对整块 | 5 | 1 | 2 × 1,024 B | 8 | 10 KiB |
| 原配对扇区 | 5 | 1 | 2 × 512 B | 8 | 9 KiB |
| 联合整块 | 5 | 1 | 1 × 1,024 B | 7 | 9 KiB |
| 联合扇区 | 5 | 1 | 1 × 512 B | 7 | 8.5 KiB |
| 整块合写 | 5 | 0 | 1 × 2,048 B | 6 | 9 KiB |
| 三扇区合写 | 5 | 0 | 1 × 1,536 B | 6 | 8.5 KiB |

表中假设两笔已经配对成功，无重试且没有第三个事务插入。原配对整块的最后三次设备写合成一次后，**最后阶段从 3 KiB 降为 1.5 KiB**。与原配对扇区比较，要把独立清日志头的 1 KiB 也计入。单看 ACK 请求，原扇区方案合计 1 KiB，三扇区版多覆盖了相邻日志头。所有字节统计都来自虚拟设备接口，不能推断物理闪存实际写放大。

## 故障与一致性

- **同版全量回归**　默认、整块合写、三扇区合写分别 30/30，两架构每端 63 个快测、6 个慢测按序通过。三种配置都运行两端总集成，分别检查单写 3 个窗口、块服务替换、重启和链路停滞等场景。默认版还包含 14 个双写者场景，合写版本另有专项配对测试。三扇区版本跑三卷文件模型，3 个种子 × 1、3、8 核 × 2 架构，共 55,296 个动作、1,248,348 B 预期读回、6,768 次预期拒绝和 162 次服务替换。额外 6 种错误记录均被复查程序拒绝。
- **故障切点**　[配对测试](../../integration/run_pair.py)在每端检查原配对整块 12、原配对扇区 16、两种联合确认各 16、两种合写各 17 个场景。每组另有 7 个共享描述符对照，共 272 个。检查日志落盘、发布、安装、服务丢回复、设备发出和回复时退出、错误落点、偏移不符、附件未读、独立回退和关闭已删除文件导致的并发回收。只有故障测试用临时插桩强制制造排队。
- **发起者或等待者退出**　[取消测试](../../integration/run_cancel.py)在联合确认送达、确认已写完等待回复两个时点分别终止其中一个应用进程。父进程用继承的文件描述符再写一个字节。核对另一进程结果、同一 ID 的独立确认、原写入只结算一次、续写位置、最终磁盘内容与冷读。双架构、两种确认宽度共 16 个场景。
- **部分写完的两种顺序**　真实双客户端确认前后，2,000 KiB 根卷只有两处状态和一处日志计数发生变化。基于真实快照，分别只替换收据首扇区、只替换日志头首扇区。前者由仍然有效的日志重放，后者使用已经完成安装的数据。各重启两次，均保留两份数据及待确认状态。
- **复用与迟到确认**　[双槽测试](../../integration/run_slots.py)在两种合写宽度与两架构上共检查 28 个独立槽场景。另从确认前快照和两种部分写完快照启动，分别先确认槽 0 或 1，共 24 个组合。确认一槽、替换服务、重复确认、写入新文件并复用、再次重启、拒绝旧 ID、确认另一槽，最后用普通内核读回三个文件。重复和迟到的确认都产生 0 次写入。[篡改副本的自测](../../integration/test_ack_replay.py)还拒绝了 6 类错误，包括计数、日志头、相邻扇区、部分完成状态、独立槽及重用时序。测试集间存在重复路径，不相加充当独立功能数。

**边界**　扇区子集是从两份真实快照重建的故障模型，假设单个 512 B 扇区内写入完整。未覆盖扇区内部撕裂、控制器虚报完成和真机失电。正式构建不提供跨启动的客户端身份重建接口。若重启后两个槽都保留 COMMITTED，普通内核会拒绝新的受保护写入，保留两个 ID 与对应结果。按原 ID 的跨启动查询、确认和复用使用专用恢复测试内核验证。因此保留默认单槽和独立交付分支。

## 测量口径

[测量脚本](../../baseline_compare/ack_queue.py)用北航的 C 库编译一次 [pairbench](../../baseline_compare/pairbench.c)，每次实验为每个架构准备一份预置盘，十种内核共用。团队版本的服务镜像嵌在各自内核中，启动后在用户态运行。每批恢复原始镜像并校验 SHA-256。空白区按稀疏文件保存。程序在两个已有的 64 KiB 文件上运行，每批共 256 次 write，单客户端写 256 次，双客户端各写 128 次。所有工作进程都准备好后才放行。计时从宿主放行到父进程确认所有子进程成功退出并发回完成标记，不含启动、预置、校验和重启。

首轮、复测与补充实验都在停机后读收据，重启同一张磁盘，在来宾内逐字检查两个文件和 EOF，再核对两槽不变。首轮未保存写完且重启前的文件内容。复测与补充实验还在重启前保存与初始根卷不同的每一个 1 KiB 块。重启后逐字节比对完整 2,000 KiB 根卷。离线程序可从种子镜像、变化块和重启后 SHA-256 复原并检查每批的写入前缀、未触及区域、inode、位图、收据和日志计数。

| 代号 | 生产版本 | 作用 |
|---|---|---|
| buaa | `41290d3` | 北航原版 |
| serial / current | `662491a` / `5b4b7c5` | 改动前后的默认单槽对照 |
| pair / sector | `662491a` | 原双槽配对，逐笔整块或扇区确认 |
| joint | `912a8eb` | 联合整块，保留第二笔独立 STATUS |
| fold | `e47792b` | 再合写日志头，仍单独查第二笔 |
| compact | `5b4b7c5` | 同次核验两笔，联合扇区，日志头单写 |
| fused / narrow | `5b4b7c5` | 同次核验两笔，分别用整块或三扇区合写日志头 |

宿主 Intel Core i7-14650HX，WSL2 原生 ext4，容器固定逻辑核 4、6、8、10、12、14。QEMU 8.2.2，TCG，3 个虚拟核，磁盘 `cache=directsync`。正式测试两架构串行，没有并行的其他测试来宾。每一轮每种配置都运行一次，按平衡拉丁方轮换顺序，单双客户端先后交替。两次十配置实验各自在每个架构上完成 1,000 批及 1,000 次写后重启。

- **吞吐**　未插桩内核 20 轮，后十轮为前十轮的逆序。取每批 256 除以主机计时秒数，单位为次/秒，双客户端为两个进程合计。增幅取各轮“新值 ÷ 同轮参照值 − 1”的中位数，未必等于表内两个中位数之比。设备写计数来自 QEMU 的 QMP 差值。非满配对样本全部保留。
- **延迟**　另编译 20 轮仅计时内核。来宾在内核 filewrite 入口与返回之间计时，同一配置和客户端数下共 5,120 个样本。P99 采用合并后从小到大的第 5,069 个，CSV 中另列每批 P99 的中位数。两种 P99 的单位均为来宾时钟 ticks，跨架构数值不直接比较。
- **排队与确认**　另 10 轮记录进入写队列至轮到当前票号、轮到自己后占用写入权的时间、文件服务 STATUS 与 ACK 往返、确认内的块服务写入耗时。各耗时先除以该批 256 笔，再取批次中位数。等待包含排在后面的进程由前一进程代办 I/O 的时间，也包含排队前后的复制和调度。持有时间不含最后一次交接唤醒。确认往返包含设备耗时，两者不能相加。北航没有此队列与确认协议，相关列留空。所有插桩数据都在工作进程退出后输出，插桩批次只用来解释开销，不计算吞吐。
- **检查**　[离线复算](../../baseline_compare/verify_ack_queue.py)检查构建参数、同一应用和初始内容、执行顺序、时间、收据、两个服务的请求计数和重启读回。配对数由设备请求数推导，另用写入字节、第二槽和插桩批次中的实际加入次数核对。仿真结果只代表本机和这个受控场景。

### 版本与可复查范围

- 首轮使用 [c267c1b](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/c267c1bd27b9764015b3584b52cf7d0b9f2a341e)，生产树 `abfce37798f7775857391acd87bc6a6c07ed78cd`。当时关闭优化的 LoongArch 单客户端也比 `662491a` 低 6.46%。检查发现块代理的长度计算改变了默认内核。复测只在日志合写配置中使用多扇区长度，旧的默认表达式仍用于其他配置。两轮使用相同的计时边界。复测新增的停机检查在计时结束后才执行。
- [实际装载内容对照](load-images.tsv)的首行有意用首轮默认版做反例。其余六组比较通过。每组独立编译并直接比较 ELF 机器类型、入口地址、所有 PT_LOAD 段的权限、虚实地址、内存长度与字节。两架构的默认版和 `662491a` 一致，两种合写版和 `c267c1b` 一致。该检查不要求调试路径或整个 ELF 文件散列相同，也不能单独证明首轮吞吐差异的根因。
- [首轮结果](first-results.csv)与[首轮相对变化](first-comparisons.csv)由 [first.tar.xz](first.tar.xz) 复算，版本见 [first.version](first.version)。[复测结果](results.csv)与[复测相对变化](comparisons.csv)由 [performance.tar.xz](performance.tar.xz) 复算，和 [checks.tar.xz](checks.tar.xz) 的回归及故障记录共用[同一生产版本](version)。配置、执行顺序、脚本版本、编译日志、种子盘、两次启动的串口和每批设备计数都保留在各自的归档内。首轮、复测与短间隔对照的采样脚本分别对应 [846a1ee](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/846a1ee237b8e770084b0387ff987fa473b7f975)、[4ea5701](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/4ea5701c42ff0e256bf488dcc5d9780e6aaf85d6)、[b265437](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/b265437746ee0cd5ae0662a7f04c668c82252cfa)。各次独立报告，不混合样本。
- 回归归档含 4,452 项文件摘要，保留默认版集成记录与三种配置的全量套件记录。合写版另外保留两次总集成的双架构控制台，以及单写窗口、块服务替换、日志扩展、服务卡住与重启相关的原始数据。配对、取消、双槽与文件模型均可离线重放。重复覆盖的子测试不相加。
- 复测与补测还各自用两端数据做反例。改错写入次数、写入量、两份收据、排队计数或缓存模式，检查程序都会报错。每个架构另有 14 份重算了摘要的错误根卷，覆盖两个文件、未触及区、日志头、超级块和无关块，均被拒绝。

## 十配置复测

十配置复测的 **2,000 批和 2,000 次写后重启全部通过**。首轮与复测中的 LoongArch 北航内核各有 4 次在 init 之前超时。写入前开机或写后重启都可能触发。保留原记录，核对磁盘未变化后只重试开机，未重做或筛掉任一计时样本。RISC-V 两轮均无此类重试。

吞吐表的 P99 为 5,120 次独立延迟样本的合并 P99，设备写次数和字节为每批中位数，配对数为 20 批合计。相对变化表的 P99 按同轮比较。CSV 保留三位小数，正文从未舍入数据计算到两位。

### 哪一步贡献最大

以下只看双客户端。同一行按右侧相对左侧计算，各行使用不同参照和各自的同轮中位数，不能相加。设备次数和传输量按完整配对且无重试计算。

| 对照 | 改动 | 每对设备写 | 每对 KiB | LoongArch 吞吐 | LoongArch 排队 | RISC-V 吞吐 | RISC-V 排队 |
|---|---|---:|---:|---:|---:|---:|---:|
| pair → joint | 两次整块确认合为一次 | 8 → 7 | 10 → 9 | +14.80% | −12.29% | +14.94% | −13.34% |
| joint → fold | 确认时同时清日志头 | 7 → 6 | 9 → 9 | +13.84% | −10.51% | +13.99% | −10.34% |
| fold → fused | 同次核验两笔，省一次 STATUS | 6 → 6 | 9 → 9 | +2.22% | −2.73% | +2.66% | −3.23% |
| fused → narrow | 只写到日志头首扇区 | 6 → 6 | 9 → 8.5 | +0.88% | +0.34% | −2.39% | +0.85% |
| compact → narrow | 扇区确认和清日志头合并 | 7 → 6 | 8.5 → 8.5 | +17.27% | −13.31% | +13.75% | −10.47% |

**同样写 8.5 KiB 的对照最能说明问题。** compact 单写 512 B 收据，另外写 1 KiB 日志头。narrow 一次写出 1.5 KiB。后者在 LoongArch 上的确认往返反而多用 3.82%，但省去了一次独立同步请求，整批吞吐提高 17.27%，排队缩短 13.31%。只看 ACK 本身的计时会漏掉这笔开销。

### 单客户端和双客户端

| 架构 | 配置 | 单客户端次/秒 | 单客户端 P99 | 双客户端次/秒 | 双客户端 P99 | 双客户端每批设备写 | 双客户端每批 KiB | 双客户端配对数 / 2,560 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| LoongArch | buaa | 246.6 | 1,491,036 | 482.7 | 1,497,759 | 770 | 770.0 | — |
| LoongArch | serial | 237.5 | 1,633,378 | 239.9 | 2,762,927 | 1,536 | 1,792.0 | 0 |
| LoongArch | pair | 233.8 | 1,599,509 | 346.6 | 1,967,370 | 1,024 | 1,280.0 | 2,560 |
| LoongArch | sector | 229.8 | 1,584,963 | 350.2 | 2,047,567 | 1,024 | 1,152.0 | 2,560 |
| LoongArch | joint | 230.9 | 1,560,231 | 397.1 | 1,781,979 | 896 | 1,152.0 | 2,559 |
| LoongArch | fold | 233.3 | 1,569,424 | 460.8 | 1,608,096 | 768 | 1,152.0 | 2,557 |
| LoongArch | compact | 236.5 | 1,536,183 | 400.1 | 1,972,112 | 896 | 1,088.0 | 2,560 |
| LoongArch | fused | 233.8 | 1,622,752 | 469.2 | 1,761,787 | 768 | 1,152.0 | 2,559 |
| LoongArch | narrow | 237.7 | 1,676,280 | 471.3 | 1,911,019 | 768 | 1,088.0 | 2,559 |
| LoongArch | current | 235.9 | 1,601,097 | 247.2 | 2,701,261 | 1,536 | 1,792.0 | 0 |
| RISC-V | buaa | 266.7 | 47,053 | 267.8 | 84,739 | 1,527 | 1,527.0 | — |
| RISC-V | serial | 385.3 | 36,434 | 365.5 | 69,320 | 1,536 | 1,792.0 | 0 |
| RISC-V | pair | 380.6 | 34,533 | 487.1 | 60,208 | 1,028 | 1,284.0 | 2,540 |
| RISC-V | sector | 387.3 | 35,801 | 490.4 | 56,040 | 1,028 | 1,156.0 | 2,540 |
| RISC-V | joint | 386.8 | 37,561 | 559.5 | 55,773 | 901 | 1,157.0 | 2,540 |
| RISC-V | fold | 381.2 | 36,919 | 638.5 | 52,486 | 774 | 1,157.0 | 2,537 |
| RISC-V | compact | 376.0 | 35,423 | 563.1 | 57,857 | 901 | 1,092.5 | 2,540 |
| RISC-V | fused | 382.3 | 36,847 | 649.5 | 49,632 | 774 | 1,157.0 | 2,540 |
| RISC-V | narrow | 380.6 | 36,792 | 645.7 | 50,182 | 774 | 1,092.5 | 2,540 |
| RISC-V | current | 391.0 | 34,573 | 365.3 | 72,459 | 1,536 | 1,792.0 | 0 |

### 相同轮次的吞吐与尾延迟差值

参照方向为 narrow 相对表中配置。吞吐为正更快，P99 为负更好。P99 差值按每轮第 254 个样本分别比较。

| 架构 | 参照 | 单客户端吞吐 | 单客户端 P99 | 双客户端吞吐 | 双客户端前十轮 | 双客户端后十轮 | 双客户端胜出 / 20 | 双客户端 P99 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| LoongArch | buaa | −3.93% | +13.66% | −5.14% | −5.55% | −5.14% | 4 | +16.37% |
| LoongArch | serial | +2.75% | +4.68% | +95.15% | +99.96% | +92.62% | 20 | −43.09% |
| LoongArch | current | +0.77% | +1.53% | +91.36% | +92.70% | +90.24% | 20 | −43.08% |
| LoongArch | pair | +0.73% | +1.42% | +31.89% | +36.16% | +30.62% | 20 | −18.89% |
| LoongArch | sector | +2.15% | +4.23% | +36.28% | +36.30% | +35.66% | 20 | −20.60% |
| LoongArch | compact | +2.45% | −0.99% | +17.27% | +23.17% | +15.36% | 20 | −12.72% |
| LoongArch | fused | +2.88% | +0.69% | +0.88% | +2.05% | +0.88% | 13 | −3.95% |
| RISC-V | buaa | +39.46% | −24.57% | +147.04% | +144.98% | +147.04% | 20 | −36.63% |
| RISC-V | serial | −1.29% | −0.31% | +74.79% | +76.33% | +74.55% | 20 | −27.89% |
| RISC-V | current | −1.57% | +0.46% | +74.97% | +72.40% | +77.15% | 19 | −30.19% |
| RISC-V | pair | −0.93% | +2.03% | +31.82% | +26.79% | +33.67% | 19 | −11.62% |
| RISC-V | sector | +0.57% | −2.42% | +29.73% | +26.85% | +29.88% | 19 | −13.32% |
| RISC-V | compact | −0.73% | +0.62% | +13.75% | +11.16% | +17.21% | 19 | −9.25% |
| RISC-V | fused | −1.37% | −4.06% | −2.39% | −0.40% | −3.17% | 6 | +0.53% |

### 双客户端的排队与确认

每批 256 笔。前五个计数取各批中位数，时间为每笔摊销的来宾 ticks。文件服务调用只统计 WRITE、STATUS 和确认。

| 架构 | 配置 | 合并对数 | 文件服务调用 | STATUS | 确认写 | 独立清日志头 | 排队 | 占用写入权 | 确认往返 | 其中块服务写 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| LoongArch | serial | 0 | 512 | 0 | 256 | 256 | 425,026 | 424,878 | 73,027 | 67,750 |
| LoongArch | pair | 128 | 512 | 128 | 256 | 128 | 287,799 | 286,092 | 75,853 | 67,518 |
| LoongArch | sector | 128 | 512 | 128 | 256 | 128 | 295,375 | 293,603 | 77,170 | 69,050 |
| LoongArch | joint | 128 | 384 | 128 | 128 | 128 | 258,236 | 256,097 | 39,532 | 34,366 |
| LoongArch | fold | 128 | 384 | 128 | 128 | 0 | 230,932 | 228,642 | 41,196 | 35,517 |
| LoongArch | compact | 128 | 256 | 0 | 128 | 128 | 253,533 | 251,330 | 37,920 | 33,723 |
| LoongArch | fused | 128 | 256 | 0 | 128 | 0 | 220,000 | 217,777 | 38,624 | 34,240 |
| LoongArch | narrow | 128 | 256 | 0 | 128 | 0 | 224,085 | 221,793 | 39,647 | 35,293 |
| RISC-V | serial | 0 | 512 | 0 | 256 | 256 | 27,164 | 26,927 | 4,854 | 3,881 |
| RISC-V | pair | 127 | 512 | 127 | 256 | 129 | 20,869 | 20,602 | 5,662 | 4,247 |
| RISC-V | sector | 127 | 512 | 127 | 256 | 129 | 21,000 | 20,737 | 5,729 | 4,305 |
| RISC-V | joint | 127 | 385 | 127 | 129 | 129 | 18,205 | 17,949 | 3,172 | 2,210 |
| RISC-V | fold | 127 | 385 | 127 | 129 | 2 | 15,705 | 15,446 | 3,208 | 2,206 |
| RISC-V | compact | 127 | 258 | 0 | 129 | 129 | 17,792 | 17,541 | 2,886 | 2,149 |
| RISC-V | fused | 127 | 258 | 0 | 129 | 2 | 15,192 | 14,943 | 2,918 | 2,158 |
| RISC-V | narrow | 127 | 258 | 0 | 129 | 2 | 15,794 | 15,535 | 3,094 | 2,324 |

### 发起者与加入者各自的耗时

按实际票号角色分别统计每次调用的时间。发起者包括未能配对的单写。加入者是把数据交给前一张票的调用者。加入者排队时，前一张票正在处理这两笔 I/O。

| 架构 | 配置 | 发起者排队 | 发起者占用 | 加入者排队 | 加入者占用 |
|---|---|---:|---:|---:|---:|
| LoongArch | pair | 80,681 | 493,511 | 495,918 | 79,553 |
| LoongArch | joint | 2,315 | 510,007 | 512,803 | 195 |
| LoongArch | fold | 2,357 | 457,091 | 459,455 | 194 |
| LoongArch | fused | 2,335 | 435,362 | 437,679 | 194 |
| LoongArch | narrow | 2,409 | 443,380 | 445,766 | 201 |
| RISC-V | pair | 7,138 | 34,797 | 34,948 | 6,309 |
| RISC-V | joint | 940 | 35,585 | 35,776 | 36 |
| RISC-V | fold | 952 | 30,616 | 30,675 | 37 |
| RISC-V | fused | 943 | 29,619 | 29,693 | 36 |
| RISC-V | narrow | 942 | 30,791 | 30,879 | 35 |

### 三扇区版双客户端各环节变化

| 架构 | 参照 | 新方案次/秒 | 吞吐 | 排队 | 占用写入权 | 确认往返 | 其中块服务写 |
|---|---|---:|---:|---:|---:|---:|---:|
| LoongArch | serial | 471.3 | +95.15% | −47.54% | −48.10% | −46.14% | −48.60% |
| LoongArch | pair | 471.3 | +31.89% | −23.57% | −23.89% | −48.03% | −48.24% |
| LoongArch | sector | 471.3 | +36.28% | −23.25% | −23.55% | −47.14% | −47.19% |
| LoongArch | compact | 471.3 | +17.27% | −13.31% | −13.48% | +3.82% | +3.74% |
| LoongArch | fused | 471.3 | +0.88% | +0.34% | +0.33% | +1.91% | +2.36% |
| RISC-V | serial | 645.7 | +74.79% | −42.40% | −42.89% | −37.76% | −41.75% |
| RISC-V | pair | 645.7 | +31.82% | −24.08% | −24.37% | −45.55% | −45.63% |
| RISC-V | sector | 645.7 | +29.73% | −24.18% | −24.84% | −45.00% | −44.89% |
| RISC-V | compact | 645.7 | +13.75% | −10.47% | −10.62% | +4.93% | +4.59% |
| RISC-V | fused | 645.7 | −2.39% | +0.85% | +0.93% | +0.64% | +1.03% |

### 未插桩的设备写入

以下为双客户端 20 轮。每轮累计耗时用 QMP 的 `wr_total_time_ns` 差值，每次请求的平均耗时另除以同批设备写次数。表中时间取 20 个批次值的中位数。设备计时和宿主耗时的覆盖区间有重叠，不能相加。最后两列是 5,120 笔应用写在虚拟设备端的合计数。

| 架构 | 配置 | 每批累计写耗时 ms | 每次设备写 μs | 累计耗时相对 pair | 设备写总数 | 总字节 |
|---|---|---:|---:|---:|---:|---:|
| LoongArch | buaa | 409.8 | 532.2 | −29.50% | 15,400 | 15,769,600 |
| LoongArch | serial | 841.7 | 548.0 | +52.79% | 30,720 | 36,700,160 |
| LoongArch | pair | 567.3 | 554.0 | — | 20,480 | 26,214,400 |
| LoongArch | sector | 563.9 | 550.7 | +4.06% | 20,480 | 23,592,960 |
| LoongArch | fused | 411.8 | 536.2 | −23.64% | 15,366 | 23,598,080 |
| LoongArch | narrow | 409.6 | 533.3 | −24.77% | 15,366 | 22,286,848 |
| RISC-V | buaa | 276.7 | 194.9 | +46.34% | 28,228 | 28,905,472 |
| RISC-V | serial | 257.2 | 167.4 | +36.69% | 30,720 | 36,700,160 |
| RISC-V | pair | 192.6 | 187.4 | — | 20,560 | 26,296,320 |
| RISC-V | sector | 186.0 | 180.9 | −4.64% | 20,560 | 23,674,880 |
| RISC-V | fused | 138.6 | 179.1 | −28.84% | 15,480 | 23,695,360 |
| RISC-V | narrow | 141.8 | 183.2 | −24.44% | 15,480 | 22,374,400 |

### 首轮对照（c267c1b）

| 架构 | 参照 | 新方案次/秒 | 吞吐 | 排队 | 占用写入权 | 确认往返 | 其中块服务写 |
|---|---|---:|---:|---:|---:|---:|---:|
| LoongArch | serial | 453.3 | +92.16% | −46.14% | −46.73% | −43.47% | −45.96% |
| LoongArch | pair | 453.3 | +33.61% | −23.69% | −24.08% | −48.46% | −48.97% |
| LoongArch | sector | 453.3 | +39.25% | −21.87% | −22.28% | −46.26% | −46.73% |
| LoongArch | compact | 453.3 | +18.53% | −13.08% | −13.73% | −1.08% | −1.79% |
| LoongArch | fused | 453.3 | +2.76% | −2.22% | −2.20% | −2.52% | −2.48% |
| RISC-V | serial | 618.2 | +77.00% | −44.98% | −45.50% | −40.28% | −45.39% |
| RISC-V | pair | 618.2 | +27.99% | −21.99% | −22.23% | −45.49% | −45.60% |
| RISC-V | sector | 618.2 | +31.53% | −22.62% | −22.85% | −47.33% | −48.70% |
| RISC-V | compact | 618.2 | +13.67% | −7.76% | −7.87% | +7.52% | +7.30% |
| RISC-V | fused | 618.2 | −1.16% | +4.53% | +4.24% | +3.52% | +4.70% |

## 设备波动与补充验证

**吞吐异常样本也计入结果。** RISC-V 两次十配置实验中，三扇区双客户端各有一轮低于原配对。首轮第 12 轮为 300.76 次/秒，复测第 10 轮为 297.14 次/秒。复测该轮三扇区版和相邻的旧默认版比各自的典型批次分别多用 465、514 ms，设备累计写入耗时分别增加 477、498 ms。这里的典型批次取各配置本次 20 轮的中位数。设备耗时和主机耗时同时变长，不能仅根据这组数据断定原因。

**LoongArch 复测的延迟阶段有连续多轮的设备写入变慢。**每批用 QMP 的 `wr_total_time_ns ÷ wr_operations` 算单次设备写的平均耗时，再对同轮十种配置取中位数。下表按 1 ms 分组描述已经观察到的波动，全部原始样本均保留。P99 差值按同轮的三扇区版相对原配对整块计算。

| 客户端 | 轮次 | 设备写中位耗时范围 | 每轮 P99 差值的中位数 | P99 较低的轮次 |
|---|---|---:|---:|---:|
| 单 | 1–5、15–20 | 503–633 μs | −0.85% | 6/11 |
| 单 | 6–14 | 1,623–1,745 μs | +2.08% | 3/9 |
| 双 | 1–5、14–20 | 463–624 μs | −31.68% | 12/12 |
| 双 | 6–13 | 1,665–1,798 μs | −14.85% | 5/8 |

双客户端的 5,120 次调用合并后，P99 从 1,967,370 降为 1,911,019 ticks，降幅只有 2.86%。按批次配对则低 18.89%。两者分别描述所有写入中靠后的 1% 和典型轮次的相对差异。高延迟时段的样本在合并 P99 中更容易出现。单客户端两种口径均未显示稳定改善。这些观察不能确定主机变慢的原因。

为缩短相同条件下几个版本之间的时间间隔，在同一生产版本上另做一次交错实验。只取 current、pair、fused、narrow 四种配置。每架构、每类采样、每种客户端数量跑遍 4! = 24 种顺序，每四轮为一组，组内都让每种配置在每个位置各出现一次。每种配置每个并发度有 24 个吞吐值、6,144 个延迟值和 24 批排队计数，每个架构共 576 批并逐批重启。合并 P99 取第 6,083 个值。[原始记录](focus.tar.xz) · [补充实测](focus-results.csv) · [同轮对照](focus-comparisons.csv)。

下表中的变化均以同一轮的 pair 为参照。P99 变化取各轮差值中位数，合并 P99 另列。

| 架构 | 配置 | 单客户端次/秒 | 吞吐变化 | P99 变化 | 双客户端次/秒 | 吞吐变化 | 双客户端胜出 / 24 |
|---|---|---:|---:|---:|---:|---:|---:|
| LoongArch | current | 233.2 | −0.52% | −3.91% | 233.1 | −31.47% | 0 |
| LoongArch | pair | 235.5 | — | — | 347.4 | — | — |
| LoongArch | fused | 223.6 | −1.84% | +3.13% | 457.0 | +31.99% | 24 |
| LoongArch | narrow | 238.0 | +0.71% | −0.98% | 456.5 | +33.86% | 24 |
| RISC-V | current | 363.3 | −0.71% | −0.81% | 364.9 | −26.37% | 0 |
| RISC-V | pair | 370.7 | — | — | 481.2 | — | — |
| RISC-V | fused | 369.0 | −1.66% | +0.02% | 617.7 | +29.86% | 24 |
| RISC-V | narrow | 380.1 | +1.28% | −1.32% | 628.7 | +30.36% | 24 |

双客户端的设备成本与时间变化如下。

| 架构 | 配置 | 每批设备写 | 合并 P99 | 批内 P99 变化 | 排队变化 | 确认往返变化 |
|---|---|---:|---:|---:|---:|---:|
| LoongArch | current | 1,536 | 2,912,742 | +39.72% | +47.86% | −2.87% |
| LoongArch | pair | 1,024 | 2,387,960 | — | — | — |
| LoongArch | fused | 768 | 1,735,582 | −20.67% | −24.43% | −48.98% |
| LoongArch | narrow | 768 | 1,668,169 | −20.49% | −25.70% | −50.47% |
| RISC-V | current | 1,536 | 68,685 | +22.46% | +33.18% | −13.93% |
| RISC-V | pair | 1,028 | 57,058 | — | — | — |
| RISC-V | fused | 774 | 50,771 | −10.47% | −24.35% | −47.88% |
| RISC-V | narrow | 774 | 54,283 | −6.79% | −24.29% | −47.33% |

两架构合计 **1,152 批及 1,152 次写后重启通过，无启动重试**。与原配对相比，三扇区版双客户端在两架构的全部 24 种顺序下吞吐都更高。LoongArch 24 批吞吐测试中实际配成 3,072 / 3,072 对，RISC-V 配成 3,047 / 3,072 对。排队时间分别有 23、24 轮更短。

LoongArch 的双客户端延迟阶段第 1–9 轮的设备写耗时中位数超过 1 ms，批内 P99 变化中位数为 −20.45%（8/9 轮更低）。第 10–24 轮设备较快，批内 P99 变化为 −20.54%（12/15）。RISC-V 的 24 轮双客户端延迟均未达到该设备耗时阈值，批内 P99 中位变化为 −6.79%（16/24）。

单客户端三扇区版的批内 P99 在 LoongArch 仅 13/24 轮低于原配对，RISC-V 为 14/24。两架构的合并 P99 均高于原配对，分别为 1,631,891 → 1,705,082 和 36,033 → 36,867 ticks。**不把单客户端尾延迟列为改进。**

**配置建议**　LoongArch 双客户端优先验证三扇区合写，按每对 6 次设备写、8.5 KiB 的预算测试。RISC-V 若更重视尾延迟，保留整块合写作为对照。其双客户端合并 P99 在十配置复测和四配置补测中均低于三扇区版。两种合写的吞吐差异小于它们各自相对原配对的增幅。启用前仍需用普通内核验证原客户端在重启后领取结果，尤其是两个收据槽都待确认时的行为。

## 离线复查

在开发容器的仓库根目录执行。需要 Python 3.12、GNU tar 和仓库已有的文件系统检查工具。下列命令在临时目录解包，不需要启动 QEMU。归档用稀疏文件保存镜像。请在支持稀疏文件的 Linux 文件系统上预留约 3 GiB 临时空间。根卷专项只保存 xv6 的前 2,000 KiB，不能把它当作三卷交付盘启动。

```bash
set -eu -o pipefail
d=tests/evidence/proj7-ack-queue-1227
(cd "$d" && sha256sum -c SHA256SUMS)
work=$(mktemp -d)
echo "$work"
for set in checks performance first focus; do
  mkdir "$work/$set"
  python3 -c 'import sys, lzma, shutil; shutil.copyfileobj(lzma.open(sys.argv[1]), sys.stdout.buffer)' \
    "$d/$set.tar.xz" | tar -xf - -C "$work/$set"
  if [ "$set" = first ]; then
    cmp "$d/first.version" "$work/$set/version"
  else
    cmp "$d/version" "$work/$set/version"
  fi
done
bash tests/release/replay.sh "$work/checks"
python3 tests/integration/replay_ack.py "$work/checks"
python3 tests/integration/test_ack_replay.py "$work/checks"
python3 tests/fs_model/audit.py --full "$work/checks/model/riscv" "$work/checks/model/loongarch"
python3 tests/fs_model/test_audit.py "$work/checks/model/riscv/14029-8"
(cd "$work/performance" && sha256sum --quiet -c SHA256SUMS)
python3 tests/baseline_compare/verify_ack_queue.py "$work/performance" "$work/derived"
cmp "$d/results.csv" "$work/derived/results.csv"
cmp "$d/comparisons.csv" "$work/derived/comparisons.csv"
(cd "$work/first" && sha256sum --quiet -c SHA256SUMS)
python3 tests/baseline_compare/verify_ack_queue.py "$work/first" "$work/early"
cmp "$d/first-results.csv" "$work/early/results.csv"
cmp "$d/first-comparisons.csv" "$work/early/comparisons.csv"
(cd "$work/focus" && sha256sum --quiet -c SHA256SUMS)
python3 tests/baseline_compare/verify_ack_queue.py "$work/focus" "$work/short" --focus
cmp "$d/focus-results.csv" "$work/short/results.csv"
cmp "$d/focus-comparisons.csv" "$work/short/comparisons.csv"
```

如果要复算上面的设备快慢分组，在同一终端执行以下命令。输出列为实验、架构、客户端数、设备耗时是否达到 1 ms、轮次、设备耗时范围（μs）、批内 P99 变化中位数（%）和更低的轮数。

```bash
python3 - "$work" <<'PY'
from collections import defaultdict
import json, re, sys
from pathlib import Path
from statistics import median

for run in ("performance", "focus"):
    for arch in ("loongarch", "riscv"):
        d = Path(sys.argv[1]) / run / "bench" / arch
        rows = defaultdict(dict)
        for line in (d / "raw.jsonl").read_text().splitlines():
            r = json.loads(line)
            if r["phase"] != "latency":
                continue
            log = (d / r["log"]).read_text()
            ticks = re.search(r"^ticks (.+)$", log, re.M)[1]
            cost = r["wr_total_time_ns"] / r["wr_operations"] / 1000
            rows[r["clients"], r["round"]][r["name"]] = cost, sorted(map(int, ticks.split()))[253]
        groups = defaultdict(list)
        for (clients, i), row in sorted(rows.items()):
            t = median(x[0] for x in row.values())
            change = 100 * (row["narrow"][1] / row["pair"][1] - 1)
            groups[clients, t >= 1000].append((i, t, change))
        for (clients, slow), values in sorted(groups.items()):
            ids, costs, changes = zip(*values)
            print(run, arch, clients, slow, ids, round(min(costs)), round(max(costs)),
                  round(median(changes), 2), sum(x < 0 for x in changes))
PY
```

## 重新实跑

用当前分支的测试脚本配合指定生产提交。测试目录会保留镜像和各个切点的副本。磁盘空间有限时，建议在一次性容器中按架构和配置分批运行，保留结果后再跑下一批。准备完整 Git 历史，运行 `bash tests/check_env.sh` 确认工具链。切换宏前用全新的构建目录，避免复用旧目标文件。

### 启用优化和复现故障

```bash
set -eu -o pipefail
unset CPPFLAGS
rev=5b4b7c509d709a9fa18ec31f5d9918fd6224b4d6
test "$(git rev-parse "$rev:src")" = 3fb5da21d3c6694f6d0bf45bff9da9b78d7c85fd
python3 tests/baseline_compare/check_ack_build.py "$rev"
out=$(mktemp -d)
echo "$out"
wide="-DPROJ7_DUAL_RECEIPTS -DPROJ7_PAIR_WRITES -DPROJ7_PAIR_ACK -DPROJ7_FOLD_ACK"
narrow="$wide -DPROJ7_SECTOR_ACK"
for arch in riscv loongarch; do
  mkdir "$out/$arch"
  git archive "$rev" src | tar -xf - -C "$out/$arch"
  make -C "$out/$arch/src" -j4 ARCH="$arch" CPPFLAGS="$narrow" kernel/kernel fs.img
  for mode in old oldsector joint sector fold narrow; do
    case "$mode" in
      old)       opts=() ;;
      oldsector) opts=(--sector-ack) ;;
      joint)     opts=(--joint-ack) ;;
      sector)    opts=(--joint-ack --sector-ack) ;;
      fold)      opts=(--fold-ack) ;;
      narrow)    opts=(--fold-ack --sector-ack) ;;
    esac
    python3 tests/integration/run_pair.py "$arch" "$rev" "$out/$arch-$mode" --placement "${opts[@]}"
  done
  python3 tests/integration/run_cancel.py "$arch" "$rev" "$out/$arch-cancel"
  python3 tests/integration/run_cancel.py "$arch" "$rev" "$out/$arch-cancel-small" --sector-ack
  python3 tests/integration/run_slots.py "$arch" "$rev" "$out/$arch-slots" --fold-ack
  python3 tests/integration/run_slots.py "$arch" "$rev" "$out/$arch-small" --fold-ack --sector-ack
done
```

同一环境下可分别运行 `bash tests/release/matrix.sh "$rev" "$out/default"`、`CPPFLAGS="$wide" bash tests/release/matrix.sh "$rev" "$out/wide"` 和 `CPPFLAGS="$narrow" bash tests/release/matrix.sh "$rev" "$out/narrow"`。完整矩阵为每套测试各建独立源码副本，建议在一次性容器的内存临时目录中逐项运行。开发容器的默认内存和可用空间不足时先调整资源。

如需重跑总集成和文件模型，沿用前面的变量。

```bash
for arch in riscv loongarch; do
  python3 tests/integration/run.py "$arch" "$rev" "$out/$arch-default" --ack --two-writers
  CPPFLAGS="$wide" python3 tests/integration/run.py "$arch" "$rev" "$out/$arch-wide" --ack
  CPPFLAGS="$narrow" python3 tests/integration/run.py "$arch" "$rev" "$out/$arch-narrow-integration" --ack
  CPPFLAGS="$narrow" python3 tests/fs_model/run.py "$arch" "$rev" "$out/model/$arch"
done
python3 tests/fs_model/audit.py --full "$out/model/riscv" "$out/model/loongarch"
```

### 复现实验

等其他 QEMU 和大批量构建结束再运行。确保 `TMPDIR` 在可用的 Linux ext4 分区。机器拓扑不同可以换核心列表，但在两种架构上要固定同一组核心。复测结果会随主机负载变化。下面默认重跑十配置。把 `options=()` 改为 `options=(--focus)`，用新的输出目录开始四配置实验。

```bash
set -eu -o pipefail
unset CPPFLAGS
d=tests/evidence/proj7-ack-queue-1227
rev=$(head -1 "$d/version")
options=()  # 补充实验改成 options=(--focus)，另建输出目录
out=$(mktemp -d)
echo "$out"
mkdir "$out/bench" "$out/disks"
export TMPDIR="$out/disks"
cp "$d/version" "$out/version"
for arch in loongarch riscv; do
  {
    printf 'filesystem %s\n' "$(stat -f -c %T "$TMPDIR")"
    printf 'pin %s source %s\n' "$rev" "$(git rev-parse "$rev:src")"
    printf 'runner %s\n' "$(git rev-parse HEAD)"
    sha256sum tests/baseline_compare/{ack_queue.py,run.py,run_pair.py,pairbench.c,write_phases.py} tests/journal/run.py
    taskset -c 4,6,8,10,12,14 python3 -u tests/baseline_compare/ack_queue.py "$arch" "$rev" "$out/bench/$arch" "${options[@]}"
    echo EXIT:0
  } | tee "$out/$arch.log"
  cp "$out/$arch.log" "$out/bench/$arch/runner.log"
done
python3 tests/baseline_compare/verify_ack_queue.py "$out" "$out/derived" "${options[@]}"
```
