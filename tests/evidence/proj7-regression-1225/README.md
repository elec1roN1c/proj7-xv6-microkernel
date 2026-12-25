# 双架构回归与创建提案检查

在干净导出目录运行 `55610ab`。两个架构各 11 组北航目标、3 组服务测试、1 组完整 usertests，共计 30 组。每架构的完整 usertests 包含 63 个快速测试和 6 个慢测，物理内存触发的预期用户态异常可见于原始串口。验收按源文件次序逐一匹配测试名，要求正常结尾、无内核崩溃。

总集成 `7e21bcc`、本次回归 `55610ab` 和扩展测试 `2696aaa` 的 `src` 树均为 `f27650e373b4ca916dd0cbed389e5ad62017b841`。后两次只改测试、材料或记录。原始记录保留首次失败，`previous/` 中 LoongArch 在 sharedfd 被 PID 25713 终止，同一个 pkill 也出现在 RISC-V 日志末尾。单独重试通过。改用独立进程组后，从零重跑 30 组全部通过。

扩展测试将 `2696aaa` 的观察器和客户程序配到 `7e21bcc` 源码上。每架构合计 6 个新对象号与 fstat 一致，拒绝 21 个错误提案。各卷在错误截断后均保留原文件的 6 个字节，正确重开及截断各成功一次。另验 4 客户端共享描述符、36 条跨块记录及冷重启。这里的全盘快照只用于核对混合写入，错误提案有独立的应用与串口记录。

## 离线回放

从仓库根目录运行，详见 [总集成](../proj7-gate-1225/README.md)。

```sh
set -eu
p=tests/evidence/proj7-regression-1225/regression.tar.xz
echo "a1c375036e3e77fa32dbf9f0ff146e0bb6a6f1186c00ac7eb9995031f5a26b84  $p" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p" "$d"
(cd "$d" && sha256sum --quiet -c SHA256SUMS)
python3 tests/release/verify_matrix.py "$d/matrix"
python3 tests/namespace/audit.py "$d/namespace/riscv" "$d/namespace/loongarch"
```

## 重跑

用开发容器和包含上述提交的 Git 克隆。每组有独立内核、文件系统镜像及日志。矩阵最多同时执行五组，性能采样请另选时段。

```sh
set -eu
d=$(mktemp -d)
bash tests/release/matrix.sh 55610ab "$d/matrix"
for a in riscv loongarch; do
  python3 tests/namespace/run.py "$a" 7e21bcc "$d/$a"
  python3 tests/namespace/audit.py "$d/$a"
done
```
