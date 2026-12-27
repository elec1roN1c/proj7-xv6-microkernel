// SPDX-License-Identifier: BSD-2-Clause
// Leave the only live child past the first directory block on every backend.
#include "kernel/types.h"
#include "kernel/stat.h"
#include "kernel/fcntl.h"
#include "kernel/svc.h"
#include "user/user.h"

static void
check(int ok, char *why)
{
  if(!ok){
    printf("namespace FAIL %s\n", why);
    exit(1);
  }
}

static void
retained(char *path)
{
  int fd = open(path, O_RDONLY);
  check(fd >= 0 && close(fd) == 0, "removed on error");
}

static void
expect(int fd, char *contents)
{
  char buf[8];
  check(fd >= 0 && read(fd, buf, sizeof(buf)) == 6 && !memcmp(buf, contents, 6) &&
        read(fd, buf, 1) == 0 && !close(fd), contents);
}

// The directory slot can be reused before the old file's last close.
static void
reuse(int dev, int cold)
{
  char *paths[] = {0, "/again", "/mnt/again", "/fat/again"};
  char *path = paths[dev];
  if(!cold){
    int old = open(path, O_CREATE | O_RDWR);
    check(old >= 0 && write(old, "v1", 2) == 2, "old");
    int pinned = open(path, O_RDONLY);
    check(pinned >= 0 && !unlink(path), "unlinked");
    int newer = open(path, O_CREATE | O_RDWR);
    check(newer >= 0 && write(newer, "second", 6) == 6 && !close(newer), "new");
    check(write(old, "-old", 4) == 4, "append through old descriptor");
    expect(open(path, O_RDONLY), "second");
    expect(pinned, "v1-old");
    check(!close(old), "last close");
  }
  expect(open(path, O_RDONLY), "second");
}

static void
longname(int cold)
{
  char *name = "/fat/longfilename.txt", *alias = "/fat/longfi~1.txt";
  if(!cold){
    retained(name);
    check(!unlink(alias) && open(name, O_RDONLY) < 0, "delete alias");
    int fd = open(alias, O_CREATE | O_RDWR);
    check(fd >= 0 && write(fd, "second", 6) == 6 && !close(fd), "reuse alias");
  }
  expect(open(alias, O_RDONLY), "second");
  check(open(name, O_RDONLY) < 0, "old long name revived");
  int fd = open("/fat/ShortLong.txt", O_RDONLY);
  char text[14];
  check(fd >= 0 && read(fd, text, sizeof(text)) == 13 &&
        !memcmp(text, "fat32-lfn-ok\n", 13) && !close(fd), "neighbor long name");
}

// A child removes and recreates the pathname while both processes hold
// the old cwd. New names must not disappear into the detached directory.
static void
detached(int dev, char *dir)
{
  char *src = dev == 1 ? "/again" : dev == 2 ? "/mnt/again" : "/fat/again";
  struct stat before, after;
  check(!stat(src, &before) && !mkdir(dir) && !chdir(dir), "cwd");
  int pid = fork(), status;
  check(pid >= 0, "fork");
  if(!pid)
    exit(unlink(dir) || mkdir(dir));
  check(wait(&status) == pid && status == 0, "replace cwd");
  int fd = open("lost", O_CREATE | O_RDWR);
  if(fd >= 0)
    close(fd);
  int sub = mkdir("sub");
  int alias = link(src, "alias");
  check(!chdir("/") && !stat(src, &after), "leave cwd");
  printf("detached %d %d %d %d %d %d\n", dev, fd, sub, alias, before.nlink, after.nlink);
  check(fd < 0 && sub < 0 && alias < 0 && after.nlink == before.nlink &&
        after.ino == before.ino && !unlink(dir), "detached mutation");
}

static int
identity(char *name, int flags)
{
  int fd = open(name, flags);
  struct stat st;
  check(fd >= 0 && fstat(fd, &st) == 0 && !close(fd), name);
  return st.ino;
}

