# proj7 演示录制脚本

主线用六分钟左右说明一个问题。文件服务在回复之前退出，已经提交的写入会得到什么返回值？时长为剪辑建议。若平台另有要求，以当次通知为准。

## 录制前准备

在 WSL2 或 Linux 中解压交付包，进入包含 `VERSION` 的 `proj7/`。推荐使用 Linux 原生文件系统。打开[演示页](../../submit/proj7-final/答辩演示.html)和[技术报告](../../submit/proj7-final/技术报告.pdf)。演示页用左右键翻页，按 N 显示本页讲稿，按 F 切换全屏。正式录制时隐藏讲稿。终端调至能看清两行完整结果的字号。关闭消息通知，画面中不出现账号、令牌和私人路径。

先在宿主机执行。镜像构建可能访问软件源，运行阶段关闭网络，源目录只读。每次录制用新输出目录，至少留出 4 GiB。将第一行输出的路径记下来，后面从该目录打开网页。

```bash
set -eu
out=$(mktemp -d "$HOME/proj7-video-XXXXXX")
printf 'Output %s\n' "$out"
docker build -t proj7-xv6-dev:review .
docker run --rm -it --network none --user "$(id -u):$(id -g)" \
  -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 \
  --mount "type=bind,source=$(pwd),target=/xv6,readonly" \
  --mount "type=bind,source=$out,target=/out" \
  --workdir /xv6 proj7-xv6-dev:review bash
```

进入容器后按镜头顺序执行。先预演一遍。若使用已经跑完的同一版本记录，画面注明“本次预跑回放”。不要为了重拍覆盖已有目录。

先显示 `VERSION`。`acceptance` 是随包实测的 `5795bdf`，`revision` 是包含这些材料的导出提交。现场新跑的 `story/result.html` 标注导出提交。核对 `source-tree` 一致，现场 PID 和令牌以该次输出为准。

```bash
set -euo pipefail
cat VERSION
sha256sum --quiet -c SHA256SUMS && echo "Manifest OK"
bash tests/release/from-export.sh demo /out/demo | tee /out/demo.log
python3 tests/release/story.py /out/story --run | tee /out/story.log
bash tests/release/from-export.sh incident /out/incident | tee /out/incident.log
for a in riscv loongarch; do
  echo "$a"
  grep -E '^issued 951 4 1031$|^stopped at 12800$' "/out/incident/$a/live.log"
  grep -Fx 'fsmodel cold 3 bytes=1598' "/out/incident/$a/cold.log"
done
grep '39 clusters reclaimed' /out/incident.log
```

三组脚本正常结束后，宿主机输出目录里会出现 `demo/`、`story/`、`incident/` 和三份总日志。WSL 用户可在宿主机原终端退出容器后运行 `explorer.exe "$(wslpath -w "$out")"`。打开 `story/result.html`，按 1、2、3 选择退出时点，点第一步回到起始状态，再用左右键逐步查看。保留最后一组终端结果供第 15 页使用。

## 六分钟分镜与口播

### 0:00–0:30　提出问题

**画面**　演示第 1、2 页。停在 `write` 和两个候选结果。切到终端，显示 `VERSION` 和 `Manifest OK`。

**口播**　“文件里已经有 head。应用继续写入 tail，文件服务却在回复之前退出。如果把一次成功误当成失败，程序可能再写一次。我们用同一个打开文件的另一个描述符写入感叹号。它落在第四个还是第八个字节之后，能直接告诉我们偏移处理得对不对。”

### 0:30–1:05　把执行位置讲清楚

**画面**　第 3 页，指向三个业务服务和监管进程。切到仓库 `src/user/svcfs.c` 和 `src/kernel/fswrite.c`，展示两个文件名即可。

**口播**　“北航原版已经支持两种架构和三种文件系统。我们把附加卷检查、目录匹配、文件映射和分配选择交给用户态文件服务。独立块服务操作 virtio 队列，控制台服务处理输入和回显。监管进程决定何时重启。挂载表、块缓存、日志和最后的写入核对还在内核。”

### 1:05–2:00　普通内核实跑

**画面**　显示运行 `demo` 的命令。保留服务就绪、两次挂载、复制、`blkfault` 和重启复读。切到另一架构的同类记录。编译等待若剪掉，在角落注明“省略编译等待”。

**口播**　“这里运行普通内核。先把根卷内容复制到 ext2，再从 ext2 复制到 FAT32。现在让块服务退出。请看旧进程和新进程的编号不同，但读取的超级块魔数相同。三份文件都能读回 proj7。我们关掉虚拟机，再从同一块盘启动，重新挂载并逐个读回。两个架构都运行这套流程。”

在容器中放大关键串口。实际进程号以现场为准。

```bash
for a in riscv loongarch; do
  echo "$a"
  grep -E '^init: required|^\$ (mount|echo|cat)|^blkfault:|^proj7$' "/out/demo/$a/live.log"
  tail -n 11 "/out/demo/$a/cold.log"
done
grep 'cold boot PASS' /out/demo.log
```

