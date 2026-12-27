# 根卷短覆写在何时生效

在已有的 8 字节文件 `seedDATA` 中，应用从偏移 0 写入 4 字节 `NEXT`。新数据尚未写回原位置时，只要收据和重做记录已经一起发布，普通内核从同一磁盘启动就应当读到 `NEXTDATA`。RISC-V 与 LoongArch 实测一致。每种架构 6 组实验各启动两次，另有 2 次拒绝测试，双端共 28 次启动。

| 场景 | 停机时原位置内容 | 收据 | 内联记录 | 启动后冷读 |
|---|---|---|---|---|
| 发布前 `before` | seedDATA | 空 | 无 | seedDATA |
| 发布后、写回前 `published` | seedDATA | 已提交 | 有 | NEXTDATA |
| 写回后、确认前 `installed` | NEXTDATA | 已提交 | 有 | NEXTDATA |
| 普通写入返回后 `acked` | NEXTDATA | 已确认 | 无 | NEXTDATA |
| 恢复过程中写回后再停机 `again` | NEXTDATA | 已提交 | 有 | NEXTDATA |
| 确认前已有另一笔事务提交 `drain` | LATEDATA | 已提交 | 无 | LATEDATA |

**如何核对。** [来宾程序](../file_block_handoff/joint.c)以共享描述符核对写入位置。测试只在临时构建副本插入停机点，冷读一律使用插桩前编译的普通内核。主机解析目录、块映射、分配位图、收据、内联记录及普通日志头，再逐字节比较重启前后的 2,000 KiB 根分区。只允许修改预期的目标字节并清除内联记录。普通启动重放不替原应用确认。

**顺序与反例。** `again` 从 `published` 的停机镜像启动，在安装数据后、清记录前再次停止。若另一个事务先于确认提交，旧记录不得覆盖它。为固定这个顺序，`drain` 在测试内核中插入独立的普通日志事务，将同一范围改成 `LATE`，提交后立即停机。另从 `published` 快照分别将目标改为另一文件实际占用的块、将内联记录的请求号改为下一号。普通内核两次均报 `panic: invalid inline redo` 并停止启动，整个根分区保持不变。这验证了拒绝错误记录的行为，没有实现坏盘修复。

**适用边界。** 仅默认单槽、根卷已有单块内且文件不增长的至多 368 B 覆写可以采用此路径。额外的[逐字节检查](limits.c)从 1 B 测到 368/369 B 分界、跨块、首个间接块与文件增长，最后同盘冷读。运行 `python3 tests/inline_redo/limits.py "$(mktemp -d)/limits"`。有未清理的重做记录时须先用 RC3 恢复，旧内核不识别该记录。

## 串口与故障盘

异常报告由内核直写串口，控制台服务同时可能在排空启动消息。新检查器对原始字节流逐个归属，只接受完整的 `panic: invalid inline redo` 与已知、不可重复的启动消息按各自顺序交错。不会跳过未知字符。出现 shell、其他报错、缺字或分区变化均无法通过。[反例测试](test_serial.py)验证交错、删字、错字与额外输出。正常启动和冷读仍走原有检查。故障注入阶段即使等待超时也保存当时的根分区，方便复查。

## 重现与复核

[测试脚本](run.py) · [结果摘要](summary.txt) · [双架构串口、构建输出与根分区](dual.tar.xz) · [生产实现](../../src/kernel/fsredo.c)

在工程根目录的交付容器执行。第一组命令离线核验记录，第二组命令重新编译并启动 QEMU。

```bash
set -eo pipefail
d=tests/inline_redo
r=$(mktemp -d)
python3 -m tarfile --filter data -e "$d/dual.tar.xz" "$r"
sha256sum -c "$r/inputs.sha256"
cat "$r/source-tree"
for a in riscv loongarch; do
  python3 -B "$d/run.py" "$a" "$r/$a"
done | cmp - "$d/summary.txt"
```

```bash
set -e
w=$(mktemp -d)
for a in riscv loongarch; do
  python3 -B tests/inline_redo/run.py "$a" "$w/$a" --run
done
```

2026 年 12 月 27 日由dsh执行。受测提交 `bf3c630`，生产树 `75c7416e722c1193f6523293a06d3a8896fcc0b5`。三虚拟核，QEMU 8.2.2，`cache=directsync`。测试仅验证根卷单槽下这种不增长的单块覆写。依赖同扇区原子写和完成顺序，停机点均在完整设备请求之间，不覆盖扇区撕裂或物理掉电。
