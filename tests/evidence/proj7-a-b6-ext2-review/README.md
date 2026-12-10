# B 的根盘单块写入与 ext2 冷读复审

| 候选 | 构建输入 | 独立验收结果 |
| --- | --- | --- |
| PR #6 最终提交 `937599edd4eb7c13369591d7532f13180a84b3df` | 与已测修补 `f77ba73` 的 `src` Git 树相同，均为 `f2b58e66857d8d8d805fc966d3542dd96331068f` | 在最终提交上双架构复跑原写者退出、晚完成与别名 EOF、六个写入窗口、八个双客户端读取用例，通过。 |
| ext2 分支头 `3042863612fbfac9c1234c3793186c178a44d786` | 与生产提交 `2031b2dec45543cc99f5833d034417d43d7f14fd` 的 `src` 树相同，均为 `0cd6707d8afe7f6c27b9059a2d6fb9b77bb500c4` | RISC-V 三后端 42 行记录，ext2 冷读路径通过。双架构 ext2 专项、服务回归及稀疏文件读回通过。 |

### 根盘写入

晚完成场景下，`dup` 别名首次读取返回 0，同盘重启后原文件为 `headLATE`。三个丢回复或终止窗口覆盖提交前、提交后回复前、ACK 回复前，分别比对了切断时及恢复后的磁盘数据、收据状态和偏移。原候选的最后五项文件差异均为文档或证据。本次使用最终候选复跑上述定向测试；此前同一生产源码两架构的 22/22 矩阵和各 69/69 完整 usertests 见[原始回归记录](../proj7-a-pr6-revision/README.md)。

### ext2 普通文件数据读

同盘冷启动后，应用 PID 9 从设备 2 的 inode 15 重开文件，文件服务 PID 6 收到操作 2（块 164，偏移 0，长度 8），块服务 PID 5 完成该设备该块的读。应用逐字节核对 `NEXTDATA`，随后读取返回 EOF。检查了 EOF 对应行及串口，文件服务请求、目标盘块读、目标盘块写和其他设备 I/O 均为零。在 `937599e` 对照上应用也读到正确内容，但 ext2 专用路径判定器因缺少文件服务请求而正确拒绝。[候选表](candidate-routes.csv) · [对照表](baseline-routes.csv)

双架构另外使用普通内核读取 4,185 字节文件。宿主用 debugfs 核对其逻辑块 1、2 是空洞，0、3、4 已分配。来宾交替用原描述符和 dup 别名进行非对齐跨块读取，逐字节核对数据、空洞零填充、末次短读与 EOF。ext2 专项、大文件读回及服务入口回归也在两架构通过。本次验收范围是已挂载 ext2 上的普通文件数据读。目录与路径查找、块映射、创建和写入仍由内核处理。

**给 B 的建议**　在 EOF 的判定器中加入目标盘块写数和其他设备 I/O 数均为零的断言，与已观测的串口和文档表述一致。该建议不影响本次冷读结论。

### 复跑与原始材料

使用项目开发镜像、三核 QEMU。普通候选与带探针的候选各自启动，原始串口、磁盘核对输出和稀疏文件实验脚本见[日志包](logs.tar.gz)。三后端入口、原写者交接和双客户端读工具取自 A 的 `93fa99c`。原三个额外写窗口使用同一工具副本并执行 `git apply --unidiff-zero` 应用 B 的 `a-extra-windows.patch`。

```sh
# 在含相应提交对象的 A 工具检出中，为每次运行选择新的输出目录
python3 tests/write_handoff/run.py riscv 937599e /tmp/owner-rv
python3 tests/write_handoff/run.py loongarch 937599e /tmp/owner-la
python3 tests/backend_route/run.py 3042863 /tmp/ext2-candidate
git show 3042863:tests/service/check_ext2_read_route.py > /tmp/check-ext2-route.py
python3 /tmp/check-ext2-route.py /tmp/ext2-candidate
```

在开发容器中复跑附加稀疏读时，将上述 A 工具检出置于 `/audit/repo`，使其可解析 `3042863`，创建 `/audit/out`，从该检出运行日志包内的 `sparse.py riscv` 或 `sparse.py loongarch`。
