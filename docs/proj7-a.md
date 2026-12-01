# A · 内核与 IPC 接口及验收

## 同步 IPC

应用包含 `kernel/types.h`、`kernel/ipc.h` 和 `user/user.h`。调用者用 `ipc_call(pid, &msg)` 发出一条消息，同步等候回复。服务用 `ipc_recv(&msg)` 接收消息，保留内核填入的 `sender` 和 `token`，设置返回数据，调用 `ipc_reply(&msg)`。三个调用成功均返回 0，错误返回 -1。消息的四个参数槽各为 64 位；将用户指针放到槽内不会使其在另一个地址空间可用。

每个进程最多有一个出站请求。一个服务可以连续接收多个请求，再按自己的顺序回复。内核同时匹配发送者、接收者、请求编号和已投递状态。服务退出会使正在排队或已经投递但未回复的调用返回错误。已经发出的回复可以由原调用者收取。被终止的调用者释放自己的槽位，旧回复无法完成后续调用。等待没有固定超时，互相等待的服务应由协议分层避免循环。IPC 投递编号仅在本次调用内有效，恢复协议需要独立的逻辑请求号。

内核中的 `kipc_call(pid, &msg)` 接收内核缓冲区，只能从可睡眠的进程上下文调用。调用时不得持有对端完成请求所必需的锁。

## 双架构复现

从 README 的开发容器内、仓库根目录运行：

```sh
bash tests/ipc/run.sh riscv
bash tests/ipc/run.sh loongarch
```

两个 QEMU 来宾各使用三个虚拟处理器，运行器要求在该次启动的串口中恰好出现一次 `ipctest: PASS`。测试覆盖连续请求的过期回复、四个调用者逆序收到自己的回复、服务在收到请求后退出、等待中的调用者被终止，以及无效用户缓冲区。原始串口输出在 `tests/ipc/logs/<架构>.log`。新增 IPC 测试独立于北航的 22 项基线回归。

## 独立服务引导和重启

内核镜像内嵌用户程序 `svcprobe` 和监管器 `svcsuper`。每个服务有独立页表、只读代码、可写数据、有保护页的私有栈和 IPC 端点。探针可声明就绪、接收消息、回复和退出。普通 PID 1 从根盘执行 `/init`。服务首次启动和恢复均直接使用内嵌 ELF。

普通应用用 `svc_lookup(SVC_PROBE)` 获取已就绪的当前代 PID，再向它发 `SVC_PROBE_ECHO`。回复保留 nonce，带回调用者 PID 和本代计数。`SVC_PROBE_EXIT` 使探针在回复前退出。内核撤销旧端点，用户态监管器收到退出事件、按故障频率决定重启时间。新代恢复 ELF 数据初值，清空 BSS 和寄存器，更换私有栈，领取新 PID。监管器自身退出时由内核恢复。B、C 注册镜像、设置系统调用权限及把根服务就绪设为启动前提的步骤见[服务生命周期](proj7-service-lifecycle.md)。

```sh
bash tests/service/run.sh riscv
bash tests/service/run.sh loongarch
```

每个架构验证四次在途退出和一次空闲时被 `kill`。每轮同时检查旧 PID 请求失败、另一进程可以响应心跳、新代可用且计数从一重新开始。归档的串口输出见 [RISC-V](../tests/evidence/proj7-a-service/riscv.txt) 和 [LoongArch](../tests/evidence/proj7-a-service/loongarch.txt)。

## 附件、退出通知与文件代理

`ipc_data(&msg, buf, n)` 在接收方地址空间复制请求附件。服务必须已经收到这条消息，沿用原来的 sender、完整 token 和附件长度。范围为 1–1024 字节，每笔请求只允许一次成功复制。复制失败可以在回复前换有效缓冲区重试。等待具体进程退出使用 `svc_waitexit(pid)`，端点已退役时立即返回 0，非正 PID、自身或等待者被终止时返回 -1。

