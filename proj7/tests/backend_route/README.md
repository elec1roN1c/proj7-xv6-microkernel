# 三后端文件路径验收

**12 月 17 日候选**　读取 op 1、4、5 分别代表 xv6、ext2、FAT32。挂载盘原地覆写使用 17929、17930，消息传文件标识、逻辑偏移和长度。服务提出的卷内字节位置记录在 `route target`，ext2 首写的卷内块号记录在 `route claim`。使用当前检出和 `--create-exits` 跑全部检查。[双端验收](../evidence/proj7-a-fs-1217/README.md)。以下旧版操作码和复现步骤对应各自历史提交。

在已合入 #9 及本目录的主线检出中，用项目开发容器运行。需要 Python 3.12、Git、交叉编译器和 QEMU。输出目录必须尚不存在。省略 `--arch` 时使用 RISC-V。复验合并时的结果可把 `HEAD` 换成 `725e624`。

```sh
for arch in riscv loongarch; do
  python3 tests/backend_route/run.py HEAD "/tmp/route-$arch" --arch "$arch" &&
  python3 tests/service/check_ext2_read_route.py "/tmp/route-$arch" || exit 1
done
```

第一条命令从目标提交解出 `src`，仅在临时目录加入测试应用，编译普通内核和带链接包装的观测内核。每种后端各用两份全新磁盘。每份先创建文件、写入 `seedDATA`、关闭重读并检查 EOF，再原地覆写前四字节，关机后用同一磁盘冷启动并核对 `NEXTDATA` 与 EOF。两种内核的应用返回值必须一致。第二条命令来自 #9，另行断言 ext2 冷读的 PID、设备、数据块号、成功回复以及 EOF 零请求、零 I/O。

- `revision.txt` 记录提交、架构和初始镜像哈希。每架构的原始工作负载有 12 份串口，`kernel-route-*` 为带观测的运行。
- `routes.csv` 每架构 42 行。每个后端首次启动 10 行、冷启动 4 行。空的 `fs_received` 表示该阶段未观测到应用送达文件服务的请求。操作码 `2` 对应 `SVC_FS_READ_EXT2`。
- `block_reads`、`block_writes` 只统计该阶段目标设备已成功回复的 1 KiB 请求。`block_from_fs` 是其中由文件服务发起的数量，`other_device_io` 单列异设备完成数。缓存命中可以没有块读取。包装器仅覆盖应用和文件服务进程经 `kipc_guarded` 送出的上述操作。
- 应用读写正确、文件服务收到请求、块服务完成 I/O 分别判断。表中没有请求的操作需要结合源码判断归属。更换候选后建议按阶段比较，PID 和块号可随镜像变化。

### 跨簇读的 FAT 块为什么可能提前出现

用 `python3 tests/service/test_fat32_read_route.py "$out"` 复核运行目录及被刻意改动的副本。对本测试的小文件，根簇和跨簇链位于同一 FAT 块。旧版在偏移 512 处先读表再读数据。加入用户态挂载判断后，`SVC_FS_MOUNT` 必须先由文件服务收到，随后由它读引导块和该 FAT 块，才能报告挂载成功。跨簇时只需再取两个数据块。两条路径都核对服务进程、设备号、块号、完成状态和跨簇读的三个偏移，缺少 FAT 完成或重复计入都会失败。

## #17 创建、首写和覆写复验

在包含第二步测试的检出中执行。先跑 riscv，再把架构替换为 loongarch。输出目录由脚本创建。

```sh
arch=riscv
out=$(mktemp -d)
python3 tests/backend_route/run.py HEAD "$out/files" --arch "$arch" --create-exits
python3 tests/ext2_overwrite/run.py "$arch" HEAD "$out/fat" --backend fat32
python3 tests/ext2_overwrite/run.py "$arch" HEAD "$out/ext"
```

默认运行再增加 6 份普通内核串口，分别在三个卷首写后单独重启，检查 `seedDATA` 和 EOF。加 `--create-exits` 再增加 6 份退出与重启串口，并自动运行两个冷读、覆写和创建判定器。所有额外用例均单独记录，表仍为 42 行。旧候选负对照不加该选项，生成表后单独运行 `python3 tests/service/check_create_route.py "$out/files"`。

`fs_received` 的 17925、17926 对应 ext2、FAT32 覆写。17927 是创建，17928 是首写。创建消息依次记录设备、父目录 inode、14 字节的固定名称字段，首写记录设备、文件 inode 和字节数。映射覆写记录块号、块内偏移和字节数。每次新操作接收前打印内核 IPC token。具体记录和已知限制见[三后端创建、首写验证](../../docs/proj7-b-create-first-write.md)。
