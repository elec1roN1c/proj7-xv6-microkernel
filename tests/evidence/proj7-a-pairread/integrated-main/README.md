# 合入用户态块服务后的双客户端读恢复

2026-12-08，从 A 分支 `4a92b9e` 运行已有测试，使用 `--candidate` 固定导出主线 `131bba4f96029dcd5c667c554c69a12f2fcc3bb0` 的生产源码。项目基线开发容器中两架构均以三核 QEMU 启动，每轮复制干净磁盘。每个架构各通过一次普通对照和三次故障验收，宿主的判定器单元测试也通过。[RISC-V 四次启动](riscv.txt) · [LoongArch 四次启动](loongarch.txt)

六个故障窗口均观察到旧文件服务 PID 6 已收到一笔读取，另一进程对不同 inode 的读取还在同一服务队列中。两架构三轮中，先投递的 inode 依次为 46、47、46。监管器批准换代后，PID 11 为两个客户端分别完成偏移 0 和 4 的读取。两个客户端通过共享描述符别名分别读齐 `A123a456` 和 `B123b456`，随后从原描述符读到 EOF。串口同时记录了块服务和文件服务在启动阶段就绪。本例注入的是文件服务退出，块服务在途换代由 C 单独验证。

在 A 验收分支根目录及开发容器中复跑，检出须能访问主线候选提交。

```sh
out=$(mktemp -d)
for arch in riscv loongarch; do
  python3 tests/service/run_pairread.py "$arch" "$out/$arch" --candidate 131bba4f96029dcd5c667c554c69a12f2fcc3bb0
done
python3 -m unittest discover -s tests/service -p test_pairread.py
```
