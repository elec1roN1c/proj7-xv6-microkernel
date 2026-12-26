// SPDX-License-Identifier: BSD-2-Clause
// Keep two names and two live descriptions with different lifetimes.
#include "kernel/types.h"
#include "kernel/stat.h"
#include "kernel/fcntl.h"
#include "user/user.h"

static char data[2048];

static void
check(int ok, char *what)
{
  if(!ok){
    printf("orphan FAIL %s\n", what);
    exit(1);
  }
}

static int
create(char *name, int n, char c)
{
  int fd = open(name, O_CREATE | O_RDWR);
  memset(data, c, n);
  check(fd >= 0 && write(fd, data, n) == n, "create");
  return fd;
}

static void
verify(int fd, int n, char first, char extra)
{
  check(fd >= 0 && read(fd, data, sizeof(data)) == n, "length");
  for(int i = 0; i < n; i++)
    check(data[i] == (i < 513 ? first : extra), "payload");
  check(read(fd, data, 1) == 0 && !close(fd), "EOF");
}

int
main(int argc, char **argv)
{
  check(argc == 2, "mode");
  char *mode = argv[1];
  int seed = !strcmp(mode, "seed"), park = !strcmp(mode, "park");
  int trace = !strcmp(mode, "trace"), replay = !strcmp(mode, "replay");
  if(seed)
    check(!mkdir("/fat"), "directory");
  if(replay)
    getpid(); // Enables the disk-write stop hook only in the trace kernel.
  check(!mount("fat32", "/fat", 3), "mount");
  if(replay)
    getpid();
  if(seed){
    check(!close(create("/fat/old", 513, 'A')), "old");
    check(!close(create("/fat/keep", 545, 'K')), "keep");
    check(!close(create("/fat/two", 7, 'T')), "two");
  } else if(park || trace){
    int writer = open("/fat/old", O_RDWR);
    int alias = dup(writer);
    int reader = open("/fat/old", O_RDONLY);
    check(writer >= 0 && alias >= 0 && reader >= 0 && read(writer, data, 513) == 513,
          "open and seek");
    if(trace)
      getpid();
    check(!unlink("/fat/old"), "unlink");
    check(open("/fat/old", O_RDONLY) < 0, "old still visible");
    if(park){
      int two = open("/fat/two", O_RDWR);
      check(two >= 0 && !unlink("/fat/two"), "second unlink");
      check(!close(create("/fat/new", 713, 'N')), "reuse entry");
    }
    memset(data, 'Z', 1024);
    check(write(alias, data, 1024) == 1024 && !close(writer), "append after unlink");
    verify(reader, 1537, 'A', 'Z');
    check(umount("/fat") < 0, "open descriptions must pin the mount");
    printf("orphan extended\n");
    if(park){
      verify(open("/fat/new", O_RDONLY), 713, 'N', 'N');
      printf("orphan parked\n");
      for(;;)
        pause(1);
    }
    check(!close(alias), "last close");
    getpid();
  } else if(!strcmp(mode, "reuse")){
    check(open("/fat/old", O_RDONLY) < 0 && open("/fat/two", O_RDONLY) < 0, "removed names");
    verify(open("/fat/new", O_RDONLY), 713, 'N', 'N');
  } else if(!strcmp(mode, "kept")){
    verify(open("/fat/old", O_RDONLY), 513, 'A', 'A');
  } else {
    check(replay || !strcmp(mode, "gone"), "mode");
    check(open("/fat/old", O_RDONLY) < 0, "removed file returned");
  }
  verify(open("/fat/keep", O_RDONLY), 545, 'K', 'K');
  check(!umount("/fat"), "release");
  printf("orphan %s PASS\n", mode);
  exit(0);
}