内核用 `kipc_call_buf(pid, &msg, buf, n, IPC_TO_SERVER)` 发送数据，用 `IPC_FROM_SERVER` 收数据。服务可回复 `IPC_OP_ERROR` 表示业务出错，此时调用方的数据保持原值。内核给自己的请求加上 `IPC_TOKEN_KERNEL`，普通调用者提供的 token 会被重写。这个标记证明消息经过内核入口；访问某个具体文件还要校验打开身份和权限。

### B 与 C 之间传一块数据

两个用户进程可以调用 `ipc_xfer(pid, &msg, buffer, length, direction)`。B 向 C 发送写入数据时用 `IPC_TO_SERVER`，从 C 读取时用 `IPC_FROM_SERVER`。C 在 `ipc_recv` 之后通过 `ipc_data` 复制附件，再 `ipc_reply`；参数槽中不传指针。消息与数据缓冲区需互不重叠。两方各自拥有并验证自己的内存；服务在复制数据后、回复前退出时，调用者的读缓冲区仍保留原值。

这种请求的 `IPC_TOKEN_KERNEL` 位是零。C 接入受保护设备时，应根据内核填入的 sender 及登记的当前文件服务身份授权。可运行的双进程样例在 [ipctest.c](../src/user/ipctest.c) 的 `user_transfer` 测试中，从普通用户态逐字节核对 1024 字节往返。该样例使用 RAM；设备队列、DMA 和重置由 C 的驱动提供。

### B 接入文件服务

在 xv6 shell 内运行 `svcfiledemo`，可以看到真实根盘文件的第一条集成路径。应用交替从代理数据描述符及其 `dup` 副本读取，用户态后端打开只读 `/README`，通过 IPC 返回实际字节。应用还独立打开该文件，逐段比较全部内容和 EOF。串口输出客户端 PID、服务 PID 和总字节数。样例代码在 [svcfiledemo.c](../src/user/svcfiledemo.c)。这条路径沿用北航内核 VFS 与块驱动，B 可将后端中的文件读取替换为自己的 VFS。

管理这个文件会话的进程使用 `svc_pair(fds)` 创建一个打开文件描述和一个控制描述符。测试中父进程通过 `fork` 把 `fds[0]` 交给应用，自己持有 `fds[1]`。用 `svc_key(fds[1])` 取得该打开文件身份，经可信管理通道将它与 B 的文件对象、读写权限配对。用 `svc_bind(fds[1], pid)` 绑定服务；替换时旧 PID 须已退出。其他进程可以创建自己的描述符对。文件服务须拒绝未登记的 key，不能凭普通 IPC 自报的 key 授权。对数据描述符调用标准 `read/write/dup/fork/close` 即进入代理。实际路径名解析和打开文件注册由 B 接入。

四种操作共享消息格式，详见 [svcproxy.h](../src/kernel/svcproxy.h)。`args[0]` 是逻辑请求号，高 32 位是打开身份，低 32 位是此描述符的序号。`args[1..3]` 依次是起始偏移、请求长度和有符号结果。服务回复时原样回显前三项及操作号。传输 token 每次更换；恢复查询和确认记录沿用原逻辑请求号。共享描述符上的读写逐笔执行，不同打开描述可以并行。

| 操作 | 服务端契约 |
|---|---|
| READ | 用 `ipc_data` 送回指定长度的附件，在结果槽填实际有效的字节数。代理只复制有效前缀并据此推进偏移。 |
| WRITE | 用 `ipc_data` 取数据。确定结果后回复实际提交字节数，或在能够证明未生效时返回 `SVC_NOT_COMMITTED`。每笔请求最多 1024 字节，并限制在一个 xv6 文件块内，跨边界调用允许短写。 |
| STATUS | 收到过 WRITE 但原回复丢失时，按原请求号、偏移和长度查完成记录。代理据已经确认的字节数更新共享偏移一次。若结果无定论或回显信息不匹配，数据描述符返回 `SVC_RESULT_UNKNOWN`（-3），保留待查记录。下一个持有者须先查清原写入，才能使用该偏移。 |
| ACK | 结果槽带有代理已经结算的决定，确认后才可消费收据。服务应支持重复 ACK，即使上次 ACK 已处理但回复丢失。 |

