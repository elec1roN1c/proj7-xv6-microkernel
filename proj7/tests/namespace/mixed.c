// SPDX-License-Identifier: BSD-2-Clause
// Competing O_CREATE, private metadata edits and one shared open description.
#include "kernel/types.h"
#include "kernel/stat.h"
#include "kernel/fcntl.h"
#include "user/user.h"

#define CLIENTS 4
#define ROUNDS 3
#define BYTES 1031

static uchar record[BYTES], actual[BYTES];

static void
check(int ok, char *step)
{
  if(!ok){
    printf("mixed FAIL %s pid=%d\n", step, getpid());
    exit(1);
  }
}

static void
fill(int id, int round)
{
  record[0] = id;
  record[1] = round;
  for(int i = 2; i < BYTES; i++)
    record[i] = (i * 31 + id * 47 + round * 59) % 251;
}

static void
worker(int id, int shared, int ready, int gate)
{
  struct stat st;
  int same = open("common", O_CREATE | O_RDWR);
  check(same >= 0 && !fstat(same, &st), "common");
  char dir[] = "dir0", name[] = "dir0/tmp";
  dir[3] += id;
  name[3] += id;
  check(!mkdir(dir), "mkdir");
  int report[2] = {getpid(), st.ino};
  // All four descriptions and directories must coexist before release.
  check(write(ready, report, sizeof(report)) == sizeof(report) &&
        read(gate, actual, 1) == 0, "rendezvous");
  check(!close(same), "description");
  for(int r = 0; r < ROUNDS; r++){
    fill(id, r);
    int fd = open(name, O_CREATE | O_RDWR);
    check(fd >= 0 && write(fd, record, BYTES) == BYTES, "private");
    int held = open(name, O_RDONLY);
    check(held >= 0 && !unlink(name), "pin");
    int newfd = open(name, O_CREATE | O_RDWR);
    check(newfd >= 0 && write(newfd, "new", 3) == 3, "replace");
    check(write(fd, "!", 1) == 1 && close(fd) == 0, "old append");
    check(read(held, actual, BYTES) == BYTES && !memcmp(record, actual, BYTES) &&
          read(held, actual, 1) == 1 && actual[0] == '!' && !close(held), "old bytes");
    check(!close(newfd), "new close");
    fd = open(name, O_RDONLY);
    check(fd >= 0 && read(fd, actual, BYTES) == 3 && !memcmp(actual, "new", 3) &&
          !close(fd), "replacement");
    fd = open(name, O_TRUNC | O_RDWR);
    check(fd >= 0 && read(fd, actual, 1) == 0 && !close(fd) && !unlink(name), "truncate");
    check(write(shared, record, BYTES) == BYTES, "shared write");
  }
  check(!unlink(dir), "empty directory");
  exit(0);
}

static void
exercise(void)
{
  int gate[2], ready[2], status;
  int fd = open("mixfile", O_CREATE | O_TRUNC | O_RDWR);
  check(fd >= 0 && !pipe(gate) && !pipe(ready), "prepare");
  for(int i = 0; i < CLIENTS; i++){
    int child = fork();
    check(child >= 0, "fork");
    if(!child){
      close(gate[1]);
      close(ready[0]);
      worker(i, fd, ready[1], gate[0]);
    }
  }
  close(gate[0]);
  close(ready[1]);
  int inode = 0;
  for(int i = 0; i < CLIENTS; i++){
    int pair[2];
    check(read(ready[0], pair, sizeof(pair)) == sizeof(pair), "ready");
    if(!i)
      inode = pair[1];
    check(inode && pair[1] == inode, "different inodes");
    printf("mixed ready %d inode %d\n", pair[0], inode);
  }
  close(gate[1]);
  for(int i = 0; i < CLIENTS; i++)
    check(wait(&status) > 0 && !status, "worker");
  check(read(fd, record, 1) == 0 && !close(fd) && !unlink("common"), "shared EOF");
}

int
main(int argc, char **argv)
{
  check(argc == 3 && !chdir(argv[1]), "chdir");
  if(!strcmp(argv[2], "live"))
    exercise();
  int next[CLIENTS] = {0};
  int fd = open("mixfile", O_RDONLY);
  check(fd >= 0, "verify");
  for(int i = 0; i < CLIENTS * ROUNDS; i++){
    check(read(fd, actual, BYTES) == BYTES, "length");
    int id = actual[0];
    check(id < CLIENTS && next[id] < ROUNDS, "writer");
    fill(id, next[id]++);
    check(!memcmp(record, actual, BYTES), "torn or reordered");
  }
  check(read(fd, actual, 1) == 0 && !close(fd) && open("common", O_RDONLY) < 0, "EOF");
  for(int i = 0; i < CLIENTS; i++){
    char name[] = "dir0";
    name[3] += i;
    check(open(name, O_RDONLY) < 0, "stale directory");
  }
  printf("mixed %s %s PASS 4 x 3 x 1031\n", argv[1], argv[2]);
  exit(0);
}
