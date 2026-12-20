// Test image only. Deny kernel lookup on ordinary read-only opens.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/riscv.h"
#include "kernel/spinlock.h"
#include "kernel/proc.h"
#include "kernel/defs.h"
#include "kernel/sleeplock.h"
#include "kernel/fs.h"
#include "kernel/file.h"
#include "kernel/fcntl.h"
#include "kernel/syscall.h"
#include "kernel/ipc.h"
#include "kernel/svc.h"

extern struct inode *__real_vfs_lookup(struct inode *, char *);
extern uint64 __real_sys_ipc_reply(void);
extern uint64 __real_sys_ipc_data(void);

// A read result still needs ipc_data. Only reject separate lookup-name transfers.
uint64
__wrap_sys_ipc_data(void)
{
  struct proc *p = myproc();
  struct ipc_msg msg;
  uint64 addr;
  argaddr(0, &addr);
  if(svc_role(p) == SVC_FS && copyin(p->pagetable, (char *)&msg, addr, sizeof(msg)) == 0 &&
     (msg.op == 6 || msg.op == 7 || msg.op == 8)){
    printf("lookup denied attachment %d\n", msg.op);
    return -1;
  }
  return __real_sys_ipc_data();
}

struct inode *
__wrap_vfs_lookup(struct inode *dp, char *name)
{
  int mode;
  if(myproc()->trapframe->a7 == SYS_open &&
     namecmp(name, ".") && namecmp(name, "..")){
    argint(1, &mode);
    if(mode == O_RDONLY){
      printf("lookup denied %u\n", dp->inum);
      return 0;
    }
  }
  return __real_vfs_lookup(dp, name);
}

static int reads;
extern uint64 __real_sys_fs_read_block(void);

uint64
__wrap_sys_fs_read_block(void)
{
  reads++;
  return __real_sys_fs_read_block();
}

uint64
__wrap_sys_ipc_reply(void)
{
  static int step[3];
  struct proc *p = myproc();
  struct ipc_msg msg;
  uint64 addr;
  argaddr(0, &addr);
  if(svc_role(p) != SVC_FS)
    return __real_sys_ipc_reply();
  int count = reads;
  reads = 0;
  if(copyin(p->pagetable, (char *)&msg, addr, sizeof(msg)) < 0 ||
     (msg.op < 6 || msg.op > 8))
    return __real_sys_ipc_reply();
  int n = ++step[msg.op - 6];
  char *label = msg.op == 6 ? "lookup" : msg.op == 7 ? "fatlookup" : "rootlookup";
  printf("%s reply %d %d %lu %lu %lu\n", label, n, p->pid, msg.token, msg.args[0], msg.args[3]);
  if(n <= 6)
    printf("%s fetch %d %d\n", label, n, count);
  if(n == 1){
    setkilled(p);
    return -1;
  }
  if((n >= 3 && n <= 6) || (msg.op == 7 && n == 7)){
    if(n == 7)
      msg.args[3] ^= 1; // misaligned entry offset
    else
      msg.args[n-3] ^= 1UL << 32;
    if(copyout(p->pagetable, addr, (char *)&msg, sizeof(msg)) < 0)
      panic("lookup test reply");
  }
  return __real_sys_ipc_reply();
}
