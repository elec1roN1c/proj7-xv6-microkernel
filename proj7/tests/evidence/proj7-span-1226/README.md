# 同一套逻辑写请求，谁先决定物理位置

受测生产树 `c219477658dbf7f8f19d9ec2664b3435b7613e10`，提交 [92ef5fe](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/92ef5fe20cac7570ed73533b2f1849469105c8f7)。双架构各用 QEMU 3 核、directsync。关闭旧入口的对照为 `548da0e`，其生产树与上一阶段 `e4e7ec5` 一致。归档共 248 份原始记录。

## 如何区分服务选址与内核预先算好

[原内核路径](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/548da0e407681da556a6244ecfa7af6c1d356778/src/kernel/file.c#L334-L349)在文件大小范围内先查询块或簇，持有 inode 锁发送 IPC，服务交回相同字节地址后才能提交。仅在测试链接时拒绝这两个预映射函数，原实现对两个卷、两个架构的首次覆写均返回 −1。对照盘只改变测试钩子。上述失败有意触发。

[新发送端](../../../src/kernel/file.c)提交文件身份、逻辑偏移和长度，在 IPC 前释放 inode 锁。首写沿用原协议，后续写统一使用 ext2 的 `0x460d` 或 FAT32 的 `0x460e`。[文件服务](../../../src/user/svcfs.c)判断已有映射、需要补齐的空洞与扩展位置，提交数据块和必要索引块，或 FAT 簇号。[内核](../../../src/kernel/fswrite.c)独立核验原始请求、调用者与附件，随后在锁内复核目标归属、位图或链状态。已有块的普通覆写只改数据。旧预映射符号已从普通内核移除。锁内检查及格式相关提交仍在内核。

## 结果与反例

- 普通内核与插桩内核的三卷返回值相同。两架构的 ext2 和 FAT32 各跑正常、提交前退出、提交后退出、错误目标、非法高位五种轨迹。成功的 4 B 原位覆写只产生一笔目标数据写，未提交和错误目标均无设备写。核对共享偏移、重开与普通内核重启。FAT32 跨界 8 B 分成 3 B 和 5 B，分别与冷盘簇链一致。
- ext2 预置直接区和一级间接区的空洞，在偏移 2,048、13,312 B 各写 4 B。偏移 274,432 B 覆写已有二级间接块。对比 269 个逻辑块，两个洞补齐，其他映射均保留，核对各块内容并通过 `e2fsck -fn`。
- FAT32 交错建立文件，第一个文件占用簇 5 和 7，第二个文件占用簇 6。在偏移 512 B 处，服务选择 7。重启后独立解析两文件，第二个文件仍为 `stay`。
- 大块写检查每架构 19 个文件、180 条请求、6 次退出和 11 项错误候选，另有 275 条请求覆盖 275,493 B 的 ext2 文件。ELF 加载与换代也通过。

## 复核原始轨迹

```sh
set -eu
p=tests/evidence/proj7-span-1226/dual.tar.xz
echo "4a4ca6d8cbcd34fe795bc3e3634457a1e5e337f3e7338b8569c3fb2604329a2f  $p" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p" "$d"
(cd "$d" && sha256sum --quiet -c SHA256SUMS)
rev=92ef5fe20cac7570ed73533b2f1849469105c8f7
for a in riscv loongarch; do
  x="$d/$a"
  for t in ext2 fat32; do
    test "$(cat "$x/$t/control.version")" = "548da0e407681da556a6244ecfa7af6c1d356778 $a"
    grep -E "^(fat|route) map denied " "$x/$t/control.txt"
    grep -Fx "ext2overwrite: write -1" "$x/$t/control.txt"
  done
  test "$(cat "$x/stream/revision.txt")" = "$rev $a"
  grep -Fx "candidate=$rev" "$x/files/revision.txt"
  python3 -B tests/service/check_overwrite_route.py "$x/files"
  python3 -B tests/ext2_overwrite/audit.py "$a" "$rev" "$x"
  python3 -B tests/stream_write/audit.py "$x/stream"
  e2fsck -fn "$x/stream/layoutcold.ext2"
done
```

## 完整克隆重新运行

```sh
set -eu
d=$(mktemp -d)
rev=92ef5fe20cac7570ed73533b2f1849469105c8f7
for a in riscv loongarch; do
  python3 tests/backend_route/run.py "$rev" "$d/$a/files" --arch "$a" --create-exits
  python3 tests/exec_route/run.py "$a" "$rev" "$d/$a/exec"
  python3 tests/stream_write/run.py "$a" "$rev" "$d/$a/stream"
  python3 tests/stream_write/audit.py "$d/$a/stream"
  for t in ext2 fat32; do
    python3 tests/ext2_overwrite/run.py "$a" "$rev" "$d/$a/$t" --backend "$t"
  done
  python3 tests/ext2_overwrite/audit.py "$a" "$rev" "$d/$a"
done
```

要重现预映射拒绝，在 `548da0e` 独立检出目录使用该版本的 `tests/ext2_overwrite/run.py` 和同版本源码，预期在 `observed-0/write.txt` 看到 `map denied` 及 −1。新旧服务接口有所变化，历史归档的离线检查仍按各自格式运行。
