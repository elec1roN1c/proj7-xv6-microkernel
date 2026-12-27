// SPDX-License-Identifier: BSD-2-Clause
// Four holes, each followed by a live entry. The last entry must win a reopen.
#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "kernel/stat.h"
#include "user/user.h"

static void
check(int ok, char *name)
{
  if(!ok){
    printf("policy FAIL %s\n", name);
    exit(1);
  }
}

static void
put(char *name)
{
  int fd = open(name, O_CREATE | O_RDWR);
  check(fd >= 0 && write(fd, name, 1) == 1 && !close(fd), name);
}

static int
verify(char *name, char value, int flags)
{
  struct stat st;
  int fd = open(name, flags);
  char buf[2];
  check(fd >= 0 && !fstat(fd, &st), name);
  if(value)
    check(st.type == T_FILE && read(fd, buf, 2) == 1 && buf[0] == value, name);
  else
    check(st.type == T_DIR, name);
  check(!close(fd), name);
  return st.ino;
}

int
main(int argc, char **argv)
{
  check(argc == 3, "args");
  char *names[] = {"a", "b", "c", "d", "e", "f", "g", "keep"};
  int dev = atoi(argv[1]);
  int seed = !strcmp(argv[2], "seed"), live = !strcmp(argv[2], "live");
  check(!chdir(dev == 1 ? "/" : dev == 2 ? "/mnt" : "/fat"), "mount");
  if(seed)
    check(!mkdir("box"), "mkdir");
  check(!chdir("box"), "box");
  if(seed){
    for(int i = 0; i < 8; i++)
      put(names[i]);
    for(int i = 0; i < 8; i += 2)
      check(!unlink(names[i]), names[i]);
  }
  int keep = verify("keep", 'k', live ? O_CREATE | O_RDWR : O_RDONLY);
  if(live){
    check(!chdir("."), "reset observer");
    put("pick");
    check(!mkdir("nest"), "nest");
    if(dev != 3)
      check(!link("b", "twin"), "link");
  }
  int b = verify("b", 'b', O_RDONLY);
  verify("d", 'd', O_RDONLY);
  verify("f", 'f', O_RDONLY);
  for(int i = 0; i < 8; i += 2)
    check(open(names[i], O_RDONLY) < 0, names[i]);
  int pick = seed ? 0 : verify("pick", 'p', O_RDONLY);
  int nest = seed ? 0 : verify("nest", 0, O_RDONLY);
  if(!seed && dev != 3)
    check(verify("twin", 'b', O_RDONLY) == b, "twin");
  printf("policy %s %d %d %d %d %d %d %d PASS\n", argv[2], dev, getpid(),
         verify(".", 0, O_RDONLY), keep, b, pick, nest);
  exit(0);
}
