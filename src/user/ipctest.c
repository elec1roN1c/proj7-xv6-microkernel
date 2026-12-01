#include "kernel/types.h"
#include "kernel/ipc.h"
#include "user/user.h"

#define CLIENTS 4
#define BAD_MSG ((struct ipc_msg *)-1)

static void
check(int ok, const char *what)
{
  if(!ok){
    printf("ipctest: FAIL %s (pid %d)\n", what, getpid());
    exit(1);
  }
}

static int
spawn(void)
{
  int pid = fork();
  check(pid >= 0, "fork");
  return pid;
}

static void
wait_ok(void)
{
  int status;
  check(wait(&status) > 0 && status == 0, "child status");
}

static void
round_trip(void)
{
  int client = getpid();
  int server = spawn();
  if(server == 0){
    struct ipc_msg first, second;
    check(ipc_recv(&first) >= 0 && first.sender == client, "receive first request");
    check(first.op == 17 && first.args[0] == 0x100000006ULL, "request data");
    check(ipc_reply(BAD_MSG) < 0, "invalid reply pointer");
    first.args[3] = first.args[0] + 7;
    check(ipc_reply(&first) >= 0, "first reply");
    check(ipc_recv(&second) >= 0 && second.sender == client, "receive second request");
    check(ipc_reply(&first) < 0, "old token accepted for same caller");
    check(second.op == 19, "second request op");
    second.args[3] = 91;
    check(ipc_reply(&second) >= 0, "second reply");
    exit(0);
  }

  struct ipc_msg msg = { .op = 17, .args = { 0x100000006ULL } };
  check(ipc_call(server, BAD_MSG) < 0, "invalid call pointer");
  check(ipc_call(server, &msg) >= 0 && msg.args[3] == 0x10000000dULL, "first response");
  msg.op = 19;
  check(ipc_call(server, &msg) >= 0 && msg.args[3] == 91, "second response");
  wait_ok();
}

static void
route_clients(void)
{
  int server = getpid();
  for(int i = 0; i < CLIENTS; i++){
    if(spawn() == 0){
      int pid = getpid();
      struct ipc_msg msg = { .op = i, .args = { pid } };
      check(ipc_call(server, &msg) >= 0, "concurrent call");
      check(msg.args[1] == (uint64)pid + i, "reply routed to wrong caller");
      exit(0);
    }
  }

  struct ipc_msg pending[CLIENTS];
  unsigned seen = 0;
  for(int i = 0; i < CLIENTS; i++){
    struct ipc_msg *msg = &pending[i];
    check(ipc_recv(msg) >= 0, "receive concurrent call");
    check(msg->op >= 0 && msg->op < CLIENTS && msg->args[0] == (uint64)msg->sender,
          "concurrent request identity");
    check(!(seen & (1U << msg->op)), "duplicate request");
    seen |= 1U << msg->op;
  }
  // All four callers are waiting. Reply in reverse delivery order.
  for(int i = CLIENTS - 1; i >= 0; i--){
    struct ipc_msg *msg = &pending[i];
    msg->args[1] = msg->args[0] + msg->op;
    check(ipc_reply(msg) >= 0, "concurrent reply");
  }
  for(int i = 0; i < CLIENTS; i++)
    wait_ok();
}

static void
server_exit(void)
{
  int pid = spawn();
  struct ipc_msg msg = { .op = 8 };
  if(pid == 0){
    check(ipc_recv(&msg) >= 0 && msg.op == 8, "server received call before exit");
    exit(0);
  }
  check(ipc_call(pid, &msg) < 0, "server exit did not cancel accepted call");
  wait_ok();
  check(ipc_call(pid, &msg) < 0, "call to exited server");
}

static void
caller_exit(void)
{
  int server = getpid();
  int pid = spawn();
  if(pid == 0){
    struct ipc_msg msg = {0};
    ipc_call(server, &msg);
    exit(1);
  }

  struct ipc_msg abandoned;
  check(ipc_recv(&abandoned) >= 0 && abandoned.sender == pid, "receive call before kill");
  check(kill(pid) == 0, "kill blocked client");
  int status;
  check(wait(&status) == pid && status == -1, "killed client remained blocked");

  int next = spawn();
  if(next == 0){
    struct ipc_msg msg = {0};
    check(ipc_call(server, &msg) >= 0 && msg.args[0] == 64, "new call after caller death");
    exit(0);
  }
  struct ipc_msg current;
  check(ipc_recv(&current) >= 0 && current.sender == next, "receive new caller");
  check(ipc_reply(&abandoned) < 0, "reply to killed client");
  current.args[0] = 64;
  check(ipc_reply(&current) >= 0, "reply after caller death");
  wait_ok();
}

static void
bad_receive(void)
{
  int pid = spawn();
  if(pid == 0){
    check(ipc_recv(BAD_MSG) < 0, "invalid receive pointer");
    exit(0);
  }
  struct ipc_msg msg = {0};
  check(ipc_call(pid, &msg) < 0, "invalid receive produced a reply");
  wait_ok();
}

int
main(void)
{
  round_trip();
  route_clients();
  server_exit();
  caller_exit();
  bad_receive();
  printf("ipctest: PASS\n");
  exit(0);
}
