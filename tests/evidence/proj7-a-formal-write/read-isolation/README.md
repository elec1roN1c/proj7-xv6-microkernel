# 一个应用等待读取时，另一个用户进程还能应答吗？

2026 年 12 月 3 日，在三核 RISC-V 和 LoongArch QEMU 上，应用 PID 7 从 xv6 根盘读取 inode 44 的前四个字节。旧文件服务 PID 5 收到请求，验收内核在它即将回复时将该回复扣住。宿主收到停点标记后，依次发送两个当场随机选出的不同数。每次由测试钩子向独立的用户态 `SVC_PROBE`（PID 2）发起 IPC，宿主等收到对应应答才发送下一个数。验收同时核对回复者 PID、回显的数、来访者身份和探针进程内递增的计数。这两次应答都发生在 QEMU 仍在运行、原应用尚未得到读结果时。[探针的用户态处理代码](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/cf1935d774f7d2b80e30cf81960e8150ac46f8be/src/user/svcprobe.c)

| 架构 | 宿主发出的两个数（按顺序） | 探针返回的计数 | 读取恢复 |
| --- | --- | --- | --- |
| RISC-V | 3935979249、21964848 | 1、2 | PID 8 接手同一读取并回复 |
| LoongArch | 4018420058、2601333627 | 1、2 | PID 8 接手同一读取并回复 |

收到两次应答后，宿主才暂停 QEMU 复制磁盘，恢复运行并发出 `go`。旧文件服务退出，监管器批准重启，原应用读到 `head` 并继续写入。普通内核从最终盘重启读到 `headtail!`，从停点盘副本重启读到 `head`。[RISC-V 串口、宿主挑战和磁盘复核](riscv.txt) · [LoongArch 串口、宿主挑战和磁盘复核](loongarch.txt)

### 故意漏掉第二次回复

在一次性源码副本中，让探针成功回复第一次挑战后跳过第二次回复。两个架构均观察到第二次挑战，宿主随后超时，退出码为 1；串口停在放行之前。另将真实成功串口里的应答提早、推迟或重放，两架构各五个反例均被判定器拒绝。上表证明的是旧服务扣住读回复期间独立进程仍可响应。正式根盘写恢复另待 B 的实现。[临时反例差异](silent-probe.diff) · [RISC-V 超时串口](riscv-silent.txt) · [LoongArch 超时串口](loongarch-silent.txt)

### 复跑

在 A 验收分支的仓库根目录、项目开发容器中运行。测试工具版本为 `9899820`，生产源码固定为 B 的 `cf1935d`。每一轮会产生新的挑战值，宿主保存到各架构 `read-control/challenges.txt`。下列命令为每个架构创建新的输出目录。

```bash
set -eu
ref=cf1935d774f7d2b80e30cf81960e8150ac46f8be
out=$(mktemp -d)
for arch in riscv loongarch; do
  python3 tests/service/run_fs_write.py "$arch" "$out/$arch" --candidate "$ref" --read-isolation-only
done
```

单项成功退出 0。完整写入验收也会运行这一读取检查，随后在当前候选上报告普通文件的目标 WRITE 尚未送达 `SVC_FS`，退出 2。[验收入口](../../../service/run_fs_write.py) · [宿主判定与反例测试](../../../service/test_fs_write_trace.py)

要复现探针漏回复，可在同一位置运行下列命令。补丁只进入临时副本。预期串口有两次 challenge 和一次 answer，宿主等待第二个随机数的回复超时。

```bash
work=$(mktemp -d)
git archive cf1935d774f7d2b80e30cf81960e8150ac46f8be src | tar -x -C "$work"
git archive 9899820ebcc739685cf71a08d71bf32161e03d20 tests/service tests/journal | tar -x -C "$work"
git -C "$work" apply --unidiff-zero < tests/evidence/proj7-a-formal-write/read-isolation/silent-probe.diff
python3 "$work/tests/service/run_fs_write.py" riscv "$work/result" --read-isolation-only
```
