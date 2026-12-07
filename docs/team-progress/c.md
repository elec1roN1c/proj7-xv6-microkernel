# C · 驱动与验证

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
