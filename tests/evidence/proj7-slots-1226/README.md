# 进程槽复用、锁计数与双架构总验收

受测提交 [`4cd1984`](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/4cd1984c1f3c985ad0f539f046e1cd825eecb30a)，`src/` 树 `e83a288670b84dc1c0f13a01659acb09eaf15291`。直接对照为[上一版 `2f35705`](../proj7-irq-1226/README.md)。生产差异只在 [proc.c](../../../src/kernel/proc.c)。结果来自 QEMU 8.2.2。

## 1　为什么一次读要碰到空进程槽

一次同步调用需要调度服务进程，回复时要唤醒等待的调用者。原调度和唤醒循环即使遇到空位也会获取进程锁。现在用一个 64 位字记录哪些进程槽已分配。两个循环按原顺序检查置位的槽，拿到进程锁后再判断状态和等待条件。位图不记录进程号、运行状态或请求归属。

- 分配者持有进程锁，在进程可能运行或睡眠之前置位。分配失败、退出被回收时均在释放进程槽的路径清位。编译检查进程表不超过 64 项。
- 调度器一轮读取一个快照，新进程最迟到下一轮才参与扫描。遇到已释放或已复用的槽，重新加锁后只依据当前状态处理。
- 等待者先发布槽位，再通过条件锁交接给唤醒者。唤醒者读取位图后仍需核对通道。位图无法替代原有的条件锁和进程锁。

## 2　把进程表填满，再交错回收

[测试程序](../../ipc/procslots.c)运行在两版普通内核上。初始八个槽由 init、五个服务、shell 和测试进程占用。先创建 56 个子进程，确认继续 fork 被拒并换代文件服务。回收偶数序号的 28 个，填回 28 个，再次确认满表拒绝并换代块服务。先释放新进程，最后唤醒保留到末尾的一组，使高位槽下方存在空洞。

每个子进程过管道屏障，等待一个时钟节拍，逐字节检查两个 1 KiB 块和文件末尾。父进程核对每次 wait 的 PID、退出状态和所属组，最后检查没有遗漏。每版运行两种架构 × 1、3、8 核 × 两轮，共回收 1,008 个子进程，验证 24 次满表拒绝和 24 次服务替换。普通内核未加入统计代码。

## 3　相同服务回复下的锁开销

另用[计数构建](../../ipc/slotcount.c)在单核上预热。每个区间打开文件 64 次，两块各读一次并检查 EOF。只统计这个区间内获得进程锁的总次数，包含时钟和计数代码引起的调用。逐次核对 128 条 1 KiB 读回复均来自文件服务。三次观察值全部列出。

| 架构 | 修改前 | 修改后 | 中位数降幅 |
|---|---|---|---:|
| RISC-V | 24,386 / 24,258 / 24,386 | 6,338 / 6,354 / 6,338 | 74.01% |
| LoongArch | 22,080 / 22,080 / 22,080 | 4,160 / 4,160 / 4,160 | 81.16% |

这些次数不衡量锁等待时长，也不直接给出吞吐增益。计时实验使用不带计数器的内核。用临时副本分别篡改回收数、替换 PID、回复数、对照计数及架构间的受测提交号，五次均被[复核脚本](../../ipc/procslots.py)拒绝。

## 4　功能和资源代价

| 项目 | RISC-V | LoongArch |
|---|---:|---:|
| 北航基线、服务回归、完整用户测试 | 11 + 3 + 1 组 | 11 + 3 + 1 组 |
| MIT usertests 的名称、顺序和终止标识 | 69/69 | 69/69 |
| 生产内核中嵌入的服务 ELF 逐字节一致 | 5/5 | 5/5 |
| 错误映像、架构、入口的拒绝检查 | 7/7 | 7/7 |
| 文件服务三个退出时点与普通内核复读 | 3/3 | 3/3 |
| 设备写入中断的根分区快照及日志重放 | 7/7 | 7/7 |
| 双客户端可选配置，整块确认及共享偏移对照 | 12 + 7 | 12 + 7 |
| 双客户端可选配置，扇区确认及共享偏移对照 | 16 + 7 | 16 + 7 |

两套[总集成](../../integration/README.md)通过，包含三卷 I/O、路径与挂载关系、目录项、块空间与 inode 用尽、故障注入、双写者、进程监管和内存压力。附加的 84 组配对及共享偏移用例与双收据槽实验使用专门配置，默认构建保留单槽。端点换代、服务退出、模拟器停机分别计数。每项都只对测试触及的语义负责。

