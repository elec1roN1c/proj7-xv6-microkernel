# 同一次启动中重复服务恢复和普通写入

RISC-V 和 LoongArch 各启动一台三核 QEMU。使用 `c3edc5c` 的普通内核，测试镜像中加入 `fswcheck`。每轮先运行 `svctest`，检查文件服务读取恢复、控制台恢复、监管器重启和探针进程的五次心跳。随后运行 `fswcheck run`，核对普通文件四字节写入、别名追加和重新打开后的内容。每一轮都检查注册的文件服务 PID 与上一轮不同，再输出一行 PASS。

12 月 3 日北京时间 01:17:46 至 02:32:46，两台来宾各留下连续 26 轮成功记录，相邻轮次间隔约三分钟。每架构首末轮相隔 75 分钟，文件服务 PID 从 9 变为 284，探针心跳累计各 130 次。[RISC-V 逐轮结果](riscv.txt) · [LoongArch 逐轮结果](loongarch.txt)

运行环境中断后，从 Docker 取回了逐轮结果。两个容器的退出码均为 255，原长测缺少计划中的结束标记和原盘重启记录。可核实的时长取首末成功轮次之差。其他独立验收中普通内核同盘重启已通过。[容器终态](container-state.txt) · [单独复跑普通写、读恢复和同盘重启](../regression/candidate-check.txt)

### 用新盘补验重启

当天 06:56，从同一提交为两种架构重新构建普通内核和带测试程序的镜像。每架构在同一次启动中轮流执行 `svctest`、`fswcheck run` 三次，三轮的文件服务 PID 依次为 9、20、31，各次 `tail` 均返回 4。随后关闭该 QEMU，用普通内核从该架构刚写过的磁盘重启，执行 `fswcheck check`，两边均读回 `headtail!` 和 EOF。下列记录包括这次补验的逐轮时间、连续串口和重启串口。[RISC-V 补验](replay-riscv.txt) · [LoongArch 补验](replay-loongarch.txt)

在 WSL 或 Linux 的 A 验收分支根目录执行以下命令。先按项目 README 构建 `proj7-xv6-dev:baseline`，并保留 Python 默认断言。[补验脚本](replay.py)

```bash
set -eu
work=$(mktemp -d)
runner="$PWD/tests/evidence/proj7-a-formal-write/same-boot"
mkdir "$work/input" "$work/output"
git archive c3edc5cc0e45914eba861648f8125ad54bbcea18 src tests/journal tests/service | tar -x -C "$work/input"
for arch in riscv loongarch; do
  mkdir "$work/output/$arch"
  docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$work/input:/input:ro" -v "$runner:/runner:ro" -v "$work/output:/out" \
    proj7-xv6-dev:baseline bash -ec '
      cp -a /input/src /tmp/src
      make -s -C /tmp/src -f Makefile -f /input/tests/service/fswrite.mk -j4 ARCH="$1" \
        kernel/kernel fs.img > "/out/$1/build.log" 2>&1
      python3 /runner/replay.py "$1"
    ' bash "$arch"
  cat "$work/output/$arch/complete.txt"
done
echo "$work/output"
```
