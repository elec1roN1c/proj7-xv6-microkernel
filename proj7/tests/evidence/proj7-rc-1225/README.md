# 12 月 25 日 · 双架构集成与完整回归

本批次使用默认配置。被测版本为 `ae902879a8bf379b1e13ab3fc9ef5febee80ead7`，两套集成和 30 组回归共用 `src` 树 `f5b2d4ebedec4ae8b2c9fd36161191802a1a0324`。本页区分普通内核、测试生成的观测或故障内核、离线核对，配对提交实验单列。

| 每个架构的验收内容 | 观察结果 | 解包后的原始记录 |
|---|---|---|
| 北航 11 组、3 组服务、完整 MIT usertests | 15 组均通过。名称和顺序逐条核对，含 63 个快速、6 个慢速用例 | `matrix` |
| 普通内核与服务映像 | 5 个嵌入 ELF 与装载内容相同，7 种损坏样本均被拒绝 | `images.log` |
| 路由与目录 | 3 卷逐阶段记录应用返回、服务操作及设备 I/O。106 项目录枚举与替换校验通过 | `$a/files/routes.csv`、`$a/lookup` |
| 创建与并发 | 拒绝 21 个错误提议，验证 6 次新建、3 次重开、3 次截断。每卷 4 个并发打开，36 条记录均完整 | `$a/namespace` |
| 文件流 | 216 次请求、19 个文件、6 次服务退出、11 个错误声明。ext2 双重间接另有 275 次请求 | `$a/stream` |
| 空间与身份 | 三卷真实空间耗尽，拒绝时分区不变，释放后续写。xv6 与 ext2 另测 inode 耗尽、固定和复用 | `$a/capacity`、`$a/inodes` |
| 写入中断 | 单写者 3 个收据窗口。双写者独立和共享描述共 14 组。块服务和三代文件服务连续接替 | `$a/root`、`$a/writers`、`$a/cascade` |
| 新增恢复与日志优化 | 忙循环 3 个位置换代。首次分配间接块的重做 5120 B 分两次写，5 次停机冷启动一致 | `$a/stall`、`$a/redo-growth` |

`$a` 取 `riscv` 或 `loongarch`。归档含 960 个文件及校验清单。为缩小体积，`root`、`writers`、`block` 中的 .img 仅保留各盘前 2000 KiB 的完整 xv6 分区，不能当作三卷启动镜像。文件流保留冷启动分区快照，未收录临时整盘。离线复核直接读取分区、串口和计数，设备时序、映像破坏测试等如需重新执行请用下方实跑步骤。

第一次集成在两个架构的临时块服务探针编译时都中止，保留在 `diagnostic`。源文件头新增一行后，无上下文补丁把探针插到了错误位置。`b1e6e6b` 用队列、通知、完成和分派代码限定每个位置，随后从头重跑两个架构。普通源码未变。归档中的 `harness` 标明打包时的测试版本。

## 离线复核

在仓库根目录运行，需 Bash、Python 3.12、e2fsprogs 和 coreutils。建议使用 Linux 文件系统。

```sh
set -eu
p=tests/evidence/proj7-rc-1225/dual.tar.xz
echo "e9c748e774d93dfddc8a39c60213653996d31a8d8d6773887a69294152051b02  $p" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p" "$d"
bash tests/release/replay.sh "$d"
```

## 重新实跑

在仓库的开发容器中使用带有历史记录的工作树。保持输出目录互相独立，完整测试需要数十 GiB 临时空间。

```sh
set -eu
rev=ae902879a8bf379b1e13ab3fc9ef5febee80ead7
d=$(mktemp -d)
for a in riscv loongarch; do
  python3 tests/integration/run.py "$a" "$rev" "$d/$a" --ack --two-writers
done
bash tests/release/matrix.sh "$rev" "$d/matrix"
for a in riscv loongarch; do
  (cd "$d/matrix/full-$a" && bash tests/release/inspect.sh "$a" && python3 tests/release/test_images.py "$a")
done
```
