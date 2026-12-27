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
    check(!(first.token & IPC_TOKEN_KERNEL), "user forged kernel origin");
    char byte = 42;
    check(ipc_data(&first, &byte, 1) == -1 && byte == 42,
          "scalar user call exposed an attachment");
    struct ipc_msg forged = first;
    forged.token |= IPC_TOKEN_KERNEL;
    check(ipc_data(&forged, &byte, 1) == -1 && ipc_reply(&forged) == -1,
          "modified origin bit accepted");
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

  struct ipc_msg msg = { .token = IPC_TOKEN_KERNEL, .op = 17, .args = { 0x100000006ULL } };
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
    check(i == 0 || pending[i-1].token < msg->token, "out-of-order request");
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

// A one-block RAM service used by this test only. The caller and the
// backend have distinct address spaces; the block is filled after fork.
static uchar
block_byte(int i)
{
  return (uchar)(i * 73 + (i >> 8) * 19 + 17);
}

static void
user_transfer(void)
{
  enum { PUT = 1, GET, GET_ERROR, GET_CANCEL };
  static uchar block[IPC_DATA_MAX];
  int client = getpid();
  int server = spawn();
  if(server == 0){
    for(int op = PUT; op <= GET_CANCEL; op++){
      struct ipc_msg request;
      check(ipc_recv(&request) == 0 && request.op == op, "RAM service operation");
      check(request.sender == client && !(request.token & IPC_TOKEN_KERNEL),
            "user attachment origin");
      check(ipc_data(&request, block, sizeof(block)) == 0, "RAM service transfer");
      if(op == PUT){
        for(int i = 0; i < sizeof(block); i++)
          check(block[i] == block_byte(i), "RAM service stored bytes");
      }
      if(op == GET_CANCEL)
        exit(0); // The output was staged but no reply can commit it.
      if(op == GET_ERROR)
        request.op = IPC_OP_ERROR;
      check(ipc_reply(&request) == 0, "RAM service reply");
    }
    exit(1);
  }

  struct ipc_msg m = { .token = IPC_TOKEN_KERNEL, .op = PUT };
  check(ipc_xfer(server, &m, block, sizeof(block), -1) < 0, "invalid transfer direction");
  check(ipc_xfer(server, &m, block, sizeof(block) + 1, IPC_TO_SERVER) < 0,
        "oversized transfer");
  check(ipc_xfer(server, &m, sbrk(0) - 1, 2, IPC_TO_SERVER) < 0,
        "transfer beyond address space");
  for(int i = 0; i < sizeof(block); i++)
    block[i] = block_byte(i);
  check(ipc_xfer(server, &m, block, sizeof(block), IPC_TO_SERVER) == 0 && m.op == PUT,
        "write RAM block");
  memset(block, 0xa5, sizeof(block));
  m.op = GET;
  check(ipc_xfer(server, &m, block, sizeof(block), IPC_FROM_SERVER) == 0 && m.op == GET,
        "read RAM block");
  for(int i = 0; i < sizeof(block); i++)
    check(block[i] == block_byte(i), "RAM service returned bytes");

  memset(block, 0xa5, sizeof(block));
  m.op = GET_ERROR;
  check(ipc_xfer(server, &m, block, sizeof(block), IPC_FROM_SERVER) == 0 &&
        m.op == IPC_OP_ERROR, "explicit RAM service error");
  for(int i = 0; i < sizeof(block); i++)
    check(block[i] == 0xa5, "error published staged RAM data");
  m.op = GET_CANCEL;
  check(ipc_xfer(server, &m, block, sizeof(block), IPC_FROM_SERVER) < 0,
        "RAM service exit did not cancel transfer");
  for(int i = 0; i < sizeof(block); i++)
    check(block[i] == 0xa5, "cancellation published staged RAM data");
  wait_ok();
  printf("ipctest: user transfer %d bytes\n", IPC_DATA_MAX);
}

static void
wait_for_exit(void)
{
  int gate[2], ready[2], order[2], status;
  char event;
  check(svc_waitexit(0) == -1 && svc_waitexit(-1) == -1 &&
        svc_waitexit(getpid()) == -1, "invalid waitexit target");
  check(pipe(gate) == 0 && pipe(ready) == 0 && pipe(order) == 0, "waitexit pipes");
  int server = spawn();
  if(server == 0){
    check(read(gate[0], &event, 1) == 1, "server exit gate");
    check(write(order[1], "X", 1) == 1, "server exiting");
    exit(0);
  }
  int victim = -1;
  for(int i = 0; i <= CLIENTS; i++){
    int pid = spawn();
    if(pid == 0){
      check(write(ready[1], "R", 1) == 1, "observer ready");
      check(svc_waitexit(server) == 0, "observer missed server exit");
      check(write(order[1], "W", 1) == 1, "observer exit report");
      exit(0);
    }
    victim = pid;
  }
  for(int i = 0; i <= CLIENTS; i++)
    check(read(ready[0], &event, 1) == 1, "collect observers");
  pause(2);
  check(kill(victim) == 0, "kill exit observer");
  check(wait(&status) == victim && status == -1, "observer did not block or resume on kill");
  check(write(gate[1], "G", 1) == 1, "release live server");
  check(read(order[0], &event, 1) == 1 && event == 'X', "waitexit returned before exit");
  for(int i = 0; i < CLIENTS; i++)
    check(read(order[0], &event, 1) == 1 && event == 'W', "observer not woken");
  for(int i = 0; i <= CLIENTS; i++)
    wait_ok();
  check(svc_waitexit(server) == 0, "waitexit on retired PID");
  for(int i = 0; i < 2; i++){
    close(gate[i]);
    close(ready[i]);
    close(order[i]);
  }
}

int
main(void)
{
  round_trip();
  route_clients();
  server_exit();
  caller_exit();
  bad_receive();
  user_transfer();
  wait_for_exit();
  printf("ipctest: PASS\n");
  exit(0);
}
