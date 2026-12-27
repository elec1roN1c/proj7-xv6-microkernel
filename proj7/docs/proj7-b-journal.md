# B · xv6 根盘的日志提交实验

从团队提交 `664e5dd` 起步，沿用 [实施方案第三、五节](proj7-plan.md) 的同事务设计。实验在两种 QEMU 架构上验证，两个预先分配文件的内容可以通过一条 xv6 物理日志事务同时生效或同时保持旧值。

## 复现

在仓库根目录用项目开发容器执行。参数是尚未创建的输出目录。实验使用单核来宾，便于固定停机位置。脚本在临时目录构建内核及镜像，每个用例使用独立的磁盘副本。

```sh
python3 tests/journal/run.py riscv tests/journal/logs/riscv
python3 tests/journal/run.py loongarch tests/journal/logs/loongarch
```

普通内核先用 shell 创建 `/b-data` 和 `/b-receipt`，写入 `head` 和 `pending`。测试内核在根盘初始化后用原有 `begin_op`、`writei`、`end_op` 改写它们的已分配块。测试只替换 `proc.o`、`log.o`，并链接 [实验入口](../tests/journal/probe.c)。普通内核随后启动并通过 `cat` 读回内容。

| 停机点 | RISC-V 与 LoongArch 实测 | 回放块数 |
| --- | --- | --- |
| 日志数据块已写入，提交头尚未写入 | `head` 和 `pending` | 0 |
| 提交头已经写入，尚未安装到原位置 | `tail` 和 `written` | 3 |
| 拆成两笔事务，数据已提交，记录尚未提交 | `tail` 和 `pending` | 0 |

提交前用例检查日志数据块里已经出现新内容，磁盘上的提交头仍为空。提交后用例检查日志头同时指向两份新内容，各自的原位置仍保存旧内容。普通内核回放后，两份内容都变为新值，日志头清空。最初将数据和记录分开提交时，提交前用例实际读到 `tail` 和 `pending`，检查按预期失败。

本次环境为 QEMU 8.2.2、Python 3.11.15、RISC-V GCC 11.1.0 和 LoongArch GCC 14.2.0。QEMU 使用 `cache=directsync`。来宾到达停机点后，宿主终止 QEMU 进程，再用同一镜像启动。日志记录删除了本机目录前缀。 [RISC-V 串口](../tests/evidence/proj7-b-journal/riscv.txt) · [LoongArch 串口](../tests/evidence/proj7-b-journal/loongarch.txt)

## 接入文件服务

### 代理与真实磁盘的恢复验证

```sh
python3 tests/journal/run.py riscv tests/journal/logs/riscv-recovery --service-recovery
python3 tests/journal/run.py loongarch tests/journal/logs/loongarch-recovery --service-recovery
```

实验用三核 QEMU。在独立的测试内核中，普通应用经 A 的文件代理发起 `write("head")` 和 `write("tail")`。用户态测试服务调用实验专用系统调用，把一次写入和对应的二进制记录放进一笔独占的 xv6 日志事务。事务结束并完成磁盘提交后，系统调用才返回。应用等待期间，测试协调进程回收旧服务、启动替换进程并重新绑定代理。替换进程打开根盘记录文件，核对请求号、偏移、请求长度和结果。

| 服务退出位置 | `write("tail")` 的结果 | 替换进程收到的请求 | 从 `dup` 后的描述符写入 `!` 后 |
| --- | --- | --- | --- |
| 写入事务开始前 | `-1` | `STATUS(tail)`、`ACK(tail)`、`WRITE(!)`、`ACK(!)` | `head!` |
| 事务已提交，尚未回复 WRITE | `4` | `STATUS(tail)`、`ACK(tail)`、`WRITE(!)`、`ACK(!)` | `headtail!` |
| 已收到尾部写入的 ACK，尚未回复 ACK | `4` | `ACK(tail)`、`WRITE(!)`、`ACK(!)` | `headtail!` |

