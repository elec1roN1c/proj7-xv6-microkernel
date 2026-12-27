# FAT32 普通文件读取

本项从 #9 合入后的主线 `638ed5a` 独立开发。生产候选为 `045b162a98196ceb231e2dc7b28296cb6fb10b05`，对应 [Issue #10](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/10) 第一项。

VFS 在 inode 锁内沿 FAT 链找到当前簇，将簇内位置换算为设备 3 上的 1 KiB 块号和块内偏移。每笔请求在簇边界和缓存块边界截断，交给 `SVC_FS` 的操作码 3。文件服务通过现有受限缓存入口取数据，缓存未命中时由 `SVC_BLOCK` 完成数据读。应用返回后在同一把 inode 锁下更新共享偏移。路径查找、FAT 链解析、目录和写入继续由 VFS 后端处理。

两种架构均用三核 QEMU 运行普通内核和观测内核。冷启动重开 `rt.bin` 后读回 `NEXTDATA`，应用、文件服务、块服务的 PID 分别为 9、6、5。请求读取设备 3 的块 1041，从块内偏移 512 读 8 字节。块服务完成同一块后应用返回 8，EOF 返回 0，无文件服务请求、块读、块写或其他设备 I/O。

跨簇用例交替分配两个文件的簇。先从原描述符读 509 字节，再用 `dup` 别名在偏移 509 读 522 字节。请求分别读块 1042、1043、1044 的 3、512、7 字节。切回原描述符只剩 9 字节，别名随后返回 EOF。测试逐字节核对 1,040 字节文件的内容，并核对第二次冷读确实经过三个不同的映射。原主线能读回内容，但因没有文件服务请求被判定器拒绝。

两架构的 FAT32 专项、服务回归和三后端普通/观测内核对照均通过。

| 架构 | 冷读与跨簇串口 | 路径统计 | 构建输入 |
| --- | --- | --- | --- |
| RISC-V | [串口](../tests/evidence/proj7-b-fat32-read/riscv-cold.txt) | [统计](../tests/evidence/proj7-b-fat32-read/riscv-routes.csv) | [提交与镜像校验](../tests/evidence/proj7-b-fat32-read/riscv-revision.txt) |
| LoongArch | [串口](../tests/evidence/proj7-b-fat32-read/loongarch-cold.txt) | [统计](../tests/evidence/proj7-b-fat32-read/loongarch-routes.csv) | [提交与镜像校验](../tests/evidence/proj7-b-fat32-read/loongarch-revision.txt) |

在分支检出目录用项目开发容器、Python 3.12 和两套工具链复跑。

```sh
out=$(mktemp -d)
for arch in riscv loongarch; do
  python3 tests/backend_route/run.py 045b162 "$out/$arch" --arch "$arch" || exit 1
  python3 tests/service/check_fat32_read_route.py "$out/$arch" || exit 1
  python3 tests/service/check_ext2_read_route.py "$out/$arch" || exit 1
done
```

Codex 辅助实现、测试和整理结果。上表为 B 分支实测，待 A 独立审阅。
