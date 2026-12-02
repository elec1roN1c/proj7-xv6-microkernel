# B 的 xv6 日志提交实验 · A 侧独立复验

2026 年 12 月 2 日，A 在 RISC-V 和 LoongArch 上独立复验了 B 的提交 `fcea9b3`。两个架构各三个用例均通过。比较基准为 `main` 当时的 `664e5dd`。这次验收检查磁盘模拟掉电后，同一 xv6 日志事务中的数据与收据能否一起恢复。数据与收据分别保存在两个预分配文件中。后续文件服务退出实验的验收状态见 A 的进度页。[被测提交差异](https://github.com/elec1roN1c/proj7-xv6-microkernel/compare/664e5ddce9a71cc52a2fd0b64e1048536d3a0a60...fcea9b309a92b88be7bb0efa34e91de19bb6bb14) · [A 的进度](../../../docs/team-progress/a.md)

## 掉电与恢复结果

每个用例使用独立磁盘副本，运行单核 QEMU，磁盘参数为 `cache=directsync`。测试内核到达指定停机标记后，宿主结束 QEMU。随后用普通内核从同一磁盘启动，执行 `cat b-data b-receipt`，观察两个文件内容并核对回放块数。

| 停机窗口 | RISC-V 数据 / 收据 | LoongArch 数据 / 收据 | 回放块数（每个架构） |
| --- | --- | --- | --- |
| 日志数据已写，提交头尚未写入 | `head / pending` | `head / pending` | 0 |
| 提交头已写，尚未安装到原位 | `tail / written` | `tail / written` | 3 |
| 对照组拆成两笔，第一笔已提交，第二笔尚未提交 | `tail / pending` | `tail / pending` | 0 |

每个用例的准备、停机与恢复串口分别见 `setup.txt`、`cut.txt`、`recover.txt`。文本归档统一了换行符并去除行尾空白。[RISC-V 串口](riscv/) · [LoongArch 串口](loongarch/) · [RISC-V 构建与判定](riscv-build.txt) · [LoongArch 构建与判定](loongarch-build.txt)

## 直接检查磁盘镜像

第二轮使用相同的三个停机窗口，独立解析器在每次 QEMU 退出后读取镜像。它从根目录和 inode 定位数据与收据的原位块，与日志头及日志槽比对。两个架构共观察 18 个时点。

- 准备完毕时，两份新值均未出现在日志槽中。提交前停机时，日志槽已有两份新值，日志头为空，两个原位块仍保留旧值。
- 提交后、安装前，RISC-V 的日志头目标为 `1463,35,1464`，文件数据和收据分别位于 1463、1464 块。LoongArch 的对应目标为 `1608,35,1609`，两文件分别位于 1608、1609 块。两个架构的同一提交头均指向两份新值，原位块此时仍保留旧值。
- 六份磁盘恢复后的日志头均为空。表中三块为本次镜像的观测值，运行器按有效日志头的实际条目数核对回放数。

脚本输出 TSV，此处用 CSV 保存同一组字段和值，保留空单元格。[独立解析脚本](independent/audit.py) · [RISC-V 九个时点](independent/riscv.csv) · [LoongArch 九个时点](independent/loongarch.csv) · [RISC-V 第二轮输出](independent/riscv-driver.txt) · [LoongArch 第二轮输出](independent/loongarch-driver.txt)

## 普通内核与测试内核

`log.c` 中两个停机钩子分别在 `write_log()` 与 `write_head()` 之间，以及 `write_head()` 与 `install_trans(0)` 之间。测试构建的 `proc.c` 在 `fsinit(ROOTDEV)` 返回后、执行普通 `/init` 前进入实验。[日志钩子](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/fcea9b309a92b88be7bb0efa34e91de19bb6bb14/src/kernel/log.c#L198) · [启动钩子](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/fcea9b309a92b88be7bb0efa34e91de19bb6bb14/src/kernel/proc.c#L536)

两架构分别用目标工具链的 `objcopy -O binary` 导出普通内核。被测提交与比较基准的可装载字节逐字节相同。先构建测试内核再构建普通内核，结果也相同。`nm` 仅在测试内核找到 `journal_test_cut` 和 `journal_test_run`。[对照脚本](independent/check-kernel.sh) · [RISC-V 构建对照](independent/kernel-isolation-riscv.txt) · [LoongArch 构建对照](independent/kernel-isolation-loongarch.txt)

## 复跑

项目开发镜像为 `proj7-xv6-dev:baseline`，镜像 ID 为 `sha256:cb8dcc0527b23f13dcd6532539cb8369340dc193bd3a83a24a2d09d26170bcc8`。两个 QEMU 均为 8.2.2，Python 为 3.12.3，RISC-V GCC 为 13.2.0，LoongArch GCC 为 14.2.0。

在项目容器中将被测提交的干净源码挂载到 `/input`，将本证据目录挂载到 `/evidence`，运行以下命令。每轮选择新的输出目录。

```sh
cd /input
python3 tests/journal/run.py riscv /tmp/b-journal-riscv
python3 tests/journal/run.py loongarch /tmp/b-journal-loongarch
python3 /evidence/independent/audit.py tests/journal/run.py riscv /tmp/b-audit-riscv
python3 /evidence/independent/audit.py tests/journal/run.py loongarch /tmp/b-audit-loongarch
```

复跑普通内核对照时，将基准提交的干净源码另外挂载到 `/parent`，每个架构使用一个新容器，运行 `bash /evidence/independent/check-kernel.sh riscv` 或 `bash /evidence/independent/check-kernel.sh loongarch`。
