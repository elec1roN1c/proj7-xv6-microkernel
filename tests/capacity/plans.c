// SPDX-License-Identifier: BSD-2-Clause
// Test observer only. The service itself selects or changes the proposal.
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
extern uint64 __real_sys_fs_write_request(void);

static void
observe(int create)
{
  struct ipc_msg m;
  uint64 addr;
  argaddr(0, &addr);
  if(svc_role(myproc()) != SVC_FS ||
     copyin(myproc()->pagetable, (char*)&m, addr, sizeof(m)))
    return;
  if(create ? m.op != SVC_FS_CREATE : (m.op != SVC_FS_ALLOC && m.op != SVC_FS_LINK_SLOT))
    return;
  uint64 blocks = svc_dir_unpack(m.args);
  uint dev = m.args[create ? 0 : 2];
  uint parent = m.args[create ? 1 : 0];
  printf("proposal %d %d %d %d %d %lu %lu %lu\n", dev, m.op, parent, myproc()->pid,
         m.sender, m.token, m.args[3], blocks);
}

uint64
__wrap_sys_ipc_reply(void)
{
  observe(0);
  return __real_sys_ipc_reply();
}

uint64
__wrap_sys_fs_write_request(void)
{
  observe(1);
  return __real_sys_fs_write_request();
}
