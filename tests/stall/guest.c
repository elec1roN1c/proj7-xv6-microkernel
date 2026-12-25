// SPDX-License-Identifier: BSD-2-Clause
// A sibling runs while the caller is blocked. It never kills a service.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/fs.h"
#include "kernel/fcntl.h"
#include "kernel/stat.h"
#include "kernel/ipc.h"
#include "kernel/svc.h"
#include "user/user.h"

static void
check(int ok)
{
  if(!ok){
    printf("stall FAIL\n");
    exit(1);
  }
}

static void
monitor(int role, int pid)
{
  int child = fork();
  check(child >= 0);
  if(child)
    return;
  for(int i = 1; i <= 20; i++){
    pause(1);
    int current = svc_lookup(role);
    if(current > 0 && current != pid){
      printf("stall heartbeat %d %d %d %d\n", role, pid, current, i);
      exit(0);
    }
  }
  printf("stall waiting %d %d\n", role, pid);
  exit(1);
}

static int
changed(int role, int old)
{
  int status;
  check(wait(&status) >= 0 && !status);
  int pid = svc_lookup(role);
  check(pid > 0 && pid != old);
  return pid;
}

static void
inspect(void)
{
  int fd = open("stalled", O_RDONLY);
  char buf[10];
  check(fd >= 0 && read(fd, buf, sizeof(buf)) == 8 && !memcmp(buf, "headtail", 8) &&
        read(fd, buf, 1) == 0 && !close(fd));
}

static void
page_test(int cold)
{
  static uint data[4096], readback[4096];
  for(int i = 0; i < 4096; i++)
    data[i] = 0x67500000 + i;
  if(!cold){
    int fd = open("pages", O_CREATE | O_RDWR);
    check(fd >= 0);
    for(int i = 0; i < 12; i++)
      check(write(fd, data + i*256, 1024) == 1024);
    int alias = dup(fd);
    int fs = svc_lookup(SVC_FS);
    struct stat st;
    check(alias >= 0 && fs > 0);
    // Overlapping index, out-of-range run, then a spin before admission.
    for(int i = 0; i < 3; i++){
      if(i == 2)
        monitor(SVC_FS, fs);
      check(write(alias, data + 3072, 4096) == -1);
      if(i == 2)
        fs = changed(SVC_FS, fs);
      check(!fstat(fd, &st) && st.size == 12288 && read(fd, readback, 1) == 0);
      printf("stall page refusal %d size %lu\n", i, st.size);
    }
    monitor(SVC_FS, fs);
    check(write(fd, data + 3072, 4096) == 4096);
    changed(SVC_FS, fs);
    check(!fstat(alias, &st) && st.size == 16384 && read(alias, readback, 1) == 0);
    check(!close(fd) && !close(alias));
  }
  int fd = open("pages", O_RDONLY);
  check(fd >= 0 && read(fd, readback, sizeof(data)) == sizeof(data) &&
        !memcmp(data, readback, sizeof(data)) && read(fd, readback, 1) == 0 && !close(fd));
  printf("stall page %d PASS\n", cold);
}

int
main(int argc, char **argv)
{
  check(argc == 2);
  if(!strcmp(argv[1], "page") || !strcmp(argv[1], "pagecold")){
    page_test(!strcmp(argv[1], "pagecold"));
    exit(0);
  }
  if(!strcmp(argv[1], "cold")){
    inspect();
    printf("stall cold PASS\n");
    exit(0);
  }
  int block = svc_lookup(SVC_BLOCK), fs = svc_lookup(SVC_FS);
  int console = svc_lookup(SVC_CONSOLE), supervisor = svc_lookup(SVC_SUPERVISOR);
  check(block > 0 && fs > 0 && console > 0 && supervisor > 0);
  // Ordinary waits in the kernel are not failure signals.
  pause(12);
  check(svc_lookup(SVC_BLOCK) == block && svc_lookup(SVC_FS) == fs);
  if(!strcmp(argv[1], "all")){
    struct ipc_msg m = { .op = SVC_BLOCK_PROBE, .args = {0x5151} };
    monitor(SVC_BLOCK, block);
    check(ipc_call(block, &m) < 0);
    int next = changed(SVC_BLOCK, block);
    static uint data[BSIZE / sizeof(uint)];
    m = (struct ipc_msg){ .op = SVC_BLOCK_READ, .args = {ROOTDEV, 1, 1} };
    check(ipc_xfer(next, &m, data, BSIZE, IPC_FROM_SERVER) >= 0 &&
          !m.args[0] && data[0] == FSMAGIC && data[1] == FSSIZE);
    block = next;
    printf("stall block PASS\n");
  }
  int fd = open("stalled", O_CREATE | O_RDWR | O_TRUNC);
  check(fd >= 0 && write(fd, "head", 4) == 4);
  int alias = dup(fd);
  struct stat st;
  check(alias >= 0);
  if(strcmp(argv[1], "after")){
    monitor(SVC_FS, fs);
    check(write(alias, "bad", 3) == -1);
    fs = changed(SVC_FS, fs);
    check(!fstat(fd, &st) && st.size == 4);
    printf("stall before refused size 4\n");
  }
  monitor(SVC_FS, fs);
  check(write(fd, "tail", 4) == 4);
  changed(SVC_FS, fs);
  char c;
  check(!fstat(alias, &st) && st.size == 8 && read(alias, &c, 1) == 0);
  check(!close(fd) && !close(alias));
  inspect();
  check(svc_lookup(SVC_BLOCK) == block && svc_lookup(SVC_CONSOLE) == console &&
        svc_lookup(SVC_SUPERVISOR) == supervisor);
  printf("stall after committed size 8 inode %d PASS\n", st.ino);
  exit(0);
}
