# 双架构总验收 · 挂载可达性

受测提交 `641c6330369895ecdefd38256eba862221b4a33a`，生产树 `93f90aceebe427bd08f4794fbd8b22fdd9e0565d`，主机复核脚本截至 `c72b7af`。两套总集成、30 组回归与两种可选配对配置全部跑完。下文的“通过”是本项目在 QEMU 的实测结果。

## 先复现，再修复

1. 在 `900077d` 上先把一个卷挂在 `/mt/mid/end`，然后把另一个卷挂在 `/mt`。两次均返回成功，却无法访问或卸载第一卷。卸载第二卷后第一卷再次可见。ext2 和 FAT32 互换次序，两架构均复现。见每种架构的 `topology-control/live.log`。
2. 在 [VFS](../../../src/kernel/vfs.c) 持有挂载操作锁期间，从现有挂载的父 inode 逐级读取真实的 `..`，在锁定新挂载点前比较设备和 inode 号。当前固定一个根卷和两个外接卷。不依赖路径字符串前缀，目录链损坏时保守地拒绝挂载。
3. [来宾用例](../../namespace/topology.c) 验证重复斜线和相对路径不能绕过检查，同名前缀的兄弟目录互不影响。从上到下的正常嵌套仍可用，忙父卷不能卸载。两个进程从同一管道放行，分别尝试挂载祖先和后代，恰有一个成功，胜者可访问、可卸载，卸载后底层目录仍在。每架构 4 次独立启动 × 2 种卷顺序 × 8 轮，共 128 次竞争，见 `topology` 及 `topology-1` 至 `topology-3`。有限次调度实验不能穷尽所有交错。

## 同一生产树上的其他证据

| 范围 | 实跑内容 | 解包后位置 |
|---|---|---|
| 回归与映像 | 每架构 11 组基线、3 组服务、1 组完整 usertests。按名称和顺序核对 63 快测、6 慢测。5 个嵌入 ELF 与构建字节匹配，每架构 7 个损坏样本被拒绝 | `matrix`、`images.log` |
| 普通内核 | 两架构各挂载三卷、复制内容、终止块服务、更换 PID 后复读，同盘重启再挂载复读 | `demo.log`、各架构的 `demo` |
| 路径与分配 | 普通打开、创建、重开、截断、删除、ELF 执行、真实块耗尽、inode 耗尽、释放后复用。ext2 双重间接读写单列 | `files`、`exec`、`namespace`、`capacity`、`inodes`、`map`、`stream` |
| 根盘结果 | 提交前、提交后丢回复、确认后丢回复。独立文件描述和共享偏移共 14 组双写者。块与文件服务连续换代 | `root`、`writers`、`cascade`、`block` |
| 对齐追加 | 4 KiB 追加 6 个停机点，日志发布前保持 12 KiB，发布后恢复到 16 KiB。另有 1、3、8 核的入场前与提交后服务停滞 | `redo-extent`、`stall-page*` |
| 可选配置 | 两架构分别跑整块确认 12 组、半块确认 16 组，每种再加 7 组共享描述对照，共 84 组。附独立槽的另组日志和超级块快照 | `paired` 下的 `whole`、`sector`、`slots` |

默认使用单槽。双槽、双请求合并与 512 B 确认均为实验配置。跨重启的显式查询及确认由测试内核提供。普通应用没有通用的跨重启请求恢复接口。磁盘故障实验固定为 QEMU 指定停机位置，不涵盖任意硬件失效。归档中写入实验的 `.img` 仅保存相关的完整 2000 KiB 根卷，三卷实验使用独立分区快照。源码、可执行文件和可重复生成的中间构建物不放进证据包。

## 离线复核

在根目录的开发容器中执行。建议临时目录留出 2 GiB。解包后先核对 1,798 份文件，再按各测试的断言复核串口、原始分区、设备计数和冷启动。映像检查、独立槽实验及演示另附实跑日志。离线复核不会重新编译或启动 QEMU。

```sh
set -eu
p=tests/evidence/proj7-release-1225/dual.tar.xz
echo "2c36f1601c6cd5231465e848b71fff604676949eb929a0c2966dbddee81e2958  $p" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p" "$d"
bash tests/release/replay.sh "$d"
```

## 从完整克隆实跑

```sh
set -eu
rev=641c6330369895ecdefd38256eba862221b4a33a
d=$(mktemp -d)
bash tests/release/matrix.sh "$rev" "$d/matrix"
for a in riscv loongarch; do
  python3 tests/integration/run.py "$a" "$rev" "$d/$a" --ack --two-writers
  python3 tests/namespace/run.py "$a" 900077d "$d/$a/old" --topology control
  for n in 1 2 3; do
    python3 tests/namespace/run.py "$a" "$rev" "$d/$a/check$n" --topology check
  done
  for c in 1 8; do
    python3 tests/stall/run.py "$a" "$rev" "$d/$a/cpu$c" --page --cpus "$c"
  done
  python3 tests/integration/run_pair.py "$a" "$rev" "$d/$a/whole" --placement
  python3 tests/integration/run_pair.py "$a" "$rev" "$d/$a/sector" --placement --sector-ack
  python3 tests/integration/run_slots.py "$a" "$rev" "$d/$a/slots" --sector-ack
done
```

无历史的源码包可用[独立验收入口](../../release/from-export.sh)复跑所附版本。历史对照只在包含对应提交的仓库中重测。性能请看[按页追加](../proj7-append-perf-1225/README.md)和[双客户端](../proj7-pair-speed-1225/README.md)，数据分别绑定各自受测版本。

## 从无历史的 ZIP 独立验收

`b45b681` 的试包与本页候选生产树相同。两次独立导出逐字节相同，ZIP 的 SHA-256 为 `a6aa0859588c3dd306f1b19f7b0817cdbfb0320a463c380b002165cd0a09c484`。后来补入文档和证据的交付包有独立的摘要。基于试包构建镜像后将源码只读挂载并禁用容器网络，[普通内核演示](offline-demo.txt)两架构均成功。另从试包解压目录分别执行[完整回归](zip-matrix.txt)和[两套总集成](zip-integration.txt)。二者临时提交号不同，生产树相同。三个文本日志仅移除了行尾空白。
