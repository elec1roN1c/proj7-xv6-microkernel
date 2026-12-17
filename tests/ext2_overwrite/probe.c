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

#ifndef SVC_FS_WRITE_FAT32
#define SVC_FS_WRITE_FAT32 0x4606
#endif

extern uint64 __real_sys_fs_write_request(void);

uint64
__wrap_sys_fs_write_request(void)
{
  struct ipc_msg msg;
  uint64 addr;
  argaddr(0, &addr);
  if(copyin(myproc()->pagetable, (char *)&msg, addr, sizeof(msg)) < 0)
    panic("overwrite test copy");
  if(msg.op == SVC_FS_FIRST_WRITE && msg.args[0] == EXT2DEV){
    static uint64 owned;
    uint64 original = msg.args[3];
    if(msg.args[2] == 8)
      owned = original;
    else if(msg.args[2] >= 1 && msg.args[2] <= 4){
      msg.args[3] = (uint64[]){0, 2, owned, original | (1UL << 32)}[msg.args[2]-1];
      if(copyout(myproc()->pagetable, addr, (char *)&msg, sizeof(msg)) < 0)
        panic("first write test");
    }
    printf("claim plan %lu %lu %lu %lu\n", msg.args[1], msg.args[2], original, msg.args[3]);
    return __real_sys_fs_write_request();
  }
  if(msg.op != SVC_FS_WRITE_EXT2 && msg.op != SVC_FS_WRITE_FAT32)
    return __real_sys_fs_write_request();

  uint start = msg.op == SVC_FS_WRITE_FAT32 ? msg.args[1] % 512 : msg.args[1];
  printf("ext2overwrite: target %lu token %lu\n", msg.args[3], msg.token);
  if(start == 3 || start == 4){
    // Corrupt only the service's proposed physical byte address.
    msg.args[3] ^= start == 3 ? 1UL : (1UL << 32);
    if(copyout(myproc()->pagetable, addr, (char *)&msg, sizeof(msg)) < 0)
      panic("overwrite test injection");
    printf("ext2overwrite: changed %lu token %lu\n", msg.args[3], msg.token);
  }
  if(start == 1){
    printf("ext2overwrite: cut before token %lu\n", msg.token);
    setkilled(myproc());
    return -1;
  }
  uint64 result = __real_sys_fs_write_request();
  if(start == 2 && (int)result == 4){
    printf("ext2overwrite: cut after token %lu\n", msg.token);
    setkilled(myproc());
  }
  return result;
}
