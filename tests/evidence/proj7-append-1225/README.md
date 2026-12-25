# 4 KiB 对齐追加 · 双架构验收

生产候选 `900077dfefaca83f2276bdea04afae8f914a2d3b`，`src` 树 `12eed0ad95e16ea26315bca2bcdfa9787eccfbad`。测试更新至 `29e71bb`。普通内核默认启用对齐追加，双客户端合并与半块确认仍需显式开启。两架构均通过总集成和每架构 15 组回归，包括完整 69 项 usertests。每种架构还核对了 5 个嵌入服务映像和 7 个错误样本。

## 检查对象

常规应用仍用 `write`。仅当根卷非空文件的原偏移位于文件末尾且按 4096 字节对齐、还有至少一整页时尝试合并。服务选择连续四个空数据块，第一次间接分配还需一个独立的索引块。内核先核对全部映射、边界、占用位和请求身份，才会更新任何一位。没有合适的连续空间时，经核实未提交且否定确认完成后回到单块路径。未收到可靠结论的请求禁止按块重发。

| 实验 | 每架构的原始观察 | 独立复核 |
|---|---|---|
| 逐块到逐页 | 19 个文件的同一工作负载，216 → 180 个服务请求，另有 ext2 双重间接的 275 个请求 | `stream` 的应用内容、服务轨迹、目录和分区快照均核对 |
| 三卷满盘、根卷只剩 1 块 | 追加 4096 字节被拒绝，文件长度仍为 12288。拒绝前后完整三卷相同，释放后可继续写入 | `capacity` 与 `inodes` 分别检查块和编号耗尽 |
| 第一次间接分配 | 12 → 16 个数据块。本笔事务写 4 个数据块、索引、位图、inode 表和收据共 8 个日志槽 | `redo-extent` 中 6 次冷启动，逐字节重建日志与整个分区 |
| 连续故障 | 依次提交重叠索引和越界分配，随后在提交前和提交后使服务停滞。前 3 次保持 12 KiB，最后一次追加 4 KiB，别名读取 EOF | `stall-page`、`stall-page-1`、`stall-page-8`，每种核数两次文件服务换代，最终 ACK 的序号为 15 |
| 其余回归 | 3 个单写者断点、14 组双写者、三卷路由、目录并发、服务连续接替、控制台、真实读写重启等 | [前一批次的覆盖说明](../proj7-rc-1225/README.md)与本次 `matrix`、`riscv`、`loongarch` 原始记录 |

### 停机时刻决定可见结果

| 停机点 | 距上一点的设备写请求 | 复读长度 | 启动时重放 |
|---|---:|---:|---:|
| 进入日志写入前 | 0 | 12 KiB | 0 |
| 首批四个重做块写完 | 1 | 12 KiB | 0 |
| 全部八个重做块写完 | 1 | 12 KiB | 0 |
| 提交头发布 | 1 | 16 KiB | 8 |
| 回写四个目标块 | 4 | 16 KiB | 8 |
| 八个目标块全部回写 | 4 | 16 KiB | 8 |

正常执行随后另写清空日志头和 ACK 各 1 次，总计 13 次设备写入。冷启动用原始普通内核，已发布的镜像恢复为 COMMITTED，继续运行的镜像在正常确认后为 ACKED。实验基于 QEMU directsync 的可观察写入边界，未测试断电时物理扇区撕裂。附加的 1、3、8 核检查在同一生产源码上单独运行。首次构建测试程序时错误使用 32 位格式打印 64 位长度，诊断日志保存在 `diagnostic`，修正格式后重跑。

## 无需模拟器的复核

共 1046 个文件加校验清单，需 Bash、Python 3.12、e2fsprogs 和 coreutils。根盘异常试验的 .img 仅保留前 2000 KiB 的完整 xv6 分区。其他卷使用分区快照，FAT32 压缩保存。临时启动整盘不在归档中。

```sh
set -eu
p=tests/evidence/proj7-append-1225/dual.tar.xz
echo "255b70ea839bbfabfd849180bf629ccdb491e7999ba9a66c951f589a0d2a3bd7  $p" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p" "$d"
bash tests/release/replay.sh "$d"
```

## 完整复跑

使用带历史的仓库，按根目录说明进入开发容器，预留充足磁盘空间。

```sh
set -eu
d=$(mktemp -d)
for a in riscv loongarch; do
  python3 tests/integration/run.py "$a" 900077d "$d/$a" --ack --two-writers
  for cpu in 1 8; do
    python3 tests/stall/run.py "$a" 900077d "$d/$a/stall-page-$cpu" --page --cpus "$cpu"
  done
done
bash tests/release/matrix.sh 900077d "$d/matrix"
for a in riscv loongarch; do
  (cd "$d/matrix/full-$a" && bash tests/release/inspect.sh "$a" && python3 tests/release/test_images.py "$a")
done
```
