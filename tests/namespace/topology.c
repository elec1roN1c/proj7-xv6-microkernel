// SPDX-License-Identifier: BSD-2-Clause
// Test reachability by inode identity, including a path resolved through cwd.
#include "kernel/types.h"
#include "kernel/stat.h"
#include "user/user.h"

static void
check(int ok, char *where)
{
  if(!ok){
    printf("topology FAIL %s\n", where);
    exit(1);
  }
}

static int
place(int dev, char *path)
{
  return mount(dev == 2 ? "ext2" : "fat32", path, dev);
}

static int
device(char *path)
{
  struct stat st;
  return stat(path, &st) == 0 ? st.dev : -1;
}

static void
race(int leaf)
{
  int gate[2];
  check(pipe(gate) == 0, "pipe");
  for(int i = 0; i < 2; i++){
    int pid = fork();
    check(pid >= 0, "fork");
    if(!pid){
      char c;
      int dev = i ? leaf : 5-leaf;
      if(read(gate[0], &c, 1) != 1)
        exit(-1);
      exit(place(dev, i ? "/mt/mid/end" : "/mt") == 0 ? dev : 0);
    }
  }
  check(write(gate[1], "go", 2) == 2 && !close(gate[0]) && !close(gate[1]), "release");
  int a, b;
  check(wait(&a) > 0 && wait(&b) > 0 && a >= 0 && b >= 0 &&
        (a == 0) != (b == 0), "one winner");
  char *winner = a+b == leaf ? "/mt/mid/end" : "/mt";
  check(device(winner) == a+b && umount(winner) == 0 && device("/mt/mid/end") == 1,
        "winner remains reachable");
}

int
main(int argc, char **argv)
{
  check(argc == 2, "usage");
  int control = !strcmp(argv[1], "control");
  check(!mkdir("/mt") && !mkdir("/mt/mid") && !mkdir("/mt/mid/end") &&
        !mkdir("/mt2"), "setup");
  for(int leaf = 2; leaf <= 3; leaf++){
    int other = 5-leaf;
    check(!place(leaf, "/mt/mid/end") && device("/mt/mid/end") == leaf, "leaf");
    if(control){
      check(!place(other, "/mt") && device("/mt") == other &&
            device("/mt/mid/end") < 0 && umount("/mt/mid/end") < 0, "hidden");
      check(!umount("/mt") && device("/mt/mid/end") == leaf &&
            !umount("/mt/mid/end"), "unhide");
      printf("topology control %d hidden then visible\n", leaf);
      continue;
    }
    check(place(other, "//mt") < 0 && !chdir("/mt/mid") &&
          place(other, ".././mid") < 0 && !chdir("/") &&
          device("/mt/mid/end") == leaf, "ancestor aliases");
    check(!place(other, "/mt2") && device("/mt2") == other &&
          !umount("/mt2") && !umount("/mt/mid/end"), "prefix sibling");
    check(!place(other, "/mt") && !mkdir("/mt/child") && !place(leaf, "/mt/child") &&
          device("/mt/child") == leaf && umount("/mt") < 0 &&
          !umount("/mt/child") && !umount("/mt"), "legal nesting");
    for(int i = 0; i < 8; i++)
      race(leaf);
    printf("topology checked %d aliases sibling nested races 8\n", leaf);
  }
  printf("topology %s PASS\n", argv[1]);
  exit(0);
}
