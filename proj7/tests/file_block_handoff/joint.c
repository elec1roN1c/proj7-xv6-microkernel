#include "kernel/types.h"
#include "kernel/stat.h"
#include "kernel/fcntl.h"
#include "kernel/ipc.h"
#include "kernel/svc.h"
#include "user/user.h"

static void
check(int ok)
{
  if(!ok){
    printf("joint FAIL\n");
    exit(1);
  }
}

int
main(int argc, char **argv)
{
  check(argc == 3);
  char buf[9];
  if(strcmp(argv[1], "cold") == 0){
    int fd = open("/jtdata", O_RDONLY);
    check(fd >= 0 && read(fd, buf, sizeof(buf)) == 8);
    check(memcmp(buf, argv[2], 8) == 0 && read(fd, buf, 1) == 0);
    printf("joint cold %s EOF\n", argv[2]);
    exit(0);
  }

  int target = atoi(argv[2]);
  int fd = open("/jtdata", O_CREATE | O_RDWR);
  check(fd >= 0 && write(fd, "seedDATA", 8) == 8 && close(fd) == 0);
  fd = open("/jtdata", O_RDWR);
  int alias = dup(fd);
  struct stat st;
  check(alias >= 0 && fstat(fd, &st) == 0);
  int old = svc_lookup(SVC_BLOCK);
  int fs = svc_lookup(SVC_FS);
  check(old > 0 && fs > 0);
  if(target){
    int ack = strcmp(argv[1], "ack-before") == 0 ? 1 :
              strcmp(argv[1], "ack-after") == 0 ? 2 : 0;
    struct ipc_msg m = { .op = SVC_BLOCK_ARM, .args = { target, ack } };
    check(ipc_call(old, &m) == 0 && m.args[0] == 0);
  }
  int child = fork();
  check(child >= 0);
  if(child == 0){
    printf("joint app %d fs %d old %d ino %d target %d\n",
           getpid(), fs, old, st.ino, target);
    int rc = write(fd, "NEXT", 4);
    printf("joint write %d\n", rc);
    exit(rc != 4);
  }
  if(strcmp(argv[1], "cascade") == 0){
    int probe = svc_lookup(SVC_PROBE);
    for(int i = 0; i < 2; i++){
      char challenge[10] = {0};
      check(read(0, challenge, 9) == 9 && challenge[8] == '\n');
      int nonce = atoi(challenge);
      struct ipc_msg msg = { .op = SVC_PROBE_ECHO, .args = {nonce} };
      check(probe > 0 && nonce > 0 && ipc_call(probe, &msg) == 0 &&
            msg.op == SVC_PROBE_ECHO && msg.sender == probe &&
            msg.args[0] == nonce && msg.args[1] == getpid() &&
            msg.args[2] > 0 && msg.args[3] == 0xdecafbadULL + msg.args[2] - 1);
      printf("joint alive %d %d %d %lu\n", getpid(), probe, nonce, msg.args[2]);
    }
  }
  if(target){
    // The host releases this controller after copying the parked guest disk.
    char command[3];
    check(read(0, command, sizeof(command)) == 3 &&
          memcmp(command, "go\n", 3) == 0 && kill(old) == 0);
  }
  int status;
  check(wait(&status) == child && status == 0);
  check(read(alias, buf, sizeof(buf)) == 4 && memcmp(buf, "DATA", 4) == 0);
  check(read(alias, buf, 1) == 0);
  printf("joint alias DATA EOF block %d\n", svc_lookup(SVC_BLOCK));
  exit(0);
}
