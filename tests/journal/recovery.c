// SPDX-License-Identifier: BSD-2-Clause
#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "kernel/svcproxy.h"
#include "user/user.h"
#include "recovery.h"

enum fault { BEFORE_WRITE, AFTER_COMMIT, LOST_ACK };

int journal_write_test(int, int, const struct journal_write *);
// Keep the test syscall out of the standard user syscall table.
#define STRINGIFY_INNER(n) #n
#define STRINGIFY(n) STRINGIFY_INNER(n)
#ifdef ARCH_LOONGARCH
asm(".global journal_write_test\n"
    "journal_write_test:\n"
    "li.d $a7, " STRINGIFY(SYS_journal_write_test) "\n"
    "syscall 0\n"
    "ret\n");
#else
asm(".global journal_write_test\n"
    "journal_write_test:\n"
    "li a7, " STRINGIFY(SYS_journal_write_test) "\n"
    "ecall\n"
    "ret\n");
#endif

static void
check(int ok, const char *what)
{
  if(!ok){
    printf("journalrecover: FAIL %s\n", what);
    exit(1);
  }
}

static void
reply(struct ipc_msg *m, long result)
{
  m->args[3] = result;
  check(ipc_reply(m) == 0, "reply");
}

static struct completion
load_receipt(uint slot)
{
  struct completion receipts[JOURNAL_TEST_RECEIPTS];
  int fd = open("/b-receipt", O_RDONLY);
  check(fd >= 0 && read(fd, receipts, sizeof(receipts)) == sizeof(receipts), "load receipt");
  close(fd);
  return receipts[slot];
}

static void
serve(int data, int receipt, uint64 key, enum fault fault, int replacement)
{
  int recovery_step = 0;
  uint64 recovered_id = 0;
  for(;;){
    struct ipc_msg m;
    check(ipc_recv(&m) == 0, "receive");
    uint64 id = m.args[0], offset = m.args[1], count = m.args[2];
    if(!(m.token & IPC_TOKEN_KERNEL) || SVC_FILE_KEY(id) != key ||
       count == 0 || count > IPC_DATA_MAX){
      m.op = IPC_OP_ERROR;
      check(ipc_reply(&m) == 0, "reject request");
      continue;
    }
    if(m.op == SVC_FILE_WRITE){
      if(replacement)
        check(recovery_step == (fault == LOST_ACK ? 1 : 2) &&
              id == recovered_id + 1 && offset == (fault == BEFORE_WRITE ? 4 : 8) &&
              count == 1, "expected new write after recovery");
      struct journal_write request = { .receipt = {id, offset, count, count} };
      check(ipc_data(&m, request.bytes, count) == 0, "write data");
      if(replacement)
        check(request.bytes[0] == '!', "shared write payload");
      if(!replacement && fault == BEFORE_WRITE && offset == 4)
        exit(0);
      check(journal_write_test(data, receipt, &request) == count, "atomic journal write");
      if(!replacement && fault == AFTER_COMMIT && offset == 4)
        exit(0);
      reply(&m, count);
    } else if(m.op == SVC_FILE_STATUS || m.op == SVC_FILE_ACK){
      struct completion r = load_receipt(count == 1 ? 1 : 0);
      long result = SVC_RESULT_UNKNOWN;
      if(r.id == id && r.offset == offset && r.length == count)
        result = r.result;
      // The previous sequential WRITE is still on disk. In this fixture the
      // only intervening request exits before starting a transaction.
      if(replacement && fault == BEFORE_WRITE && r.id + 1 == id &&
         r.offset == 0 && r.length == 4 && r.result == 4 &&
         offset == 4 && count == 4)
        result = SVC_NOT_COMMITTED;
      if(replacement && count == 4){
        int status_first = recovery_step == 0 && fault != LOST_ACK;
        check(m.op == (status_first ? SVC_FILE_STATUS : SVC_FILE_ACK) &&
              offset == 4 && result == (fault == BEFORE_WRITE ? SVC_NOT_COMMITTED : 4) &&
              recovery_step < (fault == LOST_ACK ? 1 : 2) &&
              (!recovery_step || recovered_id == id), "recovery request order and identity");
        recovered_id = id;
        recovery_step++;
      }
      if(m.op == SVC_FILE_ACK){
        check((long)m.args[3] == result, "ACK result");
        if(!replacement && fault == LOST_ACK && offset == 4)
          exit(0);
      }
      reply(&m, result);
      if(replacement && m.op == SVC_FILE_ACK && count == 1)
        exit(0);
    } else {
      check(0, "unexpected request");
    }
  }
}

