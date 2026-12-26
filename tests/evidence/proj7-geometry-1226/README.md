# 两个架构读到的设备容量应该一致

受测提交 [`f38e7a3`](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/f38e7a30bad5d0681e4477ad3fe373318f2774b1)，源码树 `8dfcd83e027f9dddb8770f3500335a6181cda429`。直接对照为[挂载检查版 `ab443e7`](../proj7-volume-1226/README.md)。以下为 QEMU 8.2.2 的实验。默认构建使用单收据槽，专门的故障注入和双槽数据单列。

## 1　如何发现问题

从 `c811332` 的只读交付包重建时，RISC-V 八核串口把块服务的就绪提示插在两条文件模型的换代记录中。[保留现场与原包复跑](../proj7-readcache-1226/README.md)。服务的 PID 已可查询时，进程可能还在打印启动消息。只凭 PID 变化不能确定它已经开始处理请求。

第一次尝试在换代后先查询容量，要求非零。LoongArch 在种子 14029、第 512 号操作之前失败。检查发现块服务的 PCI 分支直接返回 0。该问题影响容量查询，前版对应的实际数据读写和换代测试仍能通过。首次同步尝试和容量对照中预期失败的串口、驱动日志在 `controls/`，不计作通过。

[文件模型](../../fs_model/fsmodel.c)现在对新 PID 请求根盘第 1 块，核对回复者、操作码、返回状态和超级块魔数后再输出换代信息。该操作使用现有块服务接口，不移动应用文件偏移。仍要求三卷的九条换代信息完整独占各自的一行。测试设备容量有单独的操作与判据。

## 2　把设备配置交给块服务