服务退出或原写入者被终止之后，仍持有该打开描述的进程可以接续查询和确认。一笔可能已经投递的 WRITE 不会被自动重发。内核能证明从未投递时，直接返回失败。关闭最后一个控制描述符会唤醒等待者并取消在途 IPC。若所有描述符被放弃，B 的文件对象生命周期管理还需回收没有持有者的收据。PID 与打开身份只在本次内核启动内有效。

若新一次读写先遇到上笔未决写，状态仍无法核实，也会返回 -3。此时新请求尚未送出。B 的收据键须绑定完整请求号、打开身份、原始偏移和长度；原调用者退出后，后续代理请求的 sender 可能已经更换。

### 双架构故障验收

```sh
bash tests/proxy/run.sh riscv
bash tests/proxy/run.sh loongarch
```

服务接收 5 字节 `head?` 后，在提交 4 字节或尚未提交的两个位置分别退出。前者要求调用返回 4、共享句柄下次从 4 写入；后者要求返回 -1、下次从 0 写入。测试还在 ACK 已收到但未回复时终止服务，在未决写入中终止原调用者，并在活服务持有请求期间关闭最后一个控制描述符。两架构分别保存[来宾串口记录](../tests/evidence/proj7-a-proxy)。

这些用例运行真实进程、IPC、文件描述符和进程退出。测试用幸存进程和管道保存提交决定；真实根盘的数据与收据是否进入同一 xv6 日志事务，需要 B 的文件服务接入后在磁盘镜像上验收。

## 验收记录

2026 年 12 月 2 日使用 WSL2 和项目开发镜像，镜像 ID 为 `sha256:cb8dcc0527b23f13dcd6532539cb8369340dc193bd3a83a24a2d09d26170bcc8`。容器为 Ubuntu 24.04.5，两个 QEMU 均为 8.2.2，RISC-V GCC 为 13.2.0，LoongArch GCC 为 14.2.0。串口文件第一行记录了内存、设备、内核和磁盘参数。

| 检查 | 结果与复现材料 |
|---|---|
| 冻结北航基线 | 团队导入提交 `1eda6a2` 上运行 `make verify-all`，22/22 通过，两个三核来宾各通过全部 69 个 `usertests`。原始运行起止标记及串口见[基线记录](../tests/evidence/proj7-a-frozen-baseline)。 |
| A 的完整回归 | 开发提交 `0db5a5ddc626114fdfc7146374b134563c6eb9aa`。12 月 2 日北京时间 01:10:21 至 01:30:45 运行 `make verify-all`，22/22 通过、两架构完整套件各 69/69，末行为 `verify-all: ALL GREEN`。[总入口输出](../tests/evidence/proj7-a-release/verify-all.txt) · [RISC-V 来宾](../tests/evidence/proj7-a-release/riscv.txt) · [LoongArch 来宾](../tests/evidence/proj7-a-release/loongarch.txt) |
| 应用读取真实根盘文件 | 在开发提交 `0db5a5d` 上，两架构的客户端 PID 13 都通过服务 PID 14 读出 `/README` 全部 2425 字节。交替使用原描述符及其副本，与直接读取逐字节核对到 EOF。[RISC-V 串口](../tests/evidence/proj7-a-supervised/riscv/service.txt) · [LoongArch 串口](../tests/evidence/proj7-a-supervised/loongarch/service.txt) |
| 用户态监管与启动门 | 两个平台均在三核下重启监管器、重启工作服务 5 次，并分别用必需角色配置确认就绪先于 shell。见 [RISC-V](../tests/evidence/proj7-a-supervised/riscv/gate.txt) 和 [LoongArch](../tests/evidence/proj7-a-supervised/loongarch/gate.txt)。 |
| 代理与并发 | 各架构同一 QEMU 内连续运行 20 轮。每轮核对已提交和未提交两类退出、丢 ACK、原写者退出、无结论或错配的回执、控制端关闭，以及两个打开文件可以并行、共享文件偏移逐次结算。见 [RISC-V](../tests/evidence/proj7-a-supervised/riscv/proxy.txt) 和 [LoongArch](../tests/evidence/proj7-a-supervised/loongarch/proxy.txt)。 |
| 判定器负对照 | 在临时源码快照中分别制造“重复推进偏移”和“提交后返回失败”。两次都观察到预定的来宾断言，干净对照通过。[负对照的命令和串口](../tests/evidence/proj7-a-oracle/README.md) |
| LoongArch 三核串口 | 冻结停机状态后修复应答顺序，用独立提交验证连续 20 次抢占测试。[诊断与复现命令](proj7-smp-regression.md) |

