#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "user/user.h"

static void
check(int ok, char *step)
{
  if(!ok){
    printf("queue FAIL %s\n", step);
    exit(1);
  }
}

int
main(int argc, char **argv)
{
  char buf[16];
  check(argc == 2, "arguments");
  if(strcmp(argv[1], "seed") == 0){
    int fd = open("queued", O_CREATE | O_WRONLY);
    check(fd >= 0 && write(fd, "abcdefghijkl", 12) == 12 && close(fd) == 0, "seed");
  } else if(strcmp(argv[1], "run") == 0 || strcmp(argv[1], "mixed") == 0){
    int fd = open("queued", O_RDWR);
    int alias = dup(fd);
    check(fd >= 0 && alias >= 0, "open");
    for(int i = 0; i < 3; i++){
      int child = fork();
      check(child >= 0, "fork");
      if(child == 0)
        exit(write(fd, "NEXT", 4) == 4 ? 0 : 1);
    }
    int reader = -1;
    if(strcmp(argv[1], "mixed") == 0){
      reader = fork();
      check(reader >= 0, "reader fork");
      if(reader == 0){
        char *args[] = {"echo", 0};
        exec("/echo", args);
        exit(1);
      }
    }
    int cancelled = 0;
    for(int i = 0; i < 3 + (reader > 0); i++){
      int status;
      int pid = wait(&status);
      check(pid > 0 && (status == 0 || status == -1), "child result");
      if(pid == reader){
        check(status == 0, "exec");
        printf("queue exec %d done\n", pid);
        continue;
      }
      printf("queue child %d status %d\n", pid, status);
      if(status == -1)
        cancelled++;
    }
    check(cancelled == 1, "one cancellation");
    check(read(alias, buf, sizeof(buf)) == 4 && memcmp(buf, "ijkl", 4) == 0 &&
          read(fd, buf, 1) == 0, "shared offset");
    check(close(fd) == 0 && close(alias) == 0, "close");
  } else {
    check(strcmp(argv[1], "cold") == 0, "phase");
    int fd = open("queued", O_RDONLY);
    check(fd >= 0 && read(fd, buf, sizeof(buf)) == 12 &&
          memcmp(buf, "NEXTNEXTijkl", 12) == 0 && read(fd, buf, 1) == 0, "disk");
    check(close(fd) == 0, "close after reboot");
  }
  printf("queue PASS %s\n", argv[1]);
  exit(0);
}
