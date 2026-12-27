// SPDX-License-Identifier: BSD-2-Clause
// Test kernel only. Intercept the real service immediately before delivery.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/riscv.h"
#include "kernel/spinlock.h"
#include "kernel/proc.h"
#include "kernel/defs.h"
#include "kernel/ipc.h"
#include "kernel/svc.h"

extern uint64 __real_sys_ipc_reply(void);

uint64
__wrap_sys_ipc_reply(void)
{
  static uint seen[2];
  struct proc *p = myproc();
  struct ipc_msg msg;
  uint64 addr;
  argaddr(0, &addr);
  if(p->pid == svc_lookup(SVC_FS) &&
     copyin(p->pagetable, (char *)&msg, addr, sizeof(msg)) == 0 &&
     msg.op == SVC_FS_MOUNT && (msg.args[0] == EXT2DEV || msg.args[0] == FAT32DEV)){
    uint dev = msg.args[0], step = seen[dev - EXT2DEV]++;
    printf("proposal %d %d pid %d root %d start %d stride %d\n",
           dev, step, p->pid, (uint)msg.args[1], (uint)msg.args[2], (uint)msg.args[3]);
    if(step < 4)
      msg.args[step]++;
    else if(step == 4)
      msg.args[1] |= 1UL << 32;
    else if(step == 5)
      kexit(17);
    if(step < 5 && copyout(p->pagetable, addr, (char *)&msg, sizeof(msg)) < 0)
      panic("probe copyout");
  }
  return __real_sys_ipc_reply();
}
