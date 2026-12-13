// Linked only into the observation kernel.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/riscv.h"
#include "kernel/spinlock.h"
#include "kernel/proc.h"
#include "kernel/defs.h"
#include "kernel/ipc.h"
#include "kernel/svcproxy.h"

// Allow the same probe to build on the pre-overwrite comparison commit.
#ifndef SVC_FS_WRITE_EXT2
#define SVC_FS_WRITE_EXT2 0x4605
#endif

extern uint64 __real_sys_fs_write_request(void);

uint64
__wrap_sys_fs_write_request(void)
{
  struct ipc_msg msg;
  uint64 addr;
  argaddr(0, &addr);
  if(copyin(myproc()->pagetable, (char *)&msg, addr, sizeof(msg)) < 0 ||
     msg.op != SVC_FS_WRITE_EXT2)
    return __real_sys_fs_write_request();

  if(msg.args[1] == 1){
    printf("ext2overwrite: cut before token %lu\n", msg.token);
    setkilled(myproc());
    return -1;
  }
  uint64 result = __real_sys_fs_write_request();
  if(msg.args[1] == 2 && (int)result == 4){
    printf("ext2overwrite: cut after token %lu\n", msg.token);
    setkilled(myproc());
  }
  return result;
}
