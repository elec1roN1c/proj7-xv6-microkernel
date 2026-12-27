# proj7 C · 控制台完整用户态验收（issue #11）

控制台服务 `SVC_CONSOLE` 拥有 UART 寄存器窗口：输入、行编辑与回显、
输出都由用户态服务完成；内核只保留输出环形缓冲、行注入和 panic/早期
启动的同步兜底。

## 结构

| 路径 | 职责 |
|---|---|
| `dev.c` | 映射 UART 窗口（含页内偏移），中断转事件，服务死亡时屏蔽中断 |
| `console.c` | 内核输出环形缓冲（`klog`）、`console_readlog/input/ctrl` 系统调用、行缓冲注入 |
| `user/svcconsole.c` | UART 初始化、RHR 读取、行编辑回显、THR 输出、环形缓冲排空 |
| `user/consoletest.c` | 越权拒绝、杀死服务、等待换代 |

## 故障与恢复

服务被杀死时，内核屏蔽 UART 中断并保留输出环形缓冲；新代初始化 UART、
排空缓冲、接受停机期间 FIFO 中的输入后报告就绪。测试中的 `consoletest`
记录旧/新 PID，随后下一行命令仍可正常输入输出。

## 结果

| 架构 | 输入 | 退格编辑 | ^U 整行删除 | 换代恢复 | 越权拒绝 |
|---|---|---|---|---|---|
| RISC-V | PASS | PASS | PASS | PASS | PASS |
| LoongArch | PASS | PASS | PASS | PASS | PASS |

原始串口：[RISC-V](riscv.txt) · [LoongArch](loongarch.txt)

## 输出在途退出

`run_inflight.py` 在测试构建的 `svcconsole` 中注入：服务写出 `KILLNOW`
的前两个字节后退出，剩余字节留在内核环形缓冲；新代必须把它们恰好补写
一次。独立子进程通过管道计数 64 次，证明服务停机期间其他进程继续运行。

| 架构 | `KILLNOW` 次数 | `RECOVERED` | 独立计数 | 旧/新 PID |
|---|---|---|---|---|
| RISC-V | 1 | 1 | 64 | 4 → 10 |
| LoongArch | 1 | 1 | 64 | 4 → 10 |

串口：[RISC-V](riscv-inflight.txt) · [LoongArch](loongarch-inflight.txt)

```sh
python3 tests/console_svc/run_inflight.py /tmp/c-inflight-rv --arch riscv
python3 tests/console_svc/run_inflight.py /tmp/c-inflight-la --arch loongarch
```

## 复跑

```sh
bash tests/console_svc/run.sh riscv
bash tests/console_svc/run.sh loongarch
```

## 边界

- panic 与早期启动仍由内核同步直写；panic 时服务可能正在写 THR，输出
  可能交织，这是应急路径的明确边界。
- 服务停机期间内核环形缓冲满时丢弃输出（`klog.lost` 计数），不阻塞
  `printf`；用户 `write()` 在缓冲满时等待。
- 输入在服务停机期间最多保留 16550 FIFO 的字节数，其余丢失；新代就绪
  后恢复正常。

## 等待输入期间服务退出

`run_waitread.py` 在前台运行 `consoletest waitread`：程序杀死控制台服务，子进程阻塞在
`read(0)`；服务换代就绪后向串口输入一行，等待者必须返回该行完整字节。

| 架构 | 旧/新 PID | 等待者返回 |
|---|---|---|
| RISC-V | 4 → 10 | `HELLO_INPUT` |
| LoongArch | 4 → 10 | `HELLO_INPUT` |

串口：[RISC-V](riscv-waitread.txt) · [LoongArch](loongarch-waitread.txt)

```sh
python3 tests/console_svc/run_waitread.py /tmp/c-wait-rv --arch riscv
python3 tests/console_svc/run_waitread.py /tmp/c-wait-la --arch loongarch
```
