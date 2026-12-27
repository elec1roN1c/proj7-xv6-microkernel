// SPDX-License-Identifier: BSD-2-Clause
// The thirteenth block needs its own data block and the first indirect block.
#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "user/user.h"

static uint block[1024];

static void
check(int ok)
{
  if(!ok){
    printf("redo FAIL\n");
    exit(1);
  }
}

int
main(int argc, char **argv)
{
  check(argc == 2);
  int extent = !strcmp(argv[1], "extent");
  int make = extent || !strcmp(argv[1], "grow");
  int blocks = make ? (extent ? 16 : 13) : atoi(argv[1]);
  int fd = open("edge", make ? O_CREATE | O_RDWR : O_RDONLY);
  check(fd >= 0 && (blocks == 12 || blocks == 13 || blocks == 16));
  for(int i = 0; i < blocks;){
    int n = extent && i == 12 ? 4 : 1;
    if(!make)
      check(read(fd, block, n*1024) == n*1024);
    for(int j = 0; j < n*256; j++){
      uint value = 0x12340000 + 256*i + j;
      if(make)
        block[j] = value;
      else
        check(block[j] == value);
    }
    if(make)
      check(write(fd, block, n*1024) == n*1024);
    i += n;
  }
  check(!read(fd, block, 1) && !close(fd));
  printf("redo %d blocks PASS\n", blocks);
  exit(0);
}
