# FAT32 删除后仍持有描述符，停机时如何回收

本页保留旧版反例与回归记录，新版见[统一验收](../proj7-acceptance-1226/README.md)。

受测提交 [743c41b](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/743c41b39b71d84987641859c6f416f18c8400c5)，生产树 `2f63786aa6322a4782ed1db3e44ccca97bb65dce`。默认单收据槽。QEMU 两种架构分别核验。对照为[容量修正版](../proj7-geometry-1226/README.md)与第一版回收实现 `8bf6069`。

## 从一份真实超时盘开始

种子 32817 的 LoongArch 单核实验在第 951 号操作附近停机。两个已经删除名字的文件仍由旧进程持有，分别占 14 和 25 个簇。原版重启后仍有 39 个已分配却无目录引用的簇。原盘和手工修复副本都读出 1,598 B，只有后者通过分配检查。

[事故重建](../../fat_orphans/incident.py)在两个架构用同一串操作，写入 1,031 B 的过程中，在文件长度达到 12,800 B 时停机。恢复时只启动普通内核。重启前后仅在**主机比对用的内存副本**上还原 OEM 标签和记录区，整卷散列分别匹配原现场和当时的手工修复副本。核对六个名字、三个可见文件、两张 FAT 和分配归属。两套系统均自动释放 39 簇。

## 恢复顺序与边界

- [格式](../../../src/kernel/fatorphan.h)只在 OEM 为 `P7XV6O01` 且布局符合项目约定的卷启用。第 15 个 1 KiB 块内放两份相同的 220 B 状态，含 50 个待回收首簇、待删槽、清理游标和两个待连接的簇。两份记录在同一扇区，只提供一致性检查。
- [内核](../../../src/kernel/fat32.c)先登记再写删除标记。如果中途重启且目录项还在，就撤销意图。完成删除后不再依赖原目录槽，未关闭的旧描述符仍能读写。逐簇释放先保存后继和待清游标，再修改两张 FAT。扩展时分别保护目标簇和填补间隙的簇。
- [文件服务](../../../src/user/svcfs.c)在非空记录下先标记待清簇与待回收链，再检查所有可达目录和文件链。空记录跳过遍历。旧格式不解析这块保留空间。前提是已完成的块写按顺序生效。没有验证扇区撕裂、宿主断电后重排、任意文件创建或截断中断，也不为旧卷自动找回无主簇。

## 故障与反例

[停机矩阵](../../fat_orphans/run.py)从宿主逐次读取已经完成的 1 KiB 设备写，保存块号、块内容和顺序。按每个前缀重建分区，用普通内核逐一冷启动。重建末态要与整盘读回一致。每个架构为 31 个删除后追加点、27 个跨空洞写入点和 17 个回收过程中再次中断点，共 75 个，两架构 150 个。另测两个活跃旧文件和同名槽复用，旧版泄漏，新版释放 5 个簇，保留新文件。

| 对照 | 首次观察 | 本次验证 |
|---|---|---|
| 删除标记写入返回失败 | `controls/` 下两架构的旧审计均报 `ns end 2 -1 2` | 保留全部写计数，核对登记时双份状态、目录项和首簇，失败后恰好两次记录写入，读回与原记录逐字节一致。无效回复仍要求零修改 |
| 清理游标指向待回收链的内部 | `8bf6069` 拒挂后仍改变 15、16、528 号块 | 先标记游标，再检查链。用相同异常卷拒挂，64 MiB 全卷无改动 |
| 257 个同级目录、17 簇根目录 | `8bf6069` 无待回收项时正常，有合法记录时拒挂 | [宽目录实验](../../fat_orphans/wide.py)能回收并读出最后一个子目录的文件。记录指向该文件时拒挂，逐字节验证没有改盘 |
| 错误记录与旧卷 | 修改记录副本、簇号、引用关系或旧卷保留区 | 双份不符、根簇、越界、重复和指向活动文件的记录均拒绝，未标记的卷可读且保留区未变 |

## 付出的代价

[设备计数](../../fat_orphans/cost.py)每架构使用同一内核和同一初始盘，只有主引导和备份的 OEM 字段不同。从保留一个已打开描述符开始，逐次观察删除和最后关闭。每次写为 1 KiB，包含重复写入。每一行两种架构结果相同。

