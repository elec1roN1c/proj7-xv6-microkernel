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
  int gap = !strcmp(mode, "gap");
  if(!strcmp(mode, "attempt")){
    int rc = mount("fat32", "/fat", 3);
    if(rc == 0)
      check(!umount("/fat"), "release attempted probe");
    printf("orphan admission %d\n", rc);
    exit(0);
  }
  if(!strcmp(mode, "reject")){
    check(mount("fat32", "/fat", 3) < 0, "bad record accepted");
    printf("orphan reject PASS\n");
    exit(0);
  }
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
  } else if(!strcmp(mode, "nested")){
    check(!mkdir("/fat/dir"), "make directory");
    check(!close(create("/fat/dir/nest", 619, 'S')), "nested file");
    verify(open("/fat/dir/nest", O_RDONLY), 619, 'S', 'S');
  } else if(!strcmp(mode, "drop") || !strcmp(mode, "swap")){
    int fd = open("/fat/old", O_RDONLY);
    check(fd >= 0, "open old");
    getpid();
    check(!unlink("/fat/old"), "delete old");
    if(!strcmp(mode, "swap")){
      check(!close(create("/fat/new", 7, 'N')), "replace");
      printf("orphan parked\n");
      for(;;)
        pause(1);
    }
    check(!close(fd), "release old");
    getpid();
  } else if(!strcmp(mode, "check") || !strcmp(mode, "swapped")){
    if(!strcmp(mode, "swapped")){
      check(open("/fat/old", O_RDONLY) < 0, "old revived");
      verify(open("/fat/new", O_RDONLY), 7, 'N', 'N');
    }
    verify(open("/fat/two", O_RDONLY), 7, 'T', 'T');
  } else if(park || trace || gap){
    int writer = open("/fat/old", O_RDWR);
    int alias = dup(writer);
    int reader = open("/fat/old", O_RDONLY);
    check(writer >= 0 && alias >= 0 && reader >= 0 && read(writer, data, 513) == 513,
          "open and seek");
    if(gap){
      check(write(writer, data, 512) == 512, "advance to 1025");
      int fd = open("/fat/old", O_RDWR | O_TRUNC);
      check(fd >= 0 && !close(fd), "shorten through other handle");
      printf("orphan gap ready\n");
      check(read(0, data, 2) == 2 && data[0] == 'g', "resume");
    }
    if(trace || gap)
      getpid();
    check(!unlink("/fat/old"), "unlink");
    check(open("/fat/old", O_RDONLY) < 0, "old still visible");
    if(park){
      int two = open("/fat/two", O_RDWR);
      check(two >= 0 && !unlink("/fat/two"), "second unlink");
      check(!close(create("/fat/new", 713, 'N')), "reuse entry");
    }
    memset(data, 'Z', 1024);
    int n = gap ? 137 : 1024;
    check(write(alias, data, n) == n && !close(writer), "append after unlink");
    if(gap){
      check(read(reader, data, sizeof(data)) == 1025 + n, "hole length");
      for(int i = 0; i < 1025 + n; i++)
        check(data[i] == (i < 1025 ? 0 : 'Z'), "hole payload");
      check(!close(reader), "close reader");
    } else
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
  } else if(!strcmp(mode, "empty")){
    verify(open("/fat/old", O_RDONLY), 0, 0, 0);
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
