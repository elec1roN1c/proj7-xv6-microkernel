// SPDX-License-Identifier: BSD-2-Clause
// Compiled once with the BUAA user library. Size is in 1 KiB read calls.
#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "user/user.h"

static char buf[1024];

static void
check(int ok)
{
  if(!ok){
    printf("window FAIL\n");
    exit(1);
  }
}

static void
scan(int n, int verify)
{
  int fd = open("working", O_RDONLY);
  check(fd >= 0);
  for(int i = 1; i <= n; i++){
    check(read(fd, buf, sizeof(buf)) == sizeof(buf));
    check(buf[0] == i && buf[sizeof(buf)-1] == i);
    if(verify)
      for(int j = 0; j < sizeof(buf); j++)
        check(buf[j] == i);
  }
  check(!close(fd));
}

int
main(int argc, char **argv)
{
  if(argc == 2 && !strcmp(argv[1], "seed")){
    int fd = open("working", O_CREATE | O_TRUNC | O_WRONLY);
    check(fd >= 0);
    for(int i = 1; i <= 32; i++){
      memset(buf, i, sizeof(buf));
      check(write(fd, buf, sizeof(buf)) == sizeof(buf));
    }
    check(!close(fd));
    printf("seeded\n");
    exit(0);
  }
  check(argc == 4 && !strcmp(argv[1], "window") && !strcmp(argv[3], "1"));
  int n = atoi(argv[2]);
  check(n >= 1 && n <= 32);
  scan(n, 1);
  printf("READY\n");
  char c;
  check(read(0, &c, 1) == 1 && c == '\n');
  for(int r = 0; r < 32; r++)
    scan(n, 0);
  check(write(1, "!", 1) == 1);
  check(read(0, &c, 1) == 1 && c == '\n');
  scan(n, 1);
  printf("window %d reads %d\nverified\n", n, n*32);
  exit(0);
}
