#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "kernel/stat.h"
#include "kernel/svcproxy.h"
#include "user/user.h"

static void
check(int ok, char *what)
{
  if(!ok){
    fprintf(2, "owner FAIL %s\n", what);
    exit(1);
  }
}

static void
checkpoint(char *stage)
{
  char go[3];
  printf("owner checkpoint %s\n", stage);
  check(read(0, go, 3) == 3 && memcmp(go, "go\n", 3) == 0, "checkpoint");
}

static void
content(char *name, char *expected)
{
  char actual[16];
  int fd = open(name, O_RDONLY);
  int n = strlen(expected);
  check(fd >= 0 && read(fd, actual, sizeof(actual)) == n &&
        memcmp(actual, expected, n) == 0 && read(fd, actual, 1) == 0, "contents");
  close(fd);
}

int
main(int argc, char **argv)
{
  if(argc == 2 && strcmp(argv[1], "late-check") == 0){
    content("owner-a", "headLATE");
    content("owner-b", "BASE");
    printf("owner late reboot PASS\n");
    exit(0);
  }
  int late = argc == 2 && strcmp(argv[1], "late") == 0;
  if(argc == 2 && strcmp(argv[1], "check") == 0){
    content("owner-a", "headtail!");
    content("owner-b", "?ASE");
    printf("owner reboot PASS\n");
    exit(0);
  }
  int a = open("owner-a", O_CREATE | O_TRUNC | O_RDWR);
  int b = open("owner-b", O_CREATE | O_TRUNC | O_WRONLY);
  check(a >= 0 && b >= 0 && write(a, "head", 4) == 4 && write(b, "BASE", 4) == 4, "setup");
  close(b);
  b = open("owner-b", O_WRONLY);
  int alias = dup(a);
  struct stat sa, sb;
  check(b >= 0 && alias >= 0 && fstat(a, &sa) == 0 && fstat(b, &sb) == 0, "stat");
  printf("owner files %d %d\n", sa.ino, sb.ino);
  int pid = fork();
  check(pid >= 0, "fork");
  if(pid == 0){
    write(a, late ? "LATE" : "tail", 4);
    exit(99);
  }
  int status;
  check(wait(&status) == pid && status == -1, "writer exit");
  if(late){
    char byte = 0;
    int rc = read(alias, &byte, 1);
    printf("owner late alias-read=%d byte=%d expected=EOF\n", rc, (int)byte);
    exit(rc == 0 ? 0 : 1);
  }
  check(write(b, "?", 1) == SVC_RESULT_UNKNOWN, "other file while pending");
  content("owner-b", "BASE");
  checkpoint("held");
  check(write(alias, "!", 1) == 1, "alias");
  checkpoint("alias");
  check(write(b, "?", 1) == 1, "other file after ACK");
  close(a);
  close(alias);
  close(b);
  content("owner-a", "headtail!");
  content("owner-b", "?ASE");
  printf("owner PASS\n");
  exit(0);
}
