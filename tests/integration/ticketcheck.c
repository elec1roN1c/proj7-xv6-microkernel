// User ABI only. No private syscall number, physical block or predicted ID.
#include "kernel/types.h"
#include "kernel/stat.h"
#include "kernel/fcntl.h"
#include "kernel/svc.h"
#include "kernel/svcproxy.h"
#include "kernel/ticket.h"
#include "user/user.h"

#define check(x) do { if(!(x)){ printf("tickets FAIL %d\n", __LINE__); exit(1); } } while(0)

static int
lookup(char *name, int slot, struct fs_ticket *t)
{
  int fd = open(name, O_RDWR);
  struct stat st;
  *t = (struct fs_ticket){ .slot = slot };
  check(fd >= 0 && fstat(fd, &st) == 0 && fs_ticket(fd, TICKET_FIND, t, 0) == 0);
  check(t->inum == st.ino && t->slot == slot && (t->id >> 32) && (uint)t->id);
  return fd;
}

static void
guards(char *name, int slot)
{
  struct fs_ticket t, bad;
  int fd = lookup(name, slot, &t);
  int alias = dup(fd), ro = open(name, O_RDONLY), wrong = open("fresh", O_RDWR);
  check(alias >= 0 && ro >= 0 && wrong >= 0);
  int status = t.state == RECEIPT_PREPARED ? SVC_NOT_COMMITTED : t.count;
  check(fs_ticket(alias, TICKET_STATUS, &t, 0) == status);
  check(fs_ticket(ro, TICKET_FIND, &t, 0) == -1 && fs_ticket(ro, TICKET_ACK, &t, 0) == -1);
  check(fs_ticket(wrong, TICKET_ACK, &t, 0) == SVC_RESULT_UNKNOWN);
  check(fs_ticket(fd, TICKET_STATUS, (void*)~0UL, 0) == -1);
  for(int k = 0; k < 8; k++){
    bad = t;
    switch(k){
    case 0: bad.id ^= 1UL << 32; break;
    case 1: bad.id++; break;
    case 2: bad.slot ^= 1; break;
    case 3: bad.inum++; break;
    case 4: bad.offset++; break;
    case 5: bad.count++; break;
    case 6: bad.client++; break;
    case 7: bad.result++; break;
    }
    check(fs_ticket(fd, TICKET_ACK, &bad, 0) == SVC_RESULT_UNKNOWN);
    if(k != 7){
      check(fs_ticket(fd, TICKET_STATUS, &bad, 0) == SVC_RESULT_UNKNOWN);
      check(fs_ticket(fd, TICKET_CANCEL, &bad, 0) == SVC_RESULT_UNKNOWN);
      check(fs_ticket(fd, TICKET_SUBMIT, &bad, "BAD!") == SVC_RESULT_UNKNOWN);
    }
  }
  if(t.state == RECEIPT_PREPARED){
    bad = (struct fs_ticket){ .client = t.client, .offset = t.offset, .count = t.count };
    check(fs_ticket(fd, TICKET_PREPARE, &bad, 0) == 0 && !memcmp(&bad, &t, sizeof(t)));
    check(fs_ticket(fd, TICKET_ACK, &t, 0) == SVC_RESULT_UNKNOWN);
    check(fs_ticket(fd, TICKET_SUBMIT, &t, (void*)~0UL) == -1);
  } else {
    check(fs_ticket(fd, TICKET_CANCEL, &t, 0) == SVC_RESULT_UNKNOWN);
    check(fs_ticket(fd, TICKET_SUBMIT, &t, "BAD!") == SVC_RESULT_UNKNOWN);
  }
  check(open(name, O_RDWR | O_TRUNC) < 0 && unlink(name) < 0);
  check(write(wrong, "BAD!", 4) == SVC_RESULT_UNKNOWN);
  char c;
  check(read(alias, &c, 1) == 1 && c == (t.offset ? '0' : t.count == 4 ? 'A' : 'B'));
}

