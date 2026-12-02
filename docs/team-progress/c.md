# C · 驱动与验证

**给 C 的提醒**　请在下方按日期更新，最新一条放在最上面。首次更新时，请补上驱动这边最近通过的测试、正在做的任务，以及下一个可以交给 B 验证的接口或样例。[可引用的 B/C 联调记录](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/b1697e4043b5abb271a6c1b5bb63d0d3aaa327e6/docs/proj7-integration.md)

## 2026-12-02 · 用户态控制台发送服务可重启

首条交接由 A 按 `c-console` 分支的提交和日志整理，后续由 C 更新本页。

**分支自测通过**　`c6a5f96` 让普通应用的控制台 `write` 经 IPC 进入用户态 `svcconsole`。分支记录覆盖 RISC-V 和 LoongArch：服务换代后立即发送 95 字节成功；旧服务已输出 8 字节后退出，首块写入返回 `-1`，串口只出现一次旧前缀，新服务可继续发送。普通构建全量回归 22/22，完整 `usertests` 两架构各 69/69。UART 寄存器访问、中断、输入编辑及启动和 panic 输出仍由内核负责。[实现与验收说明](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/c6a5f963052a28985bd997b0b144aa3839914e14/docs/proj7-service-lifecycle.md#控制台发送服务) · [分支测试记录](https://github.com/elec1roN1c/proj7-xv6-microkernel/tree/c6a5f963052a28985bd997b0b144aa3839914e14/tests/evidence/proj7-c-console)

**建议下一步**　按团队方案优先打通 `SVC_BLOCK` 的一笔真实块读，让 B 有可以对接的入口。先在 RISC-V 让用户态服务向 virtio 提交请求并回收完成项，读出一个内容已知的磁盘块，再在 LoongArch 的 PCI 路径重复。验收记录附上磁盘块号、预期和实际内容，以及同一请求从 IPC 到队列完成的日志。[团队实施方案](../proj7-plan.md)

**需要配合**　C 向 B 交付设备标识、块号单位、读写结果和最小调用样例，与 A 确认中断通知、复位与旧队列回收约定。A 复跑 B 当前的代理实验可独立进行。[A 的验收计划](a.md) · [B 的接口需求](b.md)
