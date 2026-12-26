# 双架构统一验收 · 2026-12-26

生产提交 [5795bdf](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/5795bdfdc6c0e1e5f87145f52e3d8780ea09ada9)，`src/` 树 `9ad1476bcc9cbbc63a8cd4ce11600367bd33cfcd`。两个完整标识见 [version](version)，分别对应归档的 `matrix/version` 两行。实际来宾一律从固定提交的 `src/` 构建。主归档中的测试程序以 [545dd02](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/545dd02ab74fb884c0f2c48146a904643353b790) 为准，其中的路径探针与上一轮不同，生产树未变。基础矩阵按脚本从生产提交直接导出，未加载新探针。前后对照中的历史实现单独标明。

## 核对结果

| 项目 | RISC-V 与 LoongArch 的结果 | 解压后查看 |
|---|---|---|
| 默认构建 | 共 30/30 套。每架构 11 组基线、3 组服务和 1 组完整上游测试。63 快、6 慢按原顺序执行。各 5 个服务映像精确匹配，7 个损坏映像反例均被拒绝 | `matrix/`、`images.log`、`demo.log` |
| 文件路径与三卷 | 两端均完成打开、读写、关闭重开、执行、目录枚举、满盘和 inode 耗尽。应用结果与服务 PID、设备请求、停机镜像交叉检查 | `{arch}/files/routes.csv`、`lookup/`、`stream/`、`capacity/`、`inodes/` |
| 目录扩容与分配 | 三卷在无空间时拒绝且无设备写。释放后可新增目录、建文件和建立支持的硬链接。默认及交换块位置的两种合法提案成功，4 类错误提案均零写，复启复核 | `{arch}/directories/`、`proposals/`、`ext2/` |
| 服务与恢复 | 每架构 3 个单写窗口、14 个双写者用例、文件与块服务级联退出、服务停滞、5 个增长及 6 个整页追加冷启动点。普通内核完成三卷演示和块服务换代 | `{arch}/root/`、`writers/`、`cascade/`、`stall*/`、`redo-*/`、`demo/` |
| 三卷文件模型 | 每架构 3 个种子 × 1、3、8 核。合计 18 组、55,296 步、1,248,348 B 读回、6,768 次预期拒绝、162 次服务替换。6 份改坏的输入被拒绝 | `model/`、`model.log` |
| FAT32 恢复 | 每架构 104 个写入前缀，合计 208 个。两端均重现种子 32817 的第 951 步并回收 39 个簇。257 个同级目录及末目录子文件、错误记录拒挂、同名槽复用均通过 | `orphans/`、`runs/`、`incident/`、`wide/`、`cost/` |
| 可选合并提交 | 每架构整块 ACK 12 个、扇区 ACK 16 个主场景，各加 7 个共享描述符对照。两种配置合计 84 个。另有每架构 7 个收据槽场景。复用断言包含在原用例内 | `paired/{arch}/{whole,sector,slots}` |
| 其他对照 | 进程槽复用、16 条块中断交接路径、三卷读缓存、挂载检查、容量与换代、内核和服务装载段 | `procslots/`、`handoff/`、`readcache/`、`volume/`、`geometry/`、`footprint/` |

`{arch}` 取 `riscv` 或 `loongarch`。同一行省略的架构前缀沿用前一项。总集成和专项会覆盖相同路径，不能把各行相加当作独立测试数。默认单槽，不把实验开关计入默认能力。

### 怎样复核 ext2 分配竞争

在两种架构的 `ext2/race.log` 中，第一次写入选中块 164，建目录随后占用它。第二次必须使用不同令牌选择 165。复核器限制提交只能出现一次，确认没有把旧目标当作数据块，验证服务接替以及别名追加的最后一个字节。冷读结果为 `race-ok!`。检查 `race.ext2`、`removed.ext2` 与 `claim.ext2` 时分别执行 `e2fsck -fn`，另从目录计数、inode、位图和设备轨迹独立验证。两端各用重复提交、旧令牌、改坏追加字节、拒绝时写盘和未释放目录五个反例检查复核器。

### 主归档中两类失败如何处理

- 第一次两端都在 `lookup walk` 报错，见 `failures/{arch}.log` 和同名目录的串口。四次查找之后，文件服务为硬链接的目标名字选槽，内核锁内做最后的重名检查。旧探针拦下这一步。测试内核现在仅在当前来宾、同一父目录、名字 `b`、服务先返回偏移 32 时允许一次锁内查重。原有 44 次路径回复仍须按序匹配，新增两条独立事件。保留首次失败记录，两架构各拒绝 9 类错误事件后完成从头复跑。见[路径测试](../../ext2_lookup/README.md)。
- 容量对照第一次在内存临时目录运行，QEMU 因 143,301 个扇区的镜像与宿主请求对齐不符而拒绝启动。见 `failures/geometry/`。改用 WSL 的 ext4 临时目录，保持原扇区数、三核与 `directsync`，两个架构均核对 143,264 和 143,301 两种容量。旧 LoongArch 对照仍返回零，新版在驱动换代前后均正确。

### 为什么大文件冷读正确仍判失败

