# A 复验 C 的块服务在途换代

RISC-V 和 LoongArch 分别从 `7cfb9f69f539f8a83bea368ecf04848a6f15e6b0` 的干净检出运行 C 提供的测试入口。每种架构的三个读场景和三个写场景通过，共 12 项。旧服务依次退出，替换代重新 READY，两个架构的判定器均通过。[原始判定输出](candidate-run.txt) · [两架构串口](serial.tar.gz)

| 读请求的退出位置 | RISC-V 旧 → 新 PID | LoongArch 旧 → 新 PID | A 的附加检查 |
| --- | --- | --- | --- |
| 发布队列可用索引前 | 5 → 9 | 5 → 9 | 两架构复位状态均为 0，新代读回 1,024 字节一致 |
| 通知设备后、等待完成前 | 9 → 10 | 9 → 10 | 同上 |
| 回收完成且设备成功、IPC 回复前 | 10 → 11 | 10 → 11 | 同上 |

C 原版的第一个故障点在写入可用索引之后、发出通知之前。A 在测试副本另设真正的发布前窗口。三个读窗口均保留生产写入准入规则，对比旧代读出、新代读出及宿主原始镜像中根盘块 1 的全部 1,024 字节。每轮确认旧设备复位到状态 0 后，新代才映射设备并报告就绪。两架构的已知块 SHA-256 均为 `c2862a4f4c71c74c67c026d65b976628181e9710b32b7c1c859b9f05872634a8`。[附加检查结果](whole-block.txt)

C 原版写场景直接访问测试盘的临时块，旧请求返回不确定后由新代写入并读回。写场景使用测试构建中的直接块接口。生产文件服务写入期间的块换代，以及原在途写是否已经提交，需要另用文件层收据及相应盘面验证。

在开发容器中的 C 候选检出运行第一条命令。在拥有 C 候选提交对象的 A 验收分支运行后两条，每个输出目录均需为新目录。[A 的运行器](../../block_handoff/run.py)

```sh
python3 tests/block_svc/run_inflight.py /tmp/c-candidate --arch both
python3 tests/block_handoff/run.py riscv 7cfb9f69 /tmp/a-c-read-riscv
python3 tests/block_handoff/run.py loongarch 7cfb9f69 /tmp/a-c-read-loongarch
```
