// SPDX-License-Identifier: BSD-2-Clause
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/fcntl.h"
#include "kernel/svc.h"
#include "user/user.h"

static int dev;
static uchar expected[2048], got[2048], orphan[2048];

static void
check(int ok, char *step)
{
  if(!ok){
    printf("readcache FAIL %d %s\n", dev, step);
    exit(1);
  }
}

static int
reader(char *path)
{
  int fd = open(path, O_RDONLY);
  check(fd >= 0, "open");
  return fd;
}

static void
pattern(int salt)
{
  for(int i = 0; i < sizeof(expected); i++)
    expected[i] = (dev*53 + salt*7 + i*37 + (i / 512)*23) % 251;
}

static void
seed(char *path, int salt)
{
  pattern(salt);
  int fd = open(path, O_CREATE|O_TRUNC|O_WRONLY);
  check(fd >= 0 && write(fd, expected, sizeof(expected)) == sizeof(expected) && !close(fd), "seed");
}

// Mark only data reads. No open, lookup or console output inside a sample.
static void
sample(int fd, int chunk, uchar *want, char *step)
{
  check(fd >= 0, "fd");
  int other = dup(fd);
  check(other >= 0, "dup");
  uptime();
  int off = 0;
  while(off < sizeof(got)){
    int n = chunk;
    if(n > sizeof(got) - off)
      n = sizeof(got) - off;
    check(read(off ? other : fd, got + off, n) == n, step);
    off += n;
  }
  check(!read(fd, got, 1), "eof");
  uptime();
  if(!strcmp(step, "overwrite") && memcmp(got, want, sizeof(got))){
    pattern(1);
    if(!memcmp(got, expected, sizeof(got)))
      printf("readcache stale %d bytes %d\n", dev, (int)sizeof(got));
    check(0, step);
  }
  check(!memcmp(got, want, sizeof(got)), step);
  check(!close(fd) && !close(other), "close");
}

static void
replace(void)
{
  int old = svc_lookup(SVC_FS);
  check(old > 0 && !kill(old), "kill");
  for(int i = 0; i < 200; i++){
    int next = svc_lookup(SVC_FS);
    if(next > 0 && next != old){
      printf("readcache replace %d %d %d\n", dev, old, next);
      return;
    }
    pause(1);
  }
  check(0, "replace");
}

static void
exercise(char *path)
{
  seed(path, 1);
  sample(reader(path), 512, expected, "fill");
  sample(reader(path), 1024, expected, "warm");
  sample(reader(path), 700, expected, "split");

  int held = reader(path);
  int fd = open(path, O_WRONLY);
  memmove(expected, "NEW!", 4);
  check(fd >= 0 && write(fd, expected, 4) == 4 && !close(fd), "patch");
  sample(held, 1024, expected, "overwrite");
  sample(reader(path), 1024, expected, "warm overwrite");
  held = reader(path);
  replace();
  sample(held, 1024, expected, "replacement");

  // Truncate without O_CREATE, then use a descriptor opened before the cut.
  held = reader(path);
  fd = open(path, O_WRONLY|O_TRUNC);
  check(fd >= 0 && !read(held, got, 1), "truncate");
  pattern(2);
  check(write(fd, expected, sizeof(expected)) == sizeof(expected) && !close(fd), "regrow");
  sample(held, 1024, expected, "regrown");

  held = reader(path);
  memmove(orphan, expected, sizeof(orphan));
  check(!unlink(path), "unlink");
  seed(path, 3);
  sample(reader(path), 1024, expected, "new name");
  sample(held, 1024, orphan, "old handle");
  sample(reader(path), 1024, expected, "after reclaim");
}

int
main(int argc, char **argv)
{
  char *paths[] = {0, "/cache", "/mnt/cache", "/fat/cache"};
  int cold = argc == 2 && !strcmp(argv[1], "cold");
  int only = !cold && argc == 2 ? atoi(argv[1]) : 0;
  if(!cold)
    check(!mkdir("/mnt") && !mkdir("/fat"), "mkdir");
  check(!mount("ext2", "/mnt", EXT2DEV) && !mount("fat32", "/fat", FAT32DEV), "mount");
  for(dev = ROOTDEV; dev <= FAT32DEV; dev++){
    if(only && only != dev)
      continue;
    if(cold){
      pattern(3);
      sample(reader(paths[dev]), 1024, expected, "cold");
    } else {
      exercise(paths[dev]);
    }
    printf("readcache %s %d OK\n", cold ? "cold" : "live", dev);
  }
  check(!umount("/fat") && !umount("/mnt"), "umount");
  printf("readcache PASS\n");
  exit(0);
}
