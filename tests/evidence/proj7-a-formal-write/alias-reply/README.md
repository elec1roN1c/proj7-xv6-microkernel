# 确认替换服务回复了别名写入

普通应用经 `dup` 追加一个字节时，文件正确只能证明应用看到了预期结果。A 的验收另外检查替换服务对该 WRITE 回复了 1，且收发双方、逻辑请求号、偏移 8 和长度 1 一致。

为了单独校准这两条观测，在 `31d0df1` 的临时副本给 `fswcheck` 添加一个对照。原来的四字节写入返回后，应用终止旧文件服务，等监管器启动替代进程，再通过别名写 `!`。对照版本将这一字节发给新的注册服务，由它检查字节并回复 1。实际盘面写入仍由原来的内核路径完成，四字节写入和磁盘收据的恢复留给正式候选验证。[临时副本改动](control.diff)

RISC-V 和 LoongArch 的原服务 PID 都为 5，监管器 PID 为 3，替换服务 PID 为 8。两架构均在原 `tail` 系统调用返回后，记录到 PID 8 收取并回复了请求号 `0x100000003`。宿主判定器的单测另行覆盖缺失、失败、重复及身份不符的回复。[RISC-V 完整串口](riscv.txt) · [LoongArch 完整串口](loongarch.txt) · [判定器测试](../../../service/test_fs_write_trace.py)

## 复跑

在包含 A 验收分支历史的项目开发容器中，从仓库根目录执行。测试只构建临时副本中的观测内核和普通内核。每种架构使用独立的编译目录和新磁盘。

```bash
set -eu
audit="$PWD/tests/evidence/proj7-a-formal-write/alias-reply"
for arch in riscv loongarch; do
  work=$(mktemp -d)
  git archive 31d0df108aeebe68268dd63b1bbd92552171ea82 src tests/service tests/journal | tar -x -C "$work"
  git -C "$work" apply --unidiff-zero < "$audit/control.diff"
  make -s -C "$work/src" -f Makefile -f "$work/tests/service/fswrite.mk" -j4 \
    ARCH="$arch" kernel/kernel kernel/kernel-fswtrace fs.img > "$work/build.log" 2>&1
  python3 - "$arch" "$work" <<'PY'
from pathlib import Path
import sys
arch, root = sys.argv[1], Path(sys.argv[2])
sys.path.insert(0, str(root / "tests/service"))
from run_fs_write import exercise
kernel = root / "src/kernel"
trace = exercise(arch, kernel / "kernel-fswtrace", kernel / "kernel",
                 root / "src/fs.img", root / "observed", "at-write")
for line in trace.splitlines():
    if " op=17922 " in line or line.startswith("alias-only control:"):
        print(line)
PY
done
```
