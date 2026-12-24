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
extern uint64 __real_sys_write(void);
extern struct inode *__real_vfs_create(struct inode *, char *, short, short, short);

// Test-only rendezvous. Force the real mkdir to consume the selected block
// between svcfs reading the bitmap and the kernel accepting the first write.
static int stage;

static void
barrier(int publish, int wait_for)
{
  acquire(&tickslock);
  if(publish)
    stage = publish;
  uint start = ticks;
  while(stage < wait_for){
    if(ticks - start > 100)
      panic("claim rendezvous");
    sleep(&ticks, &tickslock);
  }
  release(&tickslock);
}

// Resolve /mnt before parking svcfs. The real mkdir is now ready to edit
// the pinned directory and no longer needs a lookup from the parked server.
struct inode *
__wrap_vfs_create(struct inode *dp, char *name, short type, short major, short minor)
{
  if(namecmp(name, "race"))
    return __real_vfs_create(dp, name, type, major, minor);
  barrier(1, 2);
  struct inode *ip = __real_vfs_create(dp, name, type, major, minor);
  printf("claim mkdir %d %d\n", myproc()->pid, ip ? 0 : -1);
  barrier(3, 0);
  return ip;
}

uint64
__wrap_sys_write(void)
{
  int fd, n;
  argint(0, &fd);
  argint(2, &n);
  if(fd >= 3 && n == 7 && !strncmp(myproc()->name, "ext2overwrite", sizeof(myproc()->name)))
    barrier(0, 1);
  return __real_sys_write();
}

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
    if(msg.args[2] == 7){
      static int attempts;
      printf("claim attempt %d %lu %lu %lu\n", ++attempts, msg.token, msg.args[1], original);
      if(attempts == 1)
        barrier(2, 3);
      else if(attempts == 2){
        uint64 result = __real_sys_fs_write_request();
        if(result == 7){
          printf("claim committed %d %lu\n", myproc()->pid, msg.token);
          setkilled(myproc());
        }
        return result;
      }
    }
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
