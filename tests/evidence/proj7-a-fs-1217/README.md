# A 独立验证文件服务迁移

## 读取

回退基准 `dc4a927`。在测试镜像中让 ext2 旧映射入口返回失败，基准双端均在 274432 处无法读取 LASTmore。切到 `674c94f` 后两端通过，见 [ext2 对照](ext2.tar.gz)。在 FAT32 迁移之前，拒绝原映射入口后，`28924cd` 两端的 /fat/go 装载均在偏移 0 处失败，见 [读取验收包](reads.tar.gz) 的 fatdeny。拒绝逻辑只链接到测试镜像，写入保留单独授权。

双端集成用 `fa26b4b` 的生产源码和检查器，补充主机和反例测试用 `7850941`。每端均跑普通和带探针的镜像。FAT32 冷读、跨簇和 ELF 的首簇、表和数据块根据停机分区重算。偏移 509 起的 522 字节由 3、512、7 字节组成，后两片由文件服务发起 FAT 或数据块读。dup 共享偏移后余 9 字节，EOF 无额外请求。验收包省略编译日志和运行整盘，含串口、路由表和独立分区。解包后在解包目录执行 `sha256sum -c final2.sha256`。

在开发容器检出 `7850941`，于仓库根目录执行以下命令。建议留 20 GiB 空间。

```sh
set -eu
unset CPPFLAGS
out=$(mktemp -d)
cc -Wall -Werror -fno-builtin -Isrc -fsanitize=undefined,bounds tests/ext2_user_map/service.c -o "$out/service"
"$out/service"
for a in riscv loongarch; do
  python3 tests/integration/run.py "$a" fa26b4b "$out/$a" --ack --two-writers
  python3 tests/service/test_fat32_read_route.py "$out/$a/files"
done
```

范围限普通文件和 ELF 的服务读路径。内核仍负责打开文件、获取 inode、文件长度、锁、缓存和截断，启动阶段与目录路径另计。ext2 支持当前 1 KiB 单组镜像到二级间接块。FAT32 使用 512 字节扇区，簇链暂按每次请求从头遍历，单次遍历复用同一块的 FAT 表项。极长或高度碎片化文件可能出现二次增长，尚未测量大文件性能。检测越界、提前结束、自环和回到起始簇，未覆盖任意多节点环。读取块 0 仅放行已注册文件服务对 FAT32 引导记录的请求。

## 已分配区间的原地覆写

在 `a54c2b8` 运行同一双端集成命令，候选也指定 `a54c2b8`。生产代码为 `2a7193e`。[验收包](overwrites.tar.gz) 解包后运行 `sha256sum -c writegate.sha256`。检查 `files/kernel-route-*-new.txt` 内的 route fs、route target 和 route blk。FAT32 偏移 509 和 512 的逻辑写入分别命中卷内字节 1067517 和 1068032，停机分区复算一致。

服务接收 ext2 操作码 17929 或 FAT32 操作码 17930，参数是文件标识、逻辑偏移、长度和零。内核在持有 inode 锁期间独立固定允许写入的范围。服务按文件系统格式提出位置，内核先比较完整 64 位位置，再向 IPC 核对原始消息和一次性数据。原物理位置协议 17925 和 17926 停用。内核仍计算授权映射，不能声称已移除内核写映射。

每端每后端六种场景为普通写、观测写、接收后提交前退出、写后回复前退出、目标低位改变、目标高位改变。后两种在测试镜像中改变提交位置，要求返回失败、无块写、别名偏移保持、重开及冷启动内容未变。该保证限 ext2 已分配单块内覆写和 FAT32 的单次分片，跨片写入仍可能部分完成。

## ext2 首写选块与复验

生产代码 `fd465e9`，完整集成候选 `bfde59c`，两者 `src` 树均为 `c07ae5c41bed4a4d28e53594e47e989a8e6612c8`。[首写验收包](allocation.tar.gz) 解包后执行 `sha256sum -c alloc2.sha256`。包内的 preclaim 是迁移前的失败对照。当时首写没有提议块号，内核仍自行分配，因而未满足新协议。

1. 在当前单块组镜像上，svcfs 读取空文件的磁盘 inode 和块位图，提交候选块号。内核验证原始 IPC、文件身份、文件仍为空、设备边界及保留区。在分配锁内只检查候选位。若已被占用，向调用方返回失败，不在内核改选其他块。
2. 在分配测试中，先为原文件分配块 164，再对第二个文件的首写依次注入 0、组描述符块 2、已占用块 164 和带高位的 4294967461。两端均拒绝这四次请求，未产生块写，文件仍为空。合法重试分配 165，检查两个 inode、位图、数据和零填充，冷启动再读两个文件。两端各两份停机分区均通过只读 `e2fsck -fn` 检查。
3. 在 8 字节 seedDATA 用例中，两端的 `files/routes.csv` 均从覆写节点的 2 读 6 写变为 2 读 5 写。新分配块的清零和写入合并为一次块写。块计数只覆盖此次请求的成功完成，不代表吞吐、延迟或掉电原子性。

