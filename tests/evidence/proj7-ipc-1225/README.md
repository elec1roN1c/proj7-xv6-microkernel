# 双架构总验收 · 内存耗尽时的 IPC

[实测提交](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/1946821e2a0b63f17efbd330130913dc3db1ec9a) `1946821e2a0b63f17efbd330130913dc3db1ec9a`，生产源码树 `a6198699cedcbcc65e69cc4dc77ea66f5da827c0`。每种架构均完成总集成、11 组北航基线、3 组用户服务和 1 组完整 MIT usertests。总计 30/30 组，两个平台分别核对 63 项快测和 6 项慢测。以下是本队的 QEMU 实验。

## 1. 空闲物理页耗尽时，8 个进程还能收发吗？

两版均运行[相同来宾程序](../../ipc/pressure.c)。先创建八个客户端与两根同步管道，再由接收端用立即分配的 `sbrk` 逐步占用空闲内存。程序在传输前后分别确认连创建一根新管道也失败，再次申请一页失败，释放占用后建管道成功。所有客户端在完成校验前保持存活，避免提前退出释放页面。每架构分别以 1、3、8 个虚拟核启动，每次重复两轮。

| 来宾版本 | 每轮 8 个客户端的实测结果 | 两种架构合计 |
|---|---|---|
| `448b3f2` | 有附件的调用返回失败，随后不带附件的消息仍能送达 | 96 次附件调用被拒绝 |
| `51eb29b`，与本次生产树一致 | 收齐 8 个请求后逆序处理，依次验证发送、接收、错误回复后输出保持原值 | 96 个客户端，共 288 次 1 KiB 传输 |

[内核改动](../../../src/kernel/ipc.c)复用每个进程已有的特权陷阱帧页末尾 1 KiB。编译期检查保存的寄存器不会与暂存区重叠。xv6 每进程一次只有一个同步出站调用，进程退出时先关闭端点再归还该页。用户缓冲区已映射且可访问是本实验的前提。大于 1 KiB 的内核发送仍由调用方固定原缓冲区。系统仍可能因其他操作需要物理页而失败。

## 2. 编译所得的内核大小

同一容器、相同目标，按 ELF 中所有 PT_LOAD 的 `p_filesz` 和 `p_memsz` 分别求和。单位为字节。内嵌 ELF 列已经包含在文件装载量里，不能再次相加。内存列包含静态零初始化区域，不计页间空隙、动态页表或独立服务运行时的实际占用。

| 架构与版本 | 文件装载量 | 装载段内存 | 其中内嵌 5 个 ELF |
|---|---:|---:|---:|
| RISC-V · 北航 `41290d3` | 51,616 | 156,840 | 0 |
| RISC-V · 上一版 `641c633` | 112,448 | 303,912 | 43,816 |
| RISC-V · 仅压紧映像 `448b3f2` | 88,768 | 280,232 | 20,136 |
| RISC-V · 加入 IPC 复用 `51eb29b` | 88,768 | 214,696 | 20,136 |
| LoongArch · 北航 | 97,752 | 201,928 | 0 |
| LoongArch · 上一版 | 177,384 | 367,864 | 48,000 |
| LoongArch · 仅压紧映像 | 153,608 | 344,088 | 24,224 |
| LoongArch · 加入 IPC 复用 | 153,608 | 278,552 | 24,224 |

服务映像由内核逐段复制，文件内无需为每个段留 4 KiB 对齐填充。[构建规则](../../../src/Makefile)仅对嵌入映像使用 16 字节文件对齐，运行时映射仍按页对齐。逐角色比较入口、权限、装载地址、内存大小和段字节，两个架构各五个映像均一致。IPC 进一步去掉 65,536 字节固定暂存。相对上一版，装载段内存降低 29.4% 和 24.3%。相对北航仍分别多 57,856 和 76,624 字节。

`git diff --numstat 41290d3 51eb29b -- src` 显示 69 个文件发生变化，新增 8,003 行，删除 1,091 行，净增 6,912 个物理行。其中内核目录含共用头文件净增 3,629 行，服务与用户运行库 1,693 行，来宾测试及探针 1,501 行，构建、镜像生成、声明及运行器 89 行。统计包含空行、注释及编译开关内的代码，不代表代码原创率或迁移率。明细见归档的 `footprint/delta.tsv`，分类见[度量脚本](../../release/footprint.py)。

## 3. 其余验收

- 默认配置保留单槽。两架构的根卷写入三处故障、共享偏移、双写者、文件与块服务相继退出、三卷创建和满盘、ext2 双重间接、目录并发及挂载可达性均已通过。独立四轮挂载竞争的旧版对照见[上次验收](../proj7-release-1225/README.md)。
- 对齐追加复核六个停机位置、同盘重启以及 1、3、8 核下服务停滞。两种实验配对配置共 84 组，分别检查错位拒绝、收据确认、偏移与重启。跨重启手动确认仍限测试内核。
- [标准内核演示](../../release/demo.py)两架构均完成跨卷复制、块服务重新启动和同盘复读。每架构另检验五个嵌入映像、七个错误样本，见 `images.log`。根卷写入的 `.img` 保留与判定有关的完整 2,000 KiB 根分区，挂载卷用例使用单独快照。

## 4. 离线复核与实跑

在项目根目录的开发容器中执行。归档含 1,850 份文件。预留 2 GiB 临时空间。命令比对清单、重算 ELF 表格和四类源码差值、检查旧版与新版压力串口，并重放各专项断言。解包本身不启动 QEMU。

```sh
set -eu
p=tests/evidence/proj7-ipc-1225/dual.tar.xz
echo "a2c4f110efa46b247e6cbee65146e407b9140c56c006d8441b11dcd120b66603  $p" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p" "$d"
bash tests/release/replay.sh "$d"
python3 tests/release/story.py "$d" --check
python3 tests/release/footprint.py "$d/footprint"
```

在包含历史的完整克隆中重新构建和实跑。单次总集成内置内存压力测试。无 Git 历史的交付包按[根目录说明](../../../README.md#快速开始)运行所附版本。

```sh
set -eu
d=$(mktemp -d)
rev=1946821e2a0b63f17efbd330130913dc3db1ec9a
python3 tests/release/footprint.py "$d/footprint" --build
bash tests/release/matrix.sh "$rev" "$d/matrix"
for a in riscv loongarch; do
  python3 tests/ipc/pressure.py "$a" 448b3f2 "$d/$a/control" --control
  python3 tests/integration/run.py "$a" "$rev" "$d/$a/default" --ack --two-writers
  for c in 1 8; do
    python3 tests/stall/run.py "$a" "$rev" "$d/$a/cpu$c" --page --cpus "$c"
  done
  python3 tests/integration/run_pair.py "$a" "$rev" "$d/$a/whole" --placement
  python3 tests/integration/run_pair.py "$a" "$rev" "$d/$a/sector" --placement --sector-ack
  python3 tests/integration/run_slots.py "$a" "$rev" "$d/$a/slots" --sector-ack
done
```
