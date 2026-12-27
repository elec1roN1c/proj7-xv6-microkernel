# console_svc

proj7 C · issue #11 的控制台验收：输入、编辑回显、输出和换代恢复都在
用户态 `SVC_CONSOLE` 中完成。

## 负载

`run.sh` 生成命令文件并送入 QEMU 串口：

1. `echo CONSOLE_INPUT_BEFORE`：输入经服务进入内核行缓冲，输出经内核
   环形缓冲由服务写出。
2. `echo ZZZ` + 三个退格 + `EDIT_OK`：服务端行编辑与回显。
3. `echo KILL` + `^U` + `echo KILL_OK`：整行删除。
4. `consoletest`：普通进程不能 `dev_map` 控制台、不能注入输入或读内核
   输出；随后杀死控制台服务，等待监管器换代，再输出标记。
5. `echo CONSOLE_INPUT_AFTER`：换代后的输入输出仍然工作。

## 运行

```sh
make console_svc && make run
make loongarch_console_svc && make run
# 或
bash tests/console_svc/run.sh riscv
bash tests/console_svc/run.sh loongarch
```

## 断言

成功时串口包含两次 `svcconsole: mapped/ready`（初始与重启）、
`CONSOLE_INPUT_BEFORE`、`EDIT_OK`、`KILL_OK`、`consoletest` 的四个标记、
`CONSOLE_INPUT_AFTER`；不得出现普通进程越权成功的串或 `panic:`。

原始日志在 `logs/<架构>.log`。

## 已阻塞的输入等待者（issue #11）

```sh
python3 tests/console_svc/run_waiting.py riscv /tmp/waiting-rv
python3 tests/console_svc/run_waiting.py loongarch /tmp/waiting-la
```

在临时构建中，读者持有行缓冲锁、即将睡眠时输出标记。宿主收到标记后用 `@` 触发旧服务退出。新代初始化 UART 后暂停，宿主发出 `OK` 和换行，确认三个字节均在接收队列中才继续。验收要求原读者一次读到这三个字节，服务 PID 改变，独立计数任务完成 64 次，随后 shell 仍可执行命令。只覆盖新代初始化 UART 后已入队的输入，不保证旧服务的半行、硬件 FIFO 尚未接收的字节或超出缓冲容量的输入。

## 输出在途退出（issue #11）

`run_inflight.py` 在临时副本中注入：服务写出 `KILLNOW` 前两个字节后退出，
剩余字节留在内核环形缓冲，由新代补写。`consoletest inflight` 同时用管道计数验证
独立进程在停机期间继续运行。

```sh
python3 tests/console_svc/run_inflight.py /tmp/c-inflight-rv --arch riscv
python3 tests/console_svc/run_inflight.py /tmp/c-inflight-la --arch loongarch
```

断言：`svcconsole: inflight exit`、`KILLNOW`、`RECOVERED`、`coninflight: PASS`
各一次，计数=64。

## 等待输入期间换代

`run_waitread.py` 前台运行 `consoletest waitread`，杀死控制台服务后子进程阻塞在
`read(0)`；换代就绪后输入一行，要求等待者返回完整 `HELLO_INPUT`。

```sh
python3 tests/console_svc/run_waitread.py /tmp/c-wait-rv --arch riscv
python3 tests/console_svc/run_waitread.py /tmp/c-wait-la --arch loongarch
```

### 六写者短消息

在独立源码快照中执行 `python3 tests/console_svc/run_lines.py riscv HEAD /tmp/lines-rv`，另一架构用 `loongarch` 和新目录。三核来宾中六个子进程等待管道关闭后一起开始，每进程打印 24 条带序号的短消息。主机核对消息全集、行尾和每个发送者的次序，重复三轮。程序没有规定不同进程之间的先后次序。

原多核 FAT32 现场在 shell 已返回后仍然超时。两条完成行交错成了 `...keep)b` 和 `igfile: ok...`。`2fe30a4` 的两个架构都能用上述压力用例独立复现短消息交错。`4492f2d` 将最多 64 字节的单批输出在同一把锁下加入缓冲区，用户 printf 与该批次大小一致。测试没有放宽原 SMP 匹配条件。更长的输出、内核诊断、输入回显和服务中途退出不能据此声称具有整行原子性。
