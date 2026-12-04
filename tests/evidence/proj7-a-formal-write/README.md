# 普通文件写入与正式文件服务的验收

12 月 4 日，A 在放行旧服务前从停点磁盘副本启动普通内核。两个架构都抓到了提前报成功的测试服务，盘上仅能恢复四字节 `head`。B 的 `1314167` 在两架构仍未送达目标 WRITE。[复跑命令、串口与两份停点磁盘](premature-reply/README.md)

应用等待根盘读取期间，RISC-V 和 LoongArch 上的独立用户态探针均完成两次新挑战，随后原读取从替换服务得到回复。故意漏掉第二次应答时，两架构都在放行前超时。[两种架构的串口、反例和单项复跑命令](read-isolation/README.md)

12 月 3 日，A 与主线的本地试合并通过双架构完整回归，十份故障窗口磁盘也已归档。队友可以直接核对测试输出、原盘字节和收据。[试合并回归与原始日志](integration-replay/README.md) · [压缩磁盘与校验清单](snapshots/README.md)

从普通应用创建 `/a-write` 并写入 `head`。重新打开并读取四个字节后，通过原描述符写 `tail`，通过 `dup` 别名写 `!`。关闭、重开并校验九字节内容及 EOF。每份磁盘随后用普通内核重新启动，再读同一文件。应用全程使用普通文件描述符。[来宾程序](../../service/fswcheck.c)

## 2026-12-03 · 首次运行

两架构均以 B 的提交 `cf1935d` 为生产代码基准。每个架构用普通内核和观测内核各跑一份新磁盘，均读回 `headtail!`。观测内核记录了来自应用 PID 7 的真实根盘读请求，接收方是就绪的 `SVC_FS`（PID 5），inode 为 44。此次 `tail` 写入返回 4，期间该服务收到的目标 WRITE 数均为 0，服务 PID 保持为 5。正式写恢复的验收结果为 `NOT REACHED`。[RISC-V 四次启动](riscv.txt) · [LoongArch 四次启动](loongarch.txt)

## 2026-12-03 · 真实读取故障正对照

在第三份独立磁盘上，单独的测试内核让正式文件服务在普通应用读取 `head` 时、回复送达之前退出一次。串口记录了原服务收到请求、退出、监管器批准重启、替换服务接收并完成同一笔读取。应用返回后继续执行 `write/dup`，再用普通内核重启核对最终内容。这项实验专门验证验收工具能识别真实服务死亡与换代。另一个内核继续观测普通写入，在系统调用进入和返回之间核对来自同一应用的所有文件服务请求。[RISC-V 六次启动](riscv-controls.txt) · [LoongArch 六次启动](loongarch-controls.txt)

每架构另做 20 轮三核复测，每轮在独立磁盘上分别运行读取故障和写入观测，再用普通内核从对应磁盘重启。40 轮均观察到真实读重试、普通写未进入服务、重启文件为 `headtail!`。CSV 逐轮列出原服务、替换服务和监管器的实际 PID。[逐轮观测](smp-controls.csv)

## 2026-12-03 · 在别名追加前保留磁盘

测试内核在故障点让原服务等待宿主确认。写请求完全走内核时，停点放在目标系统调用即将返回的位置，此时应用还不能执行下一次写入。宿主暂停该 QEMU 进程，复制 raw 磁盘到 `at-window.img`，随后继续运行并让来宾完成 `!` 的追加。普通内核另从快照的可写副本启动，原始快照保留供检查日志和收据。

双架构实测，真实读取的回复被截住时，快照中的文件都是 `head`。走现有内核写入路径时，快照中已是 `headtail`。四份来宾在继续执行后最终文件均为 `headtail!`。宿主从镜像根目录定位该 inode 后读到相同内容。写入候选可沿用这一停点，在旧服务准备回复成功、应用尚未收到结果时同时保留文件和正式收据。[逐份快照的 SHA-256、文件内容和串口](window-snapshots.txt)

A 另用 B 的 `cf1935d` 实验服务验证了检查收据的时机。旧服务尚未退出时停止 QEMU，两个架构的事务前窗口均保留上一条收据；提交后和 ACK 窗口均已保留本笔收据。六个窗口里用于后续 `!` 的第二槽均为空。重新从干净源码编译第二次，六行磁盘读数一致。[实验写服务原始盘面、请求号及复跑命令](experimental-cuts/README.md)

## 反例 · 服务拒绝写入，普通应用仍成功

为检查验收能否识别部分接入，单独在临时源码副本中向真实 `SVC_FS` 发送目标 WRITE。该版本的只读服务回复 `IPC_OP_ERROR` 后，特意继续执行原来的内核写入。两个架构的应用均返回 4、重启读回 `headtail!`，但串口同时记录了服务拒绝请求 `0x100000002`。验收器在两个架构均以退出码 1 报告该拒绝。这是专用于验证判定器的反例。[RISC-V 串口](rejected-write/riscv.txt) · [LoongArch 串口](rejected-write/loongarch.txt)

复现时，在本分支根目录的项目开发容器中把固定源码和 A 的验收程序导出到临时目录，向该副本应用反例。下列命令会得到预期的退出码 1。

