# A 总集成与现场演示

在项目开发容器的仓库根目录运行。需要完整的开发工具链和目标提交的 Git 对象。仅检出主线最近一个提交也能跑 HEAD。每个架构约需 1.6 GiB 结果空间，另留编译临时空间。测试从指定提交导出 src，使用当前检出的测试脚本。未提交的生产改动不会进入镜像。

```sh
set -eu
bash tests/check_env.sh
python3 tests/integration/test_fs_write_trace.py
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
| files | xv6、ext2、FAT32 的普通内核与观察内核结果相同 | routes.csv 共 42 行。app_rc、fs_received、block_from_fs 分开看，不能用应用成功代替服务接收 |
| exec | /init 和三后端冷启动、段读取时换代 | routes.csv 共 7 行。RETRY 要有不同 PID，缓存命中允许没有新设备读 |
| ext2 | 已有块覆写，分别在服务写前、写后退出 | ordinary 和 observed 目录中核对返回值、共享偏移与同盘重启 |
| block | 日志数据、日志头及收据回写期间块服务退出 | control 为无故障对照。对比 cut-reboot 与 final-reboot 两类启动 |

脚本在现有断言失败时非零退出。末行 PASS 只覆盖表中测试。每条 `NO FS RECEIPT` 都指出缺少实际文件服务接收记录的操作。新操作码还需验证操作类型、设备和数据块。完整控制台输入及读者等待上限不在此套件中。

## 现场取证

下列命令沿用上面的 out。先保留原始串口，再投影关键行。旧 PID、请求号由本轮实际输出决定。

```sh
for arch in riscv loongarch; do
  echo "$arch"
  grep -E '^fswcheck: (begin|end)|^fswtrace: (cut|recv .*op=17922 |reply .*op=17923 )' "$out/$arch/root/observed/run.log"
  grep -E '^(before:|commit:|ack:|at-window.img:|disk.img:|NO FS RECEIPT)' "$out/$arch.txt"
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
python3 tests/service/run_inflight.py "$out/console"
python3 tests/service/run_fs_inflight.py "$out/read"
python3 tests/block_svc/run_inflight.py "$out/block"
```

## 来源与负对照

同目录除入口 run.py 之外的六个测试文件来自 A 验收提交 `c599ed26795bb07ac8297f21138b9a395404ff66` 的 tests/service，已应用仓库内 [B 的三窗口补丁](../evidence/proj7-b-formal-write/a-extra-windows.patch)。不需另取分支或再次打补丁。故障只在测试内核触发。历史提交可用时，执行 `python3 tests/integration/run.py riscv b4ccb16 "$out/old"` 应在 /init 报错 `missing or wrong FS delivery` 并非零退出。

[12 月 13 日双架构结果](../evidence/proj7-a-integration-1213/README.md) · [答辩演示](../../docs/proj7-defense/README.md)
