#include "types.h"
#include "riscv.h"
#include "defs.h"
#include "param.h"
#include "spinlock.h"
#include "sleeplock.h"
#include "proc.h"
#include "fs.h"
#include "buf.h"
#include "file.h"
#include "stat.h"
#include "ipc.h"
#include "svc.h"
#include "svcproxy.h"

// mkfs reserves the entire superblock. The existing header uses bytes 0..31.
#define RECEIPT_BLOCK 1
#define RECEIPT_OFFSET 64
#define RECEIPT_MAGIC 0x31525746U
#define RECEIPT_COMMITTED 1
#define RECEIPT_ACKED 2

struct receipt {
  uint magic;
  uint state;
  uint64 id;
  uint inum;
  uint offset;
  uint count;
  int result;
};
_Static_assert(sizeof(struct receipt) == 32, "root write receipt size");

// The root I/O writer gate serializes access to the receipt slot. A pending
// request pins its open description until a caller confirms the decision.
struct root_write {
  struct file *file;
  uint64 id;
  int caller;
  uint offset;
  uint count;
  int active;
  int started;
  int written;
  int offset_settled;
  int decision;
};
static struct spinlock request_lock;
static struct root_write pending;
static uint last_key;
static uint64 boot_receipt_id;

// The writer gate serializes mapped overwrites. The caller holds the inode
// lock until the admitted service operation finishes.
static struct {
  int caller;
  int op;
  uint block;
  uint offset;
  uint count;
  int active;
  int result;
} mapped_write;

void
fs_write_init(void)
{
  initlock(&request_lock, "root write");
}

static struct receipt
read_receipt(void)
{
  struct receipt receipt;
  struct buf *bp = bread(ROOTDEV, RECEIPT_BLOCK);
  memmove(&receipt, bp->data + RECEIPT_OFFSET, sizeof(receipt));
  brelse(bp);
  return receipt;
}

static void
write_receipt(struct receipt *receipt)
{
  struct buf *bp = bread(ROOTDEV, RECEIPT_BLOCK);
  memmove(bp->data + RECEIPT_OFFSET, receipt, sizeof(*receipt));
  log_write(bp);
  brelse(bp);
}

static int
valid_receipt(struct receipt *receipt)
{
  return receipt->magic == RECEIPT_MAGIC &&
         (receipt->state == RECEIPT_COMMITTED || receipt->state == RECEIPT_ACKED) &&
         SVC_FILE_KEY(receipt->id) && (uint)receipt->id && receipt->inum &&
         receipt->offset / BSIZE < MAXFILE &&
         receipt->count && receipt->count <= BSIZE - receipt->offset % BSIZE &&
         receipt->result == (int)receipt->count;
}

void
fs_write_seed(void)
{
  struct receipt receipt = read_receipt();
  // Only this one record survives reboot. New opens cannot reuse its ID.
  if(valid_receipt(&receipt)){
    last_key = SVC_FILE_KEY(receipt.id);
    boot_receipt_id = receipt.id;
  }
}

// Caller holds the inode lock. A file with existing bytes in the selected
// block already has that block allocated in xv6. Check again at commit.
int
fs_write_eligible(struct inode *ip, uint offset, uint count)
{
  return ip->dev == ROOTDEV && ip->fstype == FS_XV6 && ip->type == T_FILE &&
         count && offset <= ip->size && offset / BSIZE < MAXFILE &&
         count <= BSIZE - offset % BSIZE &&
         offset / BSIZE * BSIZE < ip->size;
}

static int
commit_write(struct root_write *request, char *bytes)
{
  struct inode *ip = request->file->ip;
  int result = SVC_NOT_COMMITTED;
  begin_op_exclusive();
  ilock(ip);
  if(fs_write_eligible(ip, request->offset, request->count)){
    int written = vfs_writei(ip, 0, (uint64)bytes, request->offset, request->count);
    if(written == request->count){
      struct receipt receipt = {
        .magic = RECEIPT_MAGIC, .state = RECEIPT_COMMITTED,
        .id = request->id, .inum = ip->inum, .offset = request->offset,
        .count = request->count, .result = written,
      };
      write_receipt(&receipt);
      result = written;
    }
  }
  iunlock(ip);
  end_op();
  return result;
}

