// SPDX-License-Identifier: BSD-2-Clause
// Test kernel only. Park after the real operation, before its first reply.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/riscv.h"
#include "kernel/spinlock.h"
#include "kernel/proc.h"
#include "kernel/defs.h"
#include "kernel/ipc.h"
#include "kernel/svc.h"
#include "kernel/svcproxy.h"

extern uint64 __real_sys_ipc_reply(void);
extern uint64 __real_sys_fs_read_block(void);
extern int consoleread(int, uint64, int);

static int seen[3]; // Only the single registered file service reaches the cuts.

uint64
__wrap_sys_fs_read_block(void)
{
  int dev, number;
  argint(0, &number);
  argint(2, &dev);
  uint64 rc = __real_sys_fs_read_block();
  if(svc_role(myproc()) == SVC_FS && seen[0] && seen[1] < 2)
    printf("chain read %d %d %d %ld\n", myproc()->pid, dev, number, (long)rc);
  return rc;
}

uint64
__wrap_sys_ipc_reply(void)
{
  struct proc *p = myproc();
  struct ipc_msg m;
  uint64 addr;
  argaddr(0, &addr);
  if(svc_role(p) != SVC_FS || copyin(p->pagetable, (char*)&m, addr, sizeof(m)) < 0 ||
     m.op < SVC_FILE_WRITE || m.op > SVC_FILE_ACK || m.args[1] || m.args[2] != 4)
    return __real_sys_ipc_reply();
  int lose = ++seen[m.op - SVC_FILE_WRITE] == 1;
  printf("chain %s %d %d %lu %lu %ld\n", lose ? "cut" : "reply", p->pid, m.op,
         m.args[0], m.token, (long)m.args[3]);
  if(lose){
    char command[3];
    if(consoleread(0, (uint64)command, 3) != 3 || memcmp(command, "go\n", 3))
      panic("chain: missing release");
    kexit(1);
  }
  uint64 rc = __real_sys_ipc_reply();
  if(rc)
    panic("chain: failed delivery");
  return rc;
}
