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
