// SPDX-License-Identifier: BSD-2-Clause
// getpid toggles the same test-only physical-write hook as the cut matrix.
#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "user/user.h"

static char data[4096];

static void
check(int ok)
{
  if(!ok){
    printf("cost FAIL\n");
    exit(1);
  }
}

int
main(int argc, char **argv)
{
  check(argc == 2);
  int seed = !strcmp(argv[1], "seed");
  check(seed || !strcmp(argv[1], "cost"));
  if(seed)
    check(!mkdir("/fat"));
  check(!mount("fat32", "/fat", 3));
  int sizes[] = {1, 2, 8};
  char path[] = "/fat/c1";
  for(int i = 0; i < 3; i++){
    int n = sizes[i];
    path[6] = '0' + n;
    int fd = open(path, seed ? O_CREATE | O_RDWR : O_RDONLY);
    check(fd >= 0);
    if(seed){
      memset(data, n, n*512);
      check(write(fd, data, n*512) == n*512 && !close(fd));
    } else {
      printf("cost unlink %d\n", n);
      getpid();
      check(!unlink(path));
      printf("cost close %d\n", n);
      check(!close(fd));
      getpid();
      check(open(path, O_RDONLY) < 0);
    }
  }
  check(!umount("/fat"));
  printf("orphan %s PASS\n", argv[1]);
  exit(0);
}
