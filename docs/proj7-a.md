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

## 关键 AI 交互记录

2026-12-02，工具为 Codex Desktop，本次会话未提供精确模型构建号。该记录描述 AI 辅助编写并由自动测试检验的实现。团队成员可在人工复查后补充评审意见。

| 用途 | 关键提示词或约束 | 采纳与验证 |
|---|---|---|
| IPC 生命周期 | “Handle exit/PID races, killed waiters, staleness, copy faults, self calls.” | 使用每进程固定出站槽，将退出注销放在文件清理和进程锁之前。核对与 `kkill` 的睡眠竞态，并执行双架构来宾测试。 |
| 入站验证 | “handle bad recv copyout without losing request” | 先验证完整消息缓冲区可写，复制成功后才将排队状态改为已投递。 |
| 并发与取消验收 | “Test ordinary forked server roundtrip, correct multiple clients routing/stale token rejection, death of server during in-flight call, killed caller cleanup and invalid pointers.” | 让服务持有四笔待回复请求再逆序回复；分别构造服务退出和调用者被终止的场景。 |
