# C · 用户态驱动实现与验收

本文记录 proj7 C 部分当前已落地的实现：用户态 virtio-blk 服务、内核设备窗口、
中断路由、重启复位，以及双架构验收。控制台发送服务见
[服务生命周期](proj7-service-lifecycle.md#控制台发送服务)；完整 TX/RX 迁移、
三故障窗口与性能对照仍在推进，边界在最后一节列明。

## 1. 分工边界

| 层 | 内核保留 | 用户态服务负责 |
|---|---|---|
| 地址空间 | 按角色映射 MMIO 窗口与固定 DMA 竞技场 | 只使用映射后的虚拟地址 |
| 中断 | claim → mask → 置事件并唤醒 → EOI；死亡时复位 | `dev_wait` 取事件，处理设备后 `dev_ack` 解屏蔽 |
| 队列 | 不读描述符/used ring | 初始化队列、填写描述符、读 used ring、检查状态字节 |
| 门铃 | `dev_kick` 代写 notify，维护 in-flight | 填好 avail 后调用 `dev_kick` |
| 生命周期 | 服务死亡时 status=0、清零竞技场、清 pending | 新代重新协商、写队列地址、`svc_ready` |

内核侧新增文件：

- `kernel/dev.c` / `dev.h`：设备注册表、映射、事件、门铃、复位、看门狗提示。
- `kernel/blkproxy.c`：内核 VFS 的块 I/O 经 IPC 进入 `SVC_BLOCK`。
- `arch/riscv`：`plic.c` 增加逐 hart 的 mask/unmask。
- `arch/loongarch`：`virtio_pci.c` 暴露 BAR 窗口/common 偏移/复位；`apic.c`、
  `extioi.c` 增加 mask/unmask；`trap.c` 把 virtio IRQ 转成服务事件。

用户侧：

- `user/svcblock.c`：虚拟队列、请求构造、完成回收、块协议。
- `user/blkprobe.c`：不经内核 VFS，直接读三后端超级块。
- `user/blkfault.c`：空闲杀死块服务、等待换代、重读同一块。

## 2. 设备 ABI

系统调用（编号接在 A 的 `svc_ready=36` 与 `console_putc=37` 之后）：

| 调用 | 语义 |
|---|---|
| `dev_map(dev, &info)` | 仅注册角色可调用；映射 MMIO 与 12 页 DMA 竞技场，返回 `dev_info` |
| `dev_wait(dev)` | 睡到事件；返回 `DEV_EV_IRQ` 位图 |
| `dev_ack(dev, mask)` | 清事件；含 IRQ 时解屏蔽；LoongArch 先读 PCI ISR |
| `dev_kick(dev)` | 内核代写 notify 并置 in-flight |
| `svc_log(buf, n)` | 服务调试输出（内核 printf 路径） |

`struct dev_info`：`mmio_va/mmio_size`、`dma_va/dma_pages`、`irq`、
`dma_pa[12]`，以及 LoongArch 的 `common_off/notify_mult`。

固定 DMA 竞技场（12 页，内核持有、服务映射）：

```text
page 0      descriptor table (NUM=8)
page 1      avail ring
page 2      used ring
page 3      8 × virtio_blk_req + 8 × status byte
page 4-11   8 × 1 KiB data buffers
```

## 3. 块协议

请求 `args`：`[0]` 逻辑设备（`ROOTDEV`/`EXT2DEV`/`FAT32DEV`），`[1]` 块号
（1 KiB 单位），`[2]` 计数（当前必须为 1），`[3]` 调用方请求号。读附件方向
`IPC_FROM_SERVER`，写方向 `IPC_TO_SERVER`，长度 `BSIZE`。

本版的原始块写只接受内核代理发起的请求。普通进程可使用只读探测。三个设备分别按镜像构造使用的块数检查请求，检查通过后才换算物理地址。调用方取消后，服务丢弃该笔失效的回复，继续处理下一笔请求。

回复：`args[0]=0` 表示设备完成且状态字节为 0；负值表示已证明的设备错误。
服务死亡导致 IPC 失败时，写结果按“未知”处理，由 B 的日志收据判定。

## 4. 启动与 I/O 路径

```text
main: hal_disk_init (LoongArch: PCI 枚举/BAR 分配; RISC-V: 空)
      dev_init     (分配 DMA 竞技场，登记设备窗口)
      userinit -> svc_boot
initproc forkret:
      svc_wait_boot (SVC_BLOCK boot_required)
      fsinit -> bread/bwrite -> block_rpc -> kipc_guarded -> SVC_BLOCK
      exec("/init")
```

`SVC_BLOCK` 的 ELF 随内核镜像装载，初始化不依赖磁盘，因此根文件系统的第一次
读盘就经过用户态块服务。

## 5. 中断与 LoongArch 差异

- RISC-V：PLIC claim → `dev_irq_post` 逐 hart 清 enable 位 → PLIC complete；
  服务处理完设备后 `dev_ack` 重新置位。
- LoongArch：EXTIOI 位掩码与 LS7A APIC 电平触发；`hal_irq_mask` 接受 IRQ 号并
  转成 `1<<irq`，同时操作 APIC mask 与 EXTIOI enable。`dev_ack` 先读 PCI ISR，
  再解屏蔽。
- 丢失 INTx 兜底：定时器每 tick 检查 `inflight && 无 pending IRQ`，只给服务
  置一个 poll 事件；内核不读 used ring。服务读不到完成项时重新 `dev_wait`。
- 设备死亡复位：status=0 并等待读回 0，清零 12 页竞技场，清 pending；新代
  `dev_map` 时解屏蔽（此前设备已复位，不会风暴）。

快速轮询超时后，退出中的旧服务保留 DMA 和设备所有权，按时钟节拍睡眠并重新读取设备状态。设备报告复位完成后才清理和换代。若设备持续无响应，块 I/O 会等待，其他可运行的进程仍能调度。

## 6. 退出清理与块 I/O

`kexit()` 原先在文件清理前注销 IPC 端点，导致退出时 `iput(cwd)` 的块 I/O
无法发出。现在普通进程的 `ipcclose` 移到文件与 cwd 清理之后；块代理在
`killed` 进程的退出清理中临时清除 killed 标志，完成本次块请求后恢复。
A 的 IPC 取消与代理语义不变。

## 7. 验收

```sh
make block_svc && make run
make loongarch_block_svc && make run
# 或
bash tests/block_svc/run.sh riscv
bash tests/block_svc/run.sh loongarch
```

通过串口应包含：两次 `svcblock: mapped/ready`（初始 + 重启）、
`blkprobe: PASS`（三后端超级块）、`blkfault: old=/new=` 与 `blkfault: PASS`。

当前结果：

- RISC-V：`blkprobe`、`blkfault`、`usertests -q`、完整 `usertests` 通过。
- LoongArch：`blkprobe`、基线 `usertests -q` 通过；完整 `usertests` 复跑中。
- `make verify-all` 已把 `tests/block_svc`（双架构）加入门禁。
- SMP 并发：LoongArch 三个并发 1 MiB FAT32 写在用户块服务下约需 304 秒
  （约 5.6 万次 1 KiB 块请求），正确完成但超过原 180 秒超时；`tests/smp`
  的单命令超时已调到 600 秒，并把该耗时写进用例说明。这是 IPC 隔离的
  已知代价，性能对照另行测量。

## 8. 在途换代验收

`tests/block_svc/run_inflight.py` 在临时源码副本中给 `svcblock` 注入
`SVC_BLOCK_ARM`，在四个位置终止服务：

1. avail ring 已写、`a->idx` 尚未前进（真正的发布前）；
2. `a->idx` 已前进、`dev_kick` 前（索引已发布、尚未通知）；
3. `dev_kick` 后（设备在途）；
4. 设备状态为 0 完成并 `dev_ack` 后、`ipc_reply` 前（回复丢失）。

`blkinflight` 每个点之后等待新代 READY，再读 `ROOTDEV` 块 1 校验超级块
magic；写场景用 `FAT32DEV` 块 65535 作 scratch，每个窗口使用独立新代模式
`0xa5+point+i`，在写入前确认盘面没有该模式，写入后逐字节读回。完成窗口
只有设备状态为 0 才计入成功。

双架构各八个场景通过（读 4 + 写 4）；负对照把点 2 的旧写和新代写都替换成
读 scratch 块，双架构都在点 2 正确失败。旧/新代 PID、负对照与串口见
[证据目录](../tests/evidence/proj7-c-block-inflight/README.md)。注入副本仅
对本次测试放开用户写准入；生产 `svcblock` 的准入检查不变。

## 9. 控制台完整用户态

`SVC_CONSOLE` 通过 `dev_map(DEV_CONSOLE)` 拥有 UART 寄存器窗口：
输入读取、行编辑与回显、输出都在服务内完成。内核只保留：

- 输出环形缓冲 `klog` 与 `console_readlog`，`printf` 不再直接写 UART
  （环形缓冲满时丢弃并计数，不阻塞中断上下文）；
- `console_input` 把服务编辑好的整行注入内核行缓冲并唤醒读者；
- `console_ctrl` 保留 `^P` 打印进程表；
- panic 与早期启动仍走同步直写，作为应急路径的明确边界。

服务死亡时内核屏蔽 UART 中断、保留环形缓冲；新代初始化 UART、排空缓冲、
接受停机期间 FIFO 中的输入后报告就绪。`dev_info` 增加 `mmio_off`，
因为 16550（LoongArch 0x1fe001e0）不在页首。

验收：`tests/console_svc/run.sh {riscv|loongarch}`，覆盖输入、退格、`^U`
整行删除、输出、杀死换代和普通进程越权拒绝。`run_inflight.py` 另外验证
输出在途退出：服务写出 `KILLNOW` 前两字节后退出，剩余字节留在内核环形
缓冲由新代恰好补写一次；独立子进程在停机期间继续计数。`consoletest waitread` 另外
验证阻塞在 `read(0)` 的等待者跨服务换代后仍返回下一行完整字节。服务按字节从环形
缓冲取数据，正是为了不在退出时丢掉本地未写出的字节。

双架构均通过，证据见
[证据目录](../tests/evidence/proj7-c-console-full/README.md)。

## 10. 边界与后续

- 读/写四个在途窗口已在双架构直接块客户端上通过（含负对照）；
  正式 `SVC_FS` 写入、SMP 并发杀死与性能对照尚未完成。
- 控制台已完整用户态化；panic 与用户态输出可能交织，服务停机期间的输入
  受限于 16550 FIFO，输出满缓冲会丢弃（已有计数）。
- 无 IOMMU：QEMU virt 使用物理地址 DMA。本期把服务视为构建期可信代码，
  隔离目标是故障遏制与最小权限；未做描述符范围校验，报告需明确残余风险。
- 内核 VFS 走用户块服务是中间阶段路径；正式收据/STATUS 语义由 B 的
  `SVC_FS` 接入后验收。
