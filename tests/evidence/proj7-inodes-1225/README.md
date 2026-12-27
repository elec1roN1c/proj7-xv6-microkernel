# inode 耗尽与发布内核检查

被测源码 `7e21bcc`，与主线 `a438955` 的生产树相同。普通内核在 QEMU 三核环境里运行，每架构 4 次开机。测试程序先留一个有内容的文件，再逐个创建空文件，直到新建失败。

| 项目 | RISC-V | LoongArch |
|---|---:|---:|
| xv6 新建空文件数 | 149 | 149 |
| ext2 新建空文件数 | 1,009 | 1,009 |
| 编号用尽后 xv6 空闲块 | 545 | 378 |
| 编号用尽后 ext2 空闲块 | 3,915 | 3,915 |
| xv6 旧文件编号 / 释放再分配编号 | 50 / 51 | 50 / 51 |
| ext2 旧文件编号 / 释放再分配编号 | 15 / 16 | 15 / 16 |
| ext2 离线一致性检查 | 4/4 | 4/4 |

xv6 的 1 到 199 号磁盘 inode 均有类型。ext2 的 1,024 位图全满，超级块及组描述符的空闲编号均为零。此时仍可用 `O_CREATE` 重开，创建新文件和新目录均被拒绝，完整分区与上一阶段完全相同。之后对已有对象截断重写，删掉一个空文件，要求下一个创建操作准确复用该编号。冷启动校验新旧两个文件的字节，分区保持不变。FAT32 使用首簇，另见[三卷空间耗尽](../proj7-gate-1225/README.md)。

## 用归档复核

```sh
set -eu
p=tests/evidence/proj7-inodes-1225/dual.tar.xz
echo "6b2052ab53f311a8d30a78ac10dd7661c4519604693876b9dcf8f5cc7e348268  $p" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p" "$d"
(cd "$d" && sha256sum --quiet -c SHA256SUMS)
for a in riscv loongarch; do
  python3 tests/capacity/audit.py "$d/$a"
done
```

## 发布物

`images-*.txt` 和 `negative-*.txt` 来自完整回归用的 `55610ab` 内核，经 `e7a4d9d` 检查。工具从内核符号找到 5 个嵌入镜像，将虚拟地址映射至有文件内容的 LOAD 段，再逐字节核对对应用户程序和架构。负例在副本中改坏一个已映射字节并将原镜像附在文件末尾，另测错误机器号与无效入口。每架构均拒绝 7 个错误副本。结果只覆盖这些构建和检查项。

```sh
set -eu
for a in riscv loongarch; do
  (cd src && make clean && make -j4 ARCH="$a" kernel/kernel)
  bash tests/release/inspect.sh "$a"
  python3 tests/release/test_images.py "$a"
done
```

发布检查应在一次性干净克隆中进行，避免覆盖其他测试的构建产物。