另对本次源码完整重跑[三卷文件模型](../proj7-model-1226/README.md)。18 组共 55,296 步，读回 1,248,348 B，核对 6,768 次预期拒绝和 162 次调用间的服务替换。全部同盘冷启动和分区检查通过。LoongArch 八核的两条中断线逐核恢复共 16/16 通过。

| ELF 装载段合计 | RISC-V | LoongArch |
|---|---:|---:|
| 文件字节 | 92,864 | 153,576 |
| 内存字节 | 218,808 | 278,552 |
| 比上一版多出的内存字节 | 4,112 | 8 |

RISC-V 最后一个普通函数的末地址从 `0x8000efc4` 变为 `0x8000f064`，跨过页边界。[链接脚本](../../../src/kernel/kernel.ld)要求跳板独占一页，其起始地址随之从 `0x8000f000` 移至 `0x80010000`。这解释了额外一页的来源。两个平台五个服务的可装载字节均未变化。相对北航原版，`src/` 新增 8,011 行、删除 1,094 行，内核路径含共享头文件净增 3,634 行。

## 5　离线复核

在开发容器中的项目根目录运行，预留 2 GiB 临时空间。下列命令验证 2,024 份记录，核对各子实验的受测提交，复算文件操作、故障恢复、进程锁计数及资源成本。

```sh
set -eu
p=tests/evidence/proj7-slots-1226/dual.tar.xz
echo "9828f9dbe36e019949facfaebf04e1a4ee70b8d9b07d4757068bba36b542d90d  $p" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p" "$d"
test "$(head -1 "$d/matrix/version")" = 4cd1984c1f3c985ad0f539f046e1cd825eecb30a
bash tests/release/replay.sh "$d"
python3 tests/release/story.py "$d"
python3 tests/release/footprint.py "$d/footprint"
```

## 6　重新实跑

完整克隆可在开发容器里启动两个版本的进程槽对照，再按需执行其他项目。全套需要约 50 GiB 临时空间。无历史 ZIP 的普通演示、故障回放和集成步骤见[快速开始](../../../README.md#快速开始)。

```sh
set -eu
d=$(mktemp -d)
rev=4cd1984c1f3c985ad0f539f046e1cd825eecb30a
python3 tests/ipc/procslots.py "$d/procslots" --build "$rev"
python3 tests/block_svc/handoff.py "$d/handoff" --build "$rev"
for a in riscv loongarch; do
  python3 tests/fs_model/run.py "$a" "$rev" "$d/model/$a"
done
python3 tests/fs_model/audit.py --full "$d/model/riscv" "$d/model/loongarch"
bash tests/release/matrix.sh "$rev" "$d/matrix"
for a in riscv loongarch; do
  (cd "$d/matrix/full-$a" && bash tests/release/inspect.sh "$a" && python3 tests/release/test_images.py "$a")
  python3 tests/integration/run.py "$a" "$rev" "$d/$a" --ack --two-writers
  python3 tests/ipc/pressure.py "$a" 448b3f2 "$d/control-$a" --control
  for n in 1 8; do
    python3 tests/stall/run.py "$a" "$rev" "$d/page-$a-$n" --cpus "$n" --page
  done
  python3 tests/integration/run_pair.py "$a" "$rev" "$d/whole-$a" --placement
  python3 tests/integration/run_pair.py "$a" "$rev" "$d/sector-$a" --placement --sector-ack
  python3 tests/integration/run_slots.py "$a" "$rev" "$d/slots-$a" --sector-ack
done
```

## 交付包独立启动

从完整提交 [`d0657aa`](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/d0657aaf9baa1df4048ba03eace6cbd622d39dae) 连续导出两份 ZIP，逐字节相同，SHA-256 为 `708c39eaefa36df3d05d2bf1a1086b6d074332f8a50dc3a74bf605b3ca771649`。本节记录的是该提交生成的归档，后续文档提交会改变 ZIP 散列。

从解压内容构建镜像。正式运行时关闭网络、将源码挂成只读，按录制脚本执行普通演示及故障回放，再执行 `matrix`、`integration` 和 `model`。三次临时本地提交的源码树都与 VERSION 一致，结束时再次核对清单。六个故障场景的回放数据除版本标识外与包内页面一致。

[完整控制台输出](zip-console.txt)只去除行尾空格。可在完整克隆中执行 `python3 tests/release/package.py d0657aaf9baa1df4048ba03eace6cbd622d39dae /tmp/proj7-d0657aa.zip` 重新生成该包，目标路径需尚不存在。