从交付预演包 `98219c7` 复跑时，LoongArch 在 ext2 二级间接块实验中写完、冷读成功，270 个数据块共 275,493 字节与独立模型一致。但接收和准入日志只有 272 与 249 条，正常各应有 275 条。这次总集成判失败。原始输出和停机分区保存在[跨块写入补充归档](stream-traces.tar.xz)的 `initial/`。导出脚本的临时提交号只在该次运行有效，`export.log` 记录了其与生产树的对应关系。

内核 `printf` 的 4 KiB 环形队列满时允许丢字节。为验证这种解释，在**一次性诊断副本**中让控制台读完 1,600 字节后暂停 30 个时钟刻度，输出丢字节计数。两端旧探针各留下 53 条接收、52 条准入，丢 23,097 个字节。原始故障没有计数器，无法据此推定它实际丢了多少。修正后的[测试探针](../../stream_write/probe.c)在接收返回后用阻塞写送出行尾，等待控制台读完已有输出，再让文件服务处理下一段。相同压力下两端丢失均为零，逐条核验通过。探针只用于功能测试，未改正式控制台，未计入性能对照。

补充归档内有 68 项及清单。`old/`、`new/` 按上文施压，`diagnostic.diff` 仅记录这次诊断与生产版的差异。`normal/` 是固定 `5795bdf`、不加诊断延迟的两端复跑。核验器必须拒绝原失败记录和两个旧探针对照，复核新探针全部令牌、偏移、落点、数据及普通内核冷读。通过[整包复核](../../release/verify_delivery.sh)可同时检查本归档、原主验收和性能归档。

### 恢复边界

FAT32 切点按每架构的删除后追加 24、跨空洞写 26、回收中再次中断 11、单簇 5、整扇区 5、跨扇区五段链 18、反向碎片链 15 计算。标记卷连续 1、2、8 簇的删除与最后关闭均为 2 + 3 笔 1 KiB 设备写。未标记卷另计。恢复假设已完成的写按序生效，未验证扇区撕裂、缓存重排、真实硬件断电或任意元数据事务。文件模型在调用之间替换服务，调用内部故障由专项另测。上轮的超时与失败控制保留在[历史证据](../proj7-orphan-1226/README.md)，不算入本轮。

## 从归档重放

在开发容器项目根目录运行，使用 Python 3.12 和 e2fsprogs。预留 3 GiB。归档含 3,932 份文件和一份散列清单。相同内容按硬链接保存，解压后请只读使用。单写、双写、配对与块测试保留根分区前 2,000 KiB，流式写入保留独立分区快照，其他分区按各测试原格式保存。控制台包装的退出码单列，临时目录占用统计不入包。

```sh
set -eu
p=tests/evidence/proj7-acceptance-1226
echo "d65ed00735d230084be79ccc7eea4a29783366ea858ae6c9d403e78f6ce2da15  $p/dual.tar.xz" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p/dual.tar.xz" "$d"
cmp "$p/version" "$d/matrix/version"
bash tests/release/replay.sh "$d"
python3 tests/release/story.py "$d" --check
```

## 重新启动来宾

需要包含历史提交的完整克隆，使用当前分支的验收程序。文件模型单独串行运行。容量专项的 `TMPDIR` 使用支持 512 B 对齐的原生磁盘目录。

```sh
set -eu
rev=$(head -1 tests/evidence/proj7-acceptance-1226/version)
d=$(mktemp -d)
bash tests/release/matrix.sh "$rev" "$d/matrix"
for a in riscv loongarch; do
  python3 tests/integration/run.py "$a" "$rev" "$d/$a" --ack --two-writers
  python3 tests/ext2_lookup/test_walk.py "$d/$a/lookup"
  python3 tests/capacity/run.py "$a" "$rev" "$d/$a/directories" --directories
  python3 tests/capacity/audit_dirs.py "$d/$a/directories"
  python3 tests/capacity/run.py "$a" "$rev" "$d/$a/proposals" --proposals
  python3 tests/capacity/audit_proposals.py "$d/$a/proposals"
  python3 tests/integration/run_pair.py "$a" "$rev" "$d/paired/$a/whole" --placement
  python3 tests/integration/run_pair.py "$a" "$rev" "$d/paired/$a/sector" --placement --sector-ack
  python3 tests/integration/run_slots.py "$a" "$rev" "$d/paired/$a/slots" --sector-ack
  python3 tests/fs_model/run.py "$a" "$rev" "$d/model/$a"
done
python3 tests/fs_model/audit.py --full "$d/model/riscv" "$d/model/loongarch"
for t in run runs wide incident cost; do
  python3 "tests/fat_orphans/$t.py" "$d/fat-$t" --build "$rev"
done
python3 tests/block_svc/geometry.py "$d/geometry" --build "$rev"
```

无 Git 历史的 ZIP 先核对根目录 `VERSION`、`SHA256SUMS`，用 [from-export.sh](../../release/from-export.sh) 的 `demo`、`matrix`、`integration`、`model` 和 `incident` 模式分别指定新目录。脚本创建的临时提交号不同，所用的生产树须与 `VERSION` 一致。