| 文件占用 | 旧格式删除 + 关闭 | 标记卷删除 + 关闭 | 增量 |
|---|---:|---:|---:|
| 1 簇 | 1 + 4 | 3 + 4 | +2 |
| 2 簇 | 1 + 6 | 3 + 7 | +3 |
| 8 簇 | 1 + 18 | 3 + 25 | +9 |

这里没有测延迟。三版本吞吐表对应[前一版本](../proj7-perf-geometry-1226/README.md)。[映像检查](../../release/footprint.py)显示两张位图占用 32 KiB，文件服务不含栈的映像在 RISC-V 从 8 页增至 17 页，在 LoongArch 从 9 页增至 18 页。内核 ELF 各装载段内存总量分别为 220,808 和 286,656 B，较容量版增加 2,496 和 8,048 B。

## 整体验收与首次超时

每架构 11 组北航测试、3 组服务测试和 1 组完整用户测试，共 30/30。完整用户测试逐项核对 63 快、6 慢。总集成均使用 `--ack --two-writers`，覆盖真实满盘、编号耗尽、三卷重启、双写者、服务连续接替、内存压力及设备写中断。普通内核、测试插桩与可选双槽分别归档。保留的 `unoptimized` 为既有对照版本，单独核对其提交。

首轮模型在 LoongArch 八核、种子 7349 的 `fsmodel live 1` 等待超过 20 秒。此前记录了第 256 步的服务替换。该轮与其他测试并行，未能确定超时原因。保留 `interrupted/` 下三卷和退出码 1，单独用同版普通内核 8 核重启副本。回收无链接 inode 19 后重用为 `cold1`，读回 5,864 B。六个名字、可见文件和 q1/q4 共用 inode 与第 339、340 号操作后的模型都相符，无法进一步区分。根卷分配检查通过，附加卷未变。

另一次从新目录按原 20 秒时限完整运行，18 组均通过。每个架构运行 3 个种子和 1、3、8 核，合计 55,296 步、1,248,348 B、6,768 次预期拒绝、162 次服务替换。首轮不混入这组计数。

## 离线核验

在开发容器的工程根目录运行。解压预留 3 GiB。归档包含 3,325 份记录及散列清单。复核程序会核对两批失败记录、回归名称和顺序、三卷及服务收据、每个重启点、设备写入、进程锁、映像、模型及回放页。两份压缩数据相同的记录可能共用一个归档实体，解包后请按只读使用。

```sh
set -eu
p=tests/evidence/proj7-orphan-1226/dual.tar.xz
echo "2cb4574da1a07053475db3a4e9be1801b1fe04422cd61bbaf7170c04f601d0ef  $p" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p" "$d"
test "$(head -1 "$d/matrix/version")" = 743c41b39b71d84987641859c6f416f18c8400c5
bash tests/release/replay.sh "$d"
python3 tests/release/story.py "$d"   # 在解压目录生成该版的历史回放
for a in riscv loongarch; do
  python3 tests/service/test_fat32_read_route.py "$d/$a/files"
done
python3 tests/fs_model/test_audit.py "$d/model/riscv/14029-8"
```

## 重新启动来宾

无历史 ZIP 在解压的 `proj7/` 根目录执行以下命令。临时工作目录会生成本地提交，脚本会核对它与 `VERSION` 的 `src/` 树一致。

```sh
d=$(mktemp -d)
bash tests/release/from-export.sh incident "$d/incident"
```

完整克隆可加跑全部专项。两份历史对照由 Git 导出，计数实验则只改变同一初始镜像的两处 OEM 字段。

```sh
set -eu
d=$(mktemp -d)
rev=743c41b39b71d84987641859c6f416f18c8400c5
python3 tests/fat_orphans/run.py "$d/orphans" --build "$rev"
python3 tests/fat_orphans/incident.py "$d/incident" --build "$rev"
python3 tests/fat_orphans/wide.py "$d/wide" --build "$rev"
python3 tests/fat_orphans/cost.py "$d/cost" --build "$rev"
bash tests/release/matrix.sh "$rev" "$d/matrix"
for a in riscv loongarch; do
  python3 tests/integration/run.py "$a" "$rev" "$d/$a" --ack --two-writers
  python3 tests/fs_model/run.py "$a" "$rev" "$d/model/$a"
done
python3 tests/fs_model/audit.py --full "$d/model/riscv" "$d/model/loongarch"
```

原始超时盘可单独复读。把上方离线解压目录代入 `d`，使用完整克隆运行 `python3 tests/fs_model/restart.py "$d/interrupted" "$d/new-cold" --boot`。脚本在临时副本启动，不改动归档。
