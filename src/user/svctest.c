#include "kernel/types.h"
#include "kernel/ipc.h"
#include "kernel/svc.h"
#include "user/user.h"

#define REQUESTED_EXITS 4

static void
check(int ok, const char *what)
{
  if(!ok){
    printf("svctest: FAIL %s\n", what);
    exit(1);
  }
}

static int
find_service(int role, int old)
{
  for(int i = 0; i < 50; i++){
    int pid = svc_lookup(role);
    if(pid > 0 && pid != old)
      return pid;
    pause(1);
  }
  return -1;
}

static void
check_console(void)
{
  const char before[] = "svctest: console before restart\n";
  const char after[] = "svctest: console after restart: "
                       "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ\n";
  int pid = svc_lookup(SVC_CONSOLE);
  check(pid > 0, "console service ready");
  check(console_putc('!') < 0, "ordinary process bypassed console service");
  check(write(1, before, sizeof(before) - 1) == sizeof(before) - 1,
        "console write before restart");
  check(kill(pid) == 0, "console service exit");
  check(write(1, after, sizeof(after) - 1) == sizeof(after) - 1,
        "console write after restart");
  check(find_service(SVC_CONSOLE, pid) > 0, "console service replacement");
}

static uint64
echo(int server, uint64 nonce)
{
  struct ipc_msg msg = { .op = SVC_PROBE_ECHO, .args = { nonce } };
  check(ipc_call(server, &msg) >= 0, "probe echo");
  check(msg.args[0] == nonce && msg.args[1] == (uint64)getpid(), "echo contents");
  check(msg.args[3] == 0xdecafbadULL + msg.args[2] - 1, "initialized data reset");
  return msg.args[2];
}

// A separate process makes progress on demand; no buffered beat can be
// mistaken for an acknowledgement to a challenge sent after the failure.
static void
heartbeat(int command, int reply)
{
  int seq = 0;
  char challenge;
  while(read(command, &challenge, 1) == 1){
    seq++;
    if(challenge != seq || write(reply, &challenge, 1) != 1)
      exit(1);
  }
  exit(0);
}

int
main(void)
{
  check_console();
  int commands[2], replies[2];
  check(pipe(commands) == 0 && pipe(replies) == 0, "heartbeat pipes");
  int child = fork();
  check(child >= 0, "fork heartbeat");
  if(child == 0){
    close(commands[1]);
    close(replies[0]);
    heartbeat(commands[0], replies[1]);
  }
  close(commands[0]);
  close(replies[1]);

  check(svc_lookup(-1) < 0, "unknown service role");
  check(svc_event() < 0 && svc_restart(SVC_PROBE) < 0 && svc_ready() < 0,
        "ordinary process issued service control");
  int supervisor = svc_lookup(SVC_SUPERVISOR);
  check(supervisor > 0 && kill(supervisor) == 0, "supervisor exit");
  for(int i = 0; i < 50; i++){
    int replacement = svc_lookup(SVC_SUPERVISOR);
    if(replacement > 0 && replacement != supervisor)
      break;
    pause(1);
  }
  int replacement = svc_lookup(SVC_SUPERVISOR);
  check(replacement > 0 && replacement != supervisor, "supervisor fallback");
  printf("svctest: supervisor restarted\n");
  int server = find_service(SVC_PROBE, -1);
  check(server > 0 && server != child && server != getpid(), "initial service PID");
  uint64 count = echo(server, 0x100000001ULL);
  check(count > 0 && echo(server, 0x100000002ULL) == count + 1, "live service state");
  for(int i = 1; i <= REQUESTED_EXITS + 1; i++){
    int old = server;
    int external = i > REQUESTED_EXITS;
    if(external){
      check(kill(old) == 0, "external kill");
    } else {
      struct ipc_msg stop = { .op = SVC_PROBE_EXIT };
      check(ipc_call(old, &stop) < 0, "service exit did not cancel request");
    }
    struct ipc_msg stale = { .op = SVC_PROBE_ECHO };
    check(ipc_call(old, &stale) < 0, "stale service endpoint");

    char challenge = i, ack;
    check(write(commands[1], &challenge, 1) == 1, "send heartbeat challenge");
    check(read(replies[0], &ack, 1) == 1 && ack == challenge, "heartbeat after fault");
    server = find_service(SVC_PROBE, old);
    check(server > 0 && server != child && server != getpid(), "replacement service PID");
    check(echo(server, 0x200000000ULL + i) == 1, "replacement initial state");
    check(echo(server, 0x300000000ULL + i) == 2, "replacement subsequent state");
    printf("svctest: restart %d old=%d new=%d heartbeat=%d via=%s\n",
           i, old, server, ack, external ? "kill" : "exit");
  }

  close(commands[1]);
  close(replies[0]);
  int status;
  check(wait(&status) == child && status == 0, "heartbeat exit");
  printf("svctest: PASS\n");
  exit(0);
}