static int
resolve_write(struct root_write *request, int op, long expected)
{
  static const struct receipt empty;
  struct receipt receipt = read_receipt();
  int result = SVC_NOT_COMMITTED;
  if(memcmp(&receipt, &empty, sizeof(receipt)) != 0){
    if(!valid_receipt(&receipt))
      return SVC_RESULT_UNKNOWN;
    if(receipt.id == request->id){
      if(receipt.inum != request->file->ip->inum || receipt.offset != request->offset ||
         receipt.count != request->count)
        return SVC_RESULT_UNKNOWN;
      result = receipt.result;
    } else if(receipt.state != RECEIPT_ACKED && receipt.id != boot_receipt_id){
      return SVC_RESULT_UNKNOWN;
    }
  }
  if(op == SVC_FILE_ACK){
    if(expected != result)
      return SVC_RESULT_UNKNOWN;
    if(result > 0 && receipt.state == RECEIPT_COMMITTED){
      begin_op_exclusive();
      receipt.state = RECEIPT_ACKED;
      write_receipt(&receipt);
      end_op();
    }
  }
  return result;
}

static int
mapped_overwrite_request(struct ipc_msg *msg, char *data)
{
  acquire(&request_lock);
  if(mapped_write.op != msg->op || mapped_write.caller != msg->sender ||
     !mapped_write.caller || mapped_write.active ||
     mapped_write.result != SVC_NOT_COMMITTED || mapped_write.block != msg->args[0] ||
     mapped_write.offset != msg->args[1] || mapped_write.count != msg->args[2] ||
     kipc_accept_request(msg, data, mapped_write.count) < 0){
    release(&request_lock);
    return SVC_RESULT_UNKNOWN;
  }
  mapped_write.active = 1;
  uint block = mapped_write.block, start = mapped_write.offset, count = mapped_write.count;
  release(&request_lock);

  // Only data bytes change. Size, allocation, and the on-disk inode are
  // unchanged. Keep the buffer cache coherent with VFS readers.
  uint dev = msg->op == SVC_FS_WRITE_EXT2 ? EXT2DEV : FAT32DEV;
  int result = block_write_bytes(dev, block * BSIZE + start, (uchar *)data, count);

  acquire(&request_lock);
  mapped_write.result = result == count ? result : SVC_RESULT_UNKNOWN;
  result = mapped_write.result;
  mapped_write.active = 0;
  wakeup(&mapped_write);
  release(&request_lock);
  return result;
}

uint64
sys_fs_write_request(void)
{
  struct proc *p = myproc();
  uint64 addr;
  struct ipc_msg msg;
  char data[BSIZE];

  argaddr(0, &addr);
  if(svc_lookup(SVC_FS) != p->pid ||
     copyin(p->pagetable, (char *)&msg, addr, sizeof(msg)) < 0)
    return SVC_RESULT_UNKNOWN;

  if(msg.op == SVC_FS_WRITE_EXT2 || msg.op == SVC_FS_WRITE_FAT32)
    return mapped_overwrite_request(&msg, data);

  int size = 0;
  if(msg.op == SVC_FILE_WRITE){
    if(!msg.args[2] || msg.args[2] > sizeof(data))
      return SVC_RESULT_UNKNOWN;
    size = msg.args[2];
  } else if(msg.op != SVC_FILE_STATUS && msg.op != SVC_FILE_ACK)
    return SVC_RESULT_UNKNOWN;

  if(kipc_accept_request(&msg, data, size) < 0)
    return SVC_RESULT_UNKNOWN;

  acquire(&request_lock);
  struct root_write *request = &pending;
  if(!request->file || request->active || request->caller != msg.sender ||
     request->id != msg.args[0] || request->offset != msg.args[1] ||
     request->count != msg.args[2] || (size && request->started)){
    release(&request_lock);
    return SVC_RESULT_UNKNOWN;
  }
  request->active = 1;
  if(size)
    request->started = 1;
  release(&request_lock);

  int result = size ? commit_write(request, data) :
                     resolve_write(request, msg.op, (long)msg.args[3]);

  acquire(&request_lock);
  if(size)
    request->written = result;
  request->active = 0;
  wakeup(request);
  release(&request_lock);
  return result;
}

static int
exchange(struct root_write *request, int op, int expected, char *data)
{
  for(;;){
    int pid = svc_wait_ready(SVC_FS);
    if(pid < 0 || killed(myproc()))
      return op == SVC_FILE_WRITE ? SVC_NOT_COMMITTED : SVC_RESULT_UNKNOWN;
    struct ipc_msg msg = {
      .op = op, .args = {request->id, request->offset, request->count, (long)expected},
    };
    int size = data ? request->count : 0;
    int rc = kipc_guarded(pid, &msg, data, size, data ? IPC_TO_SERVER : 0, 0);
    // A delivered WRITE may already be durable. Only STATUS may follow it.
    if(rc == IPC_UNDELIVERED)
      continue;
    if(rc < 0){
      if(op != SVC_FILE_WRITE)
        continue;
      return SVC_RESULT_UNKNOWN;
    }
    long result = (long)msg.args[3];
    if(msg.op != op || msg.args[0] != request->id ||
       msg.args[1] != request->offset || msg.args[2] != request->count ||
       (result != request->count && result != SVC_NOT_COMMITTED))
      return SVC_RESULT_UNKNOWN;
    return result;
  }
}

