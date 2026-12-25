#include "types.h"
#include "param.h"
#include "riscv.h"
#include "spinlock.h"
#include "proc.h"
#include "defs.h"
#include "ipc.h"

extern struct proc proc[NPROC];

// A single-threaded xv6 process can have at most one outgoing call.
// ipclock protects requests. The endpoint pid is published separately,
// because fork publishes it while holding the new process's lock.
static struct endpoint {
  int pid;
  int receiver;
  enum { IDLE, QUEUED, DELIVERED, REPLIED } state;
  struct ipc_msg msg;
  int size;
  int direction;
  int received;             // remains set if the receiver exits before reply
  int transferred;
  char *data;
  struct endpoint *next;
} endpoints[NPROC];
static struct spinlock ipclock;
// Only call() links and unlinks its endpoint under ipclock. A cancelled
// call stays linked until its caller wakes, but is no longer QUEUED.
static struct endpoint *active;
static uint64 nexttoken;

void
ipcinit(void)
{
  initlock(&ipclock, "ipc");
}

void
ipcopen(struct proc *p)
{
  __atomic_store_n(&endpoints[p - proc].pid, p->pid, __ATOMIC_RELEASE);
}

static struct endpoint *
findpid(int pid)
{
  if(pid > 0){
    for(struct endpoint *e = endpoints; e < endpoints + NPROC; e++)
      if(__atomic_load_n(&e->pid, __ATOMIC_ACQUIRE) == pid)
        return e;
  }
  return 0;
}

int
ipc_alive(int pid)
{
  return findpid(pid) != 0;
}

// Only the owner sleeps on its endpoint. Lock order is ipclock -> p->lock.
static void
notify(struct endpoint *e)
{
  struct proc *p = &proc[e - endpoints];
  acquire(&p->lock);
  if(p->state == SLEEPING && p->chan == e)
    p->state = RUNNABLE;
  release(&p->lock);
}

static void
cancel(struct endpoint *e, int peer)
{
  if(e->receiver == peer && (e->state == QUEUED || e->state == DELIVERED)){
    e->state = IDLE;
    notify(e);
  }
}

void
ipc_cancel_call(int caller, int peer)
{
  acquire(&ipclock);
  struct endpoint *e = findpid(caller);
  if(e)
    cancel(e, peer);
  release(&ipclock);
}

void
ipcclose(struct proc *p)
{
  struct endpoint *own = &endpoints[p - proc];
  acquire(&ipclock);
  __atomic_store_n(&own->pid, 0, __ATOMIC_RELEASE);
  own->state = IDLE;
  wakeup(&p->pid);  // service managers watching this process slot
  for(struct endpoint *e = endpoints; e < endpoints + NPROC; e++)
    cancel(e, p->pid);
  release(&ipclock);
}

uint64
sys_svc_waitexit(void)
{
  struct proc *p = myproc();
  int pid;
  argint(0, &pid);
  if(pid <= 0 || pid == p->pid)
    return -1;

  acquire(&ipclock);
  struct endpoint *peer = findpid(pid);
  while(peer && __atomic_load_n(&peer->pid, __ATOMIC_ACQUIRE) == pid){
    if(sleepkillable(&proc[peer - endpoints].pid, &ipclock) < 0)
      break;
  }
  int result = killed(p) ? -1 : 0;
  release(&ipclock);
  return result;
}

// One outstanding call per process. The kernel-only trapframe page stays
// allocated until after ipcclose. Neither trampoline touches its last KiB.
static char*
ipc_slot(struct proc *p)
{
  _Static_assert(sizeof(struct trapframe) + IPC_DATA_MAX <= PGSIZE, "IPC overlaps saved registers");
  return (char *)p->trapframe + (PGSIZE - IPC_DATA_MAX);
}

