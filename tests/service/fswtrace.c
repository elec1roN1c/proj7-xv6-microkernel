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

#ifdef FSW_READ_CONTROL
#include "kernel/sleeplock.h"
#include "kernel/fs.h"
#include "kernel/file.h"
extern uint64 __real_sys_read(void);
#endif

extern uint64 __real_sys_write(void);
extern uint64 __real_sys_ipc_recv(void);
extern uint64 __real_sys_ipc_reply(void);
extern uint64 __real_sys_svc_restart(void);
extern int consoleread(int user_dst, uint64 dst, int n);

static int active_app;
static int snapshot_due;
// Only the registered, single-threaded SVC_FS reads or writes these fields.
static uint64 received_token, received_id;
static int cut_once;

static void
wait_for_snapshot(void)
{
  // A cut in svcfs and the return to the writer share one host checkpoint.
  if(!__atomic_exchange_n(&snapshot_due, 0, __ATOMIC_ACQ_REL))
    return;
  char command[3];
  printf("fswsnap: ready\n");
  if(consoleread(0, (uint64)command, sizeof(command)) != sizeof(command) ||
     memcmp(command, "go\n", sizeof(command)) != 0)
    panic("fswsnap: expected go followed by newline");
}

#ifdef FSW_READ_CONTROL
static uint read_ino;

uint64
__wrap_sys_read(void)
{
  struct proc *p = myproc();
  int fd, n;
  argint(0, &fd);
  argint(2, &n);
  if(n != 4 || strncmp(p->name, "fswcheck", sizeof(p->name)) != 0 ||
     fd < 0 || fd >= NOFILE || !p->ofile[fd] || p->ofile[fd]->type != FD_INODE ||
     p->ofile[fd]->ip->dev != ROOTDEV)
    return __real_sys_read();
  int idle = 0;
  if(!__atomic_compare_exchange_n(&active_app, &idle, p->pid, 0,
                                  __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE))
    return __real_sys_read();
  __atomic_store_n(&read_ino, p->ofile[fd]->ip->inum, __ATOMIC_RELEASE);
  __atomic_store_n(&snapshot_due, 1, __ATOMIC_RELEASE);
  uint64 result = __real_sys_read();
  __atomic_store_n(&active_app, 0, __ATOMIC_RELEASE);
  return result;
}
#endif

uint64
__wrap_sys_write(void)
{
#ifdef FSW_READ_CONTROL
  return __real_sys_write();
#else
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
  if(!__atomic_compare_exchange_n(&active_app, &idle, p->pid, 0,
                                   __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE))
    return __real_sys_write();
  printf("fswtrace: enter app=%d fs=%d\n", p->pid, svc_lookup(SVC_FS));
  __atomic_store_n(&snapshot_due, 1, __ATOMIC_RELEASE);
  uint64 result = __real_sys_write();
  wait_for_snapshot();
  printf("fswtrace: leave app=%d fs=%d result=%ld\n", p->pid, svc_lookup(SVC_FS), (long)result);
  __atomic_store_n(&active_app, 0, __ATOMIC_RELEASE);
  return result;
#endif
}

static void
trace(char *action, struct ipc_msg *msg)
{
  printf("fswtrace: %s fs=%d app=%d op=%d id=%lu off=%lu len=%lu result=%ld\n",
         action, myproc()->pid, msg->sender, msg->op, msg->args[0], msg->args[1],
         msg->args[2], (long)msg->args[3]);
}

static int
target_request(struct ipc_msg *msg)
{
  if(msg->sender <= 0 || msg->sender != __atomic_load_n(&active_app, __ATOMIC_ACQUIRE))
    return 0;
#ifdef FSW_READ_CONTROL
  return msg->op == SVC_FS_READ_INODE && msg->args[0] != 0 &&
         msg->args[0] == __atomic_load_n(&read_ino, __ATOMIC_ACQUIRE) &&
         msg->args[1] == 0 && msg->args[2] == 4;
#else
  return msg->op == SVC_FILE_WRITE &&
         SVC_FILE_KEY(msg->args[0]) != 0 && (uint)msg->args[0] != 0 &&
         msg->args[1] == 4 && msg->args[2] == 4;
#endif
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
#ifdef FSW_READ_CONTROL
  return target_request(msg);
#else
  return msg->op == SVC_FS_READ_INODE || msg->op == SVC_FILE_WRITE ||
         msg->op == SVC_FILE_STATUS || msg->op == SVC_FILE_ACK ||
         (msg->sender > 0 && msg->sender == __atomic_load_n(&active_app, __ATOMIC_ACQUIRE));
#endif
}

uint64
__wrap_sys_ipc_recv(void)
{
  uint64 result = __real_sys_ipc_recv();
  struct ipc_msg msg;
  if(result == 0 && fs_message(&msg)){
    trace("recv", &msg);
    if(target_request(&msg)){
      received_token = msg.token;
      received_id = msg.args[0];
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
  int cut = observed && !cut_once && target_request(&msg) &&
            msg.token == received_token && msg.args[0] == received_id;
#ifdef FSW_READ_CONTROL
  char *label = "cut-read";
#else
  char *label = "cut";
  cut = cut && msg.args[3] == 4;
#endif
  if(cut){
    cut_once = 1;
    trace(label, &msg);
    wait_for_snapshot();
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
