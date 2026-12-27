# RC3 双架构验收

2026 年 12 月 27 日，在容器内构建和运行 QEMU。受测提交 `bf3c630`，生产源码树 `75c7416e722c1193f6523293a06d3a8896fcc0b5`。打包和测试脚本有独立提交。[本版标识](version)的第二行对应交付根目录 [VERSION](../../../VERSION) 的 `source-tree`。在无历史副本中重建时会生成临时 Git 提交，因此矩阵、文件模型及集成目录中的第一行标识可能不同。复验时先比较生产树，再核对测试所记录的临时提交。

## 两个可独立验证的变化

**谁决定能否创建？** [内核取消三卷查名回调](../../../docs/contest/rc3-namespace.md)，将创建、硬链接的查重以及普通目录上行交给文件服务。服务必须明确返回无同名项，错误和未回复不能授权插入。每端核对 44 条路径回复和 106 项目录读回，拒绝 21 条错误预查回复，预查阶段换代 3 次。只看应用成功不足以定位执行者，[映像检查](roles.txt)同时核查每个服务的装载段、调用引用及旧内核入口是否残留。

**写入何时生效？** [短覆写](../../inline_redo/README.md)将 32 B 收据与重做信息放入同一扇区。只适用于默认单槽下根卷已映射、文件不增长、单块内至多 368 B 的写入。常规提交发出三笔设备写，依次发布、写回、确认。主机在写回之前停机，普通内核重启后须看到新内容。若确认前已提交另一笔事务，重启不得把新内容覆盖掉。[三版本同机实测](../proj7-small-write-rc3/README.md)包含每一轮计时和冷启动核对。

## 结果怎样计数

| 检查项目 | 结果与口径 | 原始记录 |
|---|---|---|
| 回归矩阵 | 30/30。每端 11 组基线、3 组服务及 1 组完整 usertests。两端各 69 项，含 6 个慢测，已计入矩阵 | [名称与结果](matrix/check.txt) · [详细输出](matrix/records.tgz) |
| 总集成 | 两端从头运行，含确认和双写者选项。三卷创建、首写服务退出、满盘、跨块、收据、服务接替与重启检查通过 | [RISC-V](integration-riscv/run.txt) · [LoongArch](integration-loongarch/run.txt) |
| 三卷文件模型 | 两端 × 三种核数 × 三个种子，18/18 组。55,296 步，6,768 次预期拒绝，核对 1,248,348 B，调用间换代 162 次 | [结果](model/run.txt) · [原始记录与分区](model/model.tgz) |
| 名称及创建 | 每端 21 条错误预查、38 个错误提案被拒。每卷 4 个并发打开者 | [预查](lookup/run.txt) · [创建与挂载](fs-cases/run.txt) |
| 短覆写恢复 | 双端合计 28 次启动，含发布前后、安装后、再次中断、后继事务及错误块号和请求号 | [原始分区与串口](../../inline_redo/dual.tar.xz) · [摘要](../../inline_redo/summary.txt) |
| 长度与偏移 | 每端 8 组，覆盖 368/369 B、跨扇区、跨块、首个间接块及增长。每次重开逐字节核对，最后同盘冷读 | [RISC-V](limits/riscv-live.txt) · [LoongArch](limits/loongarch-live.txt) · [来宾](../../inline_redo/limits.c) |
| MIT rev5 另测 | 每端覆盖日志恢复、两类孤儿、forktest 和 stressfs 的 5 个文件。grind 只观测两个进程都持续前进 | [RISC-V](rev5/riscv-crash.txt) · [LoongArch](rev5/loongarch-crash.txt) · [驱动](../../release/rev5/run.py) |

**保留失败现场。** 首轮 [RISC-V](integration-riscv/first-attempt.txt) 和 [LoongArch](integration-loongarch/first-attempt.txt) 在旧创建路由检查中停止。它只预期 CREATE。RC3 先向用户态发送操作码 15。修正后的[检查器](../../service/check_create_route.py)要求预查、父目录身份、版本、名称与后续创建请求吻合。两端均重新跑完，生产树不变。[块服务接替实验](../../file_block_handoff/README.md)同时检查默认短覆写和强制整块日志的对照。级联故障使用整块日志对照，不能算成默认短覆写的额外通过次数。

## 离线核验与实跑

进入工程根目录的交付容器，使用新的工作目录。第一条脚本先检查清单、重建生产树，再分别复核历史记录与本版数据。离线检查从原始输出核验矩阵、模型、名称回复、级联磁盘、内联重做和性能样本。总集成保存两端的日志与根卷快照（[RISC-V](integration-riscv/records.tar.xz) · [LoongArch](integration-loongarch/records.tar.xz)），没有保存每个用例的全部附加卷。重新生成完整测试盘需运行集成脚本。

```sh
set -eu
d=$(mktemp -d)
bash tests/release/verify_delivery.sh "$d/offline"
bash tests/release/from-export.sh matrix "$d/check"
bash tests/release/from-export.sh integration "$d/integration"
bash tests/release/from-export.sh model "$d/model"
python3 tests/release/rev5/run.py --run "$d/rev5"
python3 tests/inline_redo/limits.py "$d/limits"
for a in riscv loongarch; do
  python3 tests/inline_redo/run.py "$a" "$d/redo-$a" --run
done
```

**适用范围。** 内核仍管理挂载表、块缓存、打开文件、元数据写入与日志。收据和重做信息的共同发布依赖同一 512 B 扇区原子写及设备按序完成。实验在完整设备请求之间停机，不覆盖扇区撕裂或真机断电。若有待重放的记录，应先用 RC3 恢复，旧内核不识别该格式。RC2 的回放与性能归档保留为历史对照，不能代替本版的实测。

## 稳定复验补充

本次保持同一生产树，单独调整测试控制与记录核验。历史 Rev5 记录仍在 [rev5/](rev5/)，新证据在 [rev5-event.tar.xz](rev5-event.tar.xz)。[原驱动及输入摘要](../../release/rev5/inputs.git)未改。带 `--run` 的[复验入口](../../release/rev5/run.py)会校验导出源码树、重建系统并运行测试。

原版驱动发出 `logstress` 后固定等待两秒。内存盘上压力写入可能更早耗尽空间，届时没有待恢复事务。控制器只在临时构建副本中增加 QEMU 监控端口。第一次启动后，它只读观察卷上日志，等到目录内出现 f5、日志非空、至少一个目标块仍待安装，且恢复后的 f5 有数据，再用 QMP 保持暂停。若暂停前已经完成写回，则恢复运行，等待下一次提交。原版脚本负责终止、冷启动、目录检查和两项孤儿测试。此法验证指定提交状态下的恢复，不能用于估计随机断电命中率。直接单跑原版定时脚本仍可能错过窗口。

[磁盘核对器](../../release/rev5/cut.py)从断电快照独立计算预期根分区，仅写入对应日志块并清零日志计数。逐字节比较实际冷启动盘，核对分配位图、重放顺序、f5 的 inode、长度与内容。历史和新增实验分开回放，不合并计数。

内联重做沿用原有六个时点和两个拒绝场景，[更新后的证据](../../inline_redo/dual.tar.xz)来自新检查器的双架构复跑。两项测试均使用默认调度与 3 个虚拟核，生产内核和上游输入未变。`bash tests/release/verify_delivery.sh "$d/offline"` 包含两项复验的离线回放及反例检查，须使用新的输出目录。
