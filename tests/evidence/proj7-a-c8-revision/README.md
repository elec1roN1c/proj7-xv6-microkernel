# 合并后根盘写入与 PR #8 修订复验

主线合并 #6 的提交为 `f43ba4212be83d9c692e01cefd7638714427b2d8`，其生产源码树与已批准的 `937599e` 相同。A 在合并提交上实跑 RISC-V、LoongArch 原写者退出交接、晚完成后别名立即读 EOF，并用普通内核同盘重启核对内容。两种架构均通过。

C 的待审提交为 `c8255ce0cb95a2f282cc09e7a8a2b88707fba811`。验收在项目开发镜像、三核 QEMU 中进行。A 另以 Git 的合并结果树 `0dfa84317a2f97ddbcc6abdd4db0281ccc178856` 测试这一候选与上述主线的组合。

| 检查 | RISC-V | LoongArch |
| --- | --- | --- |
| C 原候选的正常路径 | 4 个读窗口和 4 个写窗口通过 | 4 个读窗口和 4 个写窗口通过 |
| C 原候选的漏写对照 | 点 2 检出漏写 | 点 2 检出漏写 |
| A 在比较失败处分辨实际读回的数据 | 整块比较失败，首字节 166，预期 167 | 整块比较失败，首字节 166，预期 167 |
| C 与合并后主线的组合 | 8 个正常块窗口及原写者交接、别名 EOF 通过 | 8 个正常块窗口及原写者交接、别名 EOF 通过 |

窗口 1 位于可用索引发布前，窗口 2 在索引发布后、通知设备前，窗口 3 在通知设备后，窗口 4 在回收完成且设备状态为 0 后、回复前。正常运行时每个标记各出现两次，分别来自读与写。负对照中两次模拟写保持原盘面；上一轮首字节为 `0xa6`，本轮期望 `0xa7`。A 只在独立副本的最终字节比较失败处附加打印，两架构均命中，排除了此次运行因其他 I/O 错误而失败的解释。可把这一专用标记加入 C 的判定器。生产文件请求进行中块服务换代的联合验收仍由 B、C 按 #5 推进。

[运行输出与串口](logs.tar.gz) · [用于独立核对读回字节的测试补丁](witness.patch)

在 C 候选的干净检出中先运行正常及漏写用例。要复验 A 的字节对照，在单独检出中应用本目录的补丁再运行第三条命令，各输出路径均应为新目录。

```sh
python3 tests/block_svc/run_inflight.py /tmp/c8-normal --arch both
python3 tests/block_svc/run_inflight.py /tmp/c8-control --arch both --control
# 测试副本中执行 git apply --unidiff-zero /path/to/witness.patch 后
python3 tests/block_svc/run_inflight.py /tmp/c8-witness --arch both --control
```
