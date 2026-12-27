#include "types.h"
#include "riscv.h"
#include "defs.h"
#include "param.h"
#include "spinlock.h"
#include "proc.h"
#include "fs.h"
#include "sleeplock.h"
#include "file.h"
#include "ipc.h"
#include "svcproxy.h"

// One open description, shared by all fork/dup references to its data fd.
// The control fd belongs to the supervisor. Its copies share the same binding.
struct svcproxy {
  struct spinlock lock;
  int readers, closed, owner, peer, server;
  uint64 key, offset;
  uint serial;
  // Only owner touches the following request, including its ACK state.
  enum { READY, CHECK_WRITE, ACK_WRITE } phase;
  uint64 id, start;
  int len, result;
  char bytes[IPC_DATA_MAX];
};

static uint64 nextkey;

int
proxyalloc(struct file **data, struct file **ctl)
{
  struct svcproxy *s = kalloc();
  if(!s)
    return -1;
  memset(s, 0, sizeof(*s));
  initlock(&s->lock, "svcproxy");
  s->readers = 1;
  s->key = __atomic_add_fetch(&nextkey, 1, __ATOMIC_RELAXED);
  if(s->key > 0xffffffff)
    goto bad;
  if((*data = filealloc()) == 0)
    goto bad;
  if((*ctl = filealloc()) == 0){
    fileclose(*data);
    goto bad;
  }
  (*data)->type = FD_PROXY;
  (*data)->readable = (*data)->writable = 1;
  (*data)->proxy = s;
  (*ctl)->type = FD_PROXYCTL;
  (*ctl)->readable = (*ctl)->writable = 0;
  (*ctl)->proxy = s;
  return 0;
bad:
  kfree(s);
  return -1;
}

uint64
proxykey(struct svcproxy *s)
{
  return s->key;
}

int
proxybind(struct svcproxy *s, int pid)
{
  acquire(&s->lock);
  // Two live generations could each decide the same logical write.
  if(!s->readers || !ipc_alive(pid) || (pid != s->server && ipc_alive(s->server))){
    release(&s->lock);
    return -1;
  }
  s->server = pid;
  wakeup(s);
  release(&s->lock);
  return 0;
}

void
proxyclose(struct svcproxy *s, int control)
{
  acquire(&s->lock);
  if(control){
    __atomic_store_n(&s->closed, 1, __ATOMIC_RELEASE);
    if(s->peer)
      ipc_cancel_call(s->owner, s->peer);
    wakeup(s);
  } else {
    s->readers = 0;
  }
  int freeit = !s->readers && s->closed;
  release(&s->lock);
  if(freeit)
    kfree(s);
}

enum { RPC_OK, RPC_LOST, RPC_ERROR, RPC_UNSENT };

// Wait for an explicitly bound, live generation. Binding cannot replace a
// live server. Guarding the dispatch closes the last-control-close race.
static int
exchange(struct svcproxy *s, int op, long *result, int waitroute)
{
  struct ipc_msg msg = { .op = op, .args = {s->id, s->start, s->len, *result} };
  int dir = op == SVC_FILE_WRITE ? IPC_TO_SERVER :
            op == SVC_FILE_READ ? IPC_FROM_SERVER : 0;
  acquire(&s->lock);
  while(waitroute && !s->closed && !ipc_alive(s->server))
    if(sleepkillable(s, &s->lock) < 0)
      break;
  if(s->closed || killed(myproc()) || s->server == s->owner){
    release(&s->lock);
    return RPC_UNSENT;
  }
  int pid = s->peer = s->server;
  release(&s->lock);
  int rc = kipc_guarded(pid, &msg, dir ? s->bytes : 0, dir ? s->len : 0,
                        dir, &s->closed);
  acquire(&s->lock);
  s->peer = 0;
  int lost = rc < 0 && !s->closed && !killed(myproc()) && !ipc_alive(pid);
  release(&s->lock);
  if(rc == IPC_UNDELIVERED && op == SVC_FILE_WRITE)
    return RPC_UNSENT;
  if(rc < 0)
    return lost ? RPC_LOST : RPC_ERROR;
  // A generic backend error does not prove that a write had no effect.
  if(msg.op == IPC_OP_ERROR && op == SVC_FILE_WRITE)
    return RPC_LOST;
  if(msg.op != op || msg.args[0] != s->id || msg.args[1] != s->start ||
     msg.args[2] != s->len)
    return RPC_ERROR;
  *result = (long)msg.args[3];
  return RPC_OK;
}

