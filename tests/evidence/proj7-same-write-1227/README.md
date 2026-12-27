# 覆写前后内容相同，怎样知道写入是否提交？

先一次写入 `headtail` 并重开核对，读走 `head` 后用 `dup` 共享偏移。原描述符在偏移 4 处覆写相同的 `tail`。两次故障时，文件长度和字节都相同。接替服务用原请求号读取收据，应用再用另一描述符写入 `!`，它的位置显示上次写入是否推进了偏移。

| 文件服务退出位置 | 切点冷读 | 切点收据 | STATUS 结果 | write 返回值 | ! 的偏移 | 最终冷读 |
|---|---|---|---:|---:|---:|---|
| 收到写入，提交前 | headtail | 槽为空 | −2 | −1 | 4 | head!ail |
| 提交后，回复前 | headtail | 原请求已提交 | 4 | 4 | 8 | headtail! |

RISC-V 和 LoongArch 各两组，QEMU 8.2.2、3 个虚拟核、directsync。每组均从独立新盘开始。四组的文件服务 PID 都从 6 换为 9，原请求号为 4294967297，别名写入为 4294967298。编号只在本次运行内解释。−2 是内部未提交状态。[四组摘要](summary.txt) · [串口和原始根分区](dual.tar.xz) · [检查程序](../../integration/same_write.py)

## 复核

在交付容器的工程根目录运行。前一组命令离线核查原始记录，最后一行重新构建并实跑四组。

```bash
set -eo pipefail
d=$(mktemp -d)
e=tests/evidence/proj7-same-write-1227
python3 -m tarfile --filter data -e "$e/dual.tar.xz" "$d/replay"
python3 -B tests/integration/same_write.py "$d/replay" | cmp - "$e/summary.txt"
python3 -B tests/integration/same_write.py "$d/fresh" --run
```

每组的 `run.log` 保留故障注入、监督接替、收据查询和别名写入。切点复制的磁盘和最终盘分别用普通内核冷启动，见 `at-write.log` 与 `check.log`。两次冷读后仅归档原始磁盘的 xv6 根分区，`at-window.img` 与 `disk.img` 各 2,000 KiB。[独立解析](../../service/audit_root_write.py)核对 inode、数据、收据各字段和日志头。[反例记录](controls.txt)只交换同架构两组切点快照，保持串口与最终盘不变，四个方向均因收据不符被拒绝。

本次在生产树 `9ad1476bcc9cbbc63a8cd4ce11600367bd33cfcd` 上补测。归档中的 VERSION 标识原 RC1-AI 输入。仅为 [fswcheck.c](../../integration/fswcheck.c) 启用 `FSW_SAME_WRITE`，沿用原故障注入器。关闭此开关时，两端测试程序与原版逐字节相同。首次实验通过后因容器无 xz 命令，重新实跑并用 Python 归档，统计仅计保留的一批。本实验验证内核和块服务存活时的根卷单块覆写，不能推导整机断电、任意多块写入或跨卷原子性。