### 根镜像空间

首次把四个来宾工具放进镜像时，LoongArch 的 `writebig` 写到块 238 后失败。保持原根分区 2000 个 1 KiB 块，仅对新增的四个来宾 ELF 去除 DWARF 调试信息；宿主的目标文件仍可调试。以下数据来自零启动的新建镜像，按根分区分配位图统计，并与 `mkfs` 报告的已分配块数核对。

| 架构 | 四个来宾 ELF 合计字节，调整前 → 后 | 根分区可用块，调整前 → 后 |
|---|---:|---:|
| RISC-V | 213640 → 62472 | 391 → 538 |
| LoongArch | 229496 → 73664 | 239 → 392 |

复测时两个架构的 `writebig` 均通过。用原失败镜像验证了运行器也能识别来宾的终止失败标记，18 秒返回失败状态并留下[修复前的串口](../tests/evidence/proj7-a-release/loongarch-before-image-fix.txt)。

## 关键 AI 交互记录

2026-12-02，工具为 Codex Desktop，本次会话未提供精确模型构建号。该记录描述 AI 辅助编写并由自动测试检验的实现。团队成员可在人工复查后补充评审意见。

| 用途 | 关键提示词或约束 | 采纳与验证 |
|---|---|---|
| IPC 生命周期 | “Handle exit/PID races, killed waiters, staleness, copy faults, self calls.” | 使用每进程固定出站槽，将退出注销放在文件清理和进程锁之前。核对与 `kkill` 的睡眠竞态，并执行双架构来宾测试。 |
| 入站验证 | “handle bad recv copyout without losing request” | 先验证完整消息缓冲区可写，复制成功后才将排队状态改为已投递。 |
| 并发与取消验收 | “Test ordinary forked server roundtrip, correct multiple clients routing/stale token rejection, death of server during in-flight call, killed caller cleanup and invalid pointers.” | 让服务持有四笔待回复请求再逆序回复；分别构造服务退出和调用者被终止的场景。 |
| 龙芯三核启动诊断 | 保留三核条件，定位仅在多核出现的启动停顿。 | 首次失败时副核异常入口与 TLB 重填入口均为零。将页表遍历配置、异常入口和本地时钟放入每核初始化后，在三核重跑服务和 IPC 测试。 |
| 写恢复与交叉检查 | “distinguish confirmed never delivered from ambiguous delivery”；“lost ACK after write settlement and kill of original writer” | 只有接收方复制成功才记录已投递。用打开描述符保存未决状态，使下个持有者能继续查询；将偏移结算置于可重试的 ACK 之前。通过短写、错长度、坏指针、迟到回复及取消路径验收。 |
| 三核串口回归 | 对照北航原版、服务版的 `usertests preempt`，冻结 QEMU 读取停机状态。 | 发现写者睡在 UART 发送通道，而写忙标记仍为 1。把龙芯外部中断边沿确认提前到唤醒写者前，同一 QEMU 中连续 20 次复测通过。 |
| 监管与启动就绪 | “put recovery decisions in embedded independent user supervisor”；“test gate with probe required” | 普通应用不能批准重启。按角色分别重置镜像状态，挂起应用启动直至必需角色报告就绪，并在两个架构验证启动标记顺序。 |
| 承认未知结果 | “write generic IPC_OP_ERROR after commit must consult STATUS” | 在同一存活服务注入错误 ID、偏移、长度和字节数，读缓冲保持原值。原回执补全后只确认一次，新的写入才开始。 |
