# 主线块服务上的单块写恢复对照

2026-12-08，A 固定主线 `2e2c893` 的生产源码，使用项目基线开发容器和两种 QEMU 架构独立复跑。两种架构的结果相同。[RISC-V 各次启动串口](riscv.txt) · [LoongArch 各次启动串口](loongarch.txt)

| 实验写后端退出的位置 | 旧服务仍停住时，宿主从盘上读到 | 独立恢复实验中，别名写入后从同盘重启读到 |
| --- | --- | --- |
| 开始目标事务前 | 文件 `head`，上一笔收据号 4294967297，第二槽为空 | `head!`，别名追加收据的偏移为 4 |
| 已提交，成功 WRITE 回复前 | 文件 `headtail`，本笔收据号 4294967298，偏移 4、长度 4、结果 4，第二槽为空 | `headtail!`，别名追加收据的偏移为 8 |
| 已收到 ACK，回复前 | 与已提交窗口相同 | `headtail!`，别名追加收据的偏移为 8 |

停点和重启是两组独立运行。前者把实验旧服务停在退出之前，宿主直接解析根目录、文件 inode 及两个二进制收据槽。后者让服务换代及别名写入完成，使用普通内核在同盘重启，随后用同一宿主解析器核对结果。六份重启盘的追加收据号均为 4294967299。[停点盘字段](parked.csv) · [重启盘字段](reboot.csv)

**日志断电对照。** 提交头写入前停机，普通内核重启得到旧数据和旧标记 `head/pending`。同事务提交后停机，两架构都回放三个块并得到 `tail/written`。故意把数据与标记拆成两笔事务时，得到预期的混合状态 `tail/pending`。这里使用文本标记，表中的实验服务另用二进制收据。

**正式入口。** 两架构的普通写、`dup` 及同盘重启通过。正式服务收到了夹具读取，但目标四字节 `tail` 的 WRITE 送达数为零，验收器均以 2 退出（`NOT REACHED`）。上表验证的是实验后端和 A 的判据。B 提供正式候选后须按其真实收据布局复验。

## 复跑

在能访问以下三个 Git 提交的项目开发容器内执行。A 的工具需要位于自己的 Git 检出根目录下，以便 `--candidate` 导出固定生产源码。输出均使用新目录。

```bash
set -eu
ref=2e2c893cbec2dfad6bd070f50402adcf175fa262
work=$(mktemp -d)
mkdir "$work/base"
git archive "$ref" src tests/journal | tar -x -C "$work/base"
git worktree add --detach "$work/a" 8d7696e2b5414cb6d91b5897d6e60c13a4b6093a
git show 4b849e8d16e79cf906b349cab10dae366ee88d2f:tests/evidence/proj7-a-cf1935d-recovery/check_disks.py > "$work/check_disks.py"
for arch in riscv loongarch; do
  python3 "$work/base/tests/journal/run.py" "$arch" "$work/journal/$arch"
  python3 "$work/base/tests/journal/run.py" "$arch" "$work/reboot/$arch" --service-recovery
  python3 "$work/a/tests/evidence/proj7-a-formal-write/experimental-cuts/freeze_old.py" "$work/base" "$work/check_disks.py" "$arch" "$work/park/$arch"
  rc=0
  python3 "$work/a/tests/service/run_fs_write.py" "$arch" "$work/formal/$arch" --candidate "$ref" || rc=$?
  test "$rc" -eq 2
done
python3 "$work/check_disks.py" "$work/reboot"
```
