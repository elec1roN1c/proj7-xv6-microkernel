# PR #3 修订后的验收

生产源码固定为 `ba0c66c8d359b112720ef3b299ead13982c633c3`。2026-12-07 北京时间 20:53:00 至 21:15:33，从干净导出执行 `make verify-all`，命令和容器均以 0 退出。兼容性矩阵 22/22，双架构块服务用例均通过，RISC-V、LoongArch 的完整三核 `usertests` 各 69/69。[完整输出](verify-all.txt.gz) · [RISC-V usertests](riscv-usertests.txt.gz) · [LoongArch usertests](loongarch-usertests.txt.gz)

| 检查 | 方法与结果 |
| --- | --- |
| 写权限与块号边界 | 把真实服务循环链接到内存中的寄存器、DMA 和 IPC 替身，每种架构配置各运行十个请求。被拒的请求均未访问附件或提交设备队列。合法请求的扇区换算和返回值正确。 |
| 调用方取消 | 同一内存测试将第一位客户端的回复设为已失效，同一服务实例仍处理后续客户端。另在两个架构的 QEMU 中执行仓库原有的 `ipctest`，覆盖真实客户端退出后的 IPC 取消。 |
| 复位延迟与换代 | 临时测试内核推迟报告设备已复位。两架构都先记录保留 DMA，经过慢速等待后恢复读取真实状态，随后替换服务映射设备并重读根盘成功。普通内核另外通过了空闲换代。若硬件一直未确认复位，队列将一直保留，块 I/O 等待设备。 |
| 普通文件读取 | 两架构冷读均由文件服务 PID 6 取得块服务 PID 5 的正确数据。原盘 inode 44 对应的块号在 RISC-V 为 1494，在 LoongArch 为 1666。立即重读均命中缓存。 |

[RISC-V 定向记录](riscv-targeted.txt) · [LoongArch 定向记录](loongarch-targeted.txt) · [复位与块协议复跑命令](../../block_svc/README.md) · [文件读取复跑命令](../proj7-a-read-path/README.md)
