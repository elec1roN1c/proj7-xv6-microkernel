# 文件服务中的数据缓存与三卷一致性

受测提交 [`e841c4d`](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/e841c4da0854b19acc23e07c4ff2af32af2b1867)，`src/` 树 `9e0814274628148b13955f10a084cd14a4cc44b6`。直接对照为[上一版 `4cd1984`](../proj7-slots-1226/README.md)。生产变更只涉及 [svcfs.c](../../../src/user/svcfs.c)。下列实跑使用 QEMU 8.2.2。

## 1　少进内核取块，保留每次文件服务回复

相同文件被连续读取时，前一版的文件服务仍要向内核读取 inode、块指针或 FAT 表和数据。物理块即便留在内核缓冲区，每次取块也要进入内核并复制。现在单线程 `svcfs` 保存 16 个 1 KiB 的数据区。命中时从本进程直接回复，仍由内核检查描述符、文件末尾和共享偏移。

- **范围。** 只接纳普通文件的逻辑读。xv6 和 ext2 按 1 KiB 定位，FAT32 按 512 B 扇区定位并保留在物理块内的起点。目录、原始块和未完成的请求不能填入。稀疏块的整个数据区都置零。
- **填入。** 读取至少 512 B 且覆盖逻辑单元最后一个字节才会填入。格式解析成功前清掉将被替换项的有效位，回复成功后才标有效。查找同时核对卷、文件标识和逻辑起点。下标相同不能证明命中。
- **失效。** 创建和数据写入请求都在提交给内核之前使整个缓存失效，覆盖提交成功但回复丢失的情况。单独截断后旧描述符受内核 EOF 检查，文件重新增长要经过写入。换代后新进程从空缓存开始。删除后仍被打开的文件和新建同名文件分别核对。
- **范围限制。** 此设计依赖单个文件服务和当前受控写入路径。若允许多个服务并行修改同一卷、外部改盘或新增绕过服务的写入路径，应先实现相应的失效协议。全清空也会牺牲不相关文件的热数据。

## 2　如何排除跳过服务的假象

[访存程序](../../read_path/readcache.c)为每个卷生成不同的 2,048 B 数据。每次读取先 `dup`，第一段用原描述符，后续用共享偏移的副本，再检查文件末尾和每一个字节。普通内核在两个架构各跑 1、3、8 核，保留换代前后 PID，关闭所有描述符后卸载，再用同一磁盘冷启动复读。

另在单核构建中用[独立计数器](../../read_path/readcount.c)分别统计内核收到的文件服务数据回复，以及文件服务调用 `fs_read_block` 的次数。计数区间排除打开、目录查找和输出。以下各栏是**向内核取块的调用次数**，包含元数据，无法据此推算物理 I/O 次数。两个架构结果相同，左为直接对照，右为候选。

| 每次均读 2 KiB | xv6 | ext2 | FAT32 |
|---|---:|---:|---:|
| 512 B 分段预热 | 8 → 8 | 16 → 16 | 11 → 11 |
| 1 KiB 分段重读 | 4 → 0 | 8 → 0 | 11 → 0 |
| 700 B 跨界重读 | 8 → 0 | 16 → 0 | 15 → 0 |
| 从原有描述符读取覆写结果 | 4 → 4 | 8 → 8 | 11 → 11 |
| 再次读取覆写结果 | 4 → 0 | 8 → 0 | 11 → 0 |
| 杀死并替换文件服务 | 5 → 5 | 8 → 8 | 11 → 11 |
| 截断为零再长回原长度 | 4 → 4 | 8 → 8 | 11 → 11 |
| 读重建后的同名文件 | 4 → 4 | 8 → 8 | 11 → 11 |
| 读删除前持有的旧文件 | 4 → 4 | 8 → 8 | 11 → 11 |
| 回收旧文件后再读新文件 | 4 → 2 | 8 → 4 | 11 → 0 |

两版在 1 KiB 分段重读时仍分别得到 2、2、4 次有效文件服务回复。最后一行的部分命中取决于两个文件映射到的缓存位置，不能假定每次回收都得到一样的命中率。

## 3　盘上已经写对，应用还会出错吗

[反例实验](../../read_path/cache.py)只在临时源码副本中去掉一处 `cached = 0`。先读入旧文件，再通过另一描述符覆写开头四字节为 `NEW!`。两个架构、三个后端共六次，原描述符均读回完整旧图案。停机后用独立解析器读三个卷，六次都得到 `NEW!` 和原来的后 2,044 B。正向构建全部读到新内容。

