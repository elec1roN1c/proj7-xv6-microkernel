# 在普通 xv6 上从原盘找回两笔写入

应用知道的是自己的请求标签和目标文件。内核保存 64 位请求号、槽位、标签、inode、偏移、长度和结果。重启后重新打开文件就能查，不依赖原 PID、原文件描述符、原服务进程或私有测试调用。

**适用范围**　这是 [`88ee6b1`](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/88ee6b1fa75fe6f622a7aea90a719f253a95de87) 的可选双槽配置。每个 xv6 根卷共享两个槽。显式请求只支持已分配普通文件内、同一 1,024 B 块内的非空覆写。ext2、FAT32 继续走各自已有路径。默认构建和已有交付包仍是原配置。

## 现场演示

在 [开发容器](../README.md) 的仓库根目录执行。以下用干净的临时目录制作专用实验盘，不接触已有镜像。将 `arch` 改为 `loongarch` 可跑另一架构，换架构或改编译选项时新建目录。

```bash
arch=riscv
pin=88ee6b1fa75fe6f622a7aea90a719f253a95de87
wide='-DPROJ7_DUAL_RECEIPTS -DPROJ7_PAIR_WRITES -DPROJ7_PAIR_ACK -DPROJ7_FOLD_ACK'
flags="$wide -DPROJ7_SECTOR_ACK"
work=$(mktemp -d)
echo "$work"
git archive "$pin" src | tar -xf - -C "$work"
make -C "$work/src" -j4 ARCH="$arch" CPPFLAGS="$flags" kernel/kernel fs.img
cd "$work/src"
if [ "$arch" = riscv ]; then
  vm=(qemu-system-riscv64 -bios none -m 128M -global virtio-mmio.force-legacy=false
      -device virtio-blk-device,drive=x0,bus=virtio-mmio-bus.0)
else
  vm=(qemu-system-loongarch64 -m 1G -no-reboot -net none
      -device virtio-blk-pci,drive=x0,disable-legacy=on,vectors=0)
fi
vm+=(-machine virt -kernel kernel/kernel -smp 3 -nographic -monitor none
     -drive file=fs.img,if=none,format=raw,id=x0,cache=directsync)
"${vm[@]}"
```

仅需应用恢复接口时可将 `flags` 设为 `-DPROJ7_DUAL_RECEIPTS`。设为 `"$wide"` 时，普通配对使用完整的两个 1 KiB 块合写。上面的三扇区配置只合写必要的 1.5 KiB。独立确认分别写 1 KiB 或 512 B。

**同盘重启**　在 xv6 提示符下按 Ctrl+A，再按 X 退出 QEMU。在同一 Bash 窗口运行 `"${vm[@]}"`。不要重新运行 mkfs 或替换 `fs.img`。下文的大整数来自一次实际演练，每次均以本机 `receipt list` 打印的完整十进制编号为准，不能根据槽号或小整数猜测。

### 1. 先保存两笔身份，再重启

```text
echo 0123456789 > aa
receipt prepare aa 81 2 4
echo 0123456789 > bb
receipt prepare bb 91 2 4
```

标签 81 和 91 代表两笔应用请求。偏移从 0 计，预留阶段不改文件内容。即使丢失两行输出，下一步也可以从磁盘找回这两笔请求。

### 2. 找回预留，提交并拒绝第二次提交

```text
receipt list aa
receipt list bb
receipt submit aa 8589934593 AAAA
receipt submit bb 17179869185 BBBB
receipt submit aa 8589934593 TEST
cat aa bb
```

两次查询应显示 `prepared result 0`。第一次提交各返回 4。重复提交提示先查状态，两个文件仍为 `01AAAA6789` 和 `01BBBB6789`。再次重启。

### 3. 只确认第二笔，让原槽接收新请求

```text
receipt list aa
receipt list bb
receipt ack bb 17179869185
receipt ack bb 17179869185
receipt list bb
receipt prepare bb 92 3 3
receipt ack bb 17179869185
```

先核对两笔都是 `committed result 4`。确认 bb 后它变成 `acked`，相同确认可重复。新标签 92 使用已确认槽并得到新编号，旧编号此时返回 `no matching id`。aa 仍应保持待确认。再次重启。

### 4. 处理剩余请求并复读

```text
receipt list aa
receipt list bb
receipt ack aa 8589934593
receipt cancel bb 21474836481
receipt list bb
cat aa bb
```

只有标签 92 的预留可取消。取消后 bb 无当前收据，之前成功写入的 BBBB 仍然可读。更严格的测试会在原文件、原偏移和原长度复用同一槽，携带旧 ID 直接调用内核确认，检查整卷没有变化。

## 应用如何接入

在用户程序里包含 `kernel/types.h`、`kernel/ticket.h` 和 `user/user.h`。调用方式为 `fs_ticket(fd, op, &t, data)`，其中 `t` 是 [`struct fs_ticket`](../src/kernel/ticket.h)。使用 `O_WRONLY` 或 `O_RDWR` 打开的同一文件，各调用均不推进描述符偏移。命令行只接收单个文本参数，应用可传二进制数据。

