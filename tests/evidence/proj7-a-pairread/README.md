# 两个普通文件读取者遇到同一次文件服务退出

12 月 4 日，从测试工具 `dd2d730` 的干净检出对 B 的生产源码 `cf1935d` 运行。RISC-V 和 LoongArch 各用普通内核跑一次，再分别用观测内核从三份新盘启动。普通对照 2/2 通过，六次观测均命中预期的 IPC 状态并通过恢复验收。第二轮交换两个文件对应的子进程创建次序。

| 架构 | 普通内核 | 首笔已投递的 inode（按轮次） | 两个客户端均恢复 |
| --- | --- | --- | --- |
| RISC-V | [通过](riscv/ordinary.txt) | 44、45、44 | [第 1 轮](riscv/fault-1.txt) · [第 2 轮](riscv/fault-2.txt) · [第 3 轮](riscv/fault-3.txt) |
| LoongArch | [通过](loongarch/ordinary.txt) | 44、45、44 | [第 1 轮](loongarch/fault-1.txt) · [第 2 轮](loongarch/fault-2.txt) · [第 3 轮](loongarch/fault-3.txt) |

在旧文件服务 PID 5 即将回复首笔读取时，观测内核在同一把 IPC 锁下检查两笔请求。首笔已经由服务接收并传输了数据，尚未回复调用者；另一笔属于不同的 PID 和 inode，仍在发往 PID 5 的队列中。只有观察到两种状态同时成立，测试才让旧服务退出。监管器批准重启后，替换服务 PID 10 分别对两个 inode 处理偏移 0、4 的读取。[IPC 停点和观测实现](../../service/pairread_kernel.c)

两个普通进程自行逐字节核对各自文件的前四字节（`A123`、`B123`），再用自己的 `dup` 别名读后四字节（`a456`、`b456`），最后用原描述符读到 EOF。父进程核实两个子进程均以 0 退出。宿主另核对各 PID、inode、服务代际与偏移之间的对应关系。去掉排队记录、改错一个应答的 inode、把后续读取的偏移改回 0，均会令判定失败；仅有普通内核的成功输出也无法通过故障验收。[来宾程序](../../service/pairread.c) · [反例测试](../../service/test_pairread.py)

在 A 验收分支的仓库根目录，使用项目开发容器执行。运行器把固定候选的生产源码导出到临时目录，只有观测内核会链接读取两笔 IPC 状态的测试对象。环境使用三核 QEMU 8.2.2 和 `cache=directsync`。每次启动的命令、完整串口及客户端结果见上表。

```bash
set -eu
out=$(mktemp -d)
for arch in riscv loongarch; do
  python3 tests/service/run_pairread.py "$arch" "$out/$arch" --candidate cf1935d774f7d2b80e30cf81960e8150ac46f8be
done
python3 -m unittest discover -s tests/service -p test_pairread.py
```

本轮由 Codex 按 A 的计划在真实 QEMU 中执行。结论覆盖两个不同根盘文件的并发读取与同一服务的换代，正式文件写入及其持久收据另行验收。
