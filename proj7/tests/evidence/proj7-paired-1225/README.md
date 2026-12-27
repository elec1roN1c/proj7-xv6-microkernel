# 配对覆盖写 · 文件服务提交两个主张

候选 `b1e33efeaa9e12ab54efee3543febc44a712da4c`，测试 `27f45b9`。本批次使用显式开关，默认构建仍是单槽。只合并相邻票号、不同 inode、两份都已分配空间的单块内覆写。两份数据由各自客户端预先复制，写门和文件引用覆盖整次决策。单个 WRITE 附带两个 inode 号和第二个偏移，服务必须读取该附件，分别算出块号。内核核对原始请求并在两个 inode 均上锁后检查两个映射，随后才进行第一处修改。偏移和 ACK 按各自请求号独立结算。

| 每架构 | 满块 ACK | 512 B ACK |
|---|---:|---:|
| 普通配对、断电、服务接替、错误位置等 | 12 | 16 |
| 共享描述的非配对对照 | 7 | 7 |
| 正常两次覆写的设备写请求 | 8 | 8 |
| 合计设备写入字节 | 10240 | 9216 |

共 84 组，其中错误落点 8 组。测试把第一个位置换成第二个合法位置，或把第二个换成第一个。两种情况下，拒绝结果均为 −1 和 −1，描述偏移未推进，前后完整 2000 KiB 根分区相同，两条收据仍为空，冷启动内容未变。断电试验检查未发布重做的丢弃、发布后的双写重放及再次重启。两条未确认记录均存活时，新写返回结果未知，防止覆盖待确认结果。只有复用已确认槽的操作可以进入。尚未提供通用应用的跨重启恢复接口，保留实验配置。

两次早期中断保留在 `diagnostic`。`pair22` 的审计把准备文件的重做也算入样本，现按客户端启动事件划分窗口。`pair24` 的错误落点实验已收到拒绝，控制端少恢复一次暂停，导致等待最后一个 ACK 超时。修正后两种配置都从头运行。

## 离线复核

```sh
set -eu
p=tests/evidence/proj7-paired-1225/dual.tar.xz
echo "fce52bedcc9a240a8a48191891b6e211eee8fe88f36ef0c58f54272feacf012f  $p" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p" "$d"
(cd "$d" && sha256sum --quiet -c SHA256SUMS)
python3 tests/integration/replay_pair.py "$d"
```

729 个文件中，.img 仅保留完整 xv6 分区，离线程序按日志重建请求次序，检查仲裁、收据、原始分区、重启后的结果及 QMP 计数。另附双槽独立确认日志与超级块快照，未计入上述 84 组。

## 实跑

```sh
set -eu
d=$(mktemp -d)
for a in riscv loongarch; do
  python3 tests/integration/run_pair.py "$a" b1e33ef "$d/$a/whole" --placement
  python3 tests/integration/run_pair.py "$a" b1e33ef "$d/$a/sector" --placement --sector-ack
  python3 tests/integration/run_slots.py "$a" b1e33ef "$d/$a/slots" --sector-ack
done
```
