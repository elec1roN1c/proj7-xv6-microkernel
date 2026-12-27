# ext2 普通文件由 svcfs 选块的验证

**当前检出**　生产候选已覆盖二级间接块。用 `python3 tests/ext2_user_map/run.py riscv HEAD /tmp/map-rv` 运行，随后执行 `python3 tests/ext2_user_map/test_trace.py /tmp/map-rv` 和 `python3 tests/integration/check_ext2_boundary.py /tmp/map-rv`。冷读和缓存两次都要求 op 4。旧版 op 2 与预验记录使用原提交的脚本重放，禁止用旧记录证明本轮通过。

## 12 月 17 日正式发送端和旧操作码边界

受测生产提交为 cc35435。[双端结果](../evidence/proj7-b-ext2-review-1217/) · [原始串口、停机快照及校验清单](../evidence/proj7-b-ext2-review-1217/evidence.tar.gz)

从 B 的分支运行。A 的 12 项测试取自候选，B 的测试取自 `86e114a`。探针和链接规则复用 A 的 `8bb9e61`。两者都从 `cc35435` 提取 `src`，使用正式发送端。需要 Python 3.12、e2fsprogs、QEMU 和两套交叉工具链。

```sh
set -eu
unset CPPFLAGS
git fetch origin a-three-way-1217
out=$(mktemp -d)
echo "$out"
git worktree add --detach "$out/candidate" cc35435
for arch in riscv loongarch; do
  python3 "$out/candidate/tests/ext2_read_contract/run.py" "$arch" cc35435 "$out/contract-$arch"
  python3 tests/ext2_user_map/run.py "$arch" cc35435 "$out/map-$arch"
  python3 tests/ext2_user_map/test_trace.py "$out/map-$arch"
done
git worktree remove "$out/candidate"
```

在 `mapread` 的最后一次跨块读中，偏移 274429 的 3 字节来自逻辑块 267，服务接收操作码 4。接下来检查两次内核映射均指向本轮停机快照中逻辑块 268 对应的卷内块。首次从 274432 开始，要求操作码 2、块内偏移 0、长度 5，块服务完成冷读。随后从 274437 读最后 1 字节，块内偏移 5，命中缓存。两片使用不同的内核 token，均由换代后的服务处理。保留路径的块号由 `debugfs bmap` 给出，检查器不固定块号。

重放 12 月 17 日的证据需在含历史对象的原开发仓库中取出同期检查器，可跳过编译和启动。提交副本中的路径和归档账户字段已脱敏，镜像摘要随之更新。每端应接受完整记录并拒绝 16 个反例。

```sh
set -eu
out=$(mktemp -d)
git archive 86e114a tests/ext2_user_map tests/journal | tar -xf - -C "$out"
tar -xzf tests/evidence/proj7-b-ext2-review-1217/evidence.tar.gz -C "$out"
(cd "$out" && sha256sum -c manifest.sha256)
for arch in riscv loongarch; do
  python3 "$out/tests/ext2_user_map/test_trace.py" "$out/$arch/map"
done
```

## 12 月 16 日临时发送端预验

2026-12-16 · B · [初版接口的五项选择](../../docs/contest/proj7-prompts.md) 对应主线 `2d5310e`。实现与夹具为 `38f13ca`。本轮由dsh生成和运行，个人复核、C 的独立观察和三方联合验收待完成。

[两端快照和记录](../evidence/proj7-b-ext2-user-map/evidence.tar.gz) · [RISC-V 串口](../evidence/proj7-b-ext2-user-map/riscv-cold.txt) · [LoongArch 串口](../evidence/proj7-b-ext2-user-map/loongarch-cold.txt)

### 预验范围

| 构建 | RISC-V | LoongArch | 验证内容 |
| --- | --- | --- | --- |
| 测试发送端，三核 QEMU | 普通启动、冷启动均通过 | 普通启动、冷启动均通过 | 非对齐跨块、直接块到一级间接块、空洞、268 KiB 分界、短读、EOF、换代和共享偏移、挂载盘 ELF、打开后删除 |
| 默认生产配置，保留操作码 2 | 集成通过 | 集成通过 | 每端根盘三个窗口各一次，双写者 14 项，三后端创建和首写、覆写、ELF、块服务换代与 ACK |
| 从本轮快照复查串口 | 原始通过，3 个反例被拒绝 | 原始通过，3 个反例被拒绝 | 分别删去 inode 读取、删去间接表读取、替换目标块 |

