# 文件恢复实验与控制台集成验收

本文记录 `b1697e4` 的测试和当时的服务边界。后续 B 的变更见[用户态根盘读取](proj7-b-read.md)。

内核和用户程序取自 `da0f46b`，合并了 B 的 `08ae8b3` 和 C 的 `c6a5f96`，两者均以 A 的 `664e5dd` 为基础。三核服务验收在普通内核运行。磁盘写入恢复在专用测试内核运行，每个用例从新镜像开始，并在同一镜像上重启检查内容与回执。测试专用调用号 63 仅在恢复构建启用，普通控制台发送使用调用号 37。 [B 的日志实验](proj7-b-journal.md) · [控制台与服务生命周期](proj7-service-lifecycle.md)

## 实测结果

| 检查 | RISC-V | LoongArch |
| --- | --- | --- |
| B 的三个写入故障窗口，每个窗口 20 次 | 60/60，故障后重启检查均通过。 [串口与轮次](../tests/evidence/proj7-integration/riscv-journal.txt) | 60/60，故障后重启检查均通过。 [串口与轮次](../tests/evidence/proj7-integration/loongarch-journal.txt) |
| A 的独立服务、IPC 与文件代理 | 服务和 IPC 通过，代理 3/3。 [串口](../tests/evidence/proj7-integration/riscv-service.txt) | 服务和 IPC 通过，代理 3/3。 [串口](../tests/evidence/proj7-integration/loongarch-service.txt) |
| C 的在途控制台发送故障 | 通过。 [串口](../tests/evidence/proj7-integration/riscv-service.txt) | 通过。 [串口](../tests/evidence/proj7-integration/loongarch-service.txt) |
| 完整 `usertests` | 69/69。 [串口](../tests/evidence/proj7-integration/riscv-usertests.txt) | 69/69。 [串口](../tests/evidence/proj7-integration/loongarch-usertests.txt) |

兼容性回归 22/22，完整入口以 `verify-all: ALL GREEN` 结束。两种架构的普通内核链接控制台入口，未链接日志实验系统调用及独占事务入口。 [完整回归输出](../tests/evidence/proj7-integration/verify-all.txt)

单核磁盘实验在两个架构都复现了三种状态。提交前读到 `head` 与 `pending`，提交后读到 `tail` 与 `written`，拆成两笔事务时读到 `tail` 与 `pending`。

## 复现命令

测试使用 Linux、QEMU 8.2.2、RISC-V GCC 11.1.0 和 LoongArch GCC 14.2.0。在装好两套工具链的仓库根目录执行。完整回归在独立 PID 命名空间运行，因为原有脚本会按进程名清理 QEMU。若开发容器限制 `unshare`，在专用于此项目且无其他 QEMU 测试运行的容器内直接执行 `make verify-all`。

```bash
bash tests/verify_a.sh riscv 3 tests/logs/proj7-integration
bash tests/verify_a.sh loongarch 3 tests/logs/proj7-integration
python3 tests/journal/run.py riscv tests/journal/logs/riscv-integration \
  --service-recovery --rounds 20
python3 tests/journal/run.py loongarch tests/journal/logs/loongarch-integration \
  --service-recovery --rounds 20
python3 tests/service/run_inflight.py tests/service/logs/console-inflight
unshare --user --map-root-user --pid --fork --mount-proc make verify-all
```

每轮分别在事务开始前、事务已提交而 WRITE 回复尚未送达时，以及服务收到 ACK 后尚未回复时终止文件服务。提交前，应用写入返回 `-1`，使用 `dup` 共享的描述符再写 `!` 后内容为 `head!`。其余两组返回 `4`，最终为 `headtail!`。测试校验恢复请求顺序和磁盘记录，禁止向替换服务重新发送 `WRITE(tail)`。20 轮保留 60 份镜像，约占 4.1 GiB。 [测试入口](../tests/journal/recovery.c)

控制台测试在独立源码副本编译故障版本。发送 8 字节后故障，应用收到 `-1`，串口上的前缀只出现一次，替换服务完成下一次写入。两种架构的测试均使用三核来宾。 [控制台故障脚本](../tests/service/run_inflight.py)

## 赛题剩余项

| 范围 | 现有路径和下一次验收 |
| --- | --- |
| B 文件服务 | `SVC_FS` 尚未注册。普通 `open`、挂载和 `exec` 仍走内核。接入真实服务后，验证它实际承担路径解析、三后端读写和跨卷 `exec` 所需的文件读取。复测共享偏移、打开文件被删除及忙卷卸载。 [系统调用](../src/kernel/sysfile.c) · [VFS](../src/kernel/vfs.c) · [文件代理契约](proj7-a.md) |
| B 写恢复 | 测试服务借测试系统调用完成 xv6 日志写入，由测试协调进程替换。将已验收的 `STATUS/ACK` 序列接入正式 `SVC_FS` 后，复跑三个窗口并验证自动监管重启与持久回执回收。 [恢复契约](proj7-b-journal.md) |
| C 驱动 | 普通控制台的发送请求已进入 `svcconsole`。输入、UART 寄存器操作和 virtio 队列在内核。注册 `SVC_BLOCK` 后，要从两种架构的文件服务请求追踪到用户态实际提交并回收 virtio 描述符，再验证旧队列与 DMA 缓冲区在重启时正确收回。 [控制台](../src/kernel/console.c) · [块驱动](../src/kernel/virtio_disk.c) |
| 双架构联合恢复 | 文件和块服务的依赖恢复待实现。两种架构需验证文件服务、块服务分别退出时，独立进程继续运行，未完成请求返回约定结果，重启后能校验已确认落盘的文件。 [团队验收方案](proj7-plan.md) |
| 参赛材料 | 正式功能、性能原始样本、来源说明、关键提示词、人工贡献记录与演示视频须对应同一个冻结提交。仓库继承的北航材料用于基线对照。 [团队交付要求](proj7-plan.md) · [基线材料](../submit/README.md) |

本次使用 Codex Desktop（GPT-6 系列，未提供精确构建号）合并 B 与 C、为恢复脚本增加重复轮次、执行集成回归并整理证据。提示词为“那你把他做完】”。B、C 的实现及实验来源分别记录在模块文档。团队人工实现、修改和复验按实际提交补充。 [A 的 AI 使用记录](proj7-a.md#关键-ai-交互记录) · [B 的 AI 使用记录](proj7-b-journal.md#ai-使用记录) · [C 的 AI 使用记录](proj7-service-lifecycle.md#控制台发送服务)
