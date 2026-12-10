# PR #6 原写者退出与共享偏移复验

复验 B 的 `fa53fc14ac4cc465a9f42ab4ea92e1ad271813ba`，对照 A 的修补 `f77ba73dbbcbc8e8bb3e3ae4b8080a47becdb649`。两次实验分别从相应提交导出生产源码。运行环境为项目开发容器中的三核 QEMU。故障窗口和调度探针只加入测试构建，冷启动使用普通内核。[逐项判定](targeted.txt) · [串口及检查点](serial.tar.gz)

| 场景 | B 候选 | A 修补 |
| --- | --- | --- |
| 每架构在 WRITE 前、提交后回复前、ACK 回复前丢失服务，核对切断时的盘面及同盘重启 | 双架构 6/6 | 双架构 6/6 |
| 每架构双客户端普通读及三个在途故障点 | 8/8 | 8/8 |
| 原写者退出后，首次 STATUS 未知，再由别名接手，最后写另一文件 | 两架构通过 | 两架构通过 |
| 原写者退出时，已准入的服务晚于第一次读取 written 才完成，别名立即 read | 两架构均读出 1 字节 L，预期 EOF | 两架构均返回 0，冷启动内容正确 |
| RISC-V 三后端创建、首写、关闭、重开、读回、覆写及冷启动 | 42 行 | 42 行，各列与 B 候选相同 |

### 原请求、别名和另一文件

首次 STATUS 读取时，测试探针使内存中的收据副本无效。另一文件的尝试返回未知（-3）。暂停 QEMU 后直接解析磁盘，原文件为 `headtail`，另一文件为 `BASE`，原始收据 ID 为 4294967297，状态 1，偏移 4，完成 4 字节。随后别名通过 STATUS、ACK 确认原请求，在偏移 8 写入 `!`，盘上状态 2，ID 为 4294967298。另一文件再用独立 ID 8589934593 写入首字节，盘面为 `headtail!` 和 `?ASE`。普通内核同盘重启后逐字节核对并确认 EOF。B 的两种宿主收据测试也分别通过。

### 需要修正的共享偏移

原写者在 IPC 返回前被终止。服务已验证请求，但尚未登记 active。第一次读取 written 得到 0，随后服务实际提交 4 字节。原实现等到服务结束才放开文件，却用了较早的值结算共享偏移。磁盘上已经是 `headLATE`，别名此时从偏移 4 又读到 `L`。两种架构都有普通内核重启后的内容对照。此测试固定了调度顺序，未测自然发生频率。

修补把一次性结算移到最后一次等待 active 结束并清除 caller 之后，在同一把锁内读取最终 written。修补只变动 `src/kernel/fswrite.c`。在修补上，普通应用的别名读取立即返回 EOF。[修补提交](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/f77ba73dbbcbc8e8bb3e3ae4b8080a47becdb649)

### 三后端服务路径

两版各生成 42 行，应用返回值、文件服务收到的操作及目标盘块 I/O 全部一致。xv6 已有块覆写收到 WRITE、ACK，并有 12 次由文件服务发起的块写完成。xv6 创建和空文件首写，以及 ext2、FAT32 的这批文件操作仍未观察到文件服务请求。各后端的创建、写入、关闭、重开及冷读应用校验通过。[B 候选表](head-routes.csv) · [修补表](fix-routes.csv)

### 复跑

在开发容器中使用包含这份验收代码的 Git 检出，先 fetch 两个候选提交。每个输出目录须为新目录。脚本对原候选的晚完成用例返回 2，并打印实际读到的字节。修补版返回 0。

```sh
for arch in riscv loongarch; do
  python3 tests/write_handoff/run.py "$arch" fa53fc14 "/tmp/head-owner-$arch"
  python3 tests/write_handoff/run.py "$arch" f77ba73d "/tmp/fix-owner-$arch"
done
```

原有三个写窗口用 A 验收工具 `779a43f` 的临时检出，加 B 提供的 `tests/evidence/proj7-b-formal-write/a-extra-windows.patch`，运行 `tests/service/run_fs_write.py` 的 `--candidate`、`--extra-windows` 模式。B 仓库的 `tests/service/audit_root_write.py` 分别检查 before、observed、ack 三个目录，对应参数 before、commit、ack。双客户端用 `tests/service/run_pairread.py`，三后端用 `tests/backend_route/run.py`。

### 完整回归及复现环境

在独立容器中分别导出原候选和修补提交，运行项目根目录的 `make verify-all`。两版均通过 22/22 套件，RISC-V 与 LoongArch 各通过块探测、块服务换代及完整的 69/69 项 usertests。逐一比对了 usertests 名称、顺序和 OK，对应各提交的 219 个生产、测试与构建输入也与 Git 对象一致。宿主收据分类及跨调用者恢复在两版分别通过。两组运行时间重叠，时间戳仅用于定位日志。[判定、时间与镜像 ID](full-regressions.txt) · [两版完整总日志、四份块服务串口和四份 usertests 串口](full-regressions.tar.gz)

本轮 A 使用 OpenAI Codex（GPT-6）执行队员指令“可以，把A的工作全部做完”，编写临时故障探针、归档实测并提出共享偏移修补。判定依据包括普通应用的 read 返回值、冷启动盘面、文件服务收据和运行器结果。队友可按以上命令独立复跑，生产变更由 PR #7 进入代码审阅。
