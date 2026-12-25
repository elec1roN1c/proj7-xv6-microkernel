# 服务忙循环的对照实验

在旧版 `7e21bcc` 和候选 `ea82c57` 中，只在测试副本的用户态服务插入不再发起系统调用的循环。每个观察进程都是普通应用的子进程，只报告服务 PID 和等待轮数，没有发出 kill 或重启请求。冷启动使用相同源码的普通内核和未插入循环的服务。

| 观察 | 旧版，每架构 3 核 | 候选，每架构 1、3、8 核 |
|---|---|---|
| 块服务在探测请求中停转 | 20 次单刻度等待后仍未换代 | 旧调用取消。新 PID 实际读回根盘超级块，魔数及块数正确 |
| 文件服务在接到 WRITE 后、提交前停转 | 同上 | `write("bad", 3)` 返回 -1，原文件长度仍为 4 |
| 文件服务在提交后、回复前停转 | 同上 | `write("tail", 4)` 返回 4，别名已到 EOF，长度 8 |
| 收据及复读 | 调用未完成，未计入通过 | 磁盘收据序号 2，偏移 4、长度 4、状态 ACKED。普通内核冷启读到 `headtail`，根分区逐字节相同 |

六组均各发生三次服务换代，观察进程在 9–10 次单刻度等待内看到新 PID。三次共覆盖块服务一次和文件服务两次。监管进程、控制台与普通应用持续存活。归档里的 `diagnostic` 保留早期 LoongArch 失败。测试曾要求探测接口返回非零容量，但该平台的 PCI 探测实现返回零。最终验收改用真实超级块读回，在两个平台均复跑。

内核只累计服务在用户态被定时器中断的采样次数。进入允许的系统调用或载入新一代服务会清零。八次连续采样后走既有退出和监管流程。该机制不测墙钟超时，不能发现内核内等待、反复执行允许调用的停滞或全部死锁。它也要求服务将长时间纯计算拆分。没有为普通应用设置这一限制。

## 离线核对

```sh
set -eu
p=tests/evidence/proj7-stall-1225/stall.tar.xz
echo "0d0cf14d412e396c9989c8832e5ba6714189972832ee86a32880e6eb414f6a09  $p" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p" "$d"
(cd "$d" && sha256sum --quiet -c SHA256SUMS)
PYTHONPATH=tests python3 - "$d" <<'PY'
from pathlib import Path
import sys
from stall.run import audit
d = Path(sys.argv[1])
for arch in ("riscv", "loongarch"):
    for kind, role in (("all", 3), ("before", 4), ("after", 4)):
        raw = (d/"control"/arch/f"{kind}.log").read_text()
        if raw.count(f"stall waiting {role} ") != 1:
            raise ValueError((arch, kind))
    for cpus in (1, 3, 8):
        audit(d/"watchdog"/f"{arch}-{cpus}")
PY
```

## 从干净源码重跑

```sh
set -eu
d=$(mktemp -d)
for a in riscv loongarch; do
  python3 tests/stall/run.py "$a" 7e21bcc "$d/control-$a" --control
  for c in 1 3 8; do
    python3 tests/stall/run.py "$a" ea82c57 "$d/$a-$c" --cpus "$c"
  done
done
```

完整集成默认复跑三核组。测试不以输出耗时短作为恢复证明，必须同时验证新 PID、读回字节、共享偏移、收据和重启镜像。