static int
call(int pid, struct ipc_msg *msg, uint64 origin, void *buf, int size,
     int direction, int *closed)
{
  struct proc *p = myproc();
  struct endpoint *own = &endpoints[p - proc];
  int result = -1;

  acquire(&ipclock);
  struct endpoint *peer = findpid(pid);
  if(peer == 0 || peer == own || killed(p) ||
     __atomic_load_n(&own->pid, __ATOMIC_ACQUIRE) == 0 ||
     (closed && __atomic_load_n(closed, __ATOMIC_ACQUIRE))){
    release(&ipclock);
    return IPC_UNDELIVERED;
  }
  own->msg = *msg;
  own->msg.sender = p->pid;
  nexttoken = (nexttoken + 1) & ~IPC_TOKEN_KERNEL;
  own->msg.token = nexttoken | origin;
  own->receiver = pid;
  own->size = size;
  own->direction = direction;
  own->received = 0;
  own->transferred = 0;
  own->data = ipc_slot(p);
  // Only synchronous kernel sends can exceed the normal slot. The log
  // committer or root writer pins the batch until return. All accesses
  // require a live DELIVERED request under ipclock, including cancellation.
  if(size > IPC_DATA_MAX)
    own->data = buf;
  else if(direction == IPC_TO_SERVER && buf != own->data)
    memmove(own->data, buf, size);
  own->next = active;
  active = own;
  own->state = QUEUED;
  notify(peer);
  while(own->state == QUEUED || own->state == DELIVERED)
    if(sleepkillable(own, &ipclock) < 0)
      break;
  if(!own->received)
    result = IPC_UNDELIVERED;
  else if(own->state == REPLIED && (!size || own->transferred || own->msg.op == IPC_OP_ERROR)){
    if(direction == IPC_FROM_SERVER && own->msg.op != IPC_OP_ERROR && buf != own->data)
      memmove(buf, own->data, size);
    *msg = own->msg;
    result = 0;
  }
  struct endpoint **link = &active;
  while(*link != own)
    link = &(*link)->next;
  *link = own->next;
  own->next = 0;
  own->state = IDLE;
  own->data = 0;
  release(&ipclock);
  return result;
}

int
kipc_call(int pid, struct ipc_msg *msg)
{
  return call(pid, msg, IPC_TOKEN_KERNEL, 0, 0, 0, 0) < 0 ? -1 : 0;
}

int
kipc_guarded(int pid, struct ipc_msg *msg, void *buf, int size, int direction,
             int *closed)
{
  if(size == 0 && direction == 0)
    return call(pid, msg, IPC_TOKEN_KERNEL, 0, 0, 0, closed);
  if(!buf || size <= 0 ||
     size > (direction == IPC_TO_SERVER ? IPC_KERNEL_MAX : IPC_DATA_MAX) ||
     (direction != IPC_TO_SERVER && direction != IPC_FROM_SERVER))
    return IPC_UNDELIVERED;
  return call(pid, msg, IPC_TOKEN_KERNEL, buf, size, direction, closed);
}

int
kipc_call_buf(int pid, struct ipc_msg *msg, void *buf, int size, int direction)
{
  if(size == 0)
    return -1;
  return kipc_guarded(pid, msg, buf, size, direction, 0) < 0 ? -1 : 0;
}

// Check that the complete in/out buffer is writable before dispatching
// a call or waiting for a request. xv6 has one thread per address space.
static int
userbuf(uint64 addr, struct ipc_msg *msg)
{
  pagetable_t pt = myproc()->pagetable;
  if(!addr || copyin(pt, (char *)msg, addr, sizeof(*msg)) < 0)
    return -1;
  return copyout(pt, addr, (char *)msg, sizeof(*msg));
}

uint64
sys_ipc_call(void)
{
  int pid;
  uint64 addr;
  struct ipc_msg msg;
  argint(0, &pid);
  argaddr(1, &addr);
  if(userbuf(addr, &msg) < 0 || call(pid, &msg, 0, 0, 0, 0, 0) < 0)
    return -1;
  return copyout(myproc()->pagetable, addr, (char *)&msg, sizeof(msg));
}

uint64
sys_ipc_xfer(void)
{
  struct proc *p = myproc();
  uint64 request, addr;
  int pid, size, dir;
  struct ipc_msg msg;
  argint(0, &pid);
  argaddr(1, &request);
  argaddr(2, &addr);
  argint(3, &size);
  argint(4, &dir);
  if(size <= 0 || size > IPC_DATA_MAX ||
     (dir != IPC_TO_SERVER && dir != IPC_FROM_SERVER) ||
     !addr || addr >= p->sz || (uint64)size > p->sz - addr ||
     request >= p->sz || sizeof(msg) > p->sz - request ||
     (addr < request + sizeof(msg) && request < addr + size) ||
     userbuf(request, &msg) < 0)
    return -1;
  // Validate both ends before dispatch. This process has one user thread.
  // A cancelled call must leave the caller's output unchanged.
  char *data = ipc_slot(p);
  if(copyin(p->pagetable, data, addr, size) < 0)
    return -1;
  if(dir == IPC_FROM_SERVER && copyout(p->pagetable, addr, data, size) < 0)
    return -1;
  if(call(pid, &msg, 0, data, size, dir, 0) < 0)
    return -1;
  if(dir == IPC_FROM_SERVER && msg.op != IPC_OP_ERROR &&
     copyout(p->pagetable, addr, data, size) < 0)
    return -1;
  return copyout(p->pagetable, request, (char *)&msg, sizeof(msg));
}

