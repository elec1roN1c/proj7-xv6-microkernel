# 三后端文件路径验收

在已合入 #9 及本目录的主线检出中，用项目开发容器运行。需要 Python 3.12、Git、交叉编译器和 QEMU。输出目录必须尚不存在。省略 `--arch` 时使用 RISC-V。复验合并时的结果可把 `HEAD` 换成 `725e624`。

```sh
for arch in riscv loongarch; do
  python3 tests/backend_route/run.py HEAD "/tmp/route-$arch" --arch "$arch" &&
  python3 tests/service/check_ext2_read_route.py "/tmp/route-$arch" || exit 1
done
```

第一条命令从目标提交解出 `src`，仅在临时目录加入测试应用，编译普通内核和带链接包装的观测内核。每种后端各用两份全新磁盘。每份先创建文件、写入 `seedDATA`、关闭重读并检查 EOF，再原地覆写前四字节，关机后用同一磁盘冷启动并核对 `NEXTDATA` 与 EOF。两种内核的应用返回值必须一致。第二条命令来自 #9，另行断言 ext2 冷读的 PID、设备、数据块号、成功回复以及 EOF 零请求、零 I/O。

- `revision.txt` 记录提交、架构和初始镜像哈希。每架构有 12 份串口，`kernel-route-*` 为带观测的运行。
- `routes.csv` 每架构 42 行。每个后端首次启动 10 行、冷启动 4 行。空的 `fs_received` 表示该阶段未观测到应用送达文件服务的请求。操作码 `2` 对应 `SVC_FS_READ_EXT2`。
- `block_reads`、`block_writes` 只统计该阶段目标设备已成功回复的 1 KiB 请求。`block_from_fs` 是其中由文件服务发起的数量，`other_device_io` 单列异设备完成数。缓存命中可以没有块读取。包装器仅覆盖应用和文件服务进程经 `kipc_guarded` 送出的上述操作。
- 应用读写正确、文件服务收到请求、块服务完成 I/O 分别判断。表中没有请求的操作需要结合源码判断归属。更换候选后建议按阶段比较，PID 和块号可随镜像变化。
