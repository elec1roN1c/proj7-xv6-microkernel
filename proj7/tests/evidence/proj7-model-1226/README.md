# 文件模型验收与修复对照

受测版本 [`2f35705`](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/2f35705a05ab12e5d2aeeffa84e55cddb57cca50)。完整输入可从分区中的 `/steps` 提取。[模型与操作约定](../../fs_model/README.md)给出了复核方法。所有结果均来自 QEMU 8.2.2。

## 1　从已打开的文件开始检查

删除文件名后，仍打开的描述符可以继续写。此时若新文件恰好占用了原目录项，两个对象必须彼此独立。我们把这一条件连同硬链接、共享偏移、截断、重新打开和服务换代放在同一个有状态的模型里。

| 检查项 | RISC-V | LoongArch |
|---|---:|---:|
| 虚拟核数 | 1、3、8 | 1、3、8 |
| 每个核数使用的种子 | 7349、14029、32817 | 7349、14029、32817 |
| 三个文件系统上的操作总数 | 27,648 | 27,648 |
| 返回 −1 且符合模型的操作 | 3,384 | 3,384 |
| 运行中逐字节核对的读回量 | 624,174 B | 624,174 B |
| 文件服务 / 块服务替换 | 54 / 27 | 54 / 27 |
| 同盘冷启动与三个分区复核 | 9 / 9 | 9 / 9 |

共 55,296 步，其中包含 10,584 次读、16,092 次写、2,088 次复制描述符和 3,096 次删除。18 组都经过同盘重启，按名字重开并检查文件是否存在、长度和内容。离线再比对根卷位图和块归属、ext2 的检查结果、FAT 两份分配表和簇归属。服务在调用之间更换。这里的 162 次替换不计作写入中途的故障注入，后者见[总集成](../proj7-irq-1226/README.md)。

**计数边界**　三套操作序列分别在不同架构、核数和卷上重复。55,296 是实跑的操作数，不代表有这么多独立的随机序列。模型覆盖该生成器的输入范围，不是文件系统正确性的证明。

## 2　用旧代码检查实验能否发现错误

三核、同一组种子，两种架构均得到下列 FAT32 的首个差异。操作从 0 编号。北航 `41290d3` 不提供服务接口，运行相同文件操作，跳过服务替换。其 xv6 和 ext2 在这些控制组中的运行时返回与模型一致。

| 种子 | 操作编号 | 预期 | 北航实测 |
|---|---:|---|---|
| 7349 | 818 | 文件长 4 B | 长 1,023 B |
| 14029 | 98 | 已读至末尾，返回 0 | 读出 1,024 B |
| 32817 | 200 | 读出 `2d3e4f60` | 读出 `d8e9fa10` |

进一步固定种子 14029 与三核。团队旧版 `3ebd146` 在两个架构上都重现第 98 号操作的差异，且盘上有已分配却没有文件占用的簇。紧邻的修复版 [`87ffbc7`](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/87ffbc726839170e86b295d7376fe649bd94f2c2) 在生产代码中只改变一处行为，删除目录项时解除旧 inode 与可复用槽位的关联，最后一次关闭再释放簇链。修复后两架构共 6,144 步和 18 次换代均通过，簇归属一致。这个对照只给第二行提供了单项归因。

归档另保留 `diagnosis/live.log` 和 `cold.log`，记录旧版 `3ebd146` 在 RISC-V、种子 32817 下冷启读回第 2 号文件失败的另一次试验，当时未保存完整盘，不计入可逐字节重放的对照。其余诊断串口与 [LoongArch 逐核实验](../proj7-irq-1226/README.md)对应。

## 3　离线复核

在项目根目录、开发容器内运行。压缩包包含 202 份记录。最后一条命令只改临时副本，检查错误服务角色、改动过的操作、错误返回、冷启动内容变化和分区摘要错误是否能被拒绝。

```sh
set -eu
p=tests/evidence/proj7-model-1226/dual.tar.xz
echo "69a4e60be0904b30bf9037dcc90304050e4137151b9f6114f02e150ea55cb10c  $p" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p" "$d"
(cd "$d" && sha256sum --quiet -c SHA256SUMS)
for a in riscv loongarch; do
  test "$(cat "$d/current/$a/revision")" = 2f35705a05ab12e5d2aeeffa84e55cddb57cca50
done
python3 tests/fs_model/audit.py --full "$d/current/riscv" "$d/current/loongarch"
python3 tests/fs_model/history.py "$d/history"
python3 tests/block_svc/handoff.py "$d/irq/control" --control
python3 tests/block_svc/handoff.py "$d/irq/fixed"
python3 tests/fs_model/test_audit.py "$d/current/riscv/7349-3"
```

## 4　启动虚拟机重做

在完整克隆中，第一段直接从该提交导出生产源码，第二段重做历史对照。离线交付 ZIP 中的当前实现可以单独用 `bash tests/release/from-export.sh model "$(mktemp -d)/model"` 复跑，不需要 GitHub。历史对照依赖对应提交。

```sh
set -eu
d=$(mktemp -d)
for a in riscv loongarch; do
  python3 tests/fs_model/run.py "$a" 2f35705a05ab12e5d2aeeffa84e55cddb57cca50 "$d/$a"
done
python3 tests/fs_model/audit.py --full "$d/riscv" "$d/loongarch"
```

```sh
set -eu
d=$(mktemp -d)
for a in riscv loongarch; do
  python3 tests/fs_model/run.py "$a" 41290d3 "$d/41290d3/$a" --cpus 3
  for rev in 3ebd146 87ffbc7; do
    python3 tests/fs_model/run.py "$a" "$rev" "$d/$rev/$a" --cpus 3 --seed 14029
  done
done
python3 tests/fs_model/history.py "$d"
```
