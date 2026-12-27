# 三卷用户态放置决策对照

[目录命名空间用例与复跑](../../namespace/README.md) · [用户态扫描](../../../src/user/svcfs.c) · [内核提交入口](../../../src/kernel/sysfile.c)

RISC-V 和 LoongArch 各用三个虚拟核心。命名空间测试的版本为 `26587b46e7425fdc13352698ba7f73147056fabd`，策略和满盘测试为 `537ae43b53f7040dbdf02e12d86da423d7121cc0`，两者的 `src` 树均为 `94b0f04e8dd10b99d9e51a12a148eb73e920db29`。主机循环使用 `ced1db0` 加上本轮的 ALLOC 测试夹具，覆盖默认及双收据构建。

## 盘面给出的答案

每架构分别比较三组。初始三卷的完整镜像摘要不变，逐一比较内核对象和服务 ELF。差异限于 `_svcfs.elf` 及嵌入它的 `serviceimages.o`。每组在同一目录、同一批文件上打开位于四个空位之后的 `keep`，再创建 `pick`、子目录 `nest`，在 xv6 和 ext2 上再硬链接 `twin`。下表是两架构从停机盘读到的 `pick`，每格为对象编号与目录内字节偏移。

| 卷 | 默认 | 改选第二个位置 | 改选第二个空闲对象 |
|---|---:|---:|---:|
| xv6 | 52 / 32 | 52 / 64 | 54 / 32 |
| ext2 | 16 / 24 | 16 / 48 | 18 / 24 |
| FAT32 | 6 / 64 | 6 / 128 | 8 / 64 |

18 组均核对服务原始请求、提交值、应用编号、普通内核冷启动读回与目录真实记录。已用对象集合只能增加文件和目录两个编号，原有目录项的位置和编号全部保留。两份 FAT 一致，ext2 的初始盘与三个结果盘均通过 `e2fsck -fn`。这证明了选择权在文件服务。内核仍检查名称、位置、对象归属并执行元数据修改，目录扩容时底层块分配也仍有内核实现。

## 失败对照与其他门槛

- RISC-V 反例 `4db3fde` 在遗漏目录位置的第十一笔提议时触发拒绝期写入监控。改动后的 `8f0c5ab` 通过文件与建目录检查，但硬链接路径在申请位置前更新链接计数，再次触发监控。保留两份串口及失败出口。检测到 panic 后停机，第二份串口仅保留到 `panic: cl`。
- `26587b4` 在锁内先核验，再写入。每架构拒绝 33 个错误文件提议、3 个错误建目录位置和 2 个错误硬链接位置，观测窗口内未向设备发写。另有三卷四客户端 36 条并发记录、6 次服务退出、12 个错误删除回复、一次拒绝写墓碑及回滚。
- 数据资源耗尽、inode 耗尽分开实跑。满盘拒绝后冷读三卷内容，保持旧描述符时旧编号受保护，最终释放后再复用。硬链接仅适用 xv6 和 ext2。

## 离线复核

需要 Python 3.12、xz 支持和 e2fsprogs。无需网络或 QEMU。

```sh
set -eu
p=tests/evidence/proj7-slot-policy-1226/dual.tar.xz
echo "73ee4f96901185d42b623525cfd75a826d4382dcefa47b13f6de82fbb6699ba1  $p" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p" "$d"
(cd "$d" && sha256sum --quiet -c SHA256SUMS)
for a in riscv loongarch; do
  test "$(cat "$d/$a/namespace/revision.txt")" = "26587b46e7425fdc13352698ba7f73147056fabd $a"
  python3 -B tests/namespace/audit.py "$d/$a/namespace"
  for t in placement capacity inodes; do
    test "$(cat "$d/$a/$t/revision.txt")" = "537ae43b53f7040dbdf02e12d86da423d7121cc0 $a"
  done
  python3 -B tests/namespace/policy_audit.py "$d/$a/placement"
  python3 -B tests/capacity/audit.py "$d/$a/capacity"
  python3 -B tests/capacity/audit.py "$d/$a/inodes"
done
for t in 58red 58linkred; do
  grep -F "panic:" "$d/$t/choice.log"
  grep -Fx EXIT:1 "$d/$t/run.log"
done
grep -Fx EXIT:0 "$d/host.log"
```
