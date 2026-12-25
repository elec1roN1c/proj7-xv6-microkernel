# 双架构总验收与八核中断恢复

受测代码 [`2f35705`](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/2f35705a05ab12e5d2aeeffa84e55cddb57cca50)，`src/` 树 `8100b498f155f659d26da74527205b28fbaa1383`。本页区分普通内核、故障注入构建和用于观察硬件寄存器的构建。下列数字来自开发容器的 QEMU 8.2.2，不推断真机行为。

## 1　为什么换了服务还会卡住

在 LoongArch、8 个虚拟核、文件操作种子 7349 下，旧版 `1946821` 的两次普通构建实跑分别在 ext2 和根卷等待命令返回时超时。第三次使用临时诊断构建，在时钟 170、176、183 观测到以下数据。原始记录在[模型归档](../proj7-model-1226/README.md)的 `diagnosis/`。

| 时钟 | 设备请求 | 轮询唤醒 | 设备中断 | 服务确认 |
|---:|---:|---:|---:|---:|
| 170 | 5,538 | 134 | 5,452 | 5,537 |
| 176 | 5,544 | 140 | 5,452 | 5,543 |
| 183 | 5,551 | 147 | 5,452 | 5,550 |

轮询次数在增长，中断计数停住。LS7A 屏蔽位已经放开，EXTIOI 使能值却只有 `0x4`，第 17 位仍关闭。这解释了为何请求偶尔能依靠轮询继续，长序列却非常慢。诊断计数只用于定位，未编入交付内核。

在该版本的 QEMU 虚拟板上，仅 0 至 3 号核装有 EXTIOI 的本地寄存器窗口。文件和驱动进程可以由其他核运行。旧版在确认时分别更新 LS7A 与 EXTIOI，若换到后四个核执行，第二处更新不起作用。见 [QEMU 虚拟板初始化](https://github.com/qemu/qemu/blob/v8.2.2/hw/loongarch/virt.c#L531-L540)和 [LS7A 屏蔽寄存器](https://github.com/qemu/qemu/blob/v8.2.2/hw/intc/loongarch_pch_pic.c#L137-L159)。

[修复](../../../src/kernel/arch/loongarch/hal.c)保持启动时的 EXTIOI 路由，只在共享的 LS7A 控制器上暂停与恢复来源。块设备和控制台各有自己的锁，两条线又共享一个掩码字，因此额外用同一把锁保护该字的读改写。驱动没有绑核。

## 2　怎么把调度偶发问题变成可重复的检查

[专用构建](../../block_svc/handoff.c)在调度开始前，由 0 号核暂停一路中断，依次让 0 到 7 号核中的一个执行恢复。0 号核观察两级寄存器，修复控制组状态后再测下一格。两版都在探测后启动正常服务，并运行 `blkprobe` 读三分区签名。

| 来源 | 旧版的 0–3 号核 | 旧版的 4–7 号核 | 修复后的 0–7 号核 |
|---|---:|---:|---:|
| 块设备，第 17 位 | 4/4 | 0/4 | 8/8 |
| 控制台，第 2 位 | 4/4 | 0/4 | 8/8 |

上表检查的是寄存器状态。真实请求另用普通内核重跑。两架构分别以 1、3、8 核执行三组固定序列，共 55,296 步、162 次服务替换，18 组同盘冷启复核通过。旧版的超时串口、临时诊断、逐核对照和新版的原始分区一起保留在[文件模型实验](../proj7-model-1226/README.md)。

## 3　总集成覆盖的范围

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

[上版内存对照](../proj7-ipc-1225/README.md)所述的 5 个服务在本版保留相同入口、权限和可装载内容。按内核 ELF 的 PT_LOAD 合计，RISC-V 的文件字节为 88,768，内存字节为 214,696，LoongArch 分别为 153,576 和 278,544。相对北航，`src/` 新增 7,994 行、删除 1,091 行。其中内核路径含共享头文件，净增 3,620 行。没有按源码行数宣称内核缩小。

## 4　离线复核

在项目根目录的开发容器中运行，预留 2 GiB 临时空间。先校验包含 1,866 份记录的归档，再重算结果，从本版原始记录重新生成六窗口故障回放。

```sh
set -eu
p=tests/evidence/proj7-irq-1226/dual.tar.xz
echo "b54fbb3039b96d03f4b792e5a57e1cd3ecc51d1ec06c55b049e9893022bf5793  $p" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p" "$d"
test "$(head -1 "$d/matrix/version")" = 2f35705a05ab12e5d2aeeffa84e55cddb57cca50
bash tests/release/replay.sh "$d"
python3 tests/release/story.py "$d"
python3 tests/release/footprint.py "$d/footprint"
```

## 5　重新启动虚拟机

完整 Git 克隆内可按以下方式重做逐核对照和总集成。运行所有附加配置时会临时生成多份大磁盘。无 Git 历史的交付包按[根目录说明](../../../README.md#快速开始)操作。

```sh
set -eu
d=$(mktemp -d)
rev=2f35705a05ab12e5d2aeeffa84e55cddb57cca50
python3 tests/block_svc/handoff.py "$d/control" --build 1946821 --control
python3 tests/block_svc/handoff.py "$d/fixed" --build "$rev"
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

从完整提交 [`b5faeb1`](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/b5faeb12e7f6aa04320fd1d7cf73052b79001bce) 连续导出两份 ZIP，逐字节相同，SHA-256 为 `fb3984aa701f6f5e8d64548eaa711e6aee7775132296f2546d124011a685701c`。本节记录的是该提交生成的归档，后续文档提交会改变 ZIP 散列。

从解压内容构建镜像。正式运行时关闭网络、将源码挂成只读，按录制脚本执行普通演示及故障回放，再执行 `matrix`、`integration` 和 `model`。三次临时本地提交的源码树都与 VERSION 一致，结束时再次核对清单。六个故障场景的回放数据除版本标识外与包内页面一致。

[完整控制台输出](zip-console.txt)只去除行尾空格。可在完整克隆中执行 `python3 tests/release/package.py b5faeb12e7f6aa04320fd1d7cf73052b79001bce /tmp/proj7-b5faeb1.zip` 重新生成该包，目标路径需尚不存在。
