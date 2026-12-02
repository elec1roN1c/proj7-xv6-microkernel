# A 独立复验文件服务写恢复

2026-12-03，北京时间 00:42:57–00:43:04。从 B 的固定提交 `cf1935d774f7d2b80e30cf81960e8150ac46f8be` 导出源码，在两个独立容器中分别重新编译实验内核、普通内核和测试镜像。每个架构测三个故障窗口，每个窗口使用新磁盘副本，先启动实验内核执行写入，再由普通内核启动同一份磁盘检查文件和收据。双架构共 6/6 通过、12 次来宾启动。[被测运行器](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/cf1935d774f7d2b80e30cf81960e8150ac46f8be/tests/journal/run.py)

| 服务退出窗口 | 原写 `tail` 返回 | `dup` 写 `!` 的偏移 | 重启后文件 | 两个架构 |
| --- | --- | --- | --- | --- |
| 事务开始前 | −1 | 4 | `head!` | 均通过 |
| 已提交，尚未回复 WRITE | 4 | 8 | `headtail!` | 均通过 |
| 已收到 ACK，尚未回复 ACK | 4 | 8 | `headtail!` | 均通过 |

串口保存了 QEMU 命令、就绪顺序、故障窗口和每次来宾判定。原写返回值和恢复请求顺序由来宾程序逐项断言。前两个窗口的替换服务先收 STATUS 再收 ACK，第三个窗口直接重收 ACK。三个窗口均检查旧 WRITE 未重发及随后那一笔 `!` 的请求号与偏移。[来宾断言](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/cf1935d774f7d2b80e30cf81960e8150ac46f8be/tests/journal/recovery.c) · [RISC-V 串口](riscv.txt) · [LoongArch 串口](loongarch.txt)

在十二次来宾运行结束后，另外用宿主 Python 从每份镜像的根目录和 inode 定位 `/b-data`、`/b-receipt`，读取文件内容及两条磁盘收据。六例的打开身份均为 1。提交前退出，第一槽保留序号 1 的 `head` 收据；另外两窗第一槽为序号 2 的 `tail` 收据。第二槽均为序号 3 的 `!` 收据，实际偏移分别为 4、8、8。[六份磁盘的逐槽读数](disks.csv) · [独立读盘脚本](check_disks.py)

普通内核重启后，文件和收据通过正式 `svcfs` 读取。故障发生时的事务由实验内核调用提交，旧写服务的更换由测试协调进程执行。普通应用经正式 `SVC_FS` 写入、并由监管器自动重启该写服务，是后续验收目标。[A 的两小时计划](../../../docs/team-progress/a.md)

## 复跑

使用项目镜像 `proj7-xv6-dev:baseline`，本轮镜像 ID 为 `sha256:cb8dcc0527b23f13dcd6532539cb8369340dc193bd3a83a24a2d09d26170bcc8`。QEMU 均为 8.2.2，三核，磁盘缓存模式为 `directsync`。Python 3.12.3，RISC-V GCC 13.2.0，LoongArch GCC 14.2.0。[RISC-V 构建与判定](riscv-build.txt) · [LoongArch 构建与判定](loongarch-build.txt)

在包含本报告的仓库根目录使用 Bash 执行。每次产生一个新目录，保留磁盘镜像和运行日志；最后的读盘脚本会校验六个窗口结果并输出 CSV。

```bash
set -eu
ref=cf1935d774f7d2b80e30cf81960e8150ac46f8be
run=$(mktemp -d)
mkdir "$run/source" "$run/results"
git archive "$ref" src tests/journal | tar -x -C "$run/source"
for arch in riscv loongarch; do
  docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$run/source:/input:ro" -v "$run/results:/out" -w /input \
    proj7-xv6-dev:baseline python3 tests/journal/run.py "$arch" "/out/$arch" --service-recovery
done
python3 tests/evidence/proj7-a-cf1935d-recovery/check_disks.py "$run/results"
```
