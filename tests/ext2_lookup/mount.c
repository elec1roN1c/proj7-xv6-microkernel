// SPDX-License-Identifier: BSD-2-Clause
// Only the test image redirects uptime() to the architecture's hardware timer.
#include "kernel/types.h"
#include "kernel/stat.h"
#include "user/user.h"

#define RUNS 256
static uint ticks[RUNS][2];
static char samples[RUNS * 16 + 1];

static void
check(int ok)
{
  if(!ok){
    printf("mount timing FAIL\n");
    exit(1);
  }
}

int
main(int argc, char **argv)
{
  check(argc == 2);
  int dev = !strcmp(argv[1], "ext2") ? 2 : 3;
  struct stat st;
  // Warm up both operations. A successful syscall must also expose the
  // correct root, and releasing it must restore the original directory.
  for(int i = -1; i < RUNS; i++){
    uint start = uptime();
    int rc = mount(argv[1], "/vp", dev);
    uint mount_ticks = (uint)uptime() - start;
    check(rc == 0 && stat("/vp", &st) == 0 && st.dev == dev && st.type == T_DIR);

    start = uptime();
    rc = umount("/vp");
    uint umount_ticks = (uint)uptime() - start;
    check(rc == 0 && stat("/vp", &st) == 0 && st.dev == 1 && st.type == T_DIR);
    if(i >= 0){
      ticks[i][0] = mount_ticks;
      ticks[i][1] = umount_ticks;
    }
  }

  int pos = 0;
  for(int i = 0; i < RUNS; i++)
    for(int t = 0; t < 2; t++)
      for(int bit = 28; bit >= 0; bit -= 4)
        samples[pos++] = "0123456789abcdef"[(ticks[i][t] >> bit) & 15];
  samples[pos++] = '\n';
  check(write(1, samples, pos) == pos);
  printf("mount timing %d %d PASS\n", dev, RUNS);
  exit(0);
}
