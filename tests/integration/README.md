# A 总集成与现场演示

在项目开发容器的仓库根目录运行。需要完整的开发工具链和目标提交的 Git 对象。仅检出主线最近一个提交也能跑 HEAD。每个架构约需 1.6 GiB 结果空间，另留编译临时空间。测试从指定提交导出 src，使用当前检出的测试脚本。未提交的生产改动不会进入镜像。

```sh
set -eu
bash tests/check_env.sh
python3 tests/integration/test_fs_write_trace.py
python3 tests/backend_route/test_create_exits.py
out=$(mktemp -d)
echo "$out"
sha=$(git rev-parse HEAD)
for arch in riscv loongarch; do
  python3 tests/integration/run.py "$arch" "$sha" "$out/$arch" >"$out/$arch.txt" 2>&1 || {
    tail -40 "$out/$arch.txt"
    exit 1
  }
  cat "$out/$arch.txt"
done
```

## 如何判读

| 输出目录 | 检查 | 证据 |
| --- | --- | --- |
| root | 普通写、读等待、提交前退出、提交后缺回复、确认后缺回复 | before、observed、ack 下的 run.log、check.log、at-window.img 和 disk.img。宿主判定器独立核对文件和收据 |
| files | xv6、ext2、FAT32 的普通内核与观察内核结果相同。核对创建、首写、覆写、冷读和 EOF | routes.csv 共 42 行。结合串口核对服务操作码和目标卷块完成。每卷另测 4 次退出，见 exit-*-create-exit.txt |
| exec | /init 和三后端冷启动、段读取时换代 | routes.csv 共 7 行。RETRY 要有不同 PID，缓存命中允许没有新设备读 |
| ext2、fat32 | 已有范围覆写，各跑普通内核、观察内核无故障、写前退出、写后未回复退出 | 每卷在 ordinary-0 和 observed-0/1/2 下核对返回值、共享偏移与同盘重启 |
| block | 日志数据、日志头及收据回写期间块服务退出 | control 为无故障对照。对比 cut-reboot 与 final-reboot 两类启动 |

总入口使用 [三后端验收](../backend_route/README.md) 的 `--create-exits`。三卷的创建、首写、覆写共 9 个阶段均须有匹配的文件服务接收记录。缺少任一项时脚本非零退出。关闭、重开等阶段的 `fs_received` 可以为空。创建和首写各在执行前和完成后未回复时退出，检查请求标识、旧进程到新进程的交接，以及最后一代收到的读请求。单独重启读回 `seedDATA` 后再核对覆写用例的 `NEXTDATA`，两组使用独立镜像。

逐行比较 ELF 表前请对齐交叉工具链。对 `317eafe` 的 RISC-V 实测中，GCC 11.1 和 13.2 生成的 `/go` 装载总量相差 48 字节，后者多读了一个 FAT32 簇的前 9 字节。[两次结果与复跑命令](../evidence/proj7-b-merged-fs/README.md)

## 现场取证

下列命令沿用上面的 out。先保留原始串口，再投影关键行。旧 PID、请求号由本轮实际输出决定。

```sh
for arch in riscv loongarch; do
  echo "$arch"
  grep -E '^fswcheck: (begin|end)|^fswtrace: (cut|recv .*op=17922 |reply .*op=17923 )' "$out/$arch/root/observed/run.log"
  grep -E '^(before:|commit:|ack:|at-window.img:|disk.img:)|CREATE and FIRST_WRITE exits PASS' "$out/$arch.txt"
  grep -E '^mutation (cut|replacement)' "$out/$arch/files/exit-fat32-create-exit.txt"
  cat "$out/$arch/exec/routes.csv"
done
```

## 补齐主线回归

下列命令测试当前检出。测试候选前请先检出该版本，避免混用不同 src。完整回归、服务与 IPC、块设备在途、控制台输出和文件读取中断分别保留日志。

```sh
make verify-all
for arch in riscv loongarch; do
  bash tests/verify_a.sh "$arch" 20 "$out/verify"
  bash tests/service/run.sh "$arch" gate
done
python3 tests/console_svc/run_inflight.py "$out/console"
python3 tests/service/run_fs_inflight.py "$out/read"
python3 tests/block_svc/run_inflight.py "$out/block"
```

## 来源与负对照

同目录除入口 run.py 之外的六个测试文件来自 A 验收提交 `c599ed26795bb07ac8297f21138b9a395404ff66` 的 tests/service，已应用仓库内 [B 的三窗口补丁](../evidence/proj7-b-formal-write/a-extra-windows.patch)。故障只在测试内核触发。

保留历史提交时，可在当前检出中用以下两条命令分别验证负对照，预期均非零退出。

- `python3 tests/integration/run.py riscv adafbea "$out/pre-create"` 会生成完整文件表，在第一处缺失时报 `xv6 create missing SVC_FS delivery`。该版已支持 FAT32 覆写，三卷创建和首写尚未接入。
- `python3 tests/exec_route/run.py riscv b4ccb16 "$out/pre-exec"` 单独核对 ELF 路径，在 /init 报 `missing or wrong FS delivery`。单独运行可避开更早的文件检查。

[12 月 14 日合并验收](../evidence/proj7-a-integration-1214/README.md) · [12 月 13 日双架构结果](../evidence/proj7-a-integration-1213/README.md) · [答辩演示](../../docs/proj7-defense/README.md)
