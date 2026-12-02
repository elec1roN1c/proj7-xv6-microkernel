# A · 内核、IPC 与联调

## 2026-12-02 · 已独立复验 B 的日志事务

在 B 的 `fcea9b3` 上复验了 xv6 根盘的数据和收据能否一起恢复。RISC-V 和 LoongArch 各测三个断电窗口，合计 6/6 通过。提交前停机，两者保留旧值；提交后、安装前停机，两者一起恢复新值；故意拆为两笔事务时，观察到新数据配旧收据。第二轮直接读取 18 个磁盘快照时点，核对了日志头指向的数据块。两个架构的普通内核可装载字节也分别与主线基准一致。[复验报告与原始输出](../../tests/evidence/proj7-b-journal-recheck/README.md)

此前 A 的主线回归为 22/22，双架构完整 `usertests` 各 69/69，代理故障用例各连续 20 轮。对应代码为 `0db5a5d`，验收记录归档于 `664e5dd`。[内核与 IPC 验收记录](../proj7-a.md)

### 下一步 · 独立复跑文件服务退出用例

B 的 `08ae8b3` 已将原定的 `head/tail/!` 场景接入 A 的文件代理。A 从该提交的干净工作树运行以下命令，输出写入尚未创建的目录。现有实验自带磁盘和测试服务，可以先于 C 的块驱动进行。[被测实现和运行说明](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/08ae8b3d4fac4244a575a09c77ea81423e6ec9c3/docs/proj7-b-journal.md)

```sh
python3 tests/journal/run.py riscv /tmp/proj7-ab-riscv --service-recovery
python3 tests/journal/run.py loongarch /tmp/proj7-ab-loongarch --service-recovery
```

| 旧服务退出时机 | 原应用写 `tail` 的返回值 | `dup` 别名写 `!` 的偏移 | 重启后读盘 |
| --- | --- | --- | --- |
| 写入事务开始前 | `-1` | 4 | `head!` |
| 已提交，尚未回复 WRITE | `4` | 8 | `headtail!` |
| 已收到 ACK，尚未回复 ACK | `4` | 8 | `headtail!` |

**验收**　两个架构共六例均通过。核对替换服务收到的请求顺序、重启后的文件内容及两条磁盘收据，确认旧 `WRITE(tail)` 没有重放、共享偏移只结算一次。A 归档被测提交、运行命令和六例输出；若有差异，把首个失败窗口及日志交给 B。通过后，A、B 再用同一组断言验收由监管器拉起的正式 `SVC_FS`。[B 的进度](b.md)
