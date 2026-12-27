#include "kernel/types.h"
#include "kernel/ipc.h"
#include "kernel/svc.h"
#include "user/user.h"

static uint64 echoes;
static uint64 cookie = 0xdecafbadu;

int
main(void)
{
  struct ipc_msg msg;
  if(svc_ready() < 0)
    exit(1);

  for(;;){
    if(ipc_recv(&msg) < 0)
      exit(1);
    if(msg.op == SVC_PROBE_EXIT)
      exit(0);
    if(msg.op == SVC_PROBE_ECHO){
      msg.args[1] = msg.sender;
      msg.args[2] = ++echoes;
      msg.args[3] = cookie++;
    } else {
      msg.op = -1;
    }
    // A client can go away after delivery. Continue serving new requests.
    ipc_reply(&msg);
  }
}
