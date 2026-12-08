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

// root_io in file.c allows only one published request. The spinlock pins
// the caller's context until the service stops using it, even on cancellation.
struct root_write {
  struct file *file;
  uint64 id;
  int caller;
  uint offset;
  uint count;
  int active;
  int started;
  int result;
};
static struct spinlock request_lock;
static struct root_write *pending;
static uint last_key;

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

void
fs_write_seed(void)
{
  struct receipt receipt = read_receipt();
  // Only this one record survives reboot. New opens cannot reuse its ID.
  if(receipt.magic == RECEIPT_MAGIC)
    last_key = SVC_FILE_KEY(receipt.id);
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
  struct receipt receipt = read_receipt();
  int result = SVC_NOT_COMMITTED;
  if(receipt.magic == RECEIPT_MAGIC && receipt.id == request->id){
    if(receipt.inum != request->file->ip->inum || receipt.offset != request->offset ||
       receipt.count != request->count || receipt.result != request->count ||
       (receipt.state != RECEIPT_COMMITTED && receipt.state != RECEIPT_ACKED))
      return SVC_RESULT_UNKNOWN;
    result = receipt.result;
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
  struct root_write *request = pending;
  if(!request || request->active || request->caller != msg.sender ||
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
    request->result = result;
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
      return SVC_RESULT_UNKNOWN;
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

int
fs_write_request(struct file *file, uint64 addr, int count)
{
  char data[BSIZE];
  struct proc *p = myproc();
  if(copyin(p->pagetable, data, addr, count) < 0)
    return -1;
  if(!file->write_key){
    if(last_key == 0xffffffffU)
      return -1;
    file->write_key = ++last_key;
  }
  if(file->write_serial == 0xffffffffU)
    return -1;
  struct root_write request = {
    .file = file, .id = ((uint64)file->write_key << 32) | ++file->write_serial,
    .caller = p->pid, .offset = file->off, .count = count,
    .result = SVC_NOT_COMMITTED,
  };
  acquire(&request_lock);
  pending = &request;
  release(&request_lock);

  int result = exchange(&request, SVC_FILE_WRITE, 0, data);
  if(result == SVC_RESULT_UNKNOWN)
    result = exchange(&request, SVC_FILE_STATUS, 0, 0);
  if(result != SVC_RESULT_UNKNOWN &&
     exchange(&request, SVC_FILE_ACK, result, 0) != result)
    result = SVC_RESULT_UNKNOWN;

  acquire(&request_lock);
  // A killed caller can leave IPC while the service is committing its
  // request. Wait before freeing the stack or exposing the shared offset.
  while(request.active)
    sleep(&request, &request_lock);
  pending = 0;
  if(request.result > 0)
    file->off += request.result;
  release(&request_lock);
  return result == SVC_NOT_COMMITTED ? -1 : result;
}
