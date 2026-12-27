// SPDX-License-Identifier: BSD-2-Clause
// Real file allocations at the first xv6 and second ext2 indirect boundary.
#include "kernel/types.h"
#include "kernel/stat.h"
#include "kernel/fcntl.h"
#include "user/user.h"

static char buf[1024], expected[1024], page[4096];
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

// ext2 fits 41 long names after dot/dotdot, then 42 per block.
// xv6 fits 64 fixed records per block, FAT32 fits 16 per cluster.
static void
pack(int dev, int group)
{
  char path[] = "packed/h0000000000000";
  int end = dev == 3 ? 11 : sizeof(path)-2;
  int total = dev == 1 ? 766 : dev == 2 ? 503 : 14;
  path[end+1] = 0;
  for(int i = group*100; i < total && i < (group+1)*100; i++){
    path[end] = '0' + i%10;
    path[end-1] = '0' + i/10%10;
    path[end-2] = '0' + i/100;
    check(dev == 3 ? !close(create(path)) : link("source", path) == 0, path);
  }
}

static void
directory(int dev, char *phase, int kind)
{
  char *path = dev == 3 ? "packed/new" : "packed/h9999999999999";
  int reject = !strcmp(phase, "deny");
  struct stat st;
  if(strcmp(phase, "verify")){
    if(!strcmp(phase, "expand"))
      check(!unlink(dev == 1 && kind == 3 ? "edge" : "hold"), "room");
    int rc = kind == 1 ? link("source", path) : kind == 2 ?
             open(path, O_CREATE | O_RDWR) : mkdir(path);
    check(reject ? rc == -1 : rc >= 0, "growth result");
    if(!reject && kind == 2)
      check(!close(rc), "close new");
  }
  if(reject)
    check(stat(path, &st) < 0, "leaked name");
  else
    check(!stat(path, &st) && st.type == (kind == 3 ? T_DIR : T_FILE), "missing name");
  if(dev != 3){
    int linked = !reject && kind == 1;
    struct stat source, parent;
    check(!stat("source", &source) && source.nlink == (dev == 1 ? 767 : 504) + linked &&
          (!linked || source.ino == st.ino), "nlink");
    check(!stat("packed", &parent) && parent.size == 12*1024 +
          (reject ? 0 : dev == 1 ? 16 : 1024), "parent");
  }
  printf("directory %d %d %s PASS\n", dev, kind, phase);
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
  if(reject && dev == 1){
    check(write(fd, page, sizeof(page)) == -1 && !fstat(alias, &st) &&
          st.size == size && !read(alias, buf, 1), "shortage at page boundary");
    printf("capacity page refused without new bytes\n");
  }
  if(reject)
    check(write(fd, "X", 1) == -1 && !fstat(alias, &st) && st.size == size, "shortage");
  else if(resume)
    check(!unlink("hold") && write(fd, "Y", 1) == 1, "resume");
  else
    check(read(fd, buf, 1) == 1 && buf[0] == 'Y', "new byte");
  check(!read(alias, buf, 1) && !close(fd) && !close(alias), "shared EOF");
}

// Empty files consume real inode numbers but leave the data bitmap far
// from full. Work in short batches so each shell command has a deadline.
static void
fillids(int batch)
{
  if(!batch){
    int fd = create("pinned");
    check(write(fd, "intact", 6) == 6 && !close(fd), "pinned");
  }
  for(int i = batch * 64; i < (batch + 1) * 64; i++){
    char name[] = "i0000";
    int n = i;
    for(int j = 4; j; j--, n /= 10)
      name[j] += n % 10;
    int fd = open(name, O_CREATE | O_RDWR);
    if(fd < 0){
      printf("ids filled %d\n", i);
      break;
    }
    check(!close(fd), "fill close");
  }
}

static void
ids(char *phase)
{
  struct stat st, old;
  int reuse = !strcmp(phase, "reuseids");
  int cold = !strcmp(phase, "coldids");
  int fd = create("pinned");
  check(!fstat(fd, &st) && st.size == 6 && read(fd, buf, 7) == 6 &&
        !memcmp(buf, cold ? "refill" : "intact", 6) && !close(fd), "existing");
  check(open("noid", O_CREATE | O_RDWR) < 0 && mkdir("nodir") < 0 &&
        stat("noid", &old) < 0 && stat("nodir", &old) < 0, "unexpected free id");
  if(reuse){
    fd = open("pinned", O_CREATE | O_TRUNC | O_RDWR);
    check(fd >= 0 && !fstat(fd, &old) && old.ino == st.ino && !old.size &&
          write(fd, "refill", 6) == 6 && !close(fd), "truncate without new id");
    check(!stat("i0000", &old) && !unlink("i0000"), "release id");
    fd = create("moved");
    check(!fstat(fd, &st) && old.ino == st.ino && write(fd, "again", 5) == 5 &&
          !close(fd), "same id");
  }
  if(reuse || cold){
    fd = open("moved", O_RDONLY);
    check(stat("i0000", &old) < 0 && fd >= 0 && read(fd, buf, 6) == 5 &&
          !memcmp(buf, "again", 5) && !close(fd), "recycled bytes");
  }
}

int
main(int argc, char **argv)
{
  check(argc == 4, "usage");
  int dev = atoi(argv[1]);
  check(dev > 0 && dev <= 3 && !chdir(volume[dev]), "volume");
  char *phase = argv[2];
  if(!strcmp(phase, "fillids"))
    fillids(atoi(argv[3]));
  else if(!strcmp(phase, "rejectids") || !strcmp(phase, "reuseids") || !strcmp(phase, "coldids"))
    ids(phase);
  else if(!strcmp(phase, "prepare"))
    prepare(dev);
  else if(!strcmp(phase, "dirseed")){
    prepare(dev);
    if(dev != 2)
      check(!mkdir("packed"), "packed");
    if(dev == 1)
      check(!close(create("source")), "source");
  }
  else if(!strcmp(phase, "pack"))
    pack(dev, atoi(argv[3]));
  else if(!strcmp(phase, "room"))
    check(!unlink(dev == 1 ? "edge" : "hold"), "room");
  else if(!strcmp(phase, "deny") || !strcmp(phase, "expand") ||
          !strcmp(phase, "accept") || !strcmp(phase, "verify"))
    directory(dev, phase, atoi(argv[3]));
  else if(!strcmp(phase, "fill"))
    fill(atoi(argv[3]));
  else
    boundary(dev, phase);
  printf("capacity %d %s PASS\n", dev, phase);
  exit(0);
}
