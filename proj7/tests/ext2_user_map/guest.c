// SPDX-License-Identifier: BSD-2-Clause
#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "kernel/stat.h"
#include "kernel/svc.h"
#include "user/user.h"

static char buf[4096];

static void
check(int ok, const char *what)
{
  if(!ok){
    printf("mapread FAIL %s\n", what);
    exit(1);
  }
}

static void
bytes(int fd, char *want, int n)
{
  check(read(fd, buf, n) == n && memcmp(buf, want, n) == 0, want);
}

static void
zeros(int fd, int count)
{
  while(count){
    int n = count > sizeof(buf) ? sizeof(buf) : count;
    memset(buf, 'X', n);
    check(read(fd, buf, n) == n, "gap length");
    for(int i = 0; i < n; i++)
      check(buf[i] == 0, "gap data");
    count -= n;
  }
}

int
main(int argc, char **argv)
{
  int fd = open("/mnt/bmap.bin", O_RDONLY);
  struct stat st;
  check(fd >= 0 && fstat(fd, &st) == 0 && st.dev == 2 &&
        st.type == T_FILE && st.size == 274438, "open");
  int alias = dup(fd);
  check(alias >= 0, "dup");
  int old = svc_lookup(SVC_FS);
  printf("mapread app %d inode %d fs %d\n", getpid(), st.ino, old);
  bytes(fd, "HEAD", 4);
  zeros(alias, 1021 - 4);
  bytes(fd, "abcdefgh", 8);
  zeros(alias, 12285 - 1029);
  bytes(fd, "DIRind01", 8);
  int current = svc_lookup(SVC_FS);
  check(current > 0 && (current != old) == (argc == 2), "replacement");
  bytes(alias, "next", 4);
  printf("mapread DIRind01 alias 12293 next fs %d\n", current);
  zeros(fd, 274429 - 12297);
  bytes(alias, "LASTmore", 8);
  check(read(fd, buf, 8) == 1 && buf[0] == '!', "short read");
  check(read(alias, buf, 1) == 0 && read(fd, buf, 1) == 0, "EOF");
  check(close(fd) == 0 && close(alias) == 0, "close");
  printf("mapread PASS\n");
  exit(0);
}
