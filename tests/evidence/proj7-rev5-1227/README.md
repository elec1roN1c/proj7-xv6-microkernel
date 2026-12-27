# 原版 rev5 驱动能否验收这棵源码树

2026 年 12 月 27 日，在断网容器内用 QEMU 8.2.2、3 个虚拟核运行两种架构。生产树为 [9ad1476b](version)，与统一验收相同。以下数据单列，不增加原 30 组的计数。

| 项目 | RISC-V | LoongArch | 判定依据 |
|---|---|---|---|
| 原版 `crash` 日志恢复 | 第 2 次命中，f5 70,000 B | 第 1 次命中，f5 38,000 B | 同盘启动见 `recovering`，随后 `ls` 找到 f5 |
| 文件、目录孤儿回收 | [各一次 OK](riscv-crash.txt) | [各一次 OK](loongarch-crash.txt) | 分别执行 forphan、dorphan，在 wait 标记后停止 QEMU。再次启动均见 `ireclaim` |
| forktest 与 stressfs | [普通启动](riscv-stress.txt) | [普通启动](loongarch-stress.txt) | fork test OK。再启动五个写者，每文件 20 × 512 B |
| 根分区 | [停机快照](riscv-root.xz) | [停机快照](loongarch-root.xz) | 主机检查分配位图与块归属，五份文件均逐字节等于 10,240 个 a |
| 冷读与 grind | [原盘启动](riscv-cold.txt) | [原盘启动](loongarch-cold.txt) | 对五个文件逐个执行 wc，再观察 grind 的两路输出 |

**grind 的停止条件。** [原程序](../../../src/user/grind.c)循环运行，每个工作进程每 500 次迭代输出一次 A 或 B。每边出现至少四次后停止观察，输出区间只接受这两种标记。该结果表示限定窗口内两路均有进展，不能推断长时间运行必然稳定。

## 首轮与复测

原版脚本每次在发出 logstress 命令后约 2 秒终止 QEMU，最多尝试 5 次。只有重启后的输出匹配恢复标记，才进入后续判定。触发时点受调度和写入进度影响。

- **首次运行**　在容器 tmpfs 目录分别构建后，直接运行原版 crash。[RISC-V](initial/riscv-crash.txt) 第 3 次命中并通过全套。[LoongArch](initial/loongarch-crash.txt) 5 次均未观察到该标记，[脚本返回 1](initial/exits.txt)，后两项未执行。仅凭这份输出无法确定停机瞬间的日志状态。
- **复测**　改用容器普通可写层中的新副本，按上表先测 fork、文件和进展，再执行未修改的原版 crash。脚本每次自行重建文件系统，未调整五次上限、延迟或成功判据。双端各有三个 OK。两次运行的环境和负载顺序不同，不能据此确定首次失败的原因。复跑时若未命中，应保留该轮输出并报告失败。
- **另一份驱动**　此前从[原工程包](packaged/input.sha256)运行 [src/test-xv6.py](../../../src/test-xv6.py) 时，[两端返回 0](packaged/exits.txt)，[RISC-V](packaged/riscv-crash.txt) 与 [LoongArch](packaged/loongarch-crash.txt) 均在第二次看到恢复。该脚本的启动等待与进程回收等有改动，与上表的原版结果分列。

## 输入与复核

[MIT rev5 标签](https://github.com/mit-pdos/xv6-riscv/tree/xv6-riscv-rev5)中的 [test-xv6.py](../../release/rev5/test-xv6.py) 来自北航基线 `41290d3` 的 `xv6-riscv-src/`，保留[原作者与许可](../../release/rev5/LICENSE)。用 GitHub 的标签版本核对 8 个 [Git 对象标识](../../release/rev5/inputs.git)，包括驱动以及交付版 src/user 下的 usertests、forktest、stressfs、grind、logstress、forphan、dorphan。上游原件保持字节不变。普通内核和设备仍使用本项目实现。

在项目根目录第一条命令离线重读原始记录与分区，第二条命令在交付环境重新编译并运行。请使用有足够空间的普通磁盘目录。原版 crash 的等待时间固定，串行测试可减少干扰。

```sh
python3 -B tests/release/rev5/run.py
python3 -B tests/release/rev5/run.py --run /out/rev5
```

[复核程序](../../release/rev5/run.py)沿用[来宾控制](../../journal/run.py)、[文件解析](../../stream_write/audit.py)和[分配核对](../../fs_model/layout.py)。重新运行时先验证交付版清单和生产树，再将源码复制到临时目录。stressfs 停机时只保存根卷的 2,000 个块。冷读与 grind 使用原盘，原版 crash 的重建和复位由上游脚本控制。
