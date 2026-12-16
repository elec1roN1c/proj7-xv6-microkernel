// SPDX-License-Identifier: BSD-2-Clause
// Only the test kernel links these hooks. Stop the second slice after
// ipc_data has staged its bytes, but before ipc_reply releases the caller.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/riscv.h"
#include "kernel/spinlock.h"
#include "kernel/proc.h"
#include "kernel/defs.h"
#include "kernel/ipc.h"
#include "kernel/svc.h"

extern uint64 __real_sys_ipc_recv(void);
extern uint64 __real_sys_fs_read_block(void);
extern uint64 __real_sys_ipc_reply(void);

static int cut, watching;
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
  if(watching && svc_role(myproc()) == SVC_FS && rc == 0)
    printf("fetch %lu %d %d\n", msg.token, dev, b);
  return rc;
}

uint64
__wrap_sys_ipc_reply(void)
{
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
