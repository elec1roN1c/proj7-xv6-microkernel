// SPDX-License-Identifier: BSD-2-Clause
// The thirteenth block needs its own data block and the first indirect block.
#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "user/user.h"

static uint block[256];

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
  int make = !strcmp(argv[1], "grow");
  int blocks = make ? 13 : atoi(argv[1]);
  int fd = open("edge", make ? O_CREATE | O_RDWR : O_RDONLY);
  check(fd >= 0 && (blocks == 12 || blocks == 13));
  for(int i = 0; i < blocks; i++){
    if(!make)
      check(read(fd, block, sizeof(block)) == sizeof(block));
    for(int j = 0; j < 256; j++){
      uint value = 0x12340000 + 256*i + j;
      if(make)
        block[j] = value;
      else
        check(block[j] == value);
    }
    if(make)
      check(write(fd, block, sizeof(block)) == sizeof(block));
  }
  check(!read(fd, block, 1) && !close(fd));
  printf("redo %d blocks PASS\n", blocks);
  exit(0);
}
