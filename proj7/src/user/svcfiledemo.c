// A read-only user service adapter. The underlying VFS and disk driver are
// still in the kernel. This example exercises one sequential open of /README.
#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "kernel/ipc.h"
#include "kernel/svcproxy.h"
#include "user/user.h"

static const char path[] = "/README";

static void
fail(const char *what)
{
  fprintf(2, "svcfiledemo: FAIL %s\n", what);
  exit(1);
}

static void
serve(uint64 key)
{
  int fd = open(path, O_RDONLY);
  if(fd < 0)
    fail("service open");
  uint64 offset = 0;
  for(;;){
    struct ipc_msg m;
    if(ipc_recv(&m) < 0)
      fail("receive");
    uint64 len = m.args[2];
    if(!(m.token & IPC_TOKEN_KERNEL) || SVC_FILE_KEY(m.args[0]) != key ||
       m.op != SVC_FILE_READ || m.args[1] != offset || !len || len > IPC_DATA_MAX){
      m.op = IPC_OP_ERROR;
      if(ipc_reply(&m) < 0)
        fail("error reply");
      continue;
    }
    char data[IPC_DATA_MAX];
    memset(data, 0, len); // IPC stages the full attachment, including short reads.
    int count = read(fd, data, len);
    if(count < 0 || ipc_data(&m, data, len) < 0)
      fail("file read or attachment");
    m.args[3] = count;
    if(ipc_reply(&m) < 0)
      fail("read reply");
    offset += count;
    if(count == 0)
      break;
  }
  close(fd);
  exit(0);
}

int
main(void)
{
  int pair[2];
  if(svc_pair(pair) < 0)
    fail("create proxy pair");
  uint64 key = svc_key(pair[1]);
  if(key == (uint64)-1)
    fail("control key");
  int backend = fork();
  if(backend < 0)
    fail("fork");
  if(backend == 0){
    close(pair[0]);
    close(pair[1]);
    serve(key);
  }

  int direct = open(path, O_RDONLY);
  int alias = dup(pair[0]);
  int ok = direct >= 0 && alias >= 0 && svc_bind(pair[1], backend) == 0;
  // A direct user call must fail even with the right key and a forged origin.
  struct ipc_msg fake = { .token = IPC_TOKEN_KERNEL, .op = SVC_FILE_READ,
                          .args = {key << 32 | 1, 0, 1} };
  if(ok)
    ok = ipc_call(backend, &fake) == 0 && fake.op == IPC_OP_ERROR;

  char expected[127], actual[127];
  int total = 0, use_alias = 0;
  while(ok){
    int n = read(direct, expected, sizeof(expected));
    int got = read(use_alias ? alias : pair[0], actual, sizeof(actual));
    ok = n >= 0 && got == n && memcmp(actual, expected, n) == 0;
    if(!ok || n == 0)
      break;
    total += n;
    use_alias = !use_alias;
  }
  if(!ok)
    kill(backend);
  int status;
  if(wait(&status) != backend || status != 0 || !ok || total == 0)
    fail("proxy contents or service exit");
  close(direct);
  close(alias);
  close(pair[0]);
  close(pair[1]);
  printf("svcfiledemo: /README client=%d server=%d bytes=%d\n", getpid(), backend, total);
  printf("svcfiledemo: PASS\n");
  exit(0);
}
