// SPDX-License-Identifier: BSD-2-Clause
// Eight outstanding attachments on a real, page-exhausted xv6 guest.
#include "kernel/types.h"
#include "kernel/ipc.h"
#include "user/user.h"

enum { N = 8, PUT = 1, GET, ERROR, REFUSED };
static uchar data[IPC_DATA_MAX];
static struct ipc_msg pending[N];

static void
check(int ok, char *where)
{
  if(!ok){
    printf("pressure FAIL %s\n", where);
    exit(1);
  }
}

static void
pattern(int pid, int op, int write)
{
  for(int i = 0; i < sizeof data; i++){
    uchar value = (pid * 37 + op * 71 + i);
    if(write)
      data[i] = value;
    else
      check(data[i] == value, "payload");
  }
}

static void
client(int server, int start, int done, int control)
{
  char c;
  check(read(start, &c, 1) == 1, "start");
  for(int op = PUT; op <= ERROR; op++){
    pattern(getpid(), PUT, 1);
    struct ipc_msg m = { .op = op };
    int rc = ipc_xfer(server, &m, data, sizeof data, op == PUT ? IPC_TO_SERVER : IPC_FROM_SERVER);
    if(control){
      m.op = REFUSED;
      check(rc < 0 && !ipc_call(server, &m), "control");
      break;
    }
    check(!rc && m.op == (op == ERROR ? IPC_OP_ERROR : op), "reply");
    // The server staged an ERROR payload. Only a successful GET may publish it.
    pattern(getpid(), op == GET ? GET : PUT, 0);
  }
  // Do not release pages that would allow another client to allocate.
  check(read(done, &c, 1) == 1, "done");
  exit(0);
}

int
main(int argc, char **argv)
{
  int start[2], done[2], probe[2];
  check(argc == 2 && !pipe(start) && !pipe(done) && !pipe(probe), "setup");
  close(probe[0]);
  close(probe[1]);
  int control = !strcmp(argv[1], "control");
  int server = getpid();
  for(int i = 0; i < N; i++){
    int pid = fork();
    check(pid >= 0, "fork");
    if(!pid)
      client(server, start[0], done[0], control);
  }

  int bytes = 0;
  for(int n = 1 << 20; n >= 4096; n /= 16)
    while(sbrk(n) != SBRK_ERROR)
      bytes += n;
  check(bytes && pipe(probe) < 0 && write(start[1], data, N) == N, "exhaust");
  for(int op = control ? REFUSED : PUT; op <= (control ? REFUSED : ERROR); op++){
    // All calls must be live before the first transfer. Reply in reverse order.
    for(int j = 0; j < N; j++)
      check(!ipc_recv(&pending[j]) && pending[j].op == op, "receive");
    for(int j = N-1; j >= 0; j--){
      struct ipc_msg *m = &pending[j];
      if(!control){
        if(op != PUT)
          pattern(m->sender, op, 1);
        check(!ipc_data(m, data, sizeof data), "transfer");
        if(op == PUT)
          pattern(m->sender, op, 0);
        if(op == ERROR)
          m->op = IPC_OP_ERROR;
      }
      check(!ipc_reply(m), "reply");
    }
  }
  check(sbrk(4096) == SBRK_ERROR && pipe(probe) < 0, "still exhausted");
  check(sbrk(-bytes) != SBRK_ERROR && !pipe(probe) && write(done[1], data, N) == N, "release");
  for(int i = 0; i < N; i++){
    int status;
    check(wait(&status) > 0 && !status, "client");
  }
  printf("pressure %s PASS clients %d bytes %d exhausted %d\n", argv[1], N, IPC_DATA_MAX, bytes);
  exit(0);
}