// Two clients start together. With a shared reservation exactly one may
// publish, even if both callers have a previously valid ticket.
static void
submit(int same)
{
  struct fs_ticket t[2];
  int fd[2], pid[2], gate[2], done[2];
  fd[0] = lookup("left", 0, &t[0]);
  fd[1] = lookup(same ? "left" : "right", !same, &t[1]);
  check(pipe(gate) == 0);
  for(int i = 0; i < 2; i++){
    pid[i] = fork();
    check(pid[i] >= 0);
    if(!pid[i]){
      char c;
      check(read(gate[0], &c, 1) == 1);
      int rc = fs_ticket(fd[i], TICKET_SUBMIT, &t[i], i && !same ? "xyz" : "ABCD");
      check(read(fd[i], &c, 1) == 1 && c == '0');
      exit(rc);
    }
  }
  check(write(gate[1], "go", 2) == 2);
  for(int i = 0; i < 2; i++){
    int rc;
    int p = wait(&rc);
    check(p == pid[0] || p == pid[1]);
    done[p == pid[1]] = rc;
  }
  if(same)
    check((done[0] == 4 && done[1] == -3) || (done[1] == 4 && done[0] == -3));
  else
    check(done[0] == 4 && done[1] == 3);
  check(fs_ticket(fd[0], TICKET_STATUS, &t[0], 0) == 4 && t[0].state == RECEIPT_COMMITTED);
}

static void
replace(int role)
{
  int old = svc_lookup(role);
  check(old > 0 && kill(old) == 0);
  for(int i = 0; i < 200; i++){
    int next = svc_lookup(role);
    if(next > 0 && next != old){
      printf("replaced %d %d %d\n", role, old, next);
      return;
    }
    pause(1);
  }
  check(0);
}

int
main(int argc, char **argv)
{
  check(argc >= 2);
  if(argc == 4 && !strcmp(argv[1], "guards"))
    guards(argv[2], atoi(argv[3]));
  else if(argc == 3 && !strcmp(argv[1], "submit"))
    submit(!strcmp(argv[2], "same"));
  else if(argc == 6 && !strcmp(argv[1], "late")){
    struct fs_ticket t;
    int fd = lookup(argv[2], atoi(argv[3]), &t);
    uint64 old = ((uint64)atoi(argv[4]) << 32) | (uint)atoi(argv[5]);
    check(old && old != t.id && t.state == RECEIPT_COMMITTED);
    // All current fields except the old ID. A slot-only test would fail here.
    t.id = old;
    check(fs_ticket(fd, TICKET_STATUS, &t, 0) == SVC_RESULT_UNKNOWN);
    check(fs_ticket(fd, TICKET_ACK, &t, 0) == SVC_RESULT_UNKNOWN);
  } else if(argc == 2 && !strcmp(argv[1], "filter")){
    int fd = open("left", O_RDWR);
    struct fs_ticket t = { .slot = 1, .client = 81 };
    check(fd >= 0 && fs_ticket(fd, TICKET_FIND, &t, 0) == -1);
    t.client = 91;
    check(fs_ticket(fd, TICKET_FIND, &t, 0) == 0 && t.result == 3 && t.state == RECEIPT_COMMITTED);
  } else if(argc == 2 && !strcmp(argv[1], "ordinary")){
    int fd = open("fresh", O_RDWR);
    check(fd >= 0 && write(fd, "next", 4) == 4);
  } else if(argc == 2 && !strcmp(argv[1], "retire")){
    check(unlink("left") == 0);
    int fd = open("newborn", O_CREATE | O_RDWR);
    struct fs_ticket t = {0};
    check(fd >= 0 && fs_ticket(fd, TICKET_FIND, &t, 0) == -1);
  } else if(argc == 2 && !strcmp(argv[1], "replace")){
    replace(SVC_FS);
    replace(SVC_BLOCK);
  } else {
    check(0);
  }
  printf("tickets PASS\n");
  exit(0);
}
