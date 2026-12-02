# A 与主线试合并后的完整回归

2026 年 12 月 3 日北京时间 06:56:50 开始、07:54:10 结束。在本地将主线 `9e0b990` 和 A 的 `37a2b45` 生成临时合并树。该树的 `src/` 与 B 的 `cf1935d` 完全相同。两条分支仍独立维护。[主线提交](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/9e0b990a7fb28bb72b7cfe3f2440fad2e8c79cd4) · [A 的提交](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/37a2b45a36f995a91ced24afabd7ac7c8d0d3a3d)

| 验收项 | 结果 |
| --- | --- |
| `make verify-all` | 退出码 0，末行为 `verify-all: ALL GREEN` |
| 回归矩阵 | 22/22 |
| RISC-V 完整 `usertests` | 69/69 个命名用例通过 |
| LoongArch 完整 `usertests` | 同一组 69/69 个命名用例通过 |

原容器 `b374cd8a7f1a` 最终退出码为 0。归档含两个来宾的完整串口、构建和矩阵日志、起止时间、退出码、Git 版本、工具链及本次使用的校验脚本。[回归入口输出](verify-all.txt) · [原始记录包](run-records.tar.gz)

在本分支仓库根目录，可用 Python 重新逐项核对归档，并用 Git 复算被测源码树。

```bash
out=$(mktemp -d)
tar -xzf tests/evidence/proj7-a-formal-write/integration-replay/run-records.tar.gz -C "$out"
python3 "$out/check_result.py"
tree=$(git merge-tree --write-tree 9e0b990a7fb28bb72b7cfe3f2440fad2e8c79cd4 37a2b45a36f995a91ced24afabd7ac7c8d0d3a3d)
test "$tree" = eaac49ad784ee3f6c0e51d20cfef0400de7e0491
test "$(git rev-parse "$tree:src")" = "$(git rev-parse cf1935d774f7d2b80e30cf81960e8150ac46f8be:src)"
```