static int
settle(struct svcproxy *s, long result)
{
  if(result != SVC_NOT_COMMITTED && (result < 0 || result > s->len))
    return -1;
  s->result = result;
  if(result > 0)
    s->offset += result;
  s->phase = ACK_WRITE;
  return 0;
}

// A future owner can finish either phase if the original caller is killed.
// Successful settlement changes offset before ACK. Retrying an ACK therefore
// never moves it again. A missing STATUS or unknown result leaves CHECK_WRITE.
static int
finishwrite(struct svcproxy *s, int waitack)
{
  if(s->phase == CHECK_WRITE){
    long result = 0;
    int rc;
    do {
      rc = exchange(s, SVC_FILE_STATUS, &result, 1);
    } while(rc == RPC_LOST);
    if(rc != RPC_OK || settle(s, result) < 0)
      return -1;
  }
  if(s->phase == ACK_WRITE){
    long result = s->result;
    int rc;
    do {
      rc = exchange(s, SVC_FILE_ACK, &result, waitack);
    } while(waitack && rc == RPC_LOST);
    if(rc != RPC_OK || result != s->result)
      return -1;
    s->phase = READY;
  }
  return 0;
}

static int
transfer(struct svcproxy *s, uint64 addr, int n, int writing)
{
  struct proc *p = myproc();
  if(finishwrite(s, 1) < 0)
    return s->phase == CHECK_WRITE ? SVC_RESULT_UNKNOWN : -1;
  if(s->serial == 0xffffffff)
    return -1;
  if(n > IPC_DATA_MAX)
    n = IPC_DATA_MAX;
  if(writing){
    int left = BSIZE - s->offset % BSIZE;
    if(n > left)
      n = left;
    if(copyin(p->pagetable, s->bytes, addr, n) < 0)
      return -1;
  }
  s->id = (s->key << 32) | ++s->serial;
  s->start = s->offset;
  s->len = n;
  long result = 0;
  int rc;
  if(!writing){
    do {
      rc = exchange(s, SVC_FILE_READ, &result, 1);
    } while(rc == RPC_LOST);
    if(rc != RPC_OK || result < 0 || result > n ||
       copyout(p->pagetable, addr, s->bytes, result) < 0)
      return -1;
    s->offset += result;
    return result;
  }

  s->phase = CHECK_WRITE;
  rc = exchange(s, SVC_FILE_WRITE, &result, 1);
  if(rc == RPC_UNSENT){
    s->phase = READY;
    return -1;
  }
  if(rc == RPC_ERROR || (rc == RPC_OK && settle(s, result) < 0))
    return SVC_RESULT_UNKNOWN;
  finishwrite(s, 0);
  if(s->phase == CHECK_WRITE)
    return SVC_RESULT_UNKNOWN;
  if(s->result == SVC_NOT_COMMITTED)
    return -1;
  return s->result;
}

int
proxyio(struct svcproxy *s, uint64 addr, int n, int writing)
{
  if(n <= 0)
    return n == 0 ? 0 : -1;
  acquire(&s->lock);
  int pid = myproc()->pid;
  while(s->owner && !s->closed && pid != s->server)
    if(sleepkillable(s, &s->lock) < 0)
      break;
  if(s->closed || killed(myproc()) || pid == s->server){
    release(&s->lock);
    return -1;
  }
  s->owner = pid;
  release(&s->lock);
  int rc = transfer(s, addr, n, writing);
  acquire(&s->lock);
  s->owner = 0;
  wakeup(s);
  release(&s->lock);
  return rc;
}