| 操作 | 应用提供 | 成功时的结果 |
| --- | --- | --- |
| `TICKET_PREPARE` | 清零结构体后指定非零 `client`、`offset`、`count` | 0，回填完整预留。原标签和范围仍处于预留时可重复获取 |
| `TICKET_FIND` | 清零后指定 `slot` 为 0 或 1，可附非零 `client` 过滤 | 0，回填该文件对应的完整记录。两个槽需要分别查询 |
| `TICKET_SUBMIT` | 完整预留和正好 `count` 字节的缓冲区 | 正字节数。仅允许从预留状态提交一次，之后用 STATUS 或 FIND 更新结构体 |
| `TICKET_STATUS` | 完整身份 | 已提交或已确认时返回正字节数，预留时返回 −2。同步更新结构体 |
| `TICKET_ACK` | 已核对的完整记录、状态和正确结果 | 返回原字节数。相同记录未被复用时再次确认不写盘 |
| `TICKET_CANCEL` | 完整预留 | 0，释放未提交的预留。已提交的数据不可撤回 |

1. 为每笔尚未结清的应用请求分配稳定标签。应用仍须知道要重开的文件和业务意图，需要在预留后重新提交时还须能够重建原始数据。仅保存标签不会保存待写的数据，也不能证明重试的内容相同。
2. 重启或回复不确定时，先检查两个槽。对已知是同一请求的 `prepared` 才能重提或取消。`committed` 应先取走并处理结果，再确认。`acked` 表示确认已生效，记录可以随时被后继请求替换。
3. `−1` 可能表示参数、文件或地址无效，FIND 还用它表示没有匹配的记录。`−3` 表示无法安全决定、身份不符或没有空槽等情况。两者都不能用作重放写入的依据。两槽占用时先解决原请求，禁止擦除元数据强行腾位。
4. 普通 `write()` 仍会自动确认，可合并两名客户端的写入。事故后遗留的普通收据标签为 0，也可按文件查找和独立确认。若应用必须把业务请求与一笔特定写入对应，须在提交前显式预留。同文件同范围的匿名写仅凭文件和范围无法判断业务归属。

## 答辩时怎样说明取舍

最有说服力的一步是第三次开机。先给评委看两笔结果都在，再确认 bb 两次并复用它的槽。此时让旧编号再确认一次，最后重新启动，展示 aa 仍可领取、bb 的新请求仍可取消。这样可以直接区分“写入已成功”“应用已经取走结果”和“槽可以交给新请求”这三件事。

| 常见追问 | 可以现场核对的事实 |
| --- | --- |
| 如果预留后应用丢了编号怎么办 | 重新打开原文件，通过 FIND 按标签检查两槽。若请求仍为预留，应用要能提供原数据。收到已提交结果就不再写第二遍。 |
| 复用时又断电怎么办 | [复用中断试验](../tests/integration/ticket_exit.py)在另一槽待领取时，分别打断预留和提交。四组共 48 次正常内核重启，补齐未提交步骤后的整卷与无故障对照一致，旧 ID 无法确认新请求。 |
| 每次普通写都要多落盘吗 | [同机对照](../tests/evidence/proj7-ticket-recovery-1227/README.md)中，普通 4 B 写的设备次数中位数保持不变。主动持久化身份每笔需要 10 次设备写，两人依次独立提交，三扇区双客户端吞吐在 LoongArch 下降约 70%，在 RISC-V 下降约 67%。 |
| 能否宣称应用业务恰好执行一次 | 只能保证受支持的一笔预留不会重复发布同一文件写入。应用处理结果与 ACK 之间若再次崩溃，可能再次领到同一结果。业务层仍要按请求号去重，并在持久化处理结果后确认。 |

## 一致性及边界

- [入口](../src/kernel/sysfile.c)检查可写的 xv6 根卷描述符。[写路径](../src/kernel/fswrite.c)在写入队列内处理预留、提交和确认。数据与成功结果通过同一日志事务发布。服务在接收后中断，内核用原身份查询，应用无须盲重发。状态和确认经过文件服务核验。
- 超级块中的两条 32 B 记录分别从偏移 64 和 96 开始。偏移 128 起的 16 B 依次保存发放过的最大键、其按位反码和两枚应用标签。高 32 位是分配键，低 32 位是序号。显式请求各占用一个新键，序号为 1。即便取消、删除文件或低键写入覆盖了高键收据，也保留已持久化的最大键，耗尽时拒绝继续分配。
- 待处理请求保护文件最后一个名字并阻止截断。最后引用和链接都消失时，在释放 inode 的事务内清理旧收据。收据证明当次写入的结果，不提供范围锁，后续正常写入仍可覆盖数据。
- 旧式双槽卷保留区为零时，从尚在盘上的两条记录推导起点。已被旧版覆盖的历史高键无法回推。旧盘升级演练用新镜像预置用户程序，由旧内核真实生成待确认记录。不要让旧内核或单槽内核写回已有新双槽状态的盘。原盘若缺少用户程序，应先在副本上准备兼容客户端。
- 依赖 xv6 本身的文件访问模型，标签和 ID 不是权限凭据。验证覆盖 QEMU 同步写、服务替换、真实日志快照和按扇区构造的部分合写结果。没有证明物理设备断电、单扇区内部撕裂或任意介质损坏时仍能恢复。无需测试内核即可完成上面的演示，精确停在提交内部需要临时插桩。

[故障证据、性能口径和离线复核](../tests/evidence/proj7-ticket-recovery-1227/README.md) · [应用层检查](../tests/integration/ticketcheck.c) · [命令源码](../src/user/receipt.c)
