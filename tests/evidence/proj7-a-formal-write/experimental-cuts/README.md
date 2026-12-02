# 旧写服务退出前的磁盘状态

2026-12-03，以 `cf1935d774f7d2b80e30cf81960e8150ac46f8be` 的测试服务运行 RISC-V 和 LoongArch 各三个故障窗口。每例从新磁盘启动。只在原服务即将执行既有 `exit(0)` 的位置插入停车标记，记录逻辑请求号、旧 PID、发送者、偏移和长度，然后阻塞。宿主收到标记后终止 QEMU，直接读取该镜像。替换进程尚未启动，后续别名追加尚未执行。[插入停点的脚本](freeze_old.py) · [两架构实际盘面](disk.csv)

| 停车窗口 | 原请求 | 两架构的文件内容 | 第一槽收据（序号、偏移、长度、结果） | 第二槽 |
| --- | --- | --- | --- | --- |
| WRITE 事务开始之前 | WRITE(2) | `head` | (1, 0, 4, 4) | 全零 |
| 事务返回成功、即将回复 WRITE | WRITE(2) | `headtail` | (2, 4, 4, 4) | 全零 |
| 收到 ACK、即将回复 | ACK(2) | `headtail` | (2, 4, 4, 4) | 全零 |

六次实测均为旧服务 PID 8、发送者 PID 9、打开身份 1、逻辑请求号 `0x100000002`。镜像用三核 QEMU、`cache=directsync` 运行。此处观测的是通过测试专用调用提交事务的实验服务，停车得到的证据覆盖故障位置的磁盘内容。正式 `SVC_FS` 普通写入和监管重启另行验收。[RISC-V 串口](riscv.txt) · [LoongArch 串口](loongarch.txt)

## 复跑

在项目开发容器中准备被测版本的干净源码和固定读盘脚本。这些命令在可访问两个提交的仓库根目录执行，脚本将停点插入临时源码副本。脚本检查每个故障点与原源码精确对应，两架构生成同一份停车改动。

```bash
set -eu
audit=tests/evidence/proj7-a-formal-write/experimental-cuts/freeze_old.py
work=$(mktemp -d)
mkdir "$work/src"
git archive cf1935d774f7d2b80e30cf81960e8150ac46f8be src tests/journal | tar -x -C "$work/src"
git show 4b849e8d16e79cf906b349cab10dae366ee88d2f:tests/evidence/proj7-a-cf1935d-recovery/check_disks.py > "$work/check_disks.py"
for arch in riscv loongarch; do
  python3 "$audit" "$work/src" "$work/check_disks.py" "$arch" "$work/$arch"
done
```
