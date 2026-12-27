# 写入恢复测试的负对照

2026 年 12 月 2 日，从提交 `0db5a5ddc626114fdfc7146374b134563c6eb9aa` 分别构建三个快照。每个快照在 Docker 中启动一次 RISC-V QEMU 8.2.2，使用 3 个虚拟 CPU 和 128 MiB 内存，运行同一份来宾程序 `proxytest`。

| 快照 | 唯一的代码差异 | 来宾结果 | 运行器退出码 |
|---|---|---|---|
| [干净对照](clean.txt) | 无 | 总 PASS 出现 1 次 | 0 |
| [偏移重复推进](double-offset.txt) | `settle()` 将成功字节数的两倍加到共享偏移 | `FAIL offset or size` 出现 1 次，总 PASS 为 0 次 | 1 |
| [提交后误报失败](false-error.txt) | 保留已提交的字节和正确偏移，向原写入者返回 −1 | `FAIL lost write result` 出现 1 次，总 PASS 为 0 次 | 1 |

第一个变体的替代服务检测到后续请求的偏移错误后退出。另一个进程仍在等待服务，宿主运行器随后等候 shell 提示符超时。第二个变体中，写入者先报告返回值错误，父进程再报告子进程异常退出。脚本要求来宾串口出现对应的完整断言，两种变体均无内核 panic。归档串口文本仅清除了回车和末尾单独的 shell 提示符。

以下复现命令在已构建项目开发镜像的 Linux 或 WSL 环境中，从 Git 仓库根目录执行。

```bash
bash tests/proxy/check_oracle.sh 0db5a5ddc626114fdfc7146374b134563c6eb9aa proj7-xv6-dev:baseline
```

本次镜像 ID 为 `sha256:cb8dcc0527b23f13dcd6532539cb8369340dc193bd3a83a24a2d09d26170bcc8`。脚本打印原始串口与驱动日志所在的临时目录。每个变体只更改其临时源码副本。