static void
join(int pid)
{
  int status;
  check(wait(&status) == pid && status == 0, "child status");
}

static void
check_disk(enum fault fault)
{
  int data = open("/b-data", O_RDONLY);
  char bytes[10];
  const char *expected = fault == BEFORE_WRITE ? "head!" : "headtail!";
  int n = strlen(expected);
  check(data >= 0 && read(data, bytes, sizeof(bytes)) == n &&
        memcmp(bytes, expected, n) == 0, "disk bytes and shared offset");
  close(data);
  struct completion target = load_receipt(0);
  struct completion next = load_receipt(1);
  uint64 distance = fault == BEFORE_WRITE ? 2 : 1;
  check(SVC_FILE_KEY(target.id) != 0 && next.id == target.id + distance &&
        (uint)next.id == 3 && next.offset == n - 1 && next.length == 1 && next.result == 1 &&
        target.offset == (fault == BEFORE_WRITE ? 0 : 4) &&
        target.length == 4 && target.result == 4, "disk receipts");
}

static void
run(enum fault fault)
{
  int data = open("/b-data", O_CREATE | O_TRUNC | O_RDWR);
  int receipt = open("/b-receipt", O_CREATE | O_TRUNC | O_RDWR);
  struct completion empty[JOURNAL_TEST_RECEIPTS] = {0};
  check(data >= 0 && receipt >= 0 &&
        write(data, "head", 4) == 4 && write(receipt, empty, sizeof(empty)) == sizeof(empty),
        "fixture");
  int pair[2], gate[2];
  check(svc_pair(pair) == 0 && pipe(gate) == 0, "proxy and gate");
  uint64 key = svc_key(pair[1]);
  check(key != (uint64)-1, "proxy key");
  int primary = fork();
  check(primary >= 0, "fork primary");
  if(primary == 0){
    close(pair[0]);
    close(pair[1]);
    close(gate[0]);
    close(gate[1]);
    serve(data, receipt, key, fault, 0);
  }
  check(svc_bind(pair[1], primary) == 0, "bind primary");
  int writer = fork();
  check(writer >= 0, "fork writer");
  if(writer == 0){
    close(pair[1]);
    close(gate[1]);
    close(data);
    close(receipt);
    check(write(pair[0], "head", 4) == 4, "initial write");
    check(write(pair[0], "tail", 4) == (fault == BEFORE_WRITE ? -1 : 4),
          "write result after service exit");
    char resume;
    check(read(gate[0], &resume, 1) == 1, "release writer");
    exit(0);
  }
  close(gate[0]);
  join(primary);
  int standby = fork();
  check(standby >= 0, "fork replacement");
  if(standby == 0){
    close(pair[0]);
    close(pair[1]);
    close(gate[1]);
    serve(data, receipt, key, fault, 1);
  }
  close(data);
  close(receipt);
  check(svc_bind(pair[1], standby) == 0 && write(gate[1], "x", 1) == 1,
        "bind replacement");
  close(gate[1]);
  join(writer);
  int alias = dup(pair[0]);
  check(alias >= 0 && write(alias, "!", 1) == 1, "write via shared offset");
  join(standby);
  close(alias);
  close(pair[0]);
  close(pair[1]);
  check_disk(fault);
  const char *phase = fault == BEFORE_WRITE ? "before write" :
                      fault == AFTER_COMMIT ? "after commit" : "lost ACK";
  printf("journalrecover: %s -> %s\n", phase,
         fault == BEFORE_WRITE ? "head!" : "headtail!");
}

int
main(int argc, char **argv)
{
  check(argc == 3, "expected run/check and fault mode");
  enum fault fault;
  if(strcmp(argv[2], "before") == 0)
    fault = BEFORE_WRITE;
  else if(strcmp(argv[2], "commit") == 0)
    fault = AFTER_COMMIT;
  else {
    check(strcmp(argv[2], "ack") == 0, "invalid fault mode");
    fault = LOST_ACK;
  }
  if(strcmp(argv[1], "run") == 0)
    run(fault);
  else {
    check(strcmp(argv[1], "check") == 0, "invalid command");
    check_disk(fault);
  }
  printf("journalrecover: PASS\n");
  exit(0);
}