uint64
sys_ipc_recv(void)
{
  struct proc *p = myproc();
  struct endpoint *own = &endpoints[p - proc];
  struct ipc_msg msg;
  uint64 addr;
  argaddr(0, &addr);
  if(userbuf(addr, &msg) < 0)
    return -1;

  acquire(&ipclock);
  for(;;){
    struct endpoint *first = 0;
    for(struct endpoint *e = active; e; e = e->next){
      if(e->state == QUEUED && e->receiver == p->pid &&
         (first == 0 || (e->msg.token & ~IPC_TOKEN_KERNEL) <
                        (first->msg.token & ~IPC_TOKEN_KERNEL)))
        first = e;
    }
    if(first){
      int result = copyout(p->pagetable, addr, (char *)&first->msg, sizeof(msg));
      if(result == 0){
        first->received = 1;
        first->state = DELIVERED;
      }
      release(&ipclock);
      return result;
    }
    if(sleepkillable(own, &ipclock) < 0){
      release(&ipclock);
      return -1;
    }
  }
}

// ipclock must be held. A token belongs to one request and one receiver.
static struct endpoint *
delivered(struct ipc_msg *msg, struct proc *p)
{
  struct endpoint *e = findpid(msg->sender);
  if(e && e->state == DELIVERED && e->receiver == p->pid && e->msg.token == msg->token)
    return e;
  return 0;
}

// Bind a privileged operation to the exact kernel request delivered to
// this endpoint. For a write, use the caller's original snapshot.
int
kipc_accept_request(struct ipc_msg *msg, void *data, int size, int inspected)
{
  int result = -1;
  acquire(&ipclock);
  struct endpoint *e = delivered(msg, myproc());
  if(e && (msg->token & IPC_TOKEN_KERNEL) && e->msg.op == msg->op &&
     memcmp(e->msg.args, msg->args, sizeof(msg->args)) == 0 &&
     e->size == size && (!size || (e->direction == IPC_TO_SERVER && e->transferred == inspected))){
    // A service that inspected the attachment cannot replace the original
    // bytes. Copy from the endpoint, never from the service's private copy.
    if(size){
      memmove(data, e->data, size);
      e->transferred = 1;
    }
    result = 0;
  }
  release(&ipclock);
  return result;
}

uint64
sys_ipc_data(void)
{
  struct proc *p = myproc();
  struct ipc_msg msg;
  uint64 request, addr;
  int size, result = -1;
  argaddr(0, &request);
  argaddr(1, &addr);
  argint(2, &size);
  if(!request || !addr || size <= 0 || size > IPC_KERNEL_MAX ||
     request >= p->sz || sizeof(msg) > p->sz - request ||
     addr >= p->sz || (uint64)size > p->sz - addr ||
     copyin(p->pagetable, (char *)&msg, request, sizeof(msg)) < 0)
    return -1;

  acquire(&ipclock);
  struct endpoint *e = delivered(&msg, p);
  if(e && e->size == size && !e->transferred){
    if(e->direction == IPC_TO_SERVER)
      result = copyout(p->pagetable, addr, e->data, size);
    else
      result = copyin(p->pagetable, e->data, addr, size);
    if(result == 0)
      e->transferred = 1;
  }
  release(&ipclock);
  return result;
}

uint64
sys_ipc_reply(void)
{
  struct proc *p = myproc();
  struct ipc_msg msg;
  uint64 addr;
  argaddr(0, &addr);
  if(!addr || copyin(p->pagetable, (char *)&msg, addr, sizeof(msg)) < 0)
    return -1;

  acquire(&ipclock);
  struct endpoint *caller = delivered(&msg, p);
  if(!caller){
    release(&ipclock);
    return -1;
  }
  msg.sender = p->pid;
  caller->msg = msg;
  caller->state = REPLIED;
  notify(caller);
  release(&ipclock);
  return 0;
}
