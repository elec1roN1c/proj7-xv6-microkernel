# 12 月 14 日 · B、C 合并复审与 A 双架构总验收

最终受测提交 `da80eea56a9a45c9284f60746e029763271fc0b9`，源码树 `995d1635e1c59898201fa0b57287279aaa148c62`。使用 `proj7-xv6-dev:baseline` 容器，三核 QEMU。下表仅统计最终版本。分组分别导出源码，未使用单次 `make verify-all` 的耗时作为成绩。

| 验收 | RISC-V | LoongArch |
| --- | --- | --- |
| 基线、VFS、双挂载卷、错误与语义、持久化、SMP、挂载压力等 | 11/11 | 11/11 |
| 完整 usertests，含慢用例 | 69/69 | 69/69 |
| 启动门专项重复、IPC、代理 | 3 轮、通过、20/20 | 3 轮、通过、20/20 |
| 三后端普通文件服务接收与块完成 | [42 行](riscv-files.csv) | [42 行](loongarch-files.csv) |
| 创建和首写过程中服务退出 | 12/12 | 12/12 |
| ELF 启动、三卷冷读和换代 | [7 行](riscv-exec.csv) | [7 行](loongarch-exec.csv) |
| 根盘收据及盘面、日志窗口块服务换代 | 3 + 3 窗口 | 3 + 3 窗口 |
| ext2、FAT32 覆写对照与故障 | 各 4/4 | 各 4/4 |
| 块设备在途读写、文件服务在途读 | 8/8、通过 | 8/8、通过 |
| 控制台常规、阻塞输入、输出中断 | 均通过 | 均通过 |
| 同一次开机连续运行 svctest，核对换代前后完整行 | 10/10 | 10/10 |

[原始串口、检查结果及核验脚本](acceptance.tar.gz) · [A 进度](../../../docs/team-progress/a.md) · [总集成说明](../../integration/README.md)

## 复审意见

1. [#19](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/19) `adafbea` → `46357f6`。FAT32 在原文件范围内按簇和 1 KiB 块边界拆分，持有 inode 锁保持映射。仅未交付的请求可重新派发，完成的片段逐段推进共享偏移。跨簇 8 字节分 3 + 5 完成，单块四字节覆写可重启读回 `NEXTDATA` 与 EOF。旧版 FAT32 记录缺匹配的接收和设备写，检查器拒绝。
2. [#20](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/20) `ac6e318` → `f4d3f4d`。先合 #19，把目标改到 main，再在预计合并树跑两端全套文件验收。调用方解析相对路径，持有父目录引用，等待服务前释放日志预留。服务创建成功交回 inode 引用，首写覆盖空文件第一个非空片段，至多 1 KiB。#19 版本的记录会被新创建检查器拒绝。
3. [#18](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/18) `0f2560a`。原有常规和输出中断用例都通过，但原用例没有在读者阻塞时向刚启动的新服务输入。补测在两端都观察到回显 `OK` 后读者未返回。`console_input` 和 `console_readlog` 只接受 READY 服务。`9df7ad5` 将就绪声明移到首次处理收发之前，新增 [等待者回归](../../console_svc/run_waiting.py)，随 #18 一起合入 `664d1c0`。两端读者各一次收到完整的三个字节，PID 改变，独立任务完成 64 次计数，shell 能继续交互。
4. `664d1c0` 主线首轮 RISC-V 启动门实测出现 `vctest: console before restart`。应用写完立即结束服务，存在旧服务已取走字节但尚未写给 UART 的窗口。`bc2d4e3` 让普通控制台写等待服务回来取下一字节，内核打印仍不等待。代价是普通输出可能多等一次调度。随后两端测试状态行被新服务启动日志穿插，`da80eea` 把逐字输出的 PID 诊断移到确认接管后，未放宽任何输出断言。`svctest` 仍在写完后立即结束服务，另测 `KILLNOW` 中途退出后续传。新串口路径用 `tests/console_svc/run_inflight.py`，旧版针对控制台 IPC 回复的注入不适用于当前实现。

## 应用、文件服务和块服务分别看什么

两端各自两次生成的 42 行文件表逐字节相同。每端三种文件系统的创建、首写、覆写共 9 个目标阶段都有服务接收记录。曾缺的 7 项已补齐。`fs_received` 为空的关闭、重开等阶段不据此认定为文件服务操作。下表是实际完成的目标设备写次数，缓存读取另计。

| 卷 | 创建 17927 | 首写 17928 | 覆写请求 | 覆写设备写次数 |
| --- | ---: | ---: | --- | ---: |
| xv6 | 6 | 8 | WRITE + ACK | 10 |
| ext2 | 5 | 6 | 17925 | 1 |
| FAT32 | 4 | 2 | 17926 | 1 |

每卷独立验证首次写入后重启读回 `seedDATA`，避免后续覆写掩盖首写问题。另在创建和首写各自的执行前、执行后未回复处触发退出，核对不同代际和结果。根盘已有块的持久收据不能推广到创建、首写和挂载卷覆写。元数据分配、日志及后续扩展仍有内核参与。控制台验证覆盖新代 UART 初始化后已入队的输入、指定输出切点及写完即换代。旧代未提交的半行、缓冲区溢出、任意外部中断下逐字节恰好一次均无保证。独立任务计数只证明跨换代最终完成。

## 复核

归档 SHA-256 为 `34acfb740f48242f9f444153b1c3f3cc72ebdbecf4c5c231510d287b484c140c`。解包到空目录后在该目录运行 `python3 verify.py`。`out/final-*` 和 `*-done` 为最终记录，`out/pr-*`、`out/b20-*` 为合并前检查。`out/before-*`、`main-av-riscv` 和 `check-con-*` 留存三类失败现场。另有一批分组回归的默认目标仍为旧版 `c9e1654`，核查后停止并排除。最终六组均在导出前核对提交及 src，核验脚本再次检查对应日志。归档不含磁盘镜像。需要复核盘面时，用下面的命令重新生成。以下为主要验收命令，在开发容器的干净检出中串行切换架构。另测的 10 轮换代脚本在包内 `out/stress.py`，其路径指向当时的独立构建目录。

```sh
set -eu
sha=$(git rev-parse 'da80eea^{commit}')
test "$(git rev-parse HEAD:src)" = "$(git rev-parse "$sha:src")"
out=$(mktemp -d)
echo "$out"
make verify-all
python3 tests/integration/test_fs_write_trace.py
for a in riscv loongarch; do
  bash tests/verify_a.sh "$a" 20 "$out/a-$a"
  bash tests/service/run.sh "$a" gate
  python3 tests/integration/run.py "$a" "$sha" "$out/$a"
  python3 tests/backend_route/run.py "$sha" "$out/$a-files" --arch "$a" --create-exits
  for check in create overwrite ext2_read fat32_read; do
    python3 "tests/service/check_${check}_route.py" "$out/$a/files"
  done
  cmp "$out/$a/files/routes.csv" "$out/$a-files/routes.csv"
  python3 tests/ext2_overwrite/run.py "$a" "$sha" "$out/$a-fat" --backend fat32
  python3 tests/console_svc/run_waiting.py "$a" "$out/$a-waiting"
done
python3 tests/console_svc/run_inflight.py "$out/console"
python3 tests/block_svc/run_inflight.py "$out/block"
python3 tests/service/run_fs_inflight.py "$out/fs"
```