默认构建沿用 [file.c](../../src/kernel/file.c) 的选路。A 的共享头文件定义 `SVC_FS_READ_EXT2_LOGICAL` 后，[svcfs.c](../../src/user/svcfs.c) 会编译操作码 4 的处理分支。操作码 2 继续供较大偏移使用。`--preview` 只在临时导出中补测试发送端和编译参数，沿用旧内核的重试循环。它未测试 A 的新版回复校验。新旧路径的内核命中、块服务完成和 EOF 零 I/O 由 C 独立观察。

### 从第 12 个直接块读到第一个间接数据块

两端的 `/mnt/bmap.bin` 在本轮镜像中都是 inode 15，长度 274438。先停掉第一轮 QEMU，截取同一组合盘内的 ext2 分区。用 `debugfs imap` 查得 inode 在块 21 的偏移 0x300。每片从头读取块 1 的超级块、块 2 的组描述符和 inode 表块，避免写入、重挂载或换代后沿用旧的块号。

1. 偏移 12285 除以 1024 得到逻辑块 11、块内偏移 1021。`i_block[11]` 指向卷内块 166，取末尾 3 字节 `DIR`。
2. 偏移 12288 对应逻辑块 12。`i_block[12]` 指向一级间接表 167，表项 0 指向块 168，取前 5 字节 `ind01`。
3. 测试内核在第二片进入回复时令服务 6 退出。服务 10 用新 token 重新处理第二片。第一片仅收一次，应用得到 `DIRind01`，别名从 12293 读到 `next`。
4. 从 274429 读 8 字节，前 3 字节来自表项 255，后 5 字节跨入保留范围，合为 `LASTmore`。再读 8 字节只得到 `!`，两个描述符随后均返回 0。

`slice` 依次记录文件服务 PID、应用 PID、内核 token、inode、偏移、长度、设备号。`fetch` 记录同一 token 下成功的 `fs_read_block` 调用，含缓存命中。每次都从本轮盘面推导块号。初版只查超级块、组描述符和目标块，删除 inode 或间接表记录仍可通过。现按请求检查完整取块次序与退出位置。

### 预验复跑和反例

在仓库根目录运行，需要 Python 3.12、e2fsprogs、两套交叉工具链和 QEMU。第一个程序直接运行文件服务的分发循环，用内存盘和宿主端 IPC 替身检查 64 位参数、磁盘范围、128/256 字节 inode、空洞、读取失败、旧操作码和回复字段。

```sh
set -eu
unset CPPFLAGS
out=$(mktemp -d)
echo "$out"
cc -Wall -Werror -fno-builtin -Isrc -DSVC_FS_READ_EXT2_LOGICAL=4 tests/ext2_user_map/service.c -o "$out/service"
"$out/service"
python3 tests/backend_route/test_create_exits.py -v
for arch in riscv loongarch; do
  python3 tests/ext2_user_map/run.py "$arch" 38f13ca "$out/$arch" --preview
  python3 tests/ext2_user_map/test_trace.py "$out/$arch"
done
```

RISC-V 负对照使用同一入口，将提交换成 `2d5310e` 并指定新目录。保留 `--preview` 时，旧服务不识别操作码 4，首读报 `mapread FAIL HEAD`。去掉该参数，旧版能读对字节，冷启动时没有触发新请求的退出点，报 `mapread FAIL replacement`。两种情况都必须返回非零。

归档保存了本轮预验的 Git 树号 `77c9006d3096a0105b2578d3b45759f954465648`，可用 `git rev-parse '38f13ca^{tree}'` 核对。12 月 16 日串口缺少边界探针，历史证据需用当日判据回放。

```sh
set -eu
out=$(mktemp -d)
tar -xzf tests/evidence/proj7-b-ext2-user-map/evidence.tar.gz -C "$out"
git archive 9f712b8 tests/ext2_user_map tests/journal | tar -x -C "$out"
for arch in riscv loongarch; do
  (cd "$out/$arch" && sha256sum -c ext2.sha256)
  python3 "$out/tests/ext2_user_map/test_trace.py" "$out/$arch"
done
```

## 三方集成复跑

三方集成后用同一候选提交复跑，去掉 `--preview`。在包含 A、B、C 成果的检出中运行下列命令。检查失败时保留本轮完整目录，先区分发送端、服务解析和观测记录。

```sh
set -eu
unset CPPFLAGS
sha=$(git rev-parse HEAD)
out=$(mktemp -d)
echo "$sha $out"
for arch in riscv loongarch; do
  python3 tests/ext2_user_map/run.py "$arch" "$sha" "$out/$arch"
  python3 tests/ext2_user_map/test_trace.py "$out/$arch"
  python3 tests/integration/run.py "$arch" "$sha" "$out/integration-$arch" --ack --two-writers
done
```
