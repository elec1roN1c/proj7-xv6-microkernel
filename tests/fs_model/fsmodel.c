// Exercise the stock system call interface. Only actions, never expected
// replies, are in /steps. A host program checks the stopped disk independently.
#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "kernel/stat.h"
// The upstream control runs the same operations, without service restarts.
#if __has_include("kernel/svc.h")
#include "kernel/param.h"
#include "kernel/fs.h"
#include "kernel/ipc.h"
#include "kernel/svc.h"
#endif
#include "user/user.h"

enum { COUNT = 1024, NAMES = 6, SLOTS = 6 };
struct action {
  char op;
  uchar a, b, zero;
  uint n;
};
static struct action steps[COUNT];
static char names[NAMES][3], data[1537], reply[248*1024];
static int fd[SLOTS], used, dev;

static void
check(int yes, int at)
{
  if(!yes){
    printf("fsmodel FAIL dev=%d at=%d\n", dev, at);
    exit(1);
  }
}

static void
record(int rc, int payload)
{
  check(used + sizeof(rc) + payload <= sizeof(reply), used);
  memmove(reply + used, &rc, sizeof(rc));
  used += sizeof(rc);
  if(payload){
    memmove(reply + used, data, payload);
    used += payload;
  }
}

#ifdef XV6_SVC_H
static void
replace(int role, int at)
{
  int old = svc_lookup(role);
  check(old > 0 && kill(old) == 0, at);
  for(int i = 0; i < 200; i++){
    int next = svc_lookup(role);
    if(next > 0 && next != old){
      if(role == SVC_BLOCK){
        // READY is published before the driver's last startup message.
        // A real reply orders that message before our serial evidence.
        struct ipc_msg probe = { .op = SVC_BLOCK_READ, .args = {ROOTDEV, 1, 1} };
        check(ipc_xfer(next, &probe, data, BSIZE, IPC_FROM_SERVER) == 0 &&
              probe.sender == next && probe.op == SVC_BLOCK_READ && !probe.args[0], at);
        uint magic;
        memmove(&magic, data, sizeof(magic));
        check(magic == FSMAGIC, at);
      }
      printf("replace %d %d %d %d %d\n", dev, at, role, old, next);
      return;
    }
    pause(1);
  }
  check(0, at);
}
#endif

static void
run(void)
{
  int input = open("/steps", O_RDONLY);
  check(input >= 0 && read(input, steps, sizeof(steps)) == sizeof(steps) &&
        close(input) == 0, -1);
  for(int i = 0; i < SLOTS; i++)
    fd[i] = -1;
  for(int i = 0; i < COUNT; i++){

#ifdef XV6_SVC_H
    if(i == 256 || i == 768)
      replace(SVC_FS, i);
    if(i == 512)
      replace(SVC_BLOCK, i);
#endif

    struct action s = steps[i];
    int a = s.a, b = s.b, rc = -1;
    check(a < SLOTS && b < NAMES && s.n <= sizeof(data), i);
    switch(s.op){
    case 'c':
    case 't':
    case 'o': {
      check(fd[a] == -1, i);
      int flags = s.op == 'o' ? O_RDONLY : O_RDWR | O_CREATE;
      fd[a] = open(names[b], flags | (s.op == 't' ? O_TRUNC : 0));
      rc = fd[a] >= 0 ? 0 : -1;
      break;
    }
    case 'd':
      check(fd[b] == -1, i);
      fd[b] = dup(fd[a]);
      rc = fd[b] >= 0 ? 0 : -1;
      break;
    case 'x':
      rc = close(fd[a]);
      fd[a] = -1;
      break;
    case 'u':
      rc = unlink(names[a]);
      break;
    case 'h':
      rc = link(names[a], names[b]);
      break;
    case 's': {
      struct stat st;
      rc = fstat(fd[a], &st) == 0 ? (int)st.size : -1;
      break;
    }
    case 'r':
      rc = read(fd[a], data, s.n);
      break;
    case 'w':
      for(int j = 0; j < s.n; j++)
        data[j] = (31 * i + 17 * j + dev) % 251;
      rc = write(fd[a], data, s.n);
      break;
    default:
      check(0, i);
    }
    record(rc, s.op == 'r' && rc > 0 ? rc : 0);
  }
  for(int i = 0; i < SLOTS; i++)
    if(fd[i] >= 0)
      check(close(fd[i]) == 0, COUNT);
}

static void
cold(void)
{
  for(int i = 0; i < NAMES; i++){
    int f = open(names[i], O_RDONLY);
    if(f < 0){
      record(-1, 0);
      continue;
    }
    struct stat st;
    check(fstat(f, &st) == 0, i);
    record(st.size, 0);
    for(int off = 0; off < st.size;){
      int n = read(f, data, sizeof(data));
      check(n > 0 && off + n <= st.size && used + n <= sizeof(reply), i);
      memmove(reply + used, data, n);
      used += n;
      off += n;
    }
    check(read(f, data, 1) == 0 && !close(f), i);
  }
}

int
main(int argc, char **argv)
{
  check(argc == 3, -1);
  dev = atoi(argv[2]);
  char *dirs[] = {0, "/", "/mnt", "/fat"};
  check(dev >= 1 && dev <= 3 && !chdir(dirs[dev]), -1);
  for(int i = 0; i < NAMES; i++){
    names[i][0] = 'q';
    names[i][1] = '0' + i;
  }
  char out[] = "/live0";
  if(!strcmp(argv[1], "live"))
    run();
  else {
    check(!strcmp(argv[1], "cold"), -1);
    memmove(out, "/cold0", sizeof(out));
    cold();
  }
  out[5] += dev;
  int f = open(out, O_CREATE | O_WRONLY | O_TRUNC);
  check(f >= 0 && write(f, reply, used) == used && close(f) == 0, COUNT + 1);
  printf("fsmodel %s %d bytes=%d\n", argv[1], dev, used);
  exit(0);
}