### 2:00–3:35　文件服务在三个位置退出

**画面**　保留 `story.py` 命令及两种架构的 PASS 行。打开本轮生成的网页，选择 RISC-V，按 2 并点第一步。依次停在服务退出、结果与下一笔写入。展开原始记录，再按 1、3 对比。切到 LoongArch 重复第二个时点。使用页面中的 PID 和请求号，勿把示例号写死在字幕中。

**口播**　“我们切换到能控制故障时点的测试内核。旧服务已经提交，但回复没有送达。注意这次写入的业务请求号。新的文件服务接手后，用同一个号码查出磁盘收据。返回值为四，下一次写入从偏移八开始。之后我们用普通内核重新打开同一份磁盘，看到 headtail 后只有一个感叹号。”

“如果在提交之前退出，返回负一，偏移保持四，最后读到 head 加感叹号。如果确认本身的回复丢失，只重试确认。原数据没有再次提交。两个平台都检查了这三种情况。”

**核对**　串口操作号 `17922`、`17923`、`17924` 对应 WRITE、STATUS、ACK。注意 WRITE 接收行的 `result` 传递 inode 身份。用 `fswcheck: end ret=` 读取应用返回值。`at-window.img` 是故障时快照，`disk.img` 含新请求的最终收据。

### 3:35–4:05　为什么要保存原盘

**画面**　第 7、8 页。打开[三轮满盘实验](../../tests/evidence/proj7-capacity-1225/README.md)，指出第 435 块的差异，再切到根卷的 12 与 16 KiB 对照。画面标注“归档实验”。

**口播**　“ext2 满盘失败后，我们回收了分配位。文件系统检查通过，但逐字节比较发现第 435 块已经改动。最终方案是先确认整组分配可行再动盘。根盘一次追加四 KiB，我们还在六个位置停机，检查重放后究竟保留十二还是十六 KiB。”

### 4:05–4:40　一个只在高编号核上出现的问题

**画面**　第 9 页停在 55,296 和 162，切到第 10 页逐核结果。依次指向旧版断开的格子和下面两行。画面标注“QEMU 8.2.2，逐核诊断构建”。原始记录见[逐核实验](../../tests/evidence/proj7-irq-1226/README.md)。

**口播**　“让进程保持文件打开，我们执行了五万五千多步操作，期间替换服务一百六十二次。最初，龙架构八核会在不同卷上超时。轮流指定每个核恢复中断后，问题就清楚了。这个模拟板只有前四个核能写那组路由寄存器。我们保留路由，在所有核都能访问的控制器上操作，两条设备线的十六项复测全部通过。”

### 4:40–5:25　把收益与代价放在一起

**画面**　略过第 13、14 页，在第 15 页并排展示两端的 `stopped at 12800`、`bytes=1598` 和 `39 clusters reclaimed`。标注“本包单核定点复现”。再切到[归档证据](../../tests/evidence/proj7-acceptance-1226/README.md)的连续 8 簇删除计数和第 16、17 页的[同机性能](../../tests/evidence/proj7-perf-current-1226/README.md)。标明“归档 `5795bdf`，QEMU 三核，六轮配对”。

**口播**　“文件已经删名，进程还能继续写。这时停机，旧版会留下三十九个无人使用的簇。我们在两种架构重现了这次中断。普通内核重启后，标记卷回收了这些簇，文件内容也逐字节一致。连续八簇文件从删除到最后关闭，设备写从未标记卷的十九次降到五次。四 KiB 追加也减少了设备写，但在龙架构，双进程四字节覆写的吞吐比北航低约一半。”

### 5:25–6:00　说明范围并收尾

**画面**　第 18、19 页，最后给出主仓库 README 的复验入口、AI 使用说明和本轮 `VERSION`。

**口播**　“重邮公开实现把更多文件系统机制放进了服务。我们重点验证在受支持的根卷写入上，进程接替后，返回值、偏移和磁盘内容能够彼此印证。它不能推出 ext2 和 FAT32 也有任意断电原子性。AI 深度参与了实现、实验和材料整理。项目保留了关键提示、源码差异和原始分区，可以从交付包重新检查这些结果。”

## 录完后的核对

- 每个关键镜头保留版本、架构、操作和结果。归档画面与现场实跑分别标明。若某组失败，保留日志，定位失败原因后再录。
- 若临时无法启动 QEMU，可用[随包实测页](../proj7-defense/result.html)和[回收实验记录](../../tests/evidence/proj7-acceptance-1226/README.md)讲解归档。画面注明“`5795bdf` 归档回放”。单独的配对实验保留原版本号。
- 确认画面可读、声音清晰、开头与结尾完整。按平台要求将实际视频上传百度网盘，用未登录窗口验证访问，再在根 README 填写分享链接和所需提取码。修改后重新导出带新清单的交付包。
