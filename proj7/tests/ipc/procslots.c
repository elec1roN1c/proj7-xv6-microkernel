// SPDX-License-Identifier: BSD-2-Clause
// The init process, five services, shell and this program occupy eight slots.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/fcntl.h"
#include "kernel/svc.h"
#include "user/user.h"

enum { FREE = NPROC - 8 };
static int ready[2], gate[2][2], children[FREE];
static uchar data[1024];

static void
check(int ok, char *step)
{
  if(!ok){
    printf("procslots FAIL %s\n", step);
    exit(1);
  }
}

static void
readback(void)
{
  int fd = open("slotdata", O_RDONLY);
  check(fd >= 0, "open");
  for(int j = 0; j < 2; j++){
    check(read(fd, data, sizeof(data)) == sizeof(data), "read");
    for(int i = 0; i < sizeof(data); i++)
      check(data[i] == (i*37 + j) % 251, "bytes");
  }
  check(!read(fd, data, 1) && !close(fd), "eof");
}

static void
fill(int step)
{
  char c = 'r';
  for(int i = 0; i < FREE; i += step){
    int pid = fork();
    check(pid >= 0, "fork");
    if(!pid){
      check(write(ready[1], &c, 1) == 1, "ready");
      check(read(gate[i%2][0], &c, 1) == 1, "gate");
      pause(1);
      readback();
      exit(i+2);
    }
    children[i] = pid;
    check(read(ready[0], &c, 1) == 1, "barrier");
  }
  check(fork() == -1, "process table should be full");
}

static void
drain(int lane)
{
  int left = FREE / 2;
  check(write(gate[lane][1], data, left) == left, "release");
  while(left--){
    int status = -1;
    int pid = wait(&status);
    int i = status - 2;
    check(pid > 0 && i >= 0 && i < FREE && i%2 == lane && children[i] == pid, "reap");
    children[i] = 0;
  }
}

static void
replace(int role)
{
  int old = svc_lookup(role);
  check(old > 0 && !kill(old), "kill");
  for(int i = 0; i < 200; i++){
    int next = svc_lookup(role);
    if(next > 0 && next != old){
      printf("procslots replace %d %d %d\n", role, old, next);
      return;
    }
    pause(1);
  }
  check(0, "restart");
}

int
main(int argc, char **argv)
{
  if(argc == 2 && !strcmp(argv[1], "locks")){
    readback();
    uptime();
    for(int i = 0; i < 64; i++)
      readback();
    uptime();
    printf("procslots reads PASS\n");
    exit(0);
  }

  check(!pipe(ready) && !pipe(gate[0]) && !pipe(gate[1]), "pipe");
  fill(1);
  replace(SVC_FS);
  drain(0);
  fill(2);
  replace(SVC_BLOCK);
  drain(0);
  // The last slot is still asleep. Wake it with holes below it.
  drain(1);
  check(wait(0) < 0, "stray child");
  printf("procslots PASS full %d recycled %d reaped %d\n", FREE, FREE/2, FREE + FREE/2);
  exit(0);
}
