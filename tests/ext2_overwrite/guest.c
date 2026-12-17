#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "kernel/stat.h"
#include "kernel/svc.h"
#include "user/user.h"

static const char path[] = "/mnt/over.bin";

static void
check(int ok, char *what)
{
  if(!ok){
    printf("ext2overwrite: FAIL %s\n", what);
    exit(1);
  }
}

static void
bytes(int fd, const char *expected, int n)
{
  char buf[16];
  check(read(fd, buf, sizeof(buf)) == n && memcmp(buf, expected, n) == 0,
        "read bytes and length");
  check(read(fd, buf, 1) == 0, "EOF");
}

int
main(int argc, char **argv)
{
  check(argc == 4, "arguments");
  int mode = atoi(argv[2]);
  check(mode >= 0 && mode <= 4, "mode");
  const char *expected[] = {"NEXTDATA", "seedDATA", "seNEXTTA", "seedDATA", "seedDATA"};
  if(strcmp(argv[1], "race") == 0){
    int fd = open(path, O_CREATE | O_RDWR);
    int alias = dup(fd);
    check(fd >= 0 && alias >= 0, "race open");
    int pid = fork();
    check(pid >= 0, "race fork");
    if(!pid)
      exit(mkdir("/mnt/race") != 0);
    int old = svc_lookup(SVC_FS);
    int n = write(fd, "race-ok", 7);
    int status;
    check(wait(&status) == pid && status == 0, "race mkdir");
    printf("claim result %d\n", n);
    char byte;
    check(n == 7 && read(alias, &byte, 1) == 0, "race write and offset");
    check(write(alias, "!", 1) == 1, "race append");
    int current = svc_lookup(SVC_FS);
    check(current > 0 && current != old, "race replacement");
    printf("claim replacement %d %d\n", old, current);
    close(fd);
    close(alias);
  } else if(strcmp(argv[1], "racecold") == 0){
    int fd = open(path, O_RDONLY);
    check(fd >= 0, "race reopen");
    bytes(fd, "race-ok!", 8);
    close(fd);
    struct stat st;
    check(stat("/mnt/race", &st) == 0 && st.type == T_DIR, "race directory");
    printf("claim directory %d\n", st.ino);
  } else if(strcmp(argv[1], "claim") == 0){
    int fd = open(path, O_CREATE | O_RDWR);
    check(fd >= 0 && write(fd, "seedDATA", 8) == 8 && close(fd) == 0, "owner");
    fd = open("/mnt/claim.bin", O_CREATE | O_RDWR);
    int alias = dup(fd);
    check(fd >= 0 && alias >= 0, "empty file");
    printf("claim begin\n");
    for(int i = 1; i <= 4; i++){
      struct stat st;
      check(write(alias, "WRONG", i) == -1 && fstat(fd, &st) == 0 && !st.size,
            "invalid first target");
    }
    printf("claim rejected\n");
    check(write(fd, "NEXTDATA", 8) == 8, "correct first target");
    char byte;
    check(read(alias, &byte, 1) == 0 && close(fd) == 0 && close(alias) == 0, "claim alias");
  } else if(strcmp(argv[1], "check") == 0){
    int fd = open(path, O_RDONLY);
    check(fd >= 0, "owner reopen");
    bytes(fd, "seedDATA", 8);
    close(fd);
    fd = open("/mnt/claim.bin", O_RDONLY);
    check(fd >= 0, "new file reopen");
    bytes(fd, "NEXTDATA", 8);
    close(fd);
  } else if(strcmp(argv[1], "seed") == 0){
    int fd = open(path, O_CREATE | O_WRONLY);
    check(fd >= 0 && write(fd, "seedDATA", 8) == 8 && close(fd) == 0, "seed");
  } else if(strcmp(argv[1], "write") == 0){
    int fd = open(path, O_RDWR);
    check(fd >= 0, "open");
    struct stat st;
    check(fstat(fd, &st) == 0 && st.dev == atoi(argv[3]) && st.type == T_FILE && st.size == 8, "stat");
    int alias = dup(fd);
    check(alias >= 0, "dup");
    char buf[4];
    if(mode)
      check(read(fd, buf, mode) == mode && memcmp(buf, "seed", mode) == 0, "initial offset");
    int old = svc_lookup(SVC_FS);
    printf("ext2overwrite: app %d fs %d blk %d inode %d\n", getpid(), old,
           svc_lookup(SVC_BLOCK), st.ino);
    printf("ext2overwrite: begin %d\n", mode);
    int rc = write(fd, "NEXT", 4);
    printf("ext2overwrite: write %d\n", rc);
    check(rc == (mode == 1 || mode >= 3 ? -1 : 4), "write result");
    int off = mode + (rc > 0 ? rc : 0);
    bytes(alias, expected[mode] + off, 8 - off);
    printf("ext2overwrite: alias %s EOF 0\n", expected[mode] + off);
    check(close(alias) == 0 && close(fd) == 0, "close");
    if(mode == 1 || mode == 2)
      check(svc_lookup(SVC_FS) > 0 && svc_lookup(SVC_FS) != old, "replacement");
    fd = open(path, O_RDONLY);
    check(fd >= 0, "reopen");
    bytes(fd, expected[mode], 8);
    printf("ext2overwrite: reopen %s EOF 0\n", expected[mode]);
    check(close(fd) == 0, "close reopened");
  } else {
    check(strcmp(argv[1], "cold") == 0, "command");
    int fd = open(path, O_RDONLY);
    check(fd >= 0, "cold open");
    bytes(fd, expected[mode], 8);
    printf("ext2overwrite: cold %s EOF 0\n", expected[mode]);
    check(close(fd) == 0, "close cold");
  }
  printf("ext2overwrite: PASS\n");
  exit(0);
}
