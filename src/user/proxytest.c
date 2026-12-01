#include "kernel/types.h"
#include "kernel/ipc.h"
#include "kernel/svcproxy.h"
#include "user/user.h"

struct receipt {
  uint64 id;
  char bytes[4];
};

enum write_fault { LOST_WRITE_REPLY, LOST_ACK_REPLY, KILLED_WRITER };
enum cancel_case { CLOSE_AFTER_LOSS, KILL_AFTER_LOSS, CLOSE_LIVE };

static void
check(int ok, const char *what)
{
  if(!ok){
    printf("proxytest: FAIL %s (pid %d)\n", what, getpid());
    exit(1);
  }
}

static int
spawn(void)
{
  int pid = fork();
  check(pid >= 0, "fork");
  return pid;
}

static void
join(int pid, int expected)
{
  int status;
  check(wait(&status) == pid && status == expected, "child exit");
}

static struct ipc_msg
receive(int op, int offset, int len)
{
  struct ipc_msg m;
  check(ipc_recv(&m) == 0, "receive");
  check((m.token & IPC_TOKEN_KERNEL) && m.op == op, "kernel RPC operation");
  check(m.args[1] == (uint64)offset && m.args[2] == (uint64)len, "offset or size");
  return m;
}

static void
reply(struct ipc_msg *m, int count)
{
  m->args[3] = (uint64)(long)count;
  check(ipc_reply(m) == 0, "reply");
}

static void
ack(uint64 id, int offset, int len, int result)
{
  struct ipc_msg m = receive(SVC_FILE_ACK, offset, len);
  check(m.args[0] == id && (long)m.args[3] == result, "ACK identity or result");
  check(ipc_reply(&m) == 0, "ACK reply");
}

static void
first_server(int report, int committed, enum write_fault fault)
{
  struct ipc_msg direct;
  check(ipc_recv(&direct) == 0 && direct.op == SVC_FILE_WRITE, "direct request");
  check(!(direct.token & IPC_TOKEN_KERNEL), "direct caller claimed kernel origin");
  direct.op = IPC_OP_ERROR;
  check(ipc_reply(&direct) == 0, "reject direct caller");

  struct ipc_msg m = receive(SVC_FILE_WRITE, 0, 5);
  struct receipt r = { .id = m.args[0] };
  char payload[5];
  check(ipc_data(&m, payload, sizeof(payload) - 1) < 0, "wrong attachment length");
  check(ipc_data(&m, (void *)-1, sizeof(payload)) < 0, "bad attachment buffer");
  check(ipc_data(&m, payload, sizeof(payload)) == 0 &&
        memcmp(payload, "head?", 5) == 0, "initial write attachment");
  check(ipc_data(&m, payload, sizeof(payload)) < 0, "duplicate attachment transfer");
  if(committed)
    memcpy(r.bytes, payload, 4);
  if(fault == LOST_ACK_REPLY){
    reply(&m, 4);
    m = receive(SVC_FILE_ACK, 0, 5);
    check(m.args[0] == r.id && (long)m.args[3] == 4, "first generation ACK");
  }
  // Only the coordinator survives the fault. Its pipe stands in for the
  // filesystem team's persistent journal in this proxy-layer test.
  check(write(report, &r, sizeof(r)) == sizeof(r), "report commit decision");
  exit(0); // Drop the selected WRITE or ACK reply.
}

static void
replacement(struct receipt r, int committed, enum write_fault fault)
{
  int first = committed ? 4 : 0;
  int decision = committed ? 4 : SVC_NOT_COMMITTED;
  char image[9] = {0};
  memcpy(image, r.bytes, 4);
  image[first + 4] = '!';

  // Unsettled writes require STATUS. An already-settled write only needs
  // the ACK retried. Neither case permits replaying WRITE.
  struct ipc_msg m;
  if(fault != LOST_ACK_REPLY){
    m = receive(SVC_FILE_STATUS, 0, 5);
    check(m.args[0] == r.id, "lost write identity");
    reply(&m, decision);
  }
  ack(r.id, 0, 5, decision);

  m = receive(SVC_FILE_WRITE, first, 4);
  check(m.args[0] != r.id, "new write reused request ID");
  check(ipc_data(&m, image + first, 4) == 0 &&
        memcmp(image + first, "tail", 4) == 0, "subsequent write bytes");
  reply(&m, 4);
  ack(m.args[0], first, 4, 4);

  m = receive(SVC_FILE_READ, first + 4, 1);
  check(ipc_data(&m, image + first + 4, 1) == 0, "read attachment");
  check(memcmp(image, committed ? "headtail!" : "tail!", first + 5) == 0,
        "backend byte image");
  reply(&m, 1);
  exit(0);
}

