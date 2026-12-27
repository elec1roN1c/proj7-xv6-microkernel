// Link only into kernel-readpath. Record synchronous calls at their original boundaries.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/riscv.h"
#include "kernel/spinlock.h"
#include "kernel/proc.h"
#include "kernel/defs.h"
#include "kernel/ipc.h"
#include "kernel/svc.h"

extern int __real_kipc_call_buf(int, struct ipc_msg *, void *, int, int);
extern int __real_kipc_guarded(int, struct ipc_msg *, void *, int, int, int *);

int
__wrap_kipc_call_buf(int pid, struct ipc_msg *m, void *buf, int n, int dir)
{
  struct proc *p = myproc();
  int traced = strncmp(p->name, "cat", sizeof(p->name)) == 0 && dir == IPC_FROM_SERVER &&
               m->op == SVC_FS_READ_INODE && pid == svc_lookup(SVC_FS);
  if(traced)
    printf("readpath: begin app=%d fs=%d ino=%lu off=%lu len=%d\n",
           p->pid, pid, m->args[0], m->args[1], n);
  int rc = __real_kipc_call_buf(pid, m, buf, n, dir);
  if(traced && rc == 0 && m->op == SVC_FS_READ_INODE)
    printf("readpath: end app=%d sender=%d\n", p->pid, m->sender);
  return rc;
}

int
__wrap_kipc_guarded(int pid, struct ipc_msg *m, void *buf, int n, int dir, int *closed)
{
  int traced = dir == IPC_FROM_SERVER && m->op == SVC_BLOCK_READ &&
               svc_role(myproc()) == SVC_FS && pid == svc_lookup(SVC_BLOCK);
  uint64 dev = m->args[0], block = m->args[1], count = m->args[2];
  int rc = __real_kipc_guarded(pid, m, buf, n, dir, closed);
  if(traced && rc == 0 && m->op == SVC_BLOCK_READ && m->args[0] == 0)
    printf("readpath: block fs=%d sender=%d dev=%lu block=%lu count=%lu len=%d\n",
           myproc()->pid, m->sender, dev, block, count, n);
  return rc;
}
