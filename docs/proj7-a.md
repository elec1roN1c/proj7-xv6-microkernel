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

内核镜像内嵌一个用户程序 `svcprobe`。启动时给它独立页表、只读代码、有保护页的私有栈和 IPC 端点。它没有打开文件或工作目录，只能接收消息、回复、退出。常规 PID 1 继续从根盘执行 `/init`。服务的首次启动和恢复均可在没有文件系统帮助的情况下执行。

普通应用用 `svc_lookup(SVC_PROBE)` 获取当前代 PID，再向它发 `SVC_PROBE_ECHO`。回复保留 nonce，带回调用者 PID 和本代计数。向它发送 `SVC_PROBE_EXIT` 时，该服务在回复前退出；内核撤销旧端点、清空寄存器和替换私有栈，再发布新 PID。目前这个角色提供装载和故障测试样例。文件与块服务由 B、C 接入。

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

监督者使用 `svc_pair(fds)` 创建一个打开文件描述和一个控制描述符。向应用交付 `fds[0]`，自己持有 `fds[1]`。用 `svc_key(fds[1])` 取得该打开文件身份，经可信管理通道将它与 B 的文件对象、读写权限配对。用 `svc_bind(fds[1], pid)` 绑定服务；替换时旧 PID 须已退出。其他进程可以创建自己的描述符对。文件服务须拒绝未登记的 key，不能凭普通 IPC 自报的 key 授权。对数据描述符调用标准 `read/write/dup/fork/close` 即进入代理。实际路径名解析和打开文件注册由 B 接入。

四种操作共享消息格式，详见 [svcproxy.h](../src/kernel/svcproxy.h)。`args[0]` 是逻辑请求号，高 32 位是打开身份，低 32 位是此描述符的序号。`args[1..3]` 依次是起始偏移、请求长度和有符号结果。服务回复时原样回显前三项及操作号。传输 token 每次更换；恢复查询和确认记录沿用原逻辑请求号。共享描述符上的读写逐笔执行，不同打开描述可以并行。

| 操作 | 服务端契约 |
|---|---|
| READ | 用 `ipc_data` 送回指定长度的附件，在结果槽填实际有效的字节数。代理只复制有效前缀并据此推进偏移。 |
| WRITE | 用 `ipc_data` 取数据。确定结果后回复实际提交字节数，或在能够证明未生效时返回 `SVC_NOT_COMMITTED`。每笔请求最多 1024 字节，并限制在一个 xv6 文件块内，跨边界调用允许短写。 |
| STATUS | 收到过 WRITE 但原回复丢失时，按原请求号、偏移和长度查完成记录，给出确切结果。代理据已经确认的字节数更新共享偏移一次。未知结果保持待查，阻止后续请求复用有争议的偏移。 |
| ACK | 结果槽带有代理已经结算的决定，确认后才可消费收据。服务应支持重复 ACK，即使上次 ACK 已处理但回复丢失。 |

服务退出或原写入者被终止之后，仍持有该打开描述的进程可以接续查询和确认。一笔可能已经投递的 WRITE 不会被自动重发。内核能证明从未投递时，直接返回失败。关闭最后一个控制描述符会唤醒等待者并取消在途 IPC。若所有描述符被放弃，B 的文件对象生命周期管理还需回收没有持有者的收据。PID 与打开身份只在本次内核启动内有效。

### 双架构故障验收

```sh
bash tests/proxy/run.sh riscv
bash tests/proxy/run.sh loongarch
```

服务接收 5 字节 `head?` 后，在提交 4 字节或尚未提交的两个位置分别退出。前者要求调用返回 4、共享句柄下次从 4 写入；后者要求返回 -1、下次从 0 写入。测试还在 ACK 已收到但未回复时终止服务，在未决写入中终止原调用者，并在活服务持有请求期间关闭最后一个控制描述符。两架构分别保存[来宾串口记录](../tests/evidence/proj7-a-proxy)。

这些用例运行真实进程、IPC、文件描述符和进程退出。测试用幸存进程和管道保存提交决定；真实根盘的数据与收据是否进入同一 xv6 日志事务，需要 B 的文件服务接入后在磁盘镜像上验收。

## 关键 AI 交互记录

2026-12-02，工具为 Codex Desktop，本次会话未提供精确模型构建号。该记录描述 AI 辅助编写并由自动测试检验的实现。团队成员可在人工复查后补充评审意见。

| 用途 | 关键提示词或约束 | 采纳与验证 |
|---|---|---|
| IPC 生命周期 | “Handle exit/PID races, killed waiters, staleness, copy faults, self calls.” | 使用每进程固定出站槽，将退出注销放在文件清理和进程锁之前。核对与 `kkill` 的睡眠竞态，并执行双架构来宾测试。 |
| 入站验证 | “handle bad recv copyout without losing request” | 先验证完整消息缓冲区可写，复制成功后才将排队状态改为已投递。 |
| 并发与取消验收 | “Test ordinary forked server roundtrip, correct multiple clients routing/stale token rejection, death of server during in-flight call, killed caller cleanup and invalid pointers.” | 让服务持有四笔待回复请求再逆序回复；分别构造服务退出和调用者被终止的场景。 |
| 龙芯三核启动诊断 | 保留三核条件，定位仅在多核出现的启动停顿。 | 首次失败时副核异常入口与 TLB 重填入口均为零。将页表遍历配置、异常入口和本地时钟放入每核初始化后，在三核重跑服务和 IPC 测试。 |
| 写恢复与交叉检查 | “distinguish confirmed never delivered from ambiguous delivery”；“lost ACK after write settlement and kill of original writer” | 只有接收方复制成功才记录已投递。用打开描述符保存未决状态，使下个持有者能继续查询；将偏移结算置于可重试的 ACK 之前。通过短写、错长度、坏指针、迟到回复及取消路径验收。 |
