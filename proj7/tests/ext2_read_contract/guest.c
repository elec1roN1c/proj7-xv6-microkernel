// SPDX-License-Identifier: BSD-2-Clause
// Each case reopens the file. Only dup shares the offset under test.
#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "kernel/svc.h"
#include "user/user.h"

static char buf[1024];

static void
check(int ok, int trial)
{
  if(!ok){
    printf("aread FAIL case %d\n", trial);
    exit(1);
  }
}

int
main(void)
{
  for(int trial = 1; trial <= 11; trial++){
    int fd = open("/mnt/aread.bin", O_RDONLY);
    int alias = dup(fd);
    check(fd >= 0 && alias >= 0, trial);
    int old = svc_lookup(SVC_FS);
    int cross = trial == 9 || trial == 10;
    if(cross){
      for(int left = 12285; left; ){
        int n = left < sizeof(buf) ? left : sizeof(buf);
        check(read(fd, buf, n) == n, trial);
        left -= n;
      }
    }
    memset(buf, '?', 8);
    int rc = read(fd, buf, cross ? 8 : 4);
    int now = svc_lookup(SVC_FS);
    check(now > 0 && old > 0 && (now != old) == (trial == 8 || trial == 10), trial);
    if(trial <= 7 || trial == 11){
      check(rc == -1 && !memcmp(buf, "????????", 8), trial);
      check(read(alias, buf, 8) == 8 && !memcmp(buf, "NEXTDATA", 8), trial);
    } else if(trial == 8){
      check(rc == 4 && !memcmp(buf, "NEXT????", 8), trial);
      check(read(alias, buf, 4) == 4 && !memcmp(buf, "DATA", 4), trial);
    } else if(trial == 9){
      check(rc == -1 && !memcmp(buf, "DIR?????", 8), trial);
      check(read(alias, buf, 12) == 12 && !memcmp(buf, "DIRind01next", 12), trial);
    } else {
      check(rc == 8 && !memcmp(buf, "DIRind01", 8), trial);
      check(read(alias, buf, 4) == 4 && !memcmp(buf, "next", 4), trial);
    }
    if(cross)
      check(read(fd, buf, 1) == 0, trial);
    check(close(alias) == 0 && close(fd) == 0, trial);
    printf("aread case %d rc %d fs %d -> %d OK\n", trial, rc, old, now);
  }
  printf("aread PASS\n");
  exit(0);
}