复验时在开发容器检出 `bfde59c`，使用以下命令。完整回归建议将两个架构分别放到独立容器，避免上游完整用户测试脚本结束一个架构时终止另一个 QEMU。

```sh
set -eu
unset CPPFLAGS
out=$(mktemp -d)
for a in riscv loongarch; do
  python3 tests/integration/run.py "$a" bfde59c "$out/$a" --ack --two-writers
  python3 tests/service/test_fat32_read_route.py "$out/$a/files"
  e2fsck -fn "$out/$a/ext2/claim.ext2"
  e2fsck -fn "$out/$a/files/kernel-route-ext2-cold.ext2"
done
```

内核仍持有分配锁并更新位图、计数器和 inode。首写只覆盖空文件在偏移零的第一片，最长 1024 字节。后续扩展、目录分配、路径解析、日志、挂载和缓存仍有内核决策。FAT32 在创建时分配首簇，不能套用 ext2 的首写方案。

## 最终源码回归

[回归包](regression.tar.gz) 中的 version 固定生产提交和源码树。解包后执行 `sha256sum -c manifest.sha256`，查看 summary.txt 与各项串口。按 `tests/run_all.sh` 的 22 个目标在独立导出目录分别执行 `make <目标>` 和 `make run`，另跑两端 `tests/block_svc/run.sh`、`tests/console_svc/run.sh`、`tests/service/run.sh` 和 `tests/full_usertests.sh`，30 个任务全部通过。完整用户测试每端 69 项。第一次在同一容器并发执行完整用户测试，RISC-V 结束时脚本清理了仍在运行的 LoongArch QEMU。该轮不计入，两端均采用独立容器的完整日志。这里逐项验收，没有把并行运行称为单次 make verify-all。

## 并发选块与目录计数

[对照与修正记录](collision.tar.gz) 解包后用 `sha256sum -c racegate.sha256` 验证。prerace 为 `76a6505` 旧版失败对照。测试在服务选块后暂缓其提交，让子进程执行真实 mkdir。两端原版均保护了目录，但写入返回 -1。自 `807f15e` 起，仅在分配锁内确认候选位已被占用、尚未写入任何字节时，允许同一份数据换一个 IPC 请求编号重新选块一次。第二次冲突直接失败，不能按超时或丢回复推断应重写。

racegate 是 `e77ba81` 的双端集成。子进程创建目录占用 164，服务重新选择 165。测试在第二次提交后、回复前终止服务，换代后通过共享描述符追加叹号，重启读回 race-ok!。该阶段的只读磁盘检查暴露了目录计数偏少，保留失败日志。dircount 是 `2406610` 的双端修正专项，分配和释放目录 inode 时同步组描述符计数，包含创建失败回滚。两个架构分别检查创建后及删除后的分区，四次 e2fsck 均通过。

## 只读打开时的 ext2 目录查询

`431b8bf`、`7a72173` 和 `cdd7f1e` 的生产源码树均为 `cf8ea032c6b513c7565242dee9a872bfcb96127a`。双端集成运行 `7a72173`，离线检查增加了 `cdd7f1e` 的逐条核对。[375 项集成归档](lookup.tar.gz) 解包后运行 `sha256sum -c lookupgate.sha256`。[108 项回归归档](lookup-regression.tar.gz) 解包后运行 `sha256sum -c manifest.sha256`。回归使用独立导出目录，完整用户测试按架构分容器。两端都包含 11 个基线与挂载测试、完整用户测试、块服务、控制台和服务专项。

- **旧路径禁用**　测试镜像拒绝只读打开时对 ext2 普通分量的旧查询。旧版 `e77ba81` 在目录 2 失败，对照串口在 oldlookup。新版在三块目录中优先选择精确的 14 字节名字，找不到精确项才使用长名别名。验证相对路径、嵌套目录、挂载根的上级和不存在的名字。
- **换代与回复**　第一次在回复前停服，替代进程用新 token 查同一目录。第 3 至 6 次返回时分别修改父 inode、目录大小、设备和结果 inode 的高位，四次打开都须失败。每端从 fixture.ext2 独立读取目录及文件编号，核对 14 次注入前回复，另拒绝 31 组变异。主机测试覆盖目录项长度、越界块、目录大小、删除项以及别名优先级。
- **职责边界**　内核持有共享 I/O 门和父目录锁，先于日志事务获取 I/O 门。服务只通过缓存接口读取元数据，不能递归发起 open。内核保留路径拆分、挂载穿越、点和双点、inode 引用及范围校验。返回的卷内有效 inode 仍依赖文件服务正确选取。测试不证明能抵御任意错误的有效编号。创建、读写方式打开、exec 的路径查找和其他卷的目录查询未纳入此版本。将只读打开加入共享 I/O 门可能增加写负载下的等待。

