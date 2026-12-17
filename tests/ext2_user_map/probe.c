// SPDX-License-Identifier: BSD-2-Clause
// Only the test kernel links these hooks. Stop the second slice after
// ipc_data has staged its bytes, but before ipc_reply releases the caller.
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
extern uint64 __real_sys_fs_read_block(void);
extern uint64 __real_sys_ipc_reply(void);

extern int __real_ext2_file_read_block(struct inode *, uint, uint *);
extern int __real_kipc_guarded(int, struct ipc_msg *, void *, int, int, int *);

static int cut, watching, audit;
static struct ipc_msg msg;

uint64
__wrap_sys_ipc_recv(void)
{
  uint64 addr;
  argaddr(0, &addr);
  uint64 rc = __real_sys_ipc_recv();
  struct proc *p = myproc();
  if(rc == 0 && svc_role(p) == SVC_FS){
    if(copyin(p->pagetable, (char *)&msg, addr, sizeof(msg)) < 0)
      panic("mapread recv");
    watching = msg.op == 4 && ((msg.args[1] == 12285 && msg.args[2] == 3) ||
                               (msg.args[1] == 12288 && msg.args[2] == 5) ||
                               (msg.args[1] == 274429 && msg.args[2] == 3));
    uint64 off = msg.args[1];
    audit = msg.op == SVC_FS_READ_EXT2 || (msg.op == 4 &&
            (off == 0 || off == 4 || off == 2048 || off == 13312 || off == 274429));
    if(audit)
      printf("audit recv %d %d %lu %d %lu %lu %lu %lu\n", p->pid, msg.sender,
             msg.token, msg.op, msg.args[0], off, msg.args[2], msg.args[3]);
    if(watching)
      printf("slice %d %d %lu %lu %lu %lu %lu\n", p->pid, msg.sender, msg.token,
             msg.args[0], msg.args[1], msg.args[2], msg.args[3]);
  }
  return rc;
}

uint64
__wrap_sys_fs_read_block(void)
{
  int b, dev;
  argint(0, &b);
  argint(2, &dev);
  uint64 rc = __real_sys_fs_read_block();
  if(audit && svc_role(myproc()) == SVC_FS && rc == 0)
    printf("audit fetch %lu %d %d\n", msg.token, dev, b);
  if(watching && svc_role(myproc()) == SVC_FS && rc == 0)
    printf("fetch %lu %d %d\n", msg.token, dev, b);
  return rc;
}

uint64
__wrap_sys_ipc_reply(void)
{
  if(svc_role(myproc()) == SVC_FS)
    audit = 0;
  if(svc_role(myproc()) == SVC_FS && watching){
    watching = 0;
    if(!cut && msg.args[1] == 12288){
      cut = 1;
      printf("cut %lu\n", msg.token);
      setkilled(myproc());
      return -1;
    }
  }
  return __real_sys_ipc_reply();
}

// Record attempts too: a failed in-range map must not be invisible.
int
__wrap_ext2_file_read_block(struct inode *ip, uint off, uint *block)
{
  int rc = __real_ext2_file_read_block(ip, off, block);
  printf("audit map %d %u %u %u %d\n", myproc()->pid, ip->inum, off,
         rc == 0 ? *block : 0, rc);
  return rc;
}

int
__wrap_kipc_guarded(int pid, struct ipc_msg *m, void *buf, int n, int dir, int *closed)
{
  int watch = svc_role(myproc()) == SVC_FS && audit && m->op == SVC_BLOCK_READ &&
              n == BSIZE && pid == svc_lookup(SVC_BLOCK);
  uint64 dev = m->args[0], block = m->args[1];
  int rc = __real_kipc_guarded(pid, m, buf, n, dir, closed);
  if(watch && rc == 0 && m->sender == pid && m->op == SVC_BLOCK_READ && m->args[0] == 0)
    printf("audit io %lu %d %d %lu %lu\n", msg.token, myproc()->pid, pid, dev, block);
  return rc;
}
