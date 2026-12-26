# 挂载前由文件服务识别卷，内核决定是否发布

受测提交 [`ab443e7`](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/ab443e78f17572585e65e485bc237f0fa233c876)，`src/` 树 `5118178029dc782bba1041934e1cd6d680ab7e4f`。直接对照为[前版 `e841c4d`](../proj7-readcache-1226/README.md)，另保留只改变挂载、沿用原编译选项的 `229610e`。均使用 QEMU 8.2.2。

## 1　不把一份错误回复变成可见的卷

应用执行 `mount("ext2", "/vp", 2)` 后，内核[预留挂载项](../../../src/kernel/vfs.c)，此时 `/vp/under` 仍在原目录中。内核释放挂载表自旋锁和目录锁，保留挂载操作的串行化，再向文件服务发送类型和设备号。引导用的 xv6 根卷无需等待用户进程。

- [文件服务](../../../src/user/svcfs.c)检查类型全名、格式与布局。ext2 检查位图与 inode 表的相对位置、根 inode 2 的分配位和目录类型。FAT32 检查引导扇区、根簇范围及其下一项，拒绝自环。
- 服务返回设备、根编号、表或数据区起点、步长。内核核对发送者、操作码、设备及数值宽度，[ext2](../../../src/kernel/ext2.c) 和 [FAT32](../../../src/kernel/fat32.c) 再用盘面约束可写的范围。所有检查通过后才发布挂载。错误回复撤销预留，原目录仍可访问。只有端点丢失且进程已变更时才重新请求。
- 内核仍持有挂载表、引用、`..`、缓冲区、日志与元数据更新。这里验证了两个根目录入口条件，未扫描整条簇链、整个卷或所有 FAT 副本，不能作为通用文件系统检查工具。

## 2　同一类损坏，旧版挂载成功，新版拒绝

[主机实验](../../namespace/probe.py)在临时镜像中清除 ext2 根 inode 的分配位，并在两个 FAT 副本中把根簇改为指向自身。普通内核只改变受测版本。停机后按初始化镜像独立重建预期损坏内容，对比修改过的两卷全部字节。下表给出两种架构各自的结果。

| 受测实现 | ext2 返回值 | FAT32 返回值 | 两个分区的意外字节变化 |
|---|---:|---:|---:|
| `e841c4d` | 0 | 0 | 0 |
| `229610e` | −1 | −1 | 0 |
| `ab443e7` | −1 | −1 | 0 |

在正常磁盘上，[应用](../../namespace/mountprobe.c)检查类型错配、名称多一字节、目录遮挡、写后复读、打开时拒绝卸载与关闭后卸载。主机再从同一磁盘冷启动，分别解码 ext2 和 FAT32 文件核对 `ext2`、`fat32` 这两串字节。

另在 [1、3、8 核的观测内核](../../namespace/probe_reply.c) 中，每个设备依次错置设备号、根编号、起点、步长及根编号高位。两架构、三种核数、两卷共 **60 次拒绝**，每次都能再见原目录。第六次让服务在回复前实际退出，第七次由新 PID 重新提出方案，合计 **12 次换代**。这是同一操作的自动重试。普通内核另测 3 核。未加 `-O2` 的对照也跑了同一套，表中数字只统计候选一次。

## 3　多读的一块去了哪里

两架构首次总集成均停在 `cross: missing or unrelated block 16`。新版本挂载 FAT32 时由文件服务请求块 0 和 16。小文件的链和根簇共用第 16 块，随后跨簇时第 16 块已在内核缓冲区。旧版没有挂载探测，第一次读取第 16 块在跨簇过程中。

修正[路径复核器](../../service/check_fat32_read_route.py)后，新版要求在挂载前观测到同一服务的请求和两个正确的完成，随后跨簇只读数据块 1043、1044。旧版仍要求跨簇时出现第 16 块。每个架构的两份原始记录分别通过，[改坏的副本](../../service/test_fat32_read_route.py)分别拒绝 15 / 12 份，含漏读、重复、进程错配、数据位置错误与快照散列变化。初次失败的驱动日志、串口、清单与分区保存在 `first-attempts/`，不计为通过。未修改候选内核，重跑整个集成。

只给 `svcfs.o` 增加 `-O2` 前，RISC-V 和 LoongArch 的可执行段分别结束于 `0x306d` 和 `0x416d`，刚跨页。调整后变为 `0x2a9d` 和 `0x3bed`。下表的映像页数依次为前版、只改挂载、最终候选。

## 4　功能和资源代价

