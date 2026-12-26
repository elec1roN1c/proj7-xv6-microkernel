// SPDX-License-Identifier: BSD-2-Clause
// The unmounted directory contains a marker which must reappear on rollback.
#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "kernel/stat.h"
#include "kernel/svc.h"
#include "user/user.h"

static int dev;

static void
check(int ok, char *where)
{
  if(!ok){
    printf("mountprobe FAIL %d %s\n", dev, where);
    exit(1);
  }
}

static void
visible(int mounted)
{
  struct stat st;
  check(!stat("/vp", &st) && st.type == T_DIR && st.dev == (mounted ? dev : 1), "volume");
  if(mounted)
    check(stat("/vp/under", &st) < 0, "hidden marker");
  else
    check(!stat("/vp/under", &st) && st.dev == 1 && umount("/vp") < 0, "rollback");
}

int
main(int argc, char **argv)
{
  check(argc == 2, "mode");
  char *mode = argv[1];
  int cold = !strcmp(mode, "cold"), fault = !strcmp(mode, "fault");
  int bad = !strcmp(mode, "reject"), control = !strcmp(mode, "control");
  check(cold || fault || bad || control || !strcmp(mode, "live"), "mode");
  if(!cold)
    check(!mkdir("/vp") && !mkdir("/vp/under"), "fixture");
  for(dev = 2; dev <= 3; dev++){
    char *type = dev == 2 ? "ext2" : "fat32";
    visible(0);
    if(control || bad){
      int rc = mount(type, "/vp", dev);
      if(control){
        check(!rc, "control mount");
        visible(1);
        check(!umount("/vp"), "control release");
      } else
        check(rc < 0, "bad root");
      visible(0);
      printf("mountprobe %s %d result %d\n", mode, dev, rc);
      continue;
    }

    check(mount(dev == 2 ? "fat32" : "ext2", "/vp", dev) < 0 &&
          mount(dev == 2 ? "ext2x" : "fat32x", "/vp", dev) < 0, "type");
    visible(0);
    int pid = svc_lookup(SVC_FS);
    check(pid > 0, "service");
    if(fault){
      for(int i = 0; i < 5; i++){
        check(mount(type, "/vp", dev) < 0, "bad proposal");
        visible(0);
      }
    }
    check(!mount(type, "/vp", dev), "mount");
    int next = svc_lookup(SVC_FS);
    check(fault ? next > pid : next == pid, "replacement");
    visible(1);
    if(!cold){
      int fd = open("/vp/file", O_CREATE | O_WRONLY | O_TRUNC);
      check(fd >= 0 && write(fd, type, strlen(type)) == strlen(type) && !close(fd), "write");
    }
    int fd = open("/vp/file", O_RDONLY);
    char data[8] = {0};
    check(fd >= 0 && umount("/vp") < 0, "busy");
    check(read(fd, data, sizeof(data)) == strlen(type) && !strcmp(data, type) &&
          read(fd, data, 1) == 0 && !close(fd), "read");
    check(!umount("/vp"), "release");
    visible(0);
    printf("mountprobe %s %d pid %d %d\n", mode, dev, pid, next);
  }
  printf("mountprobe %s PASS\n", mode);
  exit(0);
}
