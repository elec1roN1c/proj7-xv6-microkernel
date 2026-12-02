#include "kernel/types.h"
#include "kernel/ipc.h"
#include "kernel/svc.h"
#include "user/user.h"

int
main(void)
{
  if(svc_ready() < 0)
    exit(1);

  for(;;){
    struct ipc_msg request;
    unsigned char data[SVC_CONSOLE_CHUNK];
    if(ipc_recv(&request) < 0)
      exit(1);

    uint64 size = request.args[0];
    if(!(request.token & IPC_TOKEN_KERNEL) ||
       request.op != SVC_CONSOLE_WRITE || size == 0 || size > sizeof(data) ||
       ipc_data(&request, data, size) < 0){
      request.op = IPC_OP_ERROR;
    } else {
      for(int i = 0; i < size; i++){
        if(console_putc(data[i]) < 0){
          request.op = IPC_OP_ERROR;
          break;
        }
      }
    }
    ipc_reply(&request);
  }
}
