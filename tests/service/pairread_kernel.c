// This translation unit replaces ipc.o only in kernel-pairread. Including the
// original implementation gives the test a locked view of both endpoints.
#define sys_ipc_recv pair_original_recv
#define sys_ipc_reply pair_original_reply
#include "kernel/ipc.c"
#undef sys_ipc_recv
#undef sys_ipc_reply
#include "kernel/svc.h"

extern uint64 __real_sys_svc_restart(void);
static int cut_once;

static int
target(struct endpoint *e)
{
  return e && (e->msg.token & IPC_TOKEN_KERNEL) && e->msg.op == SVC_FS_READ_INODE &&
         e->direction == IPC_FROM_SERVER && e->size == 4 && e->msg.args[2] == 4 &&
         strncmp(proc[e - endpoints].name, "pairread", sizeof(proc[0].name)) == 0;
}

static void
trace(char *event, struct ipc_msg *msg)
{
  printf("pairtrace: %s fs=%d app=%d ino=%lu off=%lu len=%lu\n",
         event, myproc()->pid, msg->sender, msg->args[0], msg->args[1], msg->args[2]);
}

// Find the original request by caller, receiver and IPC token. Checking the
// saved kernel message also excludes console, shell and unrelated traffic.
static int
target_message(struct ipc_msg *msg)
{
  struct proc *p = myproc();
  uint64 addr;
  argaddr(0, &addr);
  if(p->pid != svc_lookup(SVC_FS) ||
     copyin(p->pagetable, (char *)msg, addr, sizeof(*msg)) < 0)
    return 0;
  acquire(&ipclock);
  struct endpoint *e = delivered(msg, p);
  int ok = target(e) && msg->op == e->msg.op &&
           memcmp(msg->args, e->msg.args, 3 * sizeof(msg->args[0])) == 0;
  release(&ipclock);
  return ok;
}

uint64
sys_ipc_recv(void)
{
  uint64 result = pair_original_recv();
  struct ipc_msg msg;
  if(result == 0 && target_message(&msg))
    trace("recv", &msg);
  return result;
}

uint64
sys_ipc_reply(void)
{
  struct ipc_msg msg;
  if(!target_message(&msg))
    return pair_original_reply();

  struct proc *p = myproc();
  acquire(&ipclock);
  if(!cut_once && msg.args[1] == 0){
    for(;;){
      struct endpoint *first = delivered(&msg, p);
      if(!target(first) || !first->transferred)
        panic("pairread: first caller not awaiting reply");
      for(struct endpoint *e = endpoints; e < endpoints + NPROC; e++){
        if(e->state != QUEUED || e->receiver != p->pid || !target(e) ||
           e->msg.sender == msg.sender || e->msg.args[0] == msg.args[0] || e->msg.args[1] != 0)
          continue;
        // Both states are known under the same lock. Log copies after unlocking.
        struct ipc_msg queued = e->msg;
        cut_once = 1;
        release(&ipclock);
        trace("delivered", &msg);
        trace("queued", &queued);
        trace("cut", &msg);
        kexit(1);
        return -1;
      }
      // call() notifies this exact channel when a new request is queued.
      if(sleepkillable(&endpoints[p - proc], &ipclock) < 0)
        panic("pairread: old filesystem killed while waiting");
    }
  }
  release(&ipclock);
  uint64 result = pair_original_reply();
  if(result == 0)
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
    printf("pairtrace: restart supervisor=%d role=%d\n", myproc()->pid, role);
  return result;
}
