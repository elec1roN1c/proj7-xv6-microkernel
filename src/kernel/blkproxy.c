// Uses the three-volume layout of BUAA HandsoMeOS 41290d3. See src/NOTICE.md.
#include "types.h"
#include "param.h"
#include "riscv.h"
#include "spinlock.h"
#include "proc.h"
#include "defs.h"
#include "sleeplock.h"
#include "fs.h"
#include "buf.h"
#include "ipc.h"
#include "svc.h"

// Kernel block proxy for the intermediate stage: the existing kernel
// VFS keeps running, but every block I/O request is served by the
// user-mode SVC_BLOCK driver.  A retry is safe at block granularity:
// reads are idempotent and a retried write carries the same block
// contents.  The final FS service decides the write-result semantics
// with its own journal receipt.
static int
transfer(uint dev, uint blockno, uchar *data, int count, int op)
{
  struct proc *p = myproc();
  int restore_killed = 0;
  int write = op != SVC_BLOCK_READ;
#ifdef PROJ7_FOLD_ACK
  // Only a folded confirmation can span multiple ACK sectors.
  int bytes = count * (op == SVC_BLOCK_ACK ? SVC_ACK_BYTES : BSIZE);
#else
  int bytes = op == SVC_BLOCK_ACK ? SVC_ACK_BYTES : count * BSIZE;
#endif
  int dir = write ? IPC_TO_SERVER : IPC_FROM_SERVER;

  for(int tries = 0; tries < 100000; tries++){
    // Exit cleanup (fileclose/iput) may still need block I/O after the
    // process was marked killed.  IPC rejects killed callers, so hide
    // the flag for the duration of this kernel-originated request and
    // restore it before returning to the interrupted syscall.
    if(killed(p)){
      acquire(&p->lock);
      if(p->killed){
        p->killed = 0;
        restore_killed = 1;
      }
      release(&p->lock);
    }

    int pid = svc_wait_ready_kernel(SVC_BLOCK);
    if(pid < 0)
      continue;

    struct ipc_msg msg = {
      .op = op,
      .args = { dev, blockno, count, 0 },
    };
    int rc = kipc_guarded(pid, &msg, data, bytes, dir, 0);
    if(rc == IPC_UNDELIVERED)
      continue;
    if(rc == 0 && msg.op == op && msg.args[0] == 0){
      if(restore_killed){
        acquire(&p->lock);
        p->killed = 1;
        release(&p->lock);
      }
      return 0;
    }
    // A delivered, explicit service error is a device/protocol failure,
    // not a restart window; retrying cannot change it.
    if(rc == 0 && msg.op == IPC_OP_ERROR)
      panic("block device error");
  }
  if(restore_killed){
    acquire(&p->lock);
    p->killed = 1;
    release(&p->lock);
  }
  panic("block rpc");
  return -1;
}

int
block_rpc(struct buf *b, int write)
{
  return transfer(b->dev, b->blockno, b->data, 1, write ? SVC_BLOCK_WRITE : SVC_BLOCK_READ);
}

#ifdef PROJ7_SECTOR_ACK
void
block_write_ack(struct buf *b, uchar *folded)
{
  if(!holdingsleep(&b->lock) || b->dev != ROOTDEV || b->blockno != 1)
    panic("bad ACK buffer");
  _Static_assert(SVC_FOLDED_ACK_SECTORS * SVC_ACK_BYTES == BSIZE + SVC_ACK_BYTES,
                 "folded ACK must reach the journal count");
  transfer(ROOTDEV, 1, folded ? folded : b->data,
           folded ? SVC_FOLDED_ACK_SECTORS : 1, SVC_BLOCK_ACK);
}
#endif

void
block_write_redo(uint dev, uint blockno, uchar *data, int count)
{
  if(dev != ROOTDEV || count < 2 || count > IPC_KERNEL_MAX / BSIZE ||
     blockno > FSSIZE - count)
    panic("bad redo range");
  transfer(dev, blockno, data, count, SVC_BLOCK_WRITE);
}
