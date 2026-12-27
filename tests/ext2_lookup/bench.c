// Warm path lookup and descriptor lifecycle only. Verify contents outside timing.
#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "user/user.h"

static void
check(int ok)
{
  if(!ok){
    printf("bench FAIL\n");
    exit(1);
  }
}

static void
verify(char *path, char expect)
{
  char c;
  int fd = open(path, O_RDONLY);
  check(fd >= 0 && read(fd, &c, 1) == 1 && c == expect && close(fd) == 0);
}

int
main(int argc, char **argv)
{
  char c;
  check(argc == 4);
  int count = atoi(argv[3]);
  check(count > 0);
  verify(argv[1], argv[2][0]);
  printf("READY\n");
  check(read(0, &c, 1) == 1 && c == '\n');
  for(int i = 0; i < count; i++){
    int fd = open(argv[1], O_RDONLY);
    check(fd >= 0 && close(fd) == 0);
  }
  check(write(1, "!", 1) == 1 && read(0, &c, 1) == 1 && c == '\n');
  verify(argv[1], argv[2][0]);
  printf("verified\n");
  exit(0);
}
