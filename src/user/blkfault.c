// Kill the user-mode block service while the kernel VFS is idle, wait
// for the supervisor to publish a replacement generation, and read the
// same known block again.  This is the first restart acceptance for
// SVC_BLOCK.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/fs.h"
#include "kernel/ipc.h"
#include "kernel/svc.h"
#include "user/user.h"

static int
findblock(int old)
{
  for(int i = 0; i < 200; i++){
    int pid = svc_lookup(SVC_BLOCK);
    if(pid > 0 && pid != old)
      return pid;
    pause(1);
  }
  return -1;
}

static int
readsuper(int pid, char *buf)
{
  struct ipc_msg m;
  memset(&m, 0, sizeof(m));
  m.op = SVC_BLOCK_READ;
  m.args[0] = ROOTDEV;
  m.args[1] = 1;
  m.args[2] = 1;
  if(ipc_xfer(pid, &m, buf, BSIZE, IPC_FROM_SERVER) < 0)
    return -1;
  return (int)m.args[0];
}

int
main(void)
{
  char buf[BSIZE];
  int old = findblock(-1);
  if(old < 0 || readsuper(old, buf) < 0 ||
     ((struct superblock*)buf)->magic != 0x10203040){
    printf("blkfault: initial read failed\n");
    exit(1);
  }
  printf("blkfault: old=%d magic=0x%x\n", old,
         ((struct superblock*)buf)->magic);

  if(kill(old) < 0){
    printf("blkfault: kill failed\n");
    exit(1);
  }
  int now = findblock(old);
  if(now < 0 || readsuper(now, buf) < 0 ||
     ((struct superblock*)buf)->magic != 0x10203040){
    printf("blkfault: replacement read failed\n");
    exit(1);
  }
  printf("blkfault: new=%d magic=0x%x\n", now,
         ((struct superblock*)buf)->magic);
  printf("blkfault: PASS\n");
  exit(0);
}