[PCI 枚举](../../../src/kernel/arch/loongarch/virtio_pci.c)读取设备专用配置能力，先核对能力长度、对齐和 BAR 的范围。复用[已有设备信息](../../../src/kernel/dev.h)中预留的 32 位字段，向服务提供已经映射的窗口内偏移。没有增加设备映射。[块服务](../../../src/user/svcblock.c)在两个平台上分别读取容量的低位与高位，前后的配置代数不一致就重读。依据为 [OASIS Virtio 1.2](https://docs.oasis-open.org/virtio/virtio/v1.2/virtio-v1.2.html) 第 2.5、4.1.4、4.2 与 5.2.4 节。

[实跑和复核](../../block_svc/geometry.py)对每种架构只生成一次镜像，比较两版的输入摘要。先查容量并读取三卷，再让监管进程接替块服务，核对新 PID 和根卷魔数，最后再查容量和三卷。扩展的副本在盘末多 37 个扇区，避免固定返回默认几何参数也能通过。表中每格的两次读取来自不同进程，单位为 512 B 扇区。

| 原始镜像字节数 | RISC-V 旧版 | RISC-V 本版 | LoongArch 旧版 | LoongArch 本版 |
|---|---:|---:|---:|---:|
| 73,351,168 | 143,264 × 2 | 143,264 × 2 | 0 × 2 | 143,264 × 2 |
| 73,370,112 | 143,301 × 2 | 143,301 × 2 | 0 × 2 | 143,301 × 2 |

[主机寄存器测试](../../block_svc/policy.c)另用非零高 32 位和独立的 PCI 偏移检查组合值。真实虚拟磁盘没有达到该容量。变动返回容量、设备大小、进程号、魔数或初始盘散列共 12 份临时副本均被拒绝。未验证在线扩容，三个文件系统的卷边界仍按项目固定布局限制。

## 3　重新检查挂载路径

在同一源码版本再次运行[附加卷探测](../../namespace/probe.py)。两架构均拒绝根 inode 未分配的 ext2 和根簇自环的 FAT32，停机后分区无额外改变。60 次错误回复撤销挂载预留并恢复原目录。12 次服务退出后由新服务重新检查。普通构建另测忙卸载和同盘冷读，主机独立解析两卷。检查范围与成本见[挂载专项](../proj7-volume-1226/README.md)和[三版计时](../proj7-mount-time-1226/README.md)。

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

### 三次超时与三个不同的停机状态

第一次全量实跑，LoongArch 三核、种子 14029 在 `fsmodel live 1` 达到 20 秒等待上限。驱动退出码为 1，本轮没有计入通过。三个换代动作均有记录。停机时 `live1` 只写出应有 28,457 B 中的前 4,096 B，其内容逐字节符合主机模型，最后一条收据对应偏移 3,072、长度 1,024。归档保留了触发时的串口、退出信息、三卷及闭合的日志头。

用相同生产内核从原盘副本冷启动，六个名字的存在性、长度和内容与独立模型一致。`q1` 和 `q5` 仍共用同一 inode。`cold1` 共 8,447 B，原来不完整的结果文件仍为 4,096 B。调整临时盘中的收据、结果前缀、冷读返回或硬链接的数据，四次均被[独立检查](../../fs_model/restart.py)拒绝。这个实验验证了该次停机后的状态，不能据此推断任意掉电点都安全。

原配置独立重跑三次均通过，共 9,216 步，单列在 `repeats/`，不加入 55,296 步。第二次跑全套时，同一配置通过。随后 LoongArch 单核、种子 32817 的 FAT32 工作负载超时，退出码仍为 1。前两卷的运行记录均可逐字节重算。FAT32 的目录仍能读出三个文件，但两份 FAT 共同指向的已占用簇里，有 39 个没有目录引用。

[重建过程](../../fs_model/lost.py)核对第一条链的 6,713 B 和第二条链的 12,800 B。它们与先删除名字、再沿用旧描述符写入的两个文件相符。按从 0 编号的操作推断，第二个文件与第 951 步的跨簇写入中段一致，该次写完应为 12,984 B。活跃句柄尚未关闭时，占用空间符合预期。整机重启后，句柄已消失，原版挂载仍没有释放这两条链。

脚本只接受实测快照的原始散列，在副本上修改两张 FAT 的对应 39 项，保留数据簇和所有目录项。原盘副本和修复副本分别冷启动，返回的 1,598 B 完全一致。原盘仍被主机拒绝，修复副本的镜像分配表相符，所有占用簇都有唯一归属。此处为定点取证实验，不能用于自动修复其他 FAT32 磁盘。

另用 QEMU 设备计数诊断同一单核种子。该次停在根卷，20.002 秒内完成 2,492 笔写，设备累计写耗时 18.978 秒。普通冷启动调用 `ireclaim`，释放两个链接数为零的 inode，四个仍有名字的入口保持不变。这个对照只说明该次运行的写 I/O 时间很长。前两次超时没有同样的计数，无法归于同一原因。

最后用归档内 `incidents/qdiag50.py` 在每条模型命令前后读取设备计数，并在没有其他测试同时运行时重新执行 18 组。20 秒单命令上限保持不变。该次全部通过，LoongArch 单核 32817 的根盘命令耗时 2.823 秒，完成 3,548 次写，FAT32 命令耗时 5.185 秒。完整记录在 `model.log`。三个失败样本均未计入通过。

| 资源成本 | RISC-V | LoongArch |
|---|---:|---:|
| 内核 ELF 装载段文件字节 | 92,368 | 153,624 |
| 内核 ELF 装载段内存字节 | 218,312 | 278,608 |
| 相对上一版的内核增量，含内嵌服务 | +32 B | +232 B |
| 文件服务映像占页，不含栈 | 8 | 9 |
| 块服务映像占页，不含栈 | 3 | 3 |

相对直接对照，仅块服务变化。其余四个服务的入口、可装载段地址、标志、长度和内容与上一版相同。相对于北航，`src/` 新增 8,234 行、删除 1,231 行，内核路径含共享头文件净增 3,600 行。每个 4 KiB 页按实际映像边界计算，不能仅用 ELF 文件长度估算用户进程的空间。

## 5　离线复核

在开发容器中的项目根目录运行，预留 2 GiB 临时空间。下列命令验证 2,349 份记录，核对各子实验的受测提交，复算文件操作、故障恢复、进程锁计数、读缓存一致性、卷检查、设备容量及资源成本。

```sh
set -eu
p=tests/evidence/proj7-geometry-1226/dual.tar.xz
echo "d432195dee845f0bad73a067c2ca2fafd4e8d370e2331700eda7be3375d3619b  $p" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p" "$d"
test "$(head -1 "$d/matrix/version")" = f38e7a30bad5d0681e4477ad3fe373318f2774b1
bash tests/release/replay.sh "$d"
python3 tests/fs_model/restart.py "$d/interrupted" "$d/restored"
python3 tests/fs_model/lost.py "$d/incidents" "$d/disks"
python3 tests/release/story.py "$d" --check
for a in riscv loongarch; do
  python3 tests/service/test_fat32_read_route.py "$d/$a/files"
done
python3 tests/fs_model/test_audit.py "$d/model/riscv/14029-8"
python3 tests/release/footprint.py "$d/footprint"
```

## 6　重新实跑

完整克隆可在开发容器里运行卷识别、读缓存与进程槽对照，再按需执行其他项目。全套需要约 50 GiB 临时空间。无历史 ZIP 的普通演示、故障回放和集成步骤见[快速开始](../../../README.md#快速开始)。

```sh
set -eu
d=$(mktemp -d)
rev=f38e7a30bad5d0681e4477ad3fe373318f2774b1
python3 tests/block_svc/geometry.py "$d/geometry" --build "$rev"
p=tests/evidence/proj7-geometry-1226/dual.tar.xz
mkdir "$d/archive"
python3 -m tarfile --filter data -e "$p" "$d/archive"
python3 tests/fs_model/restart.py "$d/archive/interrupted" "$d/reboot" --boot
python3 tests/fs_model/lost.py "$d/archive/incidents" "$d/recheck-disks" --boot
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
