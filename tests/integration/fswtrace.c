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
extern uint64 __real_sys_fs_read_block(void);
extern uint64 __real_sys_ipc_reply(void);
extern uint64 __real_sys_svc_restart(void);
extern int consoleread(int user_dst, uint64 dst, int n);

static int active_app;
static int snapshot_due;
// Only the registered, single-threaded SVC_FS reads or writes these fields.
static uint64 received_token, received_id;
static int cut_once;
static struct ipc_msg status_query;

#ifdef FSW_READ_CONTROL
static void
probe_at_read_cut(char *hex)
{
  uint nonce = 0;
  for(int i = 0; i < 8; i++){
    char c = hex[i];
    if(c >= '0' && c <= '9')
      nonce = (nonce << 4) | (c - '0');
    else if(c >= 'a' && c <= 'f')
      nonce = (nonce << 4) | (c - 'a' + 10);
    else
      panic("fswiso: invalid nonce");
  }

  int fs = myproc()->pid;
  int probe = svc_lookup(SVC_PROBE);
  if(probe <= 0 || probe == fs)
    panic("fswiso: no independent probe");
  struct ipc_msg msg = { .op = SVC_PROBE_ECHO, .args = {nonce} };
  printf("fswiso: challenge fs=%d probe=%d nonce=%u\n", fs, probe, nonce);
  if(kipc_call(probe, &msg) < 0 || msg.op != SVC_PROBE_ECHO ||
     msg.sender != probe || msg.args[0] != nonce || msg.args[1] != (uint64)fs ||
     !msg.args[2] || msg.args[3] != 0xdecafbadULL + msg.args[2] - 1)
    panic("fswiso: invalid probe reply");
  printf("fswiso: answer fs=%d probe=%d nonce=%u count=%lu\n",
         fs, probe, nonce, msg.args[2]);
}
#endif

static void
wait_for_snapshot(void)
{
  // A cut in svcfs and the return to the writer share one host checkpoint.
  if(!__atomic_exchange_n(&snapshot_due, 0, __ATOMIC_ACQ_REL))
    return;
  printf("fswsnap: ready\n");
#ifdef FSW_READ_CONTROL
  char command[10];  // p + eight hex digits + newline, or go + newline.
  for(;;){
    int n = consoleread(0, (uint64)command, sizeof(command));
    if(n == 3 && memcmp(command, "go\n", 3) == 0){
      printf("fswiso: release fs=%d\n", myproc()->pid);
      return;
    }
    if(n != sizeof(command) || command[0] != 'p' || command[9] != '\n')
      panic("fswiso: invalid read-cut command");
    probe_at_read_cut(command + 1);
  }
#else
  char command[3];
  if(consoleread(0, (uint64)command, sizeof(command)) != sizeof(command) ||
     memcmp(command, "go\n", sizeof(command)) != 0)
    panic("fswsnap: expected go followed by newline");
#endif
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
  printf("fswtrace: %s fs=%d app=%d op=%d id=%lu off=%lu len=%lu result=%ld token=%lu\n",
         action, myproc()->pid, msg->sender, msg->op, msg->args[0], msg->args[1],
         msg->args[2], (long)msg->args[3], msg->token);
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

// Observe the replacement reading the coherent receipt block itself.
uint64
__wrap_sys_fs_read_block(void)
{
  int dev, block;
  argint(0, &block);
  argint(2, &dev);
  uint64 rc = __real_sys_fs_read_block();
  if(svc_role(myproc()) == SVC_FS && status_query.token)
    printf("fswtrace: status-read fs=%d app=%d id=%lu dev=%d block=%d rc=%ld token=%lu\n",
           myproc()->pid, status_query.sender, status_query.args[0], dev, block,
           (long)rc, status_query.token);
  return rc;
}

uint64
__wrap_sys_ipc_recv(void)
{
  uint64 result = __real_sys_ipc_recv();
  struct ipc_msg msg;
  if(result == 0 && fs_message(&msg)){
    trace("recv", &msg);
    if(msg.op == SVC_FILE_STATUS)
      status_query = msg;
    if(target_request(&msg)){
      received_token = msg.token;
      received_id = msg.args[0];
#ifdef FSW_BEFORE
      cut_once = 1;
      trace("cut-before", &msg);
      wait_for_snapshot();
      kexit(1);
#endif
    }
  }
  return result;
}

uint64
__wrap_sys_ipc_reply(void)
{
  struct ipc_msg msg;
  int observed = fs_message(&msg);
  if(observed && msg.token == status_query.token)
    status_query.token = 0;
  // Stop before the reply is delivered. The disk is verified separately.
  int cut = observed && !cut_once && target_request(&msg) &&
            msg.token == received_token && msg.args[0] == received_id;
#ifdef FSW_READ_CONTROL
  char *label = "cut-read";
#elif defined(FSW_ACK)
  char *label = "cut-ack";
  cut = observed && !cut_once && msg.op == SVC_FILE_ACK &&
        msg.sender == __atomic_load_n(&active_app, __ATOMIC_ACQUIRE) &&
        msg.args[0] == received_id && msg.args[1] == 4 && msg.args[2] == 4 &&
        msg.args[3] == 4;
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
  // Log before waking the caller, whose console writes can split a trace
  // line. A failed delivery must invalidate the entire observation.
  if(observed)
    trace("reply", &msg);
  uint64 result = __real_sys_ipc_reply();
  if(observed && result != 0)
    panic("fswtrace: reply failed");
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
