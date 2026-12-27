#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "kernel/stat.h"
#include "kernel/svc.h"
#include "user/user.h"

static const char path[] = "/a-write";

#ifdef FSW_SAME_WRITE
#define INITIAL "headtail"
#define BEFORE_RESULT "head!ail"
#else
#define INITIAL "head"
#define BEFORE_RESULT "head!"
#endif

static void
check(int ok, const char *what)
{
  if(!ok){
    printf("fswcheck: FAIL %s\n", what);
    exit(1);
  }
}

static int
ready_fs(void)
{
  for(int i = 0; i < 50; i++){
    int pid = svc_lookup(SVC_FS);
    if(pid > 0)
      return pid;
    pause(1);
  }
  return -1;
}

static void
check_file(const char *expected)
{
  char bytes[11];
  int fd = open(path, O_RDONLY);
  check(fd >= 0, "reopen /a-write");
  int n = strlen(expected);
  int got = read(fd, bytes, sizeof(bytes) - 1);
  check(got >= 0, "read checkpoint");
  if(got != n || memcmp(bytes, expected, n) != 0){
    bytes[got] = 0;
    printf("fswcheck: checkpoint expected=%s bytes=%d actual=%s\n", expected, got, bytes);
    check(0, "file mismatch at checkpoint");
  }
  check(read(fd, bytes, 1) == 0, "final EOF");
  close(fd);
}

static void
run(int before)
{
  int fd = open(path, O_CREATE | O_TRUNC | O_RDWR);
  check(fd >= 0, "create /a-write");
  check(write(fd, INITIAL, sizeof(INITIAL)-1) == sizeof(INITIAL)-1, "initialize head");
  close(fd);
#ifdef FSW_SAME_WRITE
  check_file(INITIAL);
  printf("fswcheck: initial=headtail\n");
#endif

  fd = open(path, O_RDWR);
  check(fd >= 0, "reopen fixture");
  char head[4];
  check(read(fd, head, sizeof(head)) == sizeof(head) &&
        memcmp(head, "head", sizeof(head)) == 0, "read head to offset 4");
  int alias = dup(fd);
  check(alias >= 0, "dup fixture");
  struct stat st;
  check(fstat(fd, &st) == 0 && st.type == T_FILE && st.size == sizeof(INITIAL)-1,
        "fixture type and size");
  int fs = ready_fs();
  check(fs > 0, "find ready svcfs before write");
  printf("fswcheck: begin pid=%d fs=%d ino=%d\n", getpid(), fs, st.ino);
  int ret = write(fd, "tail", 4);
  fs = ready_fs();
  printf("fswcheck: end ret=%d fs=%d\n", ret, fs);
  check(ret == (before ? -1 : 4), "tail write result");
  check(fs > 0, "find ready svcfs after write");
  check(write(alias, "!", 1) == 1, "append via shared offset");
  close(alias);
  close(fd);
  check_file(before ? BEFORE_RESULT : "headtail!");
}

int
main(int argc, char **argv)
{
  check(argc == 2, "usage: fswcheck run|check|at-read|at-write");
  if(strcmp(argv[1], "run") == 0)
    run(0);
  else if(strcmp(argv[1], "run-before") == 0)
    run(1);
  else if(strcmp(argv[1], "check-before") == 0)
    check_file(BEFORE_RESULT);
  else if(strcmp(argv[1], "check") == 0)
    check_file("headtail!");
  else if(strcmp(argv[1], "at-read") == 0)
    check_file("head");
  else if(strcmp(argv[1], "at-write") == 0)
    check_file("headtail");
  else
    check(0, "unknown check mode");
  printf("fswcheck: %s PASS\n", argv[1]);
  exit(0);
}
