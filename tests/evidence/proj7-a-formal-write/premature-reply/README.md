# 写回复送达前检查文件数据

2026-12-04，使用项目开发镜像 `proj7-xv6-dev:baseline`、三核 QEMU 和 `cache=directsync`。普通应用在偏移 4 写入四字节 `tail`。到达停点后，宿主暂停 QEMU、复制原盘，再用普通内核启动快照的可写副本。原应用仍在等待，只有副本中的文件内容及 EOF 都通过检查，宿主才发送 `go`。

| 被测源码 | RISC-V 和 LoongArch 的结果 | 退出码 |
| --- | --- | --- |
| B 的 `1314167` | 服务收到夹具的读请求。目标写走内核，停点盘能恢复 `headtail`，正式服务收到的目标 WRITE 为 0。 | 2（未到达正式写窗口） |
| 同一源码加测试补丁 | 旧服务收到请求 `4294967298`，偏移 4、长度 4，准备回复成功 4 字节。副本重启只读到 `head`，原应用仍在等待。 | 1（数据不符） |

反例补丁只在临时目录构建。它让正式服务消费真实 IPC 载荷，但跳过持久化。无故障时，原内核路径随后完成写入，普通写、别名追加和同盘重启能通过。停在回复前才能观察到这次提前报成功。两种架构均单独保留了该时点的原盘，串口文件中列有对应的原盘 SHA-256。[补丁](control.diff) · [RISC-V 日志](riscv.txt) · [RISC-V 原盘](riscv.img.gz) · [LoongArch 日志](loongarch.txt) · [LoongArch 原盘](loongarch.img.gz)

普通内核启动时可回放文件系统日志，因此这里核对的是停点磁盘可恢复的文件数据。正式写事务与持久收据能否按同一请求号对应，留待 B 提供写入候选和收据布局后验收。

## 复跑

在开发容器内、A 的验收分支根目录执行。每次使用新输出目录。将 `arch` 换成 `loongarch` 可复跑另一架构。

```bash
arch=riscv
ref=1314167b01c09b8a266067aae64c6af5747d1de0
work=$(mktemp -d)
python3 tests/service/run_fs_write.py "$arch" "$work/base" --candidate "$ref"
# 上一步预期退出 2。以下命令构建提前报成功的反例，预期退出 1。
git archive "$ref" src | tar -x -C "$work"
git archive HEAD tests/service tests/journal | tar -x -C "$work"
git -C "$work" apply --unidiff-zero < tests/evidence/proj7-a-formal-write/premature-reply/control.diff
python3 "$work/tests/service/run_fs_write.py" "$arch" "$work/control"
```

反例的 `observed/run.log` 应以 `fswsnap: ready` 结束，`observed/at-write.log` 应出现 `expected=headtail bytes=4 actual=head`。在本目录运行 `gzip -dc riscv.img.gz | sha256sum` 可与 RISC-V 反例日志末尾的原盘散列核对；LoongArch 同理。
