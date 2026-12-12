# #9 合并后的双架构三后端验收

目标为 `725e624ddf39ccf2c1bcabb9aac2f894f7daba27`。PR 头 `136bbd6` 与合并提交的 `src` 树同为 `8af7b7a15798416e0466c81734c0b665301619b5`。合并前双架构 ext2 和服务测试通过。在 RISC-V 真实 CSV 的 ext2 冷启动 EOF 行分别注入文件请求、读、写和异设备 I/O，检查器逐项拒绝。[负例输出](negative.txt)

合并后用三核 QEMU 运行 24 次启动，普通内核和观测内核的应用返回值一致。两份 42 行 CSV 逐列相同。每个后端都依次得到有效文件描述符、首写 8、关闭 0、重开读回 `seedDATA`、EOF 0、覆写 4、冷启动读回 `NEXTDATA` 和 EOF 0。[RISC-V](riscv.csv) · [LoongArch](loongarch.csv) · [复跑入口](../../backend_route/README.md) · [串口和回归日志](route-and-recovery.tar.gz)

下表每格为文件服务收到的操作和目标设备成功完成的读/写次数。横线表示没有收到文件请求。冷读只计 read 阶段，排除重新挂载和打开文件。

| 后端 | 创建 | 首写 | 热读 | 四字节覆写 | 冷读 |
| --- | --- | --- | --- | --- | --- |
| xv6 | — 0/8 | — 2/8 | READ 1/0 | WRITE+ACK 0/12 | READ 2/0 |
| ext2 | — 2/5 | — 2/6 | 操作 2 0/0 | — 0/2 | 操作 2 1/0 |
| FAT32 | — 3/4 | — 0/2 | — 0/0 | — 0/2 | — 1/0 |

ext2 冷启动时，打开文件的两次读由应用上下文发起。读数据时 PID 9 请求文件服务 PID 6，后者向块服务 PID 5 请求设备 2 的块 164，读回 8 字节。热读有文件请求，缓存命中无需块读。所有关闭与 EOF 阶段均无额外文件请求或块 I/O。

## 内核仍承担的操作

- [sysfile.c](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/725e624/src/kernel/sysfile.c) 负责路径查找、创建、打开和关闭。挂载、目录和文件描述符管理仍由内核承担。
- [file.c](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/725e624/src/kernel/file.c) 仍管理锁与偏移。ext2 文件读的逻辑块映射在内核，文件服务取数据或填零。FAT32 读及两个挂载后端的写均走内核 VFS。
- xv6 空文件首写、分配新块和跨块写仍在内核。符合条件的已有块覆写经过文件服务，[fswrite.c](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/725e624/src/kernel/fswrite.c) 在内核执行写入、日志提交和收据处理。服务收到了请求并不能证明全部文件系统逻辑已迁出。

## 恢复回归

[联合验收命令](../../file_block_handoff/README.md) 的目标改为 `725e624`。每架构各跑一次无故障对照及日志数据、提交日志头、收据写回三个换代窗口。8/8 均通过，别名读到 `DATA` 与 EOF，冷启动核对 `NEXTDATA` 和已确认收据。[RISC-V](joint-riscv.txt) · [LoongArch](joint-loongarch.txt)

`python3 tests/block_svc/run_inflight.py /tmp/normal --arch both` 两端通过。换用新目录并加 `--control`，两端都按预期检出第 2 个窗口的漏写。

## 合并后全量回归

在 `725e624` 的干净导出中执行 `make verify-all`，22/22 套件通过。两个架构的块服务探测和换代均通过，完整 usertests 各 69/69，已逐项对照测试名称、顺序和 OK。另核对了 226 份源文件、测试和构建文件与 Git 对象一致。[汇总](full-regression.txt) · [原始输出和四份串口](full-regression.tar.gz)

在主线发布测试工具后，又从 `7d77631` 干净检出，分别用默认架构和 `--arch loongarch` 复验。两个输出目录均通过 ext2 检查器，CSV 与合并提交对应结果逐字节相同。本轮由 A 使用 OpenAI Codex（GPT-6）扩展测试架构选项、核验串口并整理结果。