在开发容器检出 `cdd7f1e` 或对应分支，运行下列命令。旧版对照可将独立目录测试的候选换为 `e77ba81`。

```sh
set -eu
unset CPPFLAGS
out=$(mktemp -d)
for arch in riscv loongarch; do
  python3 tests/ext2_lookup/run.py "$arch" HEAD "$out/$arch"
  python3 tests/ext2_lookup/audit.py "$out/$arch"
  e2fsck -fn "$out/$arch/fixture.ext2"
done
```

## FAT32 只读目录项

`4b8902c` 分项回归与 `5ee5429` 双架构集成的生产树均为 `d412afce66c67092277debff0992aa09645b84fa`。分别解包 [30 项回归](fat-regression.tar.gz) 和 [双架构集成](fatlookup.tar.gz)，执行 `sha256sum -c manifest.sha256` 和 `sha256sum -c fatgate.sha256`。检出 `84f43bb` 后按上节运行独立目录测试，或按[总集成说明](../../integration/README.md)加 `--ack --two-writers`。旧版对照仅将独立测试目标改为 `baee0ac`，两端均出现 lookup denied 2，随后无法打开 /fat/longfilename.txt，串口保存在 oldfat。

测试内核拒绝 ext2 和 FAT32 普通只读分量的旧查询。FAT32 首次回复前停服，替换后用新 token 重试。依次改坏父簇、保留位、设备、结果首簇和目录项对齐，五次打开均应失败。每端根据停机卷及 FAT 链重算 14 个原始结果，逐项检查父簇、目录项偏移及首簇。第 17 个子目录项位于下一簇，删除后先查无此项，再重建并读取 Z，重启后核对原始卷。冷、热重开均须有 op 7，创建与首写被打断后也须由替代进程接收查询。

内核从返回位置复读一项，检查数据区范围、对齐、有效标志和簇号，再引用 inode。目录归属和名字选择仍依赖受信文件服务。长名延用基线 ASCII、14 字节分量规则，创建和删除仍限短名。主机用 `tests/ext2_user_map/service.c` 补测校验和、非法序号、跨不相邻簇的长名、短名优先和读取失败。仅覆盖测试卷与上述情况，未证明任意损坏卷均可恢复。

## 三卷只读目录查询

生产 `d1b5e26`、集成 `b187296`、主机专项 `0e1e316` 和性能脚本 `d8085a3` 对应同一生产树 `1fdeaf252e0640cf54bedd624c33e2701eaad58a`。解包 [405 项集成与性能记录](rootlookup.tar.gz)，执行 `sha256sum -c rootgate.sha256`。解包 [108 项分项回归记录](root-regression.tar.gz)，执行 `sha256sum -c manifest.sha256`。两端均以三核 QEMU 跑集成，覆盖 ACK、双写者退出、12 次创建和首写退出、三卷 42 行路由表、7 行 ELF、两种挂载盘覆写和块服务换代。归档省略运行整盘和大部分编译日志。

| 只读重开 | 应用路径 | 预期文件服务操作顺序 |
| --- | --- | --- |
| xv6 | /rt.bin | 8，根目录匹配文件 |
| ext2 | /rtmnt/rt.bin | 8 查挂载点，6 在挂载卷匹配文件 |
| FAT32 | /rtmnt/rt.bin | 8 查挂载点，7 在挂载卷匹配文件 |

- **根盘对照**　用新测试运行 `5ee5429`，普通内核通过，在拒绝只读普通分量旧查询的测试内核中，两端都出现 lookup denied 1 随后 /README 打开失败，见 oldroot。新版测试内核能完成三卷用例。根盘首次回复前终止服务，重试必须更换进程和 token。对父编号、大小、设备、结果编号分别改高位时应用须失败。
- **独立核对**　从停机的 fixture.xv6 读超级块、inode 表和目录数据，确认删除的硬链接消失，14 字节名字位于子目录偏移 1040。每端核对专用根盘测试中的 11 次回复、ext2 的 14 次及 FAT32 的 14 次，拒绝 25、31、31 组记录变异。后续穿越挂载点的根盘请求另由路由表和创建换代检查覆盖。主机测试另构造跨 12 个直接块的目录，验证一级间接块、越界结果、目录长度、错误类型和读取失败。
- **范围**　仅普通应用的 `open(path, O_RDONLY)` 非点分量由文件服务匹配。内核仍拆分路径、穿越挂载点、处理点与双点、管理 inode、持有父目录锁及共享 I/O 门。创建、删除、读写方式打开、exec 找路径和目录列举仍有内核实现。目录回复依赖受信服务选对卷内有效对象。测试不代表任意错误回复均可识别。

