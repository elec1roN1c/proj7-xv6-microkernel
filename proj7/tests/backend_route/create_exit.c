// Only linked into kernel-create-exit. The guest attempts CREATE twice,
// then FIRST_WRITE twice. Cut the first of each before entry, the other
// after completion but before svcfs can reply. State survives replacement.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/riscv.h"
#include "kernel/spinlock.h"
#include "kernel/proc.h"
#include "kernel/defs.h"
#include "kernel/ipc.h"
#include "kernel/svcproxy.h"

extern uint64 __real_sys_fs_write_request(void);

uint64
__wrap_sys_fs_write_request(void)
{
  static int step;
  uint64 addr;
  struct ipc_msg msg;
  argaddr(0, &addr);
  if(copyin(myproc()->pagetable, (char *)&msg, addr, sizeof(msg)) < 0 ||
     (msg.op != SVC_FS_CREATE && msg.op != SVC_FS_FIRST_WRITE))
    return __real_sys_fs_write_request();
  int i = step++;
  if(i >= 4 || msg.op != (i < 2 ? SVC_FS_CREATE : SVC_FS_FIRST_WRITE))
    panic("unexpected mutation replay");
  int result = i % 2 ? (int)__real_sys_fs_write_request() : -1;
  printf("mutation cut %d %d %d %lu %d\n", i, myproc()->pid, msg.op, msg.token, result);
  setkilled(myproc());
  return result;
}