```bash
work=$(mktemp -d)
git archive cf1935d774f7d2b80e30cf81960e8150ac46f8be src | tar -x -C "$work"
git archive HEAD tests/service tests/journal | tar -x -C "$work"
git -C "$work" apply --unidiff-zero < tests/evidence/proj7-a-formal-write/rejected-write/control.diff
python3 "$work/tests/service/run_fs_write.py" riscv "$work/out"
```

## 别名写入的回复

别名追加也需要独立核对。替换服务应收到同一打开身份的新 WRITE，在偏移 8 写入 `!`，并对这笔请求成功回复 1 字节。宿主会拒绝缺失、失败、重复、身份错误或先于接收的回复。两架构均已用真实服务进程验证，在原调用已返回后仍能捕捉这对消息。[别名收发串口与复跑方法](alias-reply/README.md)

## 连续运行

两种架构各在同一普通内核启动中观察了 75 分钟、26 轮服务重启和普通文件写入。每轮的结果和服务 PID 已归档，记录中也标明了长测中断的位置。[逐轮结果与核验范围](same-boot/README.md)

## 复跑

在 `fcf70ef` 从干净源码运行普通构建的 `make verify-all`，北京时间 01:00:34 至 01:21:10。兼容性回归 22/22，完整 `usertests` 两个架构各 69/69。普通镜像中没有 `fswcheck`，普通内核中没有观测包装符号。显式构建测试目标后，普通内核的可装载字节仍逐字节相同。[完整入口](regression/verify-all.txt) · [RISC-V 来宾](regression/riscv.txt) · [LoongArch 来宾](regression/loongarch.txt) · [构建隔离与环境记录](regression/build-isolation.txt)

在本分支的仓库根目录、项目开发容器内执行。输出目录须为新目录，包含构建日志、普通用例与两个观测用例的磁盘、停点快照及每次启动的串口。首次运行使用项目基线镜像、QEMU 8.2.2、三核和 `cache=directsync`。

```bash
python3 tests/service/run_fs_write.py riscv /tmp/fswrite-rv
python3 tests/service/run_fs_write.py loongarch /tmp/fswrite-la
```

验收 B 的新候选时，在能访问本仓库 Git 历史的本分支运行以下命令，将 `ref` 换为 B 给出的提交。运行器把该提交的 `src/` 导出到临时目录，A 的验收程序留在当前分支，完整候选 SHA 写入输出目录的 `candidate.txt`。这条路径已经在两个架构运行过，也在带有未提交源码修改的检出上核对过提交隔离。

```bash
git fetch origin
ref=cf1935d774f7d2b80e30cf81960e8150ac46f8be
python3 tests/service/run_fs_write.py riscv "/tmp/fswrite-$ref-rv" --candidate "$ref"
python3 tests/service/run_fs_write.py loongarch "/tmp/fswrite-$ref-la" --candidate "$ref"
```

该用例采用当前约定的根盘读接口 `SVC_FS_READ_INODE` 和写恢复协议 `SVC_FILE_WRITE/STATUS/ACK`。如果后续实现更换消息布局，先按 B 的实际接口更新观测和断言。当前实验后端使用内核缓存和 virtio，根设备号为 1，文件系统块为 1024 字节，一个根盘块对应两个 512 字节扇区。底层等待设备完成队列回报；本报告的持久性结论来自指定 QEMU 缓存模式下的重启读盘。正式块接口的完成、错误和复位语义由 B、C 对接。[本次内核块读入口](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/cf1935d774f7d2b80e30cf81960e8150ac46f8be/src/kernel/block.c) · [virtio 提交与完成](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/cf1935d774f7d2b80e30cf81960e8150ac46f8be/src/kernel/virtio_disk.c)

普通内核用于核对应用行为。两个测试内核分别注入读故障和观测写请求。对目标应用的 `tail` 写，仅在文件服务准备回复成功时终止该服务一次。输出会记录请求号、原服务、新服务和监管器批准换代的事件。判定要求新服务对原请求返回 STATUS、处理 ACK，通过同一打开身份从偏移 8 执行别名写入；旧 WRITE 重发会导致验收失败。宿主同时检查同盘重启读回。服务准备回复成功的时刻能用于模拟丢回复；文件和正式收据是否已经同事务落盘，还要根据 B 的收据格式核对磁盘。[观测代码](../../service/fswtrace.c) · [运行入口](../../service/run_fs_write.py) · [串口判定](../../service/fs_write_trace.py)

退出码 0 表示通过正式服务回复丢失检查。退出码 2 表示普通文件行为通过，读请求已观测到，目标写入未送达正式服务。其他失败按异常及对应串口定位。

本次使用 Codex（GPT-6）辅助编写来宾、内核观测和宿主验收程序，并启动真实 QEMU 收集日志。任务来自队内两小时计划中的“普通文件描述符的 `write/dup` 用例和记录服务 PID、请求号”。宿主判定器另有合成事件单测，真实服务状态以串口和磁盘为准。此记录不计为队员人工复跑。