## 只读打开与关闭的成本

`e77ba81` 为三卷目录查询迁移前的团队版本，`b187296` 为迁移后版本。每种架构使用相同的应用二进制、一份初始磁盘的独立副本和单核 QEMU。运行时未并行执行其他项目测试。每端 6 对独立启动，交替先后版本并轮换文件系统顺序。每个批次预热并核对首字节，再由主机计时 2048 次打开和关闭，计时结束再次核对内容。计时包含首尾串口同步，不含启动、挂载和校验读取。表中为各版本 6 个批次均摊耗时的中位数，单位为微秒。变化按未舍入的中位数计算。

| 架构 | 文件系统 | 迁移前 | 迁移后 | 耗时变化 |
| --- | --- | ---: | ---: | ---: |
| RISC-V | xv6 | 172.49 | 320.61 | +85.9% |
| RISC-V | ext2 | 377.63 | 552.05 | +46.2% |
| RISC-V | FAT32 | 382.34 | 493.49 | +29.1% |
| LoongArch | xv6 | 62.03 | 136.78 | +120.5% |
| LoongArch | ext2 | 127.47 | 251.03 | +96.9% |
| LoongArch | FAT32 | 127.54 | 219.51 | +72.1% |

全部 36 对均变慢，72 个计时批次的 QEMU 块设备读写计数均无增量。见 openbench 下每端的 samples.csv、identity.json、串口及 openbench.log。不同卷使用不同路径和名字，仅做同卷同架构的前后对照。试验测得包括共享 I/O 门、IPC、元数据缓存访问和文件服务计算在内的总变化。尚未区分各项占比，不能外推到冷读、大文件吞吐、尾延迟或真机。

在开发容器检出 `d8085a3`，在仓库根目录串行执行。需要保留对照提交。分项回归范围按归档中的 list，完整用户测试与其他任务隔离。

```sh
set -eu
out=$(mktemp -d)
for a in riscv loongarch; do
  python3 tests/integration/run.py "$a" b187296 "$out/$a" --ack --two-writers
  python3 tests/service/test_fat32_read_route.py "$out/$a/files"
  e2fsck -fn "$out/$a/ext2/claim.ext2"
  e2fsck -fn "$out/$a/files/kernel-route-ext2-cold.ext2"
  e2fsck -fn "$out/$a/lookup/fixture.ext2"
done
for a in riscv loongarch; do
  python3 tests/ext2_lookup/bench.py "$a" e77ba81 b187296 "$out/bench-$a"
done
```

## 根盘打开的分项对照

[79 项记录与复核脚本](root-cost.tar.gz) 解包后运行 `sha256sum -c cost.sha256` 和 `python3 check-cost.py`。在开发容器检出 `be7c9a5`，从仓库根目录运行以下命令重做实验。

```sh
set -eu
out=$(mktemp -d)
for a in riscv loongarch; do
  python3 tests/ext2_lookup/cost.py "$a" b187296 "$out/$a"
done
```

从同一生产版本分别导出四套临时镜像。plain 用原内核查目录且只读打开不取共享门，gate 用内核查目录并取共享门，memo 保留共享门、IPC、名字传输和服务回复，首次查到 /README 后只对该固定名字复用结果，full 运行完整生产实现。memo 限定在无修改的测试窗口，没有失效协议，禁止用作生产实现。四个版本的应用和初始磁盘一致，每端 8 轮，每版在四个执行位置各出现两次。64 批均核对读回内容和设备计数，每批 2048 次热缓存打开及关闭，计时区间内均无设备读写增量。

| 单次均摊耗时中位数，微秒 | plain | gate | memo | full |
| --- | ---: | ---: | ---: | ---: |
| RISC-V | 157.88 | 157.44 | 248.25 | 290.31 |
| LoongArch | 56.75 | 59.02 | 102.91 | 129.62 |

按同轮先相减再取中位数。gate 减 plain 分别为 −1.22 和 +1.76 微秒，RISC-V 仅 4/8 轮为正。memo 减 gate 为 +91.43 和 +43.96 微秒，full 减 memo 为 +43.58 和 +26.41 微秒，后两组每端均 8/8 轮为正。memo 与 gate 的差还包含匹配方式变化、调度和服务调用，不能全部归为 IPC 耗时。full 与 memo 之差反映了重新读取缓存元数据和扫描目录等操作的综合代价。这里只测一个稳定名字，不能估计并发下等待写门的代价，也不能与上一节不同批次的绝对值直接相减。

下一项实验优先拆分名字传输和服务调度，保留当前共享门、换代检查和目录锁。对新旧实现采用同一磁盘和配对顺序。通过双架构三卷、删除重建、卸载重挂以及换代回归后再考虑进入候选。
