// SPDX-License-Identifier: BSD-2-Clause
// Exercise the public write/dup/read API. No privileged testing syscall.
#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "kernel/stat.h"
#include "kernel/svc.h"
#include "user/user.h"

#define LARGE (269 * 1024 + 37)
#define SMALL (13 * 1024 + 37)
static char data[LARGE], scratch[2700];
static char *paths[] = {0, "/flow", "/mnt/flow", "/fat/flow"};

static void
check(int ok, char *step)
{
  if(!ok){
    printf("stream FAIL %s\n", step);
    exit(1);
  }
}

static void
fill(int n, int key)
{
  for(int i = 0; i < n; i++)
    data[i] = (17 * i + key) % 251 + 1;
}

static void
verify(char *path, int n)
{
  int fd = open(path, O_RDONLY);
  struct stat st;
  check(fd >= 0 && fstat(fd, &st) == 0 && st.size == n, "size");
  for(int i = 0; i < n;){
    int bytes = n - i < 733 ? n - i : 733;
    check(read(fd, scratch, bytes) == bytes && !memcmp(scratch, data + i, bytes), "contents");
    i += bytes;
  }
  check(read(fd, scratch, 1) == 0 && !close(fd), "EOF");
}

static void
normal(int dev, int n, int cold, int traced)
{
  int start = dev == 3 ? 509 : 1019;
  char *path = paths[dev];
  fill(n, dev);
  if(!cold){
    int fd = open(path, O_CREATE | O_RDWR | O_TRUNC);
    int alias = dup(fd);
    check(fd >= 0 && alias >= 0, "create");
    printf("stream seed %d %d %d %d\n", dev, n, getpid(), svc_lookup(SVC_FS));
    check(write(fd, data, n) == n, "bulk");
    check(write(alias, "XY", 2) == 2, "append");
    check(!close(alias) && !close(fd), "close");
    fd = open(path, O_RDWR);
    alias = dup(fd);
    if(traced && dev == 1)
      check(write(fd, "BAD", 3) == -1, "wrong mapped target");
    check(alias >= 0 && read(alias, scratch, start) == start, "seek");
    memset(scratch, 'P', 2060);
    check(write(fd, scratch, 2060) == 2060, "patch");
    check(read(alias, scratch, 1) == 1 && scratch[0] == data[start + 2060], "shared offset");
    check(!close(fd) && !close(alias), "close patch");
    printf("stream patched %d\n", dev);
  }
  memset(data + start, 'P', 2060);
  memmove(data + n, "XY", 2);
  verify(path, n + 2);
}

static void
fault(int dev, int tail, int cold)
{
  int unit = dev == 3 ? 512 : tail >= 53 ? 12 * 1024 : 1024;
  int n = unit + tail;
  char path[28];
  strcpy(path, paths[dev]);
  int len = strlen(path);
  path[len] = '0' + tail / 10;
  path[len + 1] = '0' + tail % 10;
  path[len + 2] = 0;
  fill(n, tail);
  if(!cold){
    int fd = open(path, O_CREATE | O_RDWR);
    int alias = dup(fd), old = svc_lookup(SVC_FS);
    check(fd >= 0 && alias >= 0 && old > 0, "fault open");
    printf("stream begin %d %d %d %d\n", dev, tail, getpid(), old);
    int rc = write(fd, data, n);
    printf("stream result %d\n", rc);
    int partial = tail == 23 || tail == 43 || tail == 53;
    check(rc == (partial ? unit : n), "written prefix");
    if(partial)
      check(write(alias, data + unit, tail) == tail, "resume");
    check(read(alias, scratch, 1) == 0 && !close(fd) && !close(alias), "fault offset");
    verify(path, n);
    int now = svc_lookup(SVC_FS);
    check(now > 0 && (now != old) == (tail < 40), "replacement");
    printf("stream end %d\n", now);
  } else
    verify(path, n);
}

int
main(int argc, char **argv)
{
  check(argc == 2, "arguments");
  int cold = !strcmp(argv[1], "cold");
  if(!strcmp(argv[1], "large") || !strcmp(argv[1], "largecold"))
    normal(2, LARGE - 2, !strcmp(argv[1], "largecold"), 0);
  else
    for(int dev = 1; dev <= 3; dev++){
      normal(dev, SMALL, cold, !strcmp(argv[1], "fault"));
      if(cold || !strcmp(argv[1], "fault")){
        fault(dev, 23, cold); // service exits before admission
        fault(dev, 31, cold); // service exits after commit
        fault(dev, 43, cold); // reject upper bits in the proposal
        fault(dev, 47, cold); // exact free-space collision
        if(dev != 3){
          fault(dev, 53, cold); // one number for data and indirect block
          fault(dev, 59, cold); // index already owned by this file
        }
      }
    }
  printf("stream PASS %s\n", argv[1]);
  exit(0);
}
