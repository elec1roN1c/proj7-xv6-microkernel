# 最后一个空闲块去了哪里

三次实验都使用正式内核和同一套[容量用例](../../capacity/README.md)。这里的版本号标识生产源码。用例在 `5d86ef5` 入库。主机预置 FAT32 占位链，来宾亲自写满其余空间。这组实验验证空间耗尽处理，不模拟突然断电。

| 生产版本 | RISC-V 与 LoongArch 的共同观察 |
|---|---|
| `610f597` | 目录扩容失败后，ext2 仍有一个分配位未释放。`e2fsck -fn` 报出 `-435`，腾出预留块后仍不能续写。 |
| `6685cc0` | 可以续写，独立检查已无位图错误。拒绝前后对照仍能看到空闲数据块 435 的内容变化。 |
| `a98c287` | 先核对计划再申请整组块。初始剩余 1、1、0，拒绝后与三份初始分区逐字节相同。释放预留空间并追加后剩余均为 0，第四次启动复读全部一致。 |

从 Linux 仓库根目录执行。需要 Python 3 和 e2fsprogs，不需要启动 QEMU。归档含 68 份文件，以硬链接去重。前两次保留两个时点的 ext2 分区及串口，最后一次保留四个时点三卷的分区、构建和串口日志。解压后不要修改文件。

```sh
p=tests/evidence/proj7-capacity-1225/dual.tar.xz
echo "ad0e99d40cfb9bdbc2782dc045e69b5b6d6eced4bd37ef93c2f532197df5d810  $p" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p" "$d"
(cd "$d" && sha256sum --quiet -c SHA256SUMS)
for a in riscv loongarch; do
  python3 tests/capacity/audit.py "$d/a98c287/$a"
done
```

可选复核前两次失败。第一条命令应报告位图差异，第二条首个差异字节为 445441（从 1 开始编号），对应 1024 字节块号 435。

```sh
e2fsck -fn "$d/610f597/riscv/reject.ext2"
cmp "$d/6685cc0/riscv/prepare.ext2" "$d/6685cc0/riscv/reject.ext2"
```
