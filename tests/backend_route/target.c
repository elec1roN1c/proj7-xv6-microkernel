// Test kernel only. Capture the byte position supplied by svcfs at admission.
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
  uint64 addr;
  struct ipc_msg m;
  argaddr(0, &addr);
  if(copyin(myproc()->pagetable, (char *)&m, addr, sizeof(m)) < 0)
    panic("route write target");
  if(m.op == SVC_FS_FIRST_WRITE && m.args[0] == EXT2DEV)
    printf("route claim %d %lu %lu\n", myproc()->pid, m.token, m.args[3]);
  if(m.op == SVC_FS_WRITE_EXT2 || m.op == SVC_FS_WRITE_FAT32)
    printf("route target %d %lu %lu\n", myproc()->pid, m.token, m.args[3]);
  return __real_sys_fs_write_request();
}
