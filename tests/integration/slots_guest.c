#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "kernel/svc.h"
#include "kernel/svcproxy.h"
#include "user/user.h"
#include "recovery.h"

int recover(int, uint64, int, int, int, int);
#define STR1(x) #x
#define STR(x) STR1(x)
asm(".global recover\nrecover:\n"
#ifdef ARCH_LOONGARCH
    "li.d $a7, " STR(SYS_journal_write_test) "\nsyscall 0\n"
#else
    "li a7, " STR(SYS_journal_write_test) "\necall\n"
#endif
    "ret\n");

#define check(ok) do { if(!(ok)){ printf("slots FAIL line %d\n", __LINE__); exit(1); } } while(0)

static void
park(char *stage)
{
  char c;
  printf("slots %s\n", stage);
  check(read(0, &c, 1) == 1 && c == '\n');
}

// A test-only service declines ACKs 1, 2 and 4. Both files stay open.
static void
live(int first)
{
  int other = 1-first;
  int fd[] = {open("left", O_RDWR), open("right", O_RDWR)};
  int fresh = open("fresh", O_RDWR);
  int different = open(first ? "right" : "left", O_RDONLY);
  int alias = dup(fd[first]);
  uint64 id[] = {(1UL<<32)+1, (2UL<<32)+1};
  int n[] = {4, 3};
  check(fd[0] >= 0 && fd[1] >= 0 && fresh >= 0 && different >= 0 && alias >= 0);
  check(write(fd[0], "AAAA", 4) == SVC_RESULT_UNKNOWN);
  check(write(fd[1], "BBB", 3) == SVC_RESULT_UNKNOWN);
  check(recover(different, id[first], 0, n[first], SVC_FILE_ACK, n[first]) == SVC_RESULT_UNKNOWN);
  for(int i = 0; i < 2; i++)
    check(recover(fd[i], id[i], 0, n[i], SVC_FILE_STATUS, 0) == n[i]);
  park("pending");
  check(recover(alias, id[first], 0, n[first], SVC_FILE_ACK, n[first]) == n[first]);
  check(write(fresh, "NEXT", 4) == SVC_RESULT_UNKNOWN);
  park("replaced");
  check(recover(alias, id[first], 0, n[first], SVC_FILE_ACK, n[first]) == SVC_RESULT_UNKNOWN);
  check(recover(fd[other], id[other], 0, n[other], SVC_FILE_STATUS, 0) == n[other]);
  park("stale");
  check(recover(fresh, (3UL<<32)+1, 0, 4, SVC_FILE_ACK, 4) == 4);
  check(recover(fd[other], id[other], 0, n[other], SVC_FILE_ACK, n[other]) == n[other]);
  char c;
  check(read(fd[0], &c, 1) == 1 && c == '4');
  check(read(fd[1], &c, 1) == 1 && c == '3');
  check(read(fresh, &c, 1) == 1 && c == '4');
  printf("slots PASS\n");
}

int
main(int argc, char **argv)
{
  check(argc == 3);
  int shared = argv[1][0] == 's';
  int first = argv[1][1] == '1';
  if(strcmp(argv[2], "live") == 0){
    live(first);
    exit(0);
  }
  int other = 1-first;
  int fd[] = {open("left", O_RDONLY), open(shared ? "left" : "right", O_RDONLY)};
  uint64 id[] = {(1UL<<32)+1, shared ? (1UL<<32)+2 : (2UL<<32)+1};
  // A real pair can have the right-hand writer arrive first. File indices
  // stay in pathname order, while the command selects a receipt slot.
  if(argv[1][0] == 'r'){
    first = 1-first;
    other = 1-first;
    id[0] = (2UL<<32)+1;
    id[1] = (1UL<<32)+1;
  }
  int off[] = {0, shared ? 4 : 0};
  int n[] = {4, 3};
  int fresh = open("fresh", O_RDWR);
  check(fd[0] >= 0 && fd[1] >= 0 && fresh >= 0);
#define status(i) recover(fd[i], id[i], off[i], n[i], SVC_FILE_STATUS, 0)
#define ack(i) recover(fd[i], id[i], off[i], n[i], SVC_FILE_ACK, n[i])

  if(strcmp(argv[2], "start") == 0){
    park("ready");
    check(status(0) == 4 && status(1) == 3);
    check(recover(fresh, id[1], off[1], 3, SVC_FILE_ACK, 3) == SVC_RESULT_UNKNOWN);
    check(recover(fd[0], id[0], 1, 4, SVC_FILE_STATUS, 0) == SVC_RESULT_UNKNOWN);
    check(recover(fd[1], id[1], off[1], 3, SVC_FILE_ACK, 4) == SVC_RESULT_UNKNOWN);
    check(write(fresh, "BAD", 3) < 0);
    park("full");
    check(ack(first) == n[first]);
    park("one");
    int old = svc_lookup(SVC_FS);
    check(old > 0 && kill(old) == 0);
    int next = 0;
    for(int i = 0; i < 100; i++){
      next = svc_lookup(SVC_FS);
      if(next > 0 && next != old)
        break;
      pause(1);
    }
    check(next > 0 && next != old);
    printf("slots service %d -> %d\n", old, next);
    check(ack(first) == n[first] && status(other) == n[other]);
    park("duplicate");
    check(write(fresh, "NEXT", 4) == 4);
    park("reuse");
  } else {
    check(strcmp(argv[2], "finish") == 0);
    park("resume");
    check(status(first) == SVC_RESULT_UNKNOWN && ack(first) == SVC_RESULT_UNKNOWN);
    check(status(other) == n[other]);
    park("late");
    check(ack(other) == n[other] && ack(other) == n[other]);
    park("both");
  }
  char b;
  check(read(fd[0], &b, 1) == 1 && b == 'A');
  check(read(fd[1], &b, 1) == 1 && b == (shared ? 'A' : 'B'));
  printf("slots PASS\n");
  exit(0);
}
