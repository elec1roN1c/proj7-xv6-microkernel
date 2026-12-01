# LoongArch 三核串口回归

LoongArch 三核运行 `usertests preempt` 时，测试父进程曾在打印 `kill... wait...` 途中睡眠直至测试超时。调整 UART 中断的应答顺序后，同一次启动中连续 20 次返回 shell。另一次启动运行完整 `usertests`，69 个用例全部通过，其中包含 6 个慢速用例。

## 验证记录

| 源码版本 | 三核测试 | 观察结果 |
| --- | --- | --- |
| 原始基线 `1eda6a26cda20ed8fef6e354ea0d1679d7c531ae` | LoongArch，独立启动两次 | 第一次进入 shell，`preempt` 连续 4/4 通过。第二次只打印两个从核的启动消息，25 秒内未出现 shell 提示符，此次未执行测试命令。 |
| 修复前 `36b1476e63b3d3540e81805a8c34040fe303ed77` | LoongArch 和 RISC-V | LoongArch 在首轮打印到 `test preempt: ki`，等待 40 秒超时。RISC-V 在一次启动中连续 4/4 通过。 |
| 修复 `5df88085f1ec6cb25611fd5992e1e8bb4a5e163e` | LoongArch | 单项连续 20/20 通过。另一次启动运行全套，末项 `outofinodes` 返回 OK，随后出现 `ALL TESTS PASSED` 和 shell 提示符。 |
| 同一修复 | RISC-V | 单项连续 8/8 通过。 |

两份串口记录均保留实际 QEMU 命令、每次执行和最后的提示符，仅统一换行并去除行尾空格。[LoongArch 三核记录](../tests/evidence/proj7-a-smp/loongarch.txt) · [RISC-V 三核记录](../tests/evidence/proj7-a-smp/riscv.txt)

## 停机现场与修复

在修复前的另一轮 LoongArch 测试中，前两次通过，第三次停在 `ki`。通过 QEMU monitor 执行 `stop`，由带符号的内核 ELF 确认变量地址。此时测试父进程 PID 15 的状态为 `SLEEPING`，等待通道为 `0x9000000000225f78`，恰好等于 `&tx_chan`。当时 `tx_busy` 等于 1。三颗 CPU 的 PC 分别为 `0x4130`、`0x40b0`、`0x40d8`，反汇编均为跳回自身的 `b` 指令，对应三个子进程的用户态自旋循环。用 `cont` 恢复虚拟机后又等了两秒仍无输出。向串口输入 Ctrl-P 触发接收中断，父进程随即写完并通过测试。

LoongArch 将 UART 配置为边沿触发。旧处理顺序先调用 `uartintr()`，该函数检查发送器状态并唤醒写者，随后才清除 EXTIOI 的待处理中断位。另一核可以在此间发出下一字节，其发送完成边沿会被上一轮清除，写者之后便可能一直等待。本次修复先清除已经锁存的边沿，再调用 `uartintr()`。下一次发送引发的边沿因此能保留下来。

## 复现

在仓库根目录的 Linux shell 运行下列命令。实测环境使用仓库 Dockerfile 的双架构工具链，两个 QEMU 均为 8.2.2（Ubuntu 包 `1:8.2.2+ds-0ubuntu1.18`）。每次调用都从所选提交导出到独立目录，并重新构建内核和磁盘镜像。单项测试在同一台虚拟机内依次运行，runner 等待每次命令返回提示符并校验通过标记的总数。

```sh
docker build -t proj7-xv6-dev:baseline .
git fetch origin tag evidence/smp-uart-fix

run_case() {
  arch=$1 count=$2 limit=$3 test_cmd=$4
  work=$(mktemp -d)
  git archive "$rev" src tests | tar -x -C "$work"
  for i in $(seq 1 "$count"); do
    printf '%s\n' "$test_cmd"
  done > "$work/commands.txt"
  echo "$work/serial.log"
  docker run --rm -e ARCH="$arch" -e COUNT="$count" -e LIMIT="$limit" \
    -v "$work:/lab" -w /lab proj7-xv6-dev:baseline sh -ec '
      make -C src -j4 ARCH="$ARCH" kernel/kernel fs.img
      python3 tests/runner/run_qemu_case.py --case smp --xv6-dir src \
        --commands commands.txt --log /lab/serial.log --cpus 3 --prompt-wait \
        --cmd-timeout "$LIMIT" --expect-count "ALL TESTS PASSED" "$COUNT" \
        --reject "panic:"
    '
}

rev=5df88085f1ec6cb25611fd5992e1e8bb4a5e163e
run_case loongarch 20 20 'usertests preempt'
run_case riscv 8 25 'usertests preempt'
run_case loongarch 1 900 'usertests'

rev=36b1476e63b3d3540e81805a8c34040fe303ed77
run_case loongarch 4 40 'usertests preempt'
```

修复前的触发时机随多核调度变化。若要观测原始基线，可将 `rev` 设为上表第一项后独立启动多次，分别记录进入 shell 与执行命令的结果。
