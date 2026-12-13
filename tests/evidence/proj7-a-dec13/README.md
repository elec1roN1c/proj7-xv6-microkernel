# 12 月 13 日三项改动的联合验收

已按 #14、#12、#13 顺序合入主线 [7141cc4](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/7141cc4dc4b0780b395c2e941d2fd4f7f35fa0be)，完整 Git 树 `299f5e21cff21413439b9930fcedd93165fc73db` 与临时组合提交逐文件相同。全量回归 22/22，两架构的块服务、挂载卷执行、忙卸载及重挂载检查通过，完整 usertests 每架构 69/69。已核对 236 份源码、测试和构建文件。[结果摘要](full-regression.txt) · [回归原始输出](full-regression.tar.gz)

合并后又从真实提交在双架构复跑三后端、ext2 覆写和 inode 四次启动。两张 CSV 与合并前对应文件逐字节一致。[合入后复跑](landed.txt)

基线 `638ed5a`。本地按 `b00b14d`、`3f8398a`（#12）、`7650d66`（#13）顺序合并，均无冲突。部分日志中的 `94d5c05` 为临时合并提交。复跑以源码树 `3789f2bdb110168d6e7931832b139f3c782d6f6a` 和下面列出的原分支头为准。[原始串口](integration.tar.gz)

## A 的 inode 更新

原主线、A 单独候选和组合版本分别在三核 RISC-V、LoongArch 上跑普通内核与栈采样内核。共 12 组，每组 4 次启动。通过目录创建与删除、硬链接、直接和间接块、分配后复制失败、原地覆写、截断清指针、冷启动再写及全内容核对。故意只比较大小、链接数和类型时，两端均报告空文件丢失已分配块的地址。[负例](negative.txt) · [复跑说明](../../inode_update/README.md)

| 架构 | iupdate 静态帧，主线 → 候选 | 文件服务最小未变前缀 | 测试进程最小未变前缀 |
| --- | ---: | ---: | ---: |
| RISC-V | 32 → 112 字节 | 2200 字节 | 2264 字节 |
| LoongArch | 32 → 112 字节 | 2152 字节 | 2184 字节 |

三版本的本轮未变前缀相同。栈标记只反映给定负载，不能证明最坏情况。[静态帧](frames.txt) · [RISC-V](inode-riscv.txt) · [LoongArch](inode-loongarch.txt)

## B 的两项交付

分别复跑两个 PR 头，再在三项组合上重测。[#12 单独复跑](fat.txt) · [#13 单独复跑](ext.txt) · [组合输出](combined.txt) · [RISC-V 表](riscv.csv) · [LoongArch 表](loongarch.csv)

- FAT32 普通文件冷读返回 `NEXTDATA`，应用 9 → 文件服务 6 → 块服务 5，设备 3 的块 1041，块内偏移 512。别名跨簇读 522 字节分成 3、512、7，原描述符读到剩余 9 字节，EOF 未再请求 I/O。
- ext2 在设备 2 的块 164 原地覆写。正常返回 4。服务接收后、执行前退出返回 -1，冷读 `seedDATA`。设备确认后、文件回复前退出返回 4，一次块写，冷读 `seNEXTTA`。本轮只认可同一内核存活期间的结果。ext2 没有根盘的持久收据。
- 两架构各 42 行应用与服务路径相同，三种文件系统冷读均由文件服务发起块读。xv6 已有块覆写为 WRITE+ACK、10 次目标盘写，ext2 收到 17925（0x4605）、1 次目标盘写，FAT32 覆写仍由内核发起 2 次写。创建和首写尚未进入文件服务。组合版本另通过双架构服务专项、根盘三个块服务换代窗口与无故障对照。

在对应集成检出中，用开发容器依次运行以下命令。

```sh
set -e
for arch in riscv loongarch; do
  python3 tests/backend_route/run.py HEAD "/tmp/route-$arch" --arch "$arch"
  python3 tests/service/check_fat32_read_route.py "/tmp/route-$arch"
  python3 tests/service/check_ext2_read_route.py "/tmp/route-$arch"
  python3 tests/ext2_overwrite/run.py "$arch" HEAD "/tmp/ext-$arch"
  python3 tests/file_block_handoff/run.py "$arch" HEAD "/tmp/joint-$arch"
  bash tests/service/run.sh "$arch"
done
```

A 使用 OpenAI Codex（GPT-6）按“检查项目进度，继续推进”复核两项交付及 inode 试验。第一版栈探针在文件服务调用 uptime，受服务权限限制未采到数据。改在临时内核的系统调用返回处采样，保留原权限并从新镜像重跑。
