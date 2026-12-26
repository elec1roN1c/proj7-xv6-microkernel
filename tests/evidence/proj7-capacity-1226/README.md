# 三卷目录扩容与服务提案验收

目录容量和提案证据对应研发提交 aac064d749ea4ab3c51ef010f2d36293b8016f8d，inode 回收竞争复验对应 33cfbdbbfa0d85bbc9befb5121a7cfb6864071a2。RISC-V 和 LoongArch 使用三核，应用只使用文件接口。

## 目录扩容

dir64-riscv.tar.gz 与 dir64-loongarch.tar.gz 由以下命令产生。

    python3 -B tests/capacity/run.py "$arch" "$revision" "$out" --directories
    python3 -B tests/capacity/audit_dirs.py "$out"

父目录恰好填满后，硬链接、新文件和新目录在三卷上分别从独立副本尝试。RISC-V 与 LoongArch 的拒绝阶段均为零设备写，释放空间后均成功，冷启动复验通过。ext2 每个阶段执行 e2fsck -fn，FAT32 核对两份分配表和预填空闲簇，xv6 核对全部目录项、inode 和位图。

## 合法与错误提案

prop64-riscv.tar.gz 与 prop64-loongarch.tar.gz 由以下命令产生。

    python3 -B tests/capacity/run.py "$arch" "$revision" "$out" --proposals
    python3 -B tests/capacity/audit_proposals.py "$out"

默认策略和交换数据块、索引块的合法策略在同一组释放后的三卷上都成功，最终盘面不同，冷启动复验通过。漏报、重复、额外申请和占用块四种错误提案在三卷上都被拒绝，QMP 写入操作和字节数均为零，拒绝盘面与初始盘逐字节一致。

## 竞争回归

ext63-riscv.tar.gz 与 ext63-loongarch.tar.gz 是 ext2 预选块被 mkdir 抢占的双架构复验，覆盖换 token、仅提交一次、服务退出、别名追加和冷启动。两架构均通过。

ext64-riscv.tar.gz 与 ext64-loongarch.tar.gz 在 inode 回收有效标志修复后重新完成同一竞争复验。

归档 SHA-256

- dir64-riscv  afe86802eeae6a7b5488bf2e3a742235c45c53374813c7749d02630b7a285eac
- dir64-loongarch  1dcd3f5b141ed5bc3e8628a88c8721d8e9d58e889465afca6cf0ef7a3538659c
- prop64-riscv  e3e1471638328c92ee56bd694c56fcd14e4336fb08972598bdf6ff223ba1b845
- prop64-loongarch  3e7f7c14141a5099ff83d3eb6fc7314c93732f1201ee3ce11dabf85e218a0ba5
- ext63-riscv  2ff0df0842e1cecffc6b6fa6b4a403313355708606538bb67a3fbfee8c34df6f
- ext63-loongarch  0edfd8415ff7a833dba316ff4d3e03f83e95d8434a444a270639553b1144105b
- ext64-riscv  da76e094c9cfbde6f73f13db2e305a9cd1f2e2ef472aac57045e8c3b89370749
- ext64-loongarch  3e143c6749ec084645ee227cb7948bddd0f5b7e95e9b5dfc329e32f69a5cf80a
