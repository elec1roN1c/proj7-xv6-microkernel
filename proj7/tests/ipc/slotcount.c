// Test-only counters around a single-hart interval. No timing taken here.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/riscv.h"
#include "kernel/spinlock.h"
#include "kernel/proc.h"
#include "kernel/defs.h"
#include "kernel/ipc.h"
#include "kernel/svc.h"

extern struct proc proc[NPROC];
void __real_acquire(struct spinlock *);
uint64 __real_sys_uptime(void);
int __real_kipc_call_buf(int, struct ipc_msg *, void *, int, int);

static int counting, locks, reads;

void
__wrap_acquire(struct spinlock *lk)
{
  __real_acquire(lk);
  uint64 off = (uint64)lk - (uint64)proc;
  if(counting && off < sizeof(proc) &&
     off % sizeof(struct proc) == __builtin_offsetof(struct proc, lock))
    locks++;
}

int
__wrap_kipc_call_buf(int pid, struct ipc_msg *m, void *buf, int n, int dir)
{
  int tracked = counting && m->op == SVC_FS_READ_INODE &&
                dir == IPC_FROM_SERVER && n == 1024;
  int rc = __real_kipc_call_buf(pid, m, buf, n, dir);
  if(tracked && !rc && m->sender == pid && m->op == SVC_FS_READ_INODE &&
     pid == svc_lookup(SVC_FS))
    reads++;
  return rc;
}

uint64
__wrap_sys_uptime(void)
{
  if(!strncmp(myproc()->name, "procslots", 16)){
    if(counting){
      counting = 0;
      printf("procslots reads %d locks %d\n", reads, locks);
    } else {
      locks = reads = 0;
      counting = 1;
    }
  }
  return __real_sys_uptime();
}
