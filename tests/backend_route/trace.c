// Test-only link wrappers around successful SVC_FS delivery and SVC_BLOCK replies.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/riscv.h"
#include "kernel/spinlock.h"
#include "kernel/proc.h"
#include "kernel/defs.h"
#include "kernel/sleeplock.h"
#include "kernel/fs.h"
#include "kernel/file.h"
#include "kernel/ipc.h"
#include "kernel/svc.h"

extern uint64 __real_sys_ipc_recv(void);
extern int __real_kipc_guarded(int, struct ipc_msg *, void *, int, int, int *);

uint64
__wrap_sys_ipc_recv(void)
{
  uint64 addr;
  argaddr(0, &addr);
  uint64 rc = __real_sys_ipc_recv();
  struct proc *p = myproc();
  if(rc == 0 && svc_role(p) == SVC_FS){
    struct ipc_msg m;
    if(copyin(p->pagetable, (char *)&m, addr, sizeof(m)) < 0)
      panic("route trace copy");
    if(m.op >= 0x4605)
      printf("route token %lu\n", m.token);
    printf("route fs %d %d %d %lu %lu %lu\n",
           p->pid, m.sender, m.op, m.args[0], m.args[1], m.args[2]);
    if(m.op == 4 || m.op == 5)
      printf("route read %d %d %d %lu %lu %lu %lu %lu\n",
             p->pid, m.sender, m.op, m.args[0], m.args[1], m.args[2], m.args[3], m.token);
  }
  return rc;
}

int
__wrap_kipc_guarded(int pid, struct ipc_msg *m, void *buf, int n, int dir, int *closed)
{
  struct proc *p = myproc();
  int op = m->op;
  uint64 dev = m->args[0], block = m->args[1];
  int watch = (op == SVC_BLOCK_READ || op == SVC_BLOCK_WRITE) && n == 1024 &&
              (strncmp(p->name, "vfsroute", sizeof(p->name)) == 0 || svc_role(p) == SVC_FS) &&
              pid == svc_lookup(SVC_BLOCK);
  int rc = __real_kipc_guarded(pid, m, buf, n, dir, closed);
  if(watch){
    int ok = rc == 0 && m->sender == pid && m->op == op && m->args[0] == 0;
    printf("route blk %d %d %d %lu %lu %d\n", p->pid, pid, op, dev, block, ok);
  }
  return rc;
}

// Test-only: record every kernel-side ext2 mapping used to build a read
// request.  New v1 logical reads (offset < 274432) must not hit this;
// the old path and the retained range must.
int __real_ext2_file_read_block(struct inode *ip, uint off, uint *block);

int
__wrap_ext2_file_read_block(struct inode *ip, uint off, uint *block)
{
  int rc = __real_ext2_file_read_block(ip, off, block);
  if(rc == 0)
    printf("route map %d %u %u %u\n", myproc()->pid, ip->inum, off, *block);
  return rc;
}
