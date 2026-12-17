#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "kernel/fs.h"
#include "kernel/ipc.h"
#include "kernel/param.h"
#include "kernel/stat.h"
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

static void
check_filesystem(void)
{
  static const char path[] = "svcfs-read";
  char block[BSIZE];
  int server = find_service(SVC_FS, -1);
  check(server > 0, "filesystem service ready");
  check(fs_read_block(1, block, ROOTDEV) < 0, "ordinary process bypassed filesystem service");
  check(fs_read_block(1, block, EXT2DEV) < 0, "ordinary process read ext2 through filesystem service entry");
  check(fs_read_block(0, block, FAT32DEV) < 0, "ordinary process read FAT32 boot record");
  check(fs_read_block(1, block, FAT32DEV) < 0, "ordinary process read FAT32 through filesystem service entry");
  unlink(path);
  int fd = open(path, O_CREATE | O_RDWR);
  check(fd >= 0, "create file for service read");
  for(int i = 0; i <= NDIRECT; i++){
    memset(block, 'a' + i, sizeof(block));
    check(write(fd, block, sizeof(block)) == sizeof(block), "write fixture block");
  }
  struct stat st;
  check(fstat(fd, &st) == 0 && st.type == T_FILE && st.size > 0,
        "stat file for service read");
  struct ipc_msg forged = { .token = IPC_TOKEN_KERNEL, .op = SVC_FS_READ_INODE,
                            .args = { st.ino, 0, 1 } };
  block[0] = '!';
  check(ipc_xfer(server, &forged, block, 1, IPC_FROM_SERVER) == 0 &&
        forged.op == IPC_OP_ERROR && block[0] == '!',
        "filesystem service accepted direct user request");
  close(fd);
  fd = open(path, O_RDONLY);
  int alias = dup(fd);
  check(fd >= 0 && alias >= 0 && unlink(path) == 0, "keep an unlinked file open");
  for(int i = 0; i < NDIRECT; i++){
    int size = i == NDIRECT - 1 ? BSIZE / 2 : BSIZE;
    check(read(fd, block, size) == size, "read direct block");
    for(int j = 0; j < size; j++)
      check(block[j] == 'a' + i, "direct block contents");
  }
  check(kill(server) == 0, "terminate filesystem service");
  check(read(alias, block, sizeof(block)) == sizeof(block), "resume read at shared offset");
  for(int j = 0; j < BSIZE / 2; j++){
    check(block[j] == 'a' + NDIRECT - 1, "end of direct block contents");
    check(block[j + BSIZE / 2] == 'a' + NDIRECT, "start of indirect block contents");
  }
  check(find_service(SVC_FS, server) > 0, "filesystem service replacement");
  check(read(fd, block, BSIZE) == BSIZE / 2, "resume at shared offset after block boundary");
  for(int j = 0; j < BSIZE / 2; j++)
    check(block[j] == 'a' + NDIRECT, "indirect block contents");
  check(read(fd, block, 1) == 0, "shared end of file");
  close(alias);
  close(fd);
  printf("svctest: filesystem read recovered\n");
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
  check_filesystem();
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
