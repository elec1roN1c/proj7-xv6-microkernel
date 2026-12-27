// Test image only. Observe ordinary name IPC and the locked link check.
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
#include "kernel/svcproxy.h"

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
     (msg.op == 6 || msg.op == 7 || msg.op == 8 || msg.op == SVC_FS_CHECK_NAME)){
    printf("lookup denied attachment %d\n", msg.op);
    return -1;
  }
  return __real_sys_ipc_data();
}

// Only the serial walk guest may recheck its final link name, and only
// after svcfs has returned the slot following "." and ".." in its cwd.
static int link_owner;

// One guest issues checks serially. Mark only its read-only opens or
// dedicated "confirm" creates, not boot, exec, chdir or the mount path.
static int reader, checking;
extern int __real_kipc_call(int, struct ipc_msg *);

int
__wrap_kipc_call(int pid, struct ipc_msg *msg)
{
  struct proc *p = myproc();
  if(msg->op == SVC_FS_CHECK_NAME && p->trapframe->a7 == SYS_open &&
     !strncmp(p->name, "lookup", sizeof(p->name)) &&
     !namecmp((char *)msg->args + SVC_FS_NAME_OFFSET, "confirm")){
    __atomic_store_n(&checking, p->pid, __ATOMIC_RELEASE);
    int rc = __real_kipc_call(pid, msg);
    __atomic_store_n(&checking, 0, __ATOMIC_RELEASE);
    return rc;
  }
  if(msg->op == SVC_FS_CHECK_NAME && p->trapframe->a7 == SYS_link &&
     !strncmp(p->name, "lookup", sizeof(p->name))){
    char *name = (char *)msg->args + SVC_FS_NAME_OFFSET;
    uint64 stamp = msg->args[1];
    if(link_owner != p->pid || !holdingsleep(&p->cwd->lock) ||
       msg->args[0] != p->cwd->inum || (ushort)msg->args[2] != ROOTDEV ||
       namecmp(name, "b") || (uint)stamp != 2 * sizeof(struct dirent))
      panic("walk recheck request");
    int rc = __real_kipc_call(pid, msg);
    if(rc || msg->op != SVC_FS_CHECK_NAME || msg->sender != pid ||
       msg->args[0] != p->cwd->inum || msg->args[1] != stamp ||
       msg->args[2] != ROOTDEV || msg->args[3] != SVC_FS_ABSENT)
      panic("walk recheck reply");
    link_owner = 0;
    printf("walk recheck %d\n", p->pid);
    return rc;
  }
  if(msg->op == SVC_FS_LINK_SLOT && p->trapframe->a7 == SYS_link &&
     !strncmp(p->name, "lookup", sizeof(p->name))){
    uint64 stamp = msg->args[1];
    char *name = (char *)msg->args + SVC_FS_NAME_OFFSET;
    if(msg->args[0] != p->cwd->inum || (ushort)msg->args[2] != ROOTDEV ||
       namecmp(name, "b") || (uint)stamp != 2 * sizeof(struct dirent))
      panic("walk link request");
    int rc = __real_kipc_call(pid, msg);
    if(!rc && msg->sender == pid && msg->op == SVC_FS_LINK_SLOT &&
       msg->args[0] == p->cwd->inum && msg->args[1] == stamp &&
       msg->args[2] == ROOTDEV && msg->args[3] == (SVC_FS_HAS_SLOT | (stamp << 32))){
      link_owner = p->pid;
      printf("walk slot %d %d %u\n", p->pid, pid, SVC_FS_SLOT_OFFSET(msg->args[3]));
    }
    return rc;
  }
  if(msg->op < 6 || msg->op > 8 || strncmp(p->name, "lookup", sizeof(p->name)))
    return __real_kipc_call(pid, msg);
  int call = p->trapframe->a7, mode = -1, op = msg->op;
  if(call == SYS_open)
    argint(1, &mode);
  if(mode == O_RDONLY)
    __atomic_store_n(&reader, p->pid, __ATOMIC_RELEASE);
  int rc = __real_kipc_call(pid, msg);
  __atomic_store_n(&reader, 0, __ATOMIC_RELEASE);
  if(mode != O_RDONLY && rc == 0 && msg->sender == pid)
    printf("walk reply %d %d %d %d %d\n", call, mode, op, p->pid, pid);
  return rc;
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
  if(copyin(p->pagetable, (char *)&msg, addr, sizeof(msg)) < 0)
    return -1;
  if(msg.op == SVC_FS_CHECK_NAME &&
     msg.sender == __atomic_load_n(&checking, __ATOMIC_ACQUIRE)){
    static int checks[4];
    uint64 dev = msg.args[2];
    if(dev < ROOTDEV || dev > FAT32DEV || count < 1)
      panic("confirm metadata");
    int n = ++checks[dev];
    printf("confirm reply %lu %d %d %d %lu %d %lu\n", dev, n, msg.sender, p->pid,
           msg.token, count, msg.args[3]);
    if(n <= 3)
      msg.args[n-1] ^= 1UL << 32;  // parent, epoch, device
    else if(n == 4)
      msg.args[3] = 0;            // no decision
    else if(n == 5)
      msg.args[3] = 1;            // false positive
    else if(n == 6){
      setkilled(p);               // retry the same absent name
      return -1;
    } else if(n == 8)
      msg.args[3] = SVC_FS_ABSENT; // existing name, would wrongly insert
    else if(n == 9)
      msg.args[3] ^= dev == FAT32DEV ? 1UL << 32 : 1; // wrong reopen
    if(copyout(p->pagetable, addr, (char *)&msg, sizeof(msg)) < 0)
      panic("confirm test reply");
    return __real_sys_ipc_reply();
  }
  if(msg.op == SVC_FS_READ_DIR){
    static int seq[4];
    uint64 dev = msg.args[3];
    if(dev < 1 || dev > 3)
      panic("listing device");
    int n = ++seq[dev];
    printf("list reply %lu %d %d %d %lu %lu %lu\n", dev, n, msg.sender, p->pid,
           msg.token, msg.args[1], msg.args[2]);
    if(n == 1){
      setkilled(p); // attachment transferred, no reply
      return -1;
    }
    if(n == 2){
      msg.args[3] ^= 4;
      if(copyout(p->pagetable, addr, (char *)&msg, sizeof(msg)) < 0)
        panic("listing test reply");
    }
    return __real_sys_ipc_reply();
  }
  if(msg.sender != __atomic_load_n(&reader, __ATOMIC_ACQUIRE) || msg.op < 6 || msg.op > 8)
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
