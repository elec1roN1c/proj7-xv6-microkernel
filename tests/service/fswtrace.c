// Linked only in the fswcheck observation kernel via --wrap.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/riscv.h"
#include "kernel/spinlock.h"
#include "kernel/proc.h"
#include "kernel/defs.h"
#include "kernel/ipc.h"
#include "kernel/svc.h"
#include "kernel/svcproxy.h"

extern uint64 __real_sys_write(void);
extern uint64 __real_sys_ipc_recv(void);
extern uint64 __real_sys_ipc_reply(void);
extern uint64 __real_sys_svc_restart(void);

static int active_writer;
// Only the registered, single-threaded SVC_FS reads or writes these fields.
static uint64 write_token, write_id;
static int cut_once;

uint64
__wrap_sys_write(void)
{
  struct proc *p = myproc();
  uint64 addr;
  int n;
  char bytes[4];
  argaddr(1, &addr);
  argint(2, &n);
  if(n != sizeof(bytes) || strncmp(p->name, "fswcheck", sizeof(p->name)) != 0 ||
     copyin(p->pagetable, bytes, addr, sizeof(bytes)) < 0 ||
     memcmp(bytes, "tail", sizeof(bytes)) != 0)
    return __real_sys_write();

  int idle = 0;
  if(!__atomic_compare_exchange_n(&active_writer, &idle, p->pid, 0,
                                   __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE))
    return __real_sys_write();
  uint64 result = __real_sys_write();
  __atomic_store_n(&active_writer, 0, __ATOMIC_RELEASE);
  return result;
}

static int
fs_message(struct ipc_msg *msg)
{
  struct proc *p = myproc();
  uint64 addr;
  argaddr(0, &addr);
  if(p->pid != svc_lookup(SVC_FS) ||
     copyin(p->pagetable, (char *)msg, addr, sizeof(*msg)) < 0 ||
     !(msg->token & IPC_TOKEN_KERNEL))
    return 0;
  return msg->op == SVC_FS_READ_INODE || msg->op == SVC_FILE_WRITE ||
         msg->op == SVC_FILE_STATUS || msg->op == SVC_FILE_ACK;
}

static void
trace(char *action, struct ipc_msg *msg)
{
  printf("fswtrace: %s fs=%d app=%d op=%d id=%lu off=%lu len=%lu result=%ld\n",
         action, myproc()->pid, msg->sender, msg->op, msg->args[0], msg->args[1],
         msg->args[2], (long)msg->args[3]);
}

static int
target_write(struct ipc_msg *msg)
{
  return msg->op == SVC_FILE_WRITE && msg->sender > 0 &&
         msg->sender == __atomic_load_n(&active_writer, __ATOMIC_ACQUIRE) &&
         SVC_FILE_KEY(msg->args[0]) != 0 && (uint)msg->args[0] != 0 &&
         msg->args[1] == 4 && msg->args[2] == 4;
}

uint64
__wrap_sys_ipc_recv(void)
{
  uint64 result = __real_sys_ipc_recv();
  struct ipc_msg msg;
  if(result == 0 && fs_message(&msg)){
    trace("recv", &msg);
    if(target_write(&msg)){
      write_token = msg.token;
      write_id = msg.args[0];
    }
  }
  return result;
}

uint64
__wrap_sys_ipc_reply(void)
{
  struct ipc_msg msg;
  int observed = fs_message(&msg);
  // Stop before the reply is delivered. The disk is verified separately.
  if(observed && !cut_once && target_write(&msg) && msg.args[3] == 4 &&
     msg.token == write_token && msg.args[0] == write_id){
    cut_once = 1;
    trace("cut", &msg);
    kexit(1);
    return -1;
  }
  uint64 result = __real_sys_ipc_reply();
  if(result == 0 && observed)
    trace("reply", &msg);
  return result;
}

uint64
__wrap_sys_svc_restart(void)
{
  int role;
  argint(0, &role);
  uint64 result = __real_sys_svc_restart();
  if(result == 0 && role == SVC_FS)
    printf("fswtrace: restart supervisor=%d role=%d\n", myproc()->pid, role);
  return result;
}
