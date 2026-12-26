// Ordinary fork/dup writers. The parent observes both return values and offsets.
#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "kernel/stat.h"
#include "user/user.h"

static void
check(int ok)
{
  if(!ok){
    printf("twowrite FAIL\n");
    exit(99);
  }
}

int
main(int argc, char **argv)
{
  int fd[2], pid[2], gate[2], result[2];
  char *paths[] = {"left", "right"};
  char *data[] = {"AAAA", "BBB"};
  char initial[] = "0123456789XY";
  struct stat st[2];
  check(argc == 2);
  int shared = strcmp(argv[1], "shared") == 0;
  int reopen = strcmp(argv[1], "reopen") == 0;
  int drain = strcmp(argv[1], "drain") == 0;
  int cancel = strcmp(argv[1], "cancel") == 0;
  check(shared || reopen || drain || cancel || strcmp(argv[1], "separate") == 0);
  if(reopen){
    data[0] = "CCCC";
    data[1] = "DDD";
  }
  for(int i = 0; i < 2; i++){
    if(reopen){
      fd[i] = open(paths[i], O_RDWR);
    } else if(shared && i){
      fd[i] = dup(fd[0]);
    } else {
      int tmp = open(paths[i], O_CREATE | O_TRUNC | O_WRONLY);
      check(tmp >= 0 && write(tmp, initial, 12) == 12 && close(tmp) == 0);
      fd[i] = open(paths[i], O_RDWR);
    }
    check(fd[i] >= 0 && fstat(fd[i], &st[i]) == 0 && st[i].size == 12);
  }

  check(pipe(gate) == 0);
  for(int i = 0; i < 2; i++){
    pid[i] = fork();
    check(pid[i] >= 0);
    if(pid[i] == 0){
      char token;
      check(read(gate[0], &token, 1) == 1);
      exit(write(fd[i], data[i], strlen(data[i])));
    }
  }
  // Only the parent holds the unlinked file. Its last close must commit
  // a different inode and bitmap before the pair's ACK can proceed.
  int retired = -1;
  if(drain){
    struct stat old;
    retired = open("retired", O_CREATE | O_WRONLY);
    check(retired >= 0 && write(retired, initial, 12) == 12 &&
          fstat(retired, &old) == 0 && unlink("retired") == 0);
    printf("retired inode %d\n", old.ino);
  }
  printf("pair start %d %d %d %d\n", pid[0], st[0].ino, pid[1], st[1].ino);
  check(write(gate[1], "gg", 2) == 2);
  if(drain)
    check(close(retired) == 0);
  for(int i = 0; i < 2; i++){
    int status;
    int child = wait(&status);
    check(child == pid[0] || child == pid[1]);
    result[child == pid[1]] = status;
  }
  printf("pair result %d %d\n", result[0], result[1]);
  for(int i = 0; i < 2; i++)
    check(result[i] == -1 || (reopen && result[i] == -3) || result[i] == strlen(data[i]));
  if(cancel){
    int victim = result[1] == -1;
    char token;
    check(result[victim] == -1 && result[1-victim] == strlen(data[1-victim]));
    printf("alias ready %d\n", getpid());
    check(read(0, &token, 1) == 1 && token == '\n');
    check(write(fd[victim], "Z", 1) == 1);
    result[victim] = strlen(data[victim]) + 1;
  }
  for(int i = 0; i < (shared ? 1 : 2); i++){
    int off = result[i] > 0 ? result[i] : 0;
    if(shared && result[1] > 0)
      off += result[1];
    char buf[13];
    check(read(fd[i], buf, sizeof(buf)) == 12-off);
    char *expected = initial;
    if(reopen && !off)
      expected = i ? "BBB3456789XY" : "AAAA456789XY";
    check(memcmp(buf, expected+off, 12-off) == 0);
    check(read(fd[i], buf, 1) == 0);
  }
  printf("pair offsets PASS\n");
  exit(0);
}
