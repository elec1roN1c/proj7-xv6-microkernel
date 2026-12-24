// SPDX-License-Identifier: BSD-2-Clause
// Real file allocations at the first xv6 and second ext2 indirect boundary.
#include "kernel/types.h"
#include "kernel/stat.h"
#include "kernel/fcntl.h"
#include "user/user.h"

static char buf[1024], expected[1024];
static int blocks[] = {0, 12, 268, 1};
static char *volume[] = {0, "/", "/mnt", "/fat"};

static void
check(int ok, char *why)
{
  if(!ok){
    printf("capacity FAIL %s\n", why);
    exit(1);
  }
}

static int
create(char *path)
{
  int fd = open(path, O_CREATE | O_RDWR);
  check(fd >= 0, path);
  return fd;
}

static void
pattern(int dev, int i)
{
  memset(expected, 17 * dev + i, sizeof(expected));
  memmove(expected, &i, sizeof(i));
}

static void
prepare(int dev)
{
  int unit = dev == 3 ? 512 : 1024;
  int fd = create("edge");
  for(int i = 0; i < blocks[dev]; i++){
    pattern(dev, i);
    check(write(fd, expected, unit) == unit, "seed");
  }
  check(!close(fd), "seed close");
  fd = create("hold");
  for(int i = 0; i < (dev == 2 ? 2 : 1); i++)
    check(write(fd, expected, unit) == unit, "hold");
  check(!close(fd), "hold close");
  if(dev != 3){
    fd = create("one");
    check(write(fd, expected, unit) == unit && !close(fd), "reserve one");
  }
  if(dev == 2)
    check(!mkdir("packed") && !close(create("source")), "hard link setup");
}

// The first block fits 41 entries after dot and dotdot. The next 11 fit 42 each.
static void
pack(int group)
{
  char path[] = "packed/h0000000000000";
  int end = sizeof(path)-2;
  for(int i = group*100; i < 503 && i < (group+1)*100; i++){
    path[end] = '0' + i%10;
    path[end-1] = '0' + i/10%10;
    path[end-2] = '0' + i/100;
    check(link("source", path) == 0, path);
  }
}

static void
fill(int index)
{
  char path[] = "load00";
  path[4] += index / 10;
  path[5] += index % 10;
  int fd = create(path), used = 0;
  memset(buf, index+1, sizeof(buf));
  while(used < 268 && write(fd, buf, sizeof(buf)) == sizeof(buf))
    used++;
  check(!close(fd), "fill close");
  if(!used)
    check(!unlink("one"), "release one");
  printf("capacity allocated %d\n", used);
}

static void
boundary(int dev, char *phase)
{
  int reject = !strcmp(phase, "reject");
  int resume = !strcmp(phase, "resume");
  struct stat st;
  if(dev == 2){
    if(reject)
      check(link("source", "packed/h9999999999999") == -1, "directory growth");
    check(!stat("packed", &st) && st.size == 12*1024 && !stat("source", &st) &&
          st.nlink == 504 && stat("packed/h9999999999999", &st) < 0, "link rollback");
  }
  if(dev == 3 && reject)
    check(open("extra", O_CREATE | O_RDWR) < 0 && mkdir("extra") < 0, "full FAT");
  int fd = create("edge"), alias = dup(fd);
  int unit = dev == 3 ? 512 : 1024;
  int size = blocks[dev] * unit;
  check(alias >= 0 && !fstat(fd, &st) && st.size == size + (!reject && !resume), "size");
  for(int i = 0; i < blocks[dev]; i++){
    pattern(dev, i);
    check(read(alias, buf, unit) == unit && !memcmp(buf, expected, unit), "old bytes");
  }
  if(reject)
    check(write(fd, "X", 1) == -1 && !fstat(alias, &st) && st.size == size, "shortage");
  else if(resume)
    check(!unlink("hold") && write(fd, "Y", 1) == 1, "resume");
  else
    check(read(fd, buf, 1) == 1 && buf[0] == 'Y', "new byte");
  check(!read(alias, buf, 1) && !close(fd) && !close(alias), "shared EOF");
}

int
main(int argc, char **argv)
{
  check(argc == 4, "usage");
  int dev = atoi(argv[1]);
  check(dev > 0 && dev <= 3 && !chdir(volume[dev]), "volume");
  char *phase = argv[2];
  if(!strcmp(phase, "prepare"))
    prepare(dev);
  else if(!strcmp(phase, "pack"))
    pack(atoi(argv[3]));
  else if(!strcmp(phase, "fill"))
    fill(atoi(argv[3]));
  else
    boundary(dev, phase);
  printf("capacity %d %s PASS\n", dev, phase);
  exit(0);
}