static void
claim(int dev)
{
  check(!chdir(dev == 1 ? "/" : dev == 2 ? "/mnt" : "/fat"), "chdir");
  int create = O_CREATE | O_RDWR;
  check(!mkdir("chosen"), "node choice");
  int dir = identity("chosen", O_RDONLY);
  int file = identity("chosen/a", create);
  check(open("chosen/b", create) < 0, "occupied");
  check(open("chosen/c", create) < 0, "no candidate");
  check(identity("chosen/a", create) == file, "tagged reopen");
  check(open("chosen/d", create) < 0, "high bits");
  check(open("chosen/b", O_RDONLY) < 0 && open("chosen/c", O_RDONLY) < 0 &&
        open("chosen/d", O_RDONLY) < 0, "unexpected names");
  int fd = open("chosen/a", O_RDWR);
  check(fd >= 0 && write(fd, "intact", 6) == 6 && !close(fd), "seed");
  for(int i = 0; i < 3; i++){
    check(open("chosen/a", create | O_TRUNC) < 0, "invalid truncate");
    expect(open("chosen/a", O_RDONLY), "intact");
  }
  check(open("chosen/e", create | O_TRUNC) < 0 && open("chosen/e", O_RDONLY) < 0,
        "false reopen");
  expect(open("chosen/a", O_RDONLY), "intact");
  check(identity("chosen/a", create | O_TRUNC) == file, "tagged truncate");
  struct stat st;
  check(!stat("chosen/a", &st) && !st.size && st.ino == file, "truncate result");
  for(int i = 0; i < 4; i++)
    check(open("chosen/f", create) < 0 && open("chosen/f", O_RDONLY) < 0, "invalid slot");
  check(mkdir("chosen/g") < 0 && open("chosen/g", O_RDONLY) < 0, "invalid mkdir slot");
  if(dev != 3)
    check(link("chosen/a", "chosen/h") < 0 && open("chosen/h", O_RDONLY) < 0 &&
          !stat("chosen/a", &st) && st.nlink == 1, "invalid link slot");
  check(identity("chosen/a", O_RDONLY) == file, "slot changed victim");
  printf("choice app %d %d %d %d PASS\n", dev, getpid(), dir, file);
}

int
main(int argc, char **argv)
{
  char path[32], buf[5];
  char *dirs[] = {0, "/gone", "/mnt/gone", "/fat/gone"};
  check(argc == 3, "usage");
  int dev = atoi(argv[1]);
  check(dev > 0 && dev <= 3, "device");
  char *dir = dirs[dev];
  if(!strcmp(argv[2], "choice")){
    claim(dev);
    exit(0);
  }
  if(!strcmp(argv[2], "cold")){
    reuse(dev, 1);
    if(dev == 3)
      longname(1);
    check(open(dir, O_RDONLY) == -1, "reappeared");
    retained(dev == 1 ? "/" : dev == 2 ? "/mnt" : "/fat");
    printf("namespace %d cold PASS\n", dev);
    exit(0);
  }
  int fault = !strcmp(argv[2], "fault");
  check(mkdir(dir) == 0, "mkdir");
  strcpy(path, dir);
  char *tail = path + strlen(path);
  for(int round = 0; round < 2; round++){
    for(int i = 0; i < 68; i++){
      strcpy(tail, "/n0000000");
      tail[7] += i / 10;
      tail[8] += i % 10;
      if(!round){
        int fd = open(path, O_CREATE | O_RDWR);
        check(fd >= 0 && close(fd) == 0, "fill");
      } else
        check(unlink(path) == 0, "clear");
    }
    if(!round){
      strcpy(tail, "/keep");
      int fd = open(path, O_CREATE | O_RDWR);
      check(fd >= 0 && write(fd, "kept", 4) == 4 && close(fd) == 0, "seed");
    }
  }
  strcpy(tail, "/keep");
  check(unlink(dir) == -1, "removed non-empty directory");
  int fd = open(path, O_RDONLY);
  check(fd >= 0, "pin");
  if(fault){
    for(int i = 0; i < 2; i++){
      check(unlink(path) == -1, "slot accepted");
      retained(path);
    }
  }
  int old = svc_lookup(SVC_FS);
  check(unlink(path) == 0 && open(path, O_RDONLY) < 0, "unlink");
  check((svc_lookup(SVC_FS) != old) == fault, "slot exit");
  check(read(fd, buf, 5) == 4 && !memcmp(buf, "kept", 4) &&
        read(fd, buf, 1) == 0 && close(fd) == 0, "held descriptor");
  old = svc_lookup(SVC_FS);
  if(fault){
    for(int i = 0; i < 2 + (dev == 3); i++){
      check(unlink(dir) == -1, "emptiness or device error");
      retained(dir);
    }
  }
  check(unlink(dir) == 0 && open(dir, O_RDONLY) < 0, "remove empty");
  check((svc_lookup(SVC_FS) != old) == fault, "empty exit");
  if(dev != 1)
    check(unlink(dev == 2 ? "/mnt" : "/fat") == -1, "mountpoint");
  reuse(dev, 0);
  if(dev == 3)
    longname(0);
  if(!fault)
    detached(dev, dir);
  printf("namespace %d %s PASS\n", dev, argv[2]);
  exit(0);
}