对归档的临时副本分别改动热读取块数、首次取块数、架构间计数、冷启动磁盘路径、换代记录、根分区内容、反例补丁和对照提交号，八次都被拒绝。另用宿主测试检查稀疏块冲突、带高位的不同标识和取块失败。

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

初次同时运行多套构建和模拟器时，两条 LoongArch 命令在相隔约一秒的时间先后达到 20 秒上限。第一条停在根卷 `fill 0`，第二条停在种子 7349 单核 FAT32 的第三次换代之后。保留 `first-attempts/` 下两个驱动日志、串口及提交号，不计作通过。错开启动后，未改变源码、时限和判据，重新执行 LoongArch 完整集成及两架构完整模型。能确认重跑通过，无法仅凭这两条日志确定超时根因。

| 资源成本 | RISC-V | LoongArch |
|---|---:|---:|
| 内核 ELF 装载段文件字节 | 93,472 | 154,360 |
| 内核 ELF 装载段内存字节 | 219,416 | 279,336 |
| 相对上一版的内核增量，含内嵌服务 | +608 B | +784 B |
| 文件服务映像占页，不含栈 | 4 → 8 | 5 → 9 |

其余四个服务的入口、可装载段地址、标志、长度和内容与上一版相同。相对于北航，`src/` 新增 8,069 行、删除 1,094 行，内核路径含共享头文件净增 3,634 行。每个 4 KiB 页按实际映像边界计算，不能仅用 ELF 文件长度估算用户进程的空间。

## 5　离线复核

在开发容器中的项目根目录运行，预留 2 GiB 临时空间。下列命令验证 2,095 份记录，核对各子实验的受测提交，复算文件操作、故障恢复、进程锁计数、读缓存一致性及资源成本。

```sh
set -eu
p=tests/evidence/proj7-readcache-1226/dual.tar.xz
echo "42a3f892168eb140482b3f6bf91a6b90194f9b3048d826c89ea656479d925ffe  $p" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p" "$d"
test "$(head -1 "$d/matrix/version")" = e841c4da0854b19acc23e07c4ff2af32af2b1867
bash tests/release/replay.sh "$d"
python3 tests/release/story.py "$d"
python3 tests/release/footprint.py "$d/footprint"
```

## 6　重新实跑

完整克隆可在开发容器里启动读缓存与进程槽对照，再按需执行其他项目。全套需要约 50 GiB 临时空间。无历史 ZIP 的普通演示、故障回放和集成步骤见[快速开始](../../../README.md#快速开始)。

```sh
set -eu
d=$(mktemp -d)
rev=e841c4da0854b19acc23e07c4ff2af32af2b1867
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

## 从无历史 ZIP 独立重建

[完整提交 `c811332`](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/c81133257e249706409c2bb6fcd8c6eaf7b4b78e) 连续两次导出相同的 ZIP，SHA-256 为 `05710ebe5e7ce2d118effc44ba117684a0e9d3715cdbdb36bf757688f554fc60`。在完整克隆中运行 `python3 tests/release/package.py c81133257e249706409c2bb6fcd8c6eaf7b4b78e /tmp/proj7-c811332.zip` 可复验此特定提交，目标文件须不存在。测试从解压的只读目录启动，运行期间断网。演示、六个实际退出时点、两架构 30 组回归及总集成通过。三次重建的生产目录 Git 树与 VERSION 一致。

[首次总输出](zip-console.txt)最终退出码为 1。RISC-V 八核、种子 14029 的[现场串口](zip-model-interleaved.txt)中，块服务发布就绪后的打印穿插在两条应用记录中。原复核器只接受完整独占一行的记录，因此九次预期换代只识别到七次。保留该次失败，没有拼接或改写来宾记录。

[第二次单独执行完整模型](zip-model-rerun.txt)仍用相同 ZIP。在全新输出目录执行 `bash tests/release/from-export.sh model /out/model`，两架构 18 组共 55,296 个操作、162 次换代均通过，最后再核对解压文件清单。两次输出只去除行尾空格。该版本仍可能偶发串口交错。后续[模型程序](../../fs_model/fsmodel.c)在换代后先让新进程真实读取根卷超级块，以一次有效回复作为打印前的同步点。