static int
finish_write(struct root_write *request, int result)
{
  // A cancelled sender may return from IPC before the service leaves the
  // transaction. Quiesce it before updating the shared offset or the owner.
  acquire(&request_lock);
  while(request->active)
    sleep(request, &request_lock);
  request->caller = myproc()->pid;
  int written = request->written;
  release(&request_lock);

  if(request->decision == SVC_RESULT_UNKNOWN){
    if(result == SVC_RESULT_UNKNOWN)
      result = exchange(request, SVC_FILE_STATUS, 0, 0);
    // For a live kernel, the service's completed transaction must agree
    // with the reply before the receipt can be acknowledged.
    if(result == (written > 0 ? written : SVC_NOT_COMMITTED))
      request->decision = result;
  }
  int decision = request->decision;
  int acknowledged = decision != SVC_RESULT_UNKNOWN &&
                     exchange(request, SVC_FILE_ACK, decision, 0) == decision;

  acquire(&request_lock);
  while(request->active)
    sleep(request, &request_lock);
  request->caller = 0;
  if(request->written > 0 && !request->offset_settled){
    request->file->off += request->written;
    request->offset_settled = 1;
  }
  struct file *file = request->file;
  if(acknowledged)
    request->file = 0;
  release(&request_lock);
  if(acknowledged)
    fileclose(file);
  return acknowledged ? decision : SVC_RESULT_UNKNOWN;
}

int
fs_write_request(struct file *file, uint64 addr, int count)
{
  char data[BSIZE];
  struct proc *p = myproc();
  if(pending.file && finish_write(&pending, SVC_RESULT_UNKNOWN) == SVC_RESULT_UNKNOWN)
    return SVC_RESULT_UNKNOWN;
  if(copyin(p->pagetable, data, addr, count) < 0)
    return -1;
  if(!file->write_key){
    if(last_key == 0xffffffffU)
      return -1;
    file->write_key = ++last_key;
  }
  if(file->write_serial == 0xffffffffU)
    return -1;
  filedup(file);
  acquire(&request_lock);
  pending = (struct root_write){
    .file = file, .id = ((uint64)file->write_key << 32) | ++file->write_serial,
    .caller = p->pid, .offset = file->off, .count = count,
    .decision = SVC_RESULT_UNKNOWN,
  };
  release(&request_lock);

  int result = exchange(&pending, SVC_FILE_WRITE, 0, data);
  result = finish_write(&pending, result);
  return result == SVC_NOT_COMMITTED ? -1 : result;
}

// The caller holds the writer gate and the inode lock for this mapping.
// Never resend this file write after delivery. Within this boot, the
// kernel can settle it from the admitted operation's completion.
int
fs_mapped_overwrite(struct file *file, uint64 addr, uint count, uint block, uint start)
{
  struct proc *p = myproc();
  char data[BSIZE];
  if(copyin(p->pagetable, data, addr, count) < 0)
    return -1;

  acquire(&request_lock);
  mapped_write.op = file->ip->dev == EXT2DEV ? SVC_FS_WRITE_EXT2 : SVC_FS_WRITE_FAT32;
  mapped_write.caller = p->pid;
  mapped_write.block = block;
  mapped_write.offset = start;
  mapped_write.count = count;
  mapped_write.result = SVC_NOT_COMMITTED;
  release(&request_lock);

  while(!killed(p)){
    int pid = svc_wait_ready(SVC_FS);
    if(pid < 0)
      break;
    struct ipc_msg msg = {
      .op = mapped_write.op, .args = {block, start, count},
    };
    if(kipc_guarded(pid, &msg, data, count, IPC_TO_SERVER, 0) != IPC_UNDELIVERED)
      break;
  }

  acquire(&request_lock);
  mapped_write.caller = 0;
  while(mapped_write.active)
    sleep(&mapped_write, &request_lock);
  int result = mapped_write.result;
  release(&request_lock);
  if(result > 0)
    file->off += result;
  return result == SVC_NOT_COMMITTED ? -1 : result;
}
