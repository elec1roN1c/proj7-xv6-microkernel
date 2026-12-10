# PR #8 块服务换代复审

PR 头为 `7cfb9f69f539f8a83bea368ecf04848a6f15e6b0`，目标主线为 `0137d70bc0986c0a8c54ac2efc9e56cefab08406`。以下结果来自项目开发镜像中的三核 QEMU，两个架构分别构建。负对照只改独立测试副本。

| 对照组 | RISC-V | LoongArch |
| --- | --- | --- |
| 原样复跑三读、三写 | 6 项通过 | 6 项通过 |
| 第二个写窗口保持原盘面，新代继续返回成功；沿用原测试的相同模式 | 错报 PASS | 错报 PASS |
| 相同故障，每个窗口采用独立的新代模式 | 正确报 write point=2 failed | 正确报 write point=2 failed |
| 移除人为故障，保留独立模式 | 6 项通过 | 6 项通过 |

第二个写窗口的旧请求结果允许未知。对照把该窗口对 FAT32 临时块的两次块写都交给实际设备执行块读，保留服务故障、换代及新代成功回复。这使盘面维持第一窗口留下的数据。每份负对照串口恰有两条 `control scratch read replaces write`。原版每轮新代都用 `0xa5+i`，所以漏写仍过关；新代模式改为 `0xa5+point+i` 后，原盘面、在途旧写模式、本轮预期值可区分。这个实验说明验收程序能漏报，不代表候选驱动在正常路径上漏写。

C 的点 1 位于 `svcblock.c` 增加可用索引之后、通知设备之前。证据表和进度页应写明请求已经发布。点 3 在读取设备状态之后、检查该值是否成功之前退出；当前标记单独只能证明收到完成。要验证设备成功完成后丢失回复，应把非零状态排除出该窗口的成功计数。A 上一轮已独立验证双架构真正发布前、通知后、成功完成后三个读窗口的整块内容和复位顺序。[此前读场景的复验](../proj7-a-c-inflight/README.md)

普通构建另跑双架构完整 `usertests`，两边各 69 项通过。完整来宾回归、四组对照的串口及判定器输出均在 [logs.tar.gz](logs.tar.gz)。

## 复跑写入对照

在开发容器中，为每组使用该 PR 头的独立干净检出，并令 `E` 指向本证据目录的绝对路径。选择表中的补丁后运行同一个入口，每次使用一个尚不存在的输出目录。

| 组别 | 在检出目录依次执行 |
| --- | --- |
| 原样 | 直接运行测试 |
| 相同模式、模拟漏写 | `git apply --unidiff-zero "$E/control.patch"` |
| 独立模式、模拟漏写 | 先 `git apply --unidiff-zero "$E/distinct.patch"`，再 `git apply --unidiff-zero "$E/control.patch"` |
| 独立模式、正常写入 | `git apply --unidiff-zero "$E/distinct.patch"` |

```sh
python3 tests/block_svc/run_inflight.py "$OUT" --arch "$ARCH"
```

`ARCH` 分别取 `riscv` 和 `loongarch`。第三组每个架构独立运行应以非零状态退出并报点 2 失败。