六个来宾用例都通过。每个用例用独立磁盘副本，重启后再核对文件内容和两个记录槽。写入前退出时，第一槽仍是 `head` 的记录。其余两个用例第一槽为 `tail` 的记录。第二槽保存后续 `!` 的记录。替换进程拒绝重新送达的 `WRITE(tail)`，并要求旧 ACK 在下一笔写之前处理。 [RISC-V](../tests/evidence/proj7-b-service-recovery/riscv.txt) · [LoongArch](../tests/evidence/proj7-b-service-recovery/loongarch.txt)

在 `b-filesystem-read` 的后续验证中，运行器用实验内核执行三个服务退出窗口，再用普通内核启动同一块磁盘。重启后的 `journalrecover check` 通过普通文件接口和 `svcfs` 读取文件与两个持久收据槽。事务开始前退出时读到 `head!`，其余两个窗口读到 `headtail!`。双架构六例通过。串口记录附有每次启动使用的内核和磁盘路径。构建记录显示普通内核使用 `syscall.o` 和 `log.o`，独立测试入口随实验内核单独链接。 [RISC-V](../tests/evidence/proj7-b-recovery-verification/riscv.txt) · [LoongArch](../tests/evidence/proj7-b-recovery-verification/loongarch.txt)

实验的用户态服务及磁盘镜像单独构建。读写、事务和块设备仍由基线内核实现，服务的更换由测试协调进程控制。未提交判定依赖实验已知的单请求顺序和上一条记录。通用缺失记录判定、ACK 记录回收、在用户态执行日志以及由监管器自动重启正式文件服务，属于下一步的服务实现。

### 正式服务剩余接口

两个实验都使用 xv6 根盘上的已分配块。正式完成记录要由文件服务管理并禁止普通应用修改。

1. `SVC_FS` 从 `SVC_BLOCK` 取块并恢复日志，完成根挂载后再调用 `svc_ready()`。上层用 A 已定义的 1024 字节 `ipc_xfer` 传一块数据。C 的真实读写和旧队列回收仍待对接。 [生命周期](proj7-service-lifecycle.md) · [块间传输和文件代理](proj7-a.md)
2. 文件服务持有请求的完成记录，绑定逻辑请求号、打开身份、原始偏移和长度。第一版只允许一笔受保护写入在途。文件修改和对应记录在同一个日志提交头覆盖的块集合里，对应用报告成功以该事务提交为准。存在其他挂起操作时，单个调用的 `end_op()` 返回不足以确定已经提交。 [日志实现](../src/kernel/log.c)
3. 新代服务完成回放后处理 `STATUS` 和可重试的 `ACK`。有对应的持久记录时返回已提交字节数，代理负责结算共享偏移。记录缺失只有在能排除写已提交及收据提前消费的情况下才能判定未提交，歧义继续按 A 的未知结果处理。然后用原方案的 `head/tail/!` 验证文件服务退出前后的返回值、数据和偏移。 [代理契约](../src/kernel/svcproxy.h) · [验收方案](proj7-plan.md)

## AI 使用记录

使用 Codex Desktop（GPT-6，本会话未提供精确构建号）辅助生成实验入口、运行器和说明。队友提供的 A 到 B 接口及同事务方案记录在 `664e5dd` 的 [实施方案](proj7-plan.md) 和 [A 验收文档](proj7-a.md)。本次代码和文档采用 AI 生成并经历编译和来宾验证。团队人工修改和复跑记录待实际发生后补充。

用户指令是“你看看可以接着做B，然后有什么成果和设计你直接同步在github就成”。实验约束为“文件数据和完成记录能否在同一个 xv6 日志事务里一起恢复”。实现复用了原有文件写入、日志和磁盘驱动，双架构实验中另外拆分事务，用混合值检验结果判定。

后续提示词为“那你把他做完】”。本次以团队规划中的三个退出窗口为输入，增加隔离的代理恢复实验。Codex 生成测试程序、测试内核入口和说明，代码审查指出需校验请求顺序、为每个窗口使用独立镜像并保留目标回执。采纳后用三核 QEMU 在两种架构复验。人工实现与人工验收记录待实际发生后补充。

根据继续完成 B 的请求，Codex 修改运行器以使用普通内核重启，运行双架构测试并整理串口和构建记录。