static void
recovery(int committed, enum write_fault fault)
{
  int pair[2], log[2], release_writer[2];
  check(svc_pair(pair) == 0 && pipe(log) == 0 && pipe(release_writer) == 0,
        "create recovery case");
  int primary = spawn();
  if(primary == 0){
    close(pair[0]);
    close(pair[1]);
    close(log[0]);
    close(release_writer[0]);
    close(release_writer[1]);
    first_server(log[1], committed, fault);
  }
  close(log[1]);
  check(svc_bind(pair[0], primary) < 0, "data fd allowed binding");
  check(svc_bind(pair[1], primary) == 0, "bind primary");
  struct ipc_msg direct = { .token = IPC_TOKEN_KERNEL, .op = SVC_FILE_WRITE };
  check(ipc_call(primary, &direct) == 0 && direct.op == IPC_OP_ERROR, "user origin check");

  int writer = spawn();
  if(writer == 0){
    close(pair[1]);
    close(log[0]);
    close(release_writer[1]);
    check(write(pair[0], "head?", 5) == (committed ? 4 : -1), "lost write result");
    check(fault != KILLED_WRITER, "unresolved write returned before replacement");
    // A settled write may return before its ACK is retried. Keep this child
    // alive until the coordinator has reaped the failed server.
    char released;
    check(read(release_writer[0], &released, 1) == 1, "release writer");
    exit(0);
  }
  close(release_writer[0]);
  struct receipt r;
  check(read(log[0], &r, sizeof(r)) == sizeof(r), "read commit decision");
  close(log[0]);
  join(primary, 0);
  if(fault == KILLED_WRITER){
    check(kill(writer) == 0, "kill original writer");
    join(writer, -1);
  }

  int standby = spawn();
  if(standby == 0){
    close(pair[0]);
    close(pair[1]);
    close(release_writer[1]);
    replacement(r, committed, fault);
  }
  check(svc_bind(pair[1], standby) == 0, "bind replacement");
  if(fault != KILLED_WRITER){
    check(write(release_writer[1], "x", 1) == 1, "allow writer exit");
    join(writer, 0);
  }
  close(release_writer[1]);
  int alias = dup(pair[0]);
  check(alias >= 0 && write(alias, "tail", 4) == 4, "write through duplicate fd");
  char byte;
  check(read(pair[0], &byte, 1) == 1 && byte == '!', "shared offset and read data");
  join(standby, 0);
  close(alias);
  close(pair[0]);
  close(pair[1]);
  if(fault == LOST_ACK_REPLY)
    printf("proxytest: lost ACK headtail!\n");
  else if(fault == KILLED_WRITER)
    printf("proxytest: surviving fd headtail!\n");
  else
    printf("proxytest: %s\n", committed ? "committed headtail!" : "not-committed tail!");
}

static void
cancel_wait(enum cancel_case which)
{
  int pair[2], signal[2], gate[2];
  check(svc_pair(pair) == 0 && pipe(signal) == 0 && pipe(gate) == 0,
        "create cancellation case");
  int server = spawn();
  if(server == 0){
    close(pair[0]);
    close(pair[1]);
    close(signal[0]);
    close(gate[1]);
    struct ipc_msg m = receive(SVC_FILE_READ, 0, 1);
    check(write(signal[1], "x", 1) == 1, "signal accepted read");
    if(which == CLOSE_LIVE){
      char step;
      check(read(gate[0], &step, 1) == 1, "await first control close");
      char value = 'a';
      check(ipc_data(&m, &value, 1) == 0, "non-last close cancelled delivered read");
      check(write(signal[1], "x", 1) == 1, "signal staged read");
      check(read(gate[0], &step, 1) == 1, "await final control close");
      m.args[3] = 1;
      check(ipc_reply(&m) < 0, "late reply accepted after cancellation");
    }
    exit(0);
  }
  check(svc_bind(pair[1], server) == 0, "bind failing reader");
  close(signal[1]);
  close(gate[0]);
  int caller = spawn();
  if(caller == 0){
    close(pair[1]);
    close(signal[0]);
    close(gate[1]);
    char byte = 'z';
    int rc = read(pair[0], &byte, 1);
    check(which != KILL_AFTER_LOSS && rc < 0 && byte == 'z', "cancelled read");
    exit(0);
  }
  char ready;
  check(read(signal[0], &ready, 1) == 1, "read actually reached failed server");
  if(which != CLOSE_LIVE)
    join(server, 0);
  if(which == KILL_AFTER_LOSS){
    check(kill(caller) == 0, "kill caller waiting for replacement");
    join(caller, -1);
    close(pair[1]);
  } else if(which == CLOSE_AFTER_LOSS){
    close(pair[1]);
    join(caller, 0);
  } else {
    int last = dup(pair[1]);
    check(last >= 0, "duplicate control fd");
    close(pair[1]);
    check(write(gate[1], "a", 1) == 1 && read(signal[0], &ready, 1) == 1,
          "backend stayed live after non-last close");
    close(last);
    join(caller, 0); // The backend is still alive and withheld its reply.
    check(write(gate[1], "b", 1) == 1, "release live backend");
    join(server, 0);
    printf("proxytest: live backend cancelled\n");
  }
  close(signal[0]);
  close(gate[1]);
  close(pair[0]);
}

int
main(void)
{
  recovery(1, LOST_WRITE_REPLY);
  recovery(0, LOST_WRITE_REPLY);
  recovery(1, LOST_ACK_REPLY);
  recovery(1, KILLED_WRITER);
  cancel_wait(CLOSE_AFTER_LOSS);
  cancel_wait(KILL_AFTER_LOSS);
  cancel_wait(CLOSE_LIVE);
  printf("proxytest: PASS\n");
  exit(0);
}