| 项目 | RISC-V | LoongArch |
|---|---:|---:|
| 北航基线、服务回归、完整用户测试 | 11 + 3 + 1 组 | 11 + 3 + 1 组 |
| MIT usertests 的名称、顺序和终止标识 | 69/69 | 69/69 |
| 生产内核中嵌入的服务 ELF 逐字节一致 | 5/5 | 5/5 |
| 错误映像、架构、入口的拒绝检查 | 7/7 | 7/7 |
| 文件服务三个退出时点与普通内核复读 | 3/3 | 3/3 |
| 设备写入中断的根分区快照及日志重放 | 7/7 | 7/7 |
| 双客户端可选配置，整块确认及共享偏移对照 | 12 + 7 | 12 + 7 |
| 双客户端可选配置，扇区确认及共享偏移对照 | 16 + 7 | 16 + 7 |

两套[总集成](../../integration/README.md)通过，包含三卷 I/O、路径与挂载关系、目录项、块空间与 inode 用尽、故障注入、双写者、进程监管和内存压力。附加的 84 组配对及共享偏移用例与双收据槽实验使用专门配置，默认构建保留单槽。端点换代、服务退出、模拟器停机分别计数。每项都只对测试触及的语义负责。

另对本次源码完整重跑[三卷文件模型](../proj7-model-1226/README.md)。18 组共 55,296 步，读回 1,248,348 B，核对 6,768 次预期拒绝和 162 次调用间的服务替换。全部同盘冷启动和分区检查通过。LoongArch 八核的两条中断线逐核恢复共 16/16 通过。

| 资源成本 | RISC-V | LoongArch |
|---|---:|---:|
| 内核 ELF 装载段文件字节 | 92,336 | 153,400 |
| 内核 ELF 装载段内存字节 | 218,280 | 278,376 |
| 相对上一版的内核增量，含内嵌服务 | −1,136 B | −960 B |
| 文件服务映像占页，不含栈 | 8 → 9 → 8 | 9 → 10 → 9 |

其余四个服务的入口、可装载段地址、标志、长度和内容与上一版相同。相对于北航，`src/` 新增 8,209 行、删除 1,230 行，内核路径含共享头文件净增 3,587 行。每个 4 KiB 页按实际映像边界计算，不能仅用 ELF 文件长度估算用户进程的空间。

## 5　离线复核

在开发容器中的项目根目录运行，预留 2 GiB 临时空间。下列命令验证 2,259 份记录，核对各子实验的受测提交，复算文件操作、故障恢复、进程锁计数、读缓存一致性、两种构建的卷判断及资源成本。

```sh
set -eu
p=tests/evidence/proj7-volume-1226/dual.tar.xz
echo "63c3df390ccd6e833dc05c021e78d0d2eac784f417a5b995cdbfbd95f8ed96e4  $p" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p" "$d"
test "$(head -1 "$d/matrix/version")" = ab443e78f17572585e65e485bc237f0fa233c876
bash tests/release/replay.sh "$d"
python3 tests/release/story.py "$d" --check
for a in riscv loongarch; do
  python3 tests/service/test_fat32_read_route.py "$d/first-attempts/$a"
done
python3 tests/release/footprint.py "$d/footprint"
```

## 6　重新实跑

完整克隆可在开发容器里运行卷识别、读缓存与进程槽对照，再按需执行其他项目。全套需要约 50 GiB 临时空间。无历史 ZIP 的普通演示、故障回放和集成步骤见[快速开始](../../../README.md#快速开始)。

```sh
set -eu
d=$(mktemp -d)
rev=ab443e78f17572585e65e485bc237f0fa233c876
python3 tests/namespace/probe.py "$d/volume" --build "$rev"
python3 tests/namespace/probe.py "$d/unoptimized" --build 229610e71910ffbc9afa3ad543cf4b95f38b4fc2
python3 tests/read_path/cache.py "$d/readcache" --build "$rev"
python3 tests/ipc/procslots.py "$d/procslots" --build "$rev"
python3 tests/block_svc/handoff.py "$d/handoff" --build "$rev"
for a in riscv loongarch; do
  python3 tests/fs_model/run.py "$a" "$rev" "$d/model/$a"
done
python3 tests/fs_model/audit.py --full "$d/model/riscv" "$d/model/loongarch"
bash tests/release/matrix.sh "$rev" "$d/matrix"
for a in riscv loongarch; do
  (cd "$d/matrix/full-$a" && bash tests/release/inspect.sh "$a" && python3 tests/release/test_images.py "$a")
  python3 tests/integration/run.py "$a" "$rev" "$d/$a" --ack --two-writers
  python3 tests/ipc/pressure.py "$a" 448b3f2 "$d/control-$a" --control
  for n in 1 8; do
    python3 tests/stall/run.py "$a" "$rev" "$d/page-$a-$n" --cpus "$n" --page
  done
  python3 tests/integration/run_pair.py "$a" "$rev" "$d/whole-$a" --placement
  python3 tests/integration/run_pair.py "$a" "$rev" "$d/sector-$a" --placement --sector-ack
  python3 tests/integration/run_slots.py "$a" "$rev" "$d/slots-$a" --sector-ack
done
```
