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
} endpoints[NPROC];
static struct spinlock ipclock;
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

// Check killed and enter SLEEPING under the same lock used by kkill.
// A separate killed() check followed by sleep() could miss a kill.
static int
ipcwait(struct endpoint *e)
{
  struct proc *p = myproc();
  acquire(&p->lock);
  if(p->killed){
    release(&p->lock);
    return -1;
  }
  release(&ipclock);
  p->chan = e;
  p->state = SLEEPING;
  sched();
  p->chan = 0;
  release(&p->lock);
  acquire(&ipclock);
  return 0;
}

void
ipcclose(struct proc *p)
{
  struct endpoint *own = &endpoints[p - proc];
  acquire(&ipclock);
  __atomic_store_n(&own->pid, 0, __ATOMIC_RELEASE);
  own->state = IDLE;
  for(struct endpoint *e = endpoints; e < endpoints + NPROC; e++){
    if(e->receiver == p->pid && (e->state == QUEUED || e->state == DELIVERED)){
      e->state = IDLE;
      notify(e);
    }
  }
  release(&ipclock);
}

int
kipc_call(int pid, struct ipc_msg *msg)
{
  struct proc *p = myproc();
  struct endpoint *own = &endpoints[p - proc];
  int result = -1;

  acquire(&ipclock);
  struct endpoint *peer = findpid(pid);
  if(peer == 0 || peer == own || __atomic_load_n(&own->pid, __ATOMIC_ACQUIRE) == 0){
    release(&ipclock);
    return -1;
  }
  own->msg = *msg;
  own->msg.sender = p->pid;
  own->msg.token = ++nexttoken;
  own->receiver = pid;
  own->state = QUEUED;
  notify(peer);
  while(own->state == QUEUED || own->state == DELIVERED)
    if(ipcwait(own) < 0)
      break;
  if(own->state == REPLIED){
    *msg = own->msg;
    result = 0;
  }
  own->state = IDLE;
  release(&ipclock);
  return result;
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
  if(userbuf(addr, &msg) < 0 || kipc_call(pid, &msg) < 0)
    return -1;
  return copyout(myproc()->pagetable, addr, (char *)&msg, sizeof(msg));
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
    for(struct endpoint *e = endpoints; e < endpoints + NPROC; e++){
      if(e->state == QUEUED && e->receiver == p->pid &&
         (first == 0 || e->msg.token < first->msg.token))
        first = e;
    }
    if(first){
      int result = copyout(p->pagetable, addr, (char *)&first->msg, sizeof(msg));
      if(result == 0)
        first->state = DELIVERED;
      release(&ipclock);
      return result;
    }
    if(ipcwait(own) < 0){
      release(&ipclock);
      return -1;
    }
  }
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
  struct endpoint *caller = findpid(msg.sender);
  if(caller == 0 || caller->state != DELIVERED || caller->receiver != p->pid ||
     caller->msg.token != msg.token){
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
