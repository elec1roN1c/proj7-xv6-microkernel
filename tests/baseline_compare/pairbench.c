// The BUAA comparison builds the ordinary workload with the original library.
// The opt-in ticket cost experiment builds one dual-capable client for both paths.
#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "user/user.h"
#ifdef PROJ7_DUAL_RECEIPTS
#include "kernel/ticket.h"
static int tracked;
#endif

enum { K = 1024, HOT = 16*K, STREAM = 128*K, LARGE = 64*K };
static char buf[K];
static char *dest[] = {"wb-a", "wb-b"};

static void
check(int ok)
{
  if(!ok){
    fprintf(2, "pairbench FAIL\n");
    exit(1);
  }
}

static void
seed(char *path, int bytes)
{
  int fd = open(path, O_CREATE|O_WRONLY|O_TRUNC);
  check(fd >= 0);
  for(int i = 0; i < bytes/K; i++){
    memset(buf, 1+i%100, K);
    check(write(fd, buf, K) == K);
  }
  check(close(fd) == 0);
}

static void
scan(int cold, int chunk, int verify)
{
  int fd = open(cold ? "stream" : "hot", O_RDONLY);
  check(fd >= 0);
  for(int i = 0; i < (cold ? STREAM : HOT); i += chunk){
    check(read(fd, buf, chunk) == chunk);
    int expected = 1+(i/K)%100;
    check(buf[0] == expected && buf[chunk-1] == expected);
    if(verify)
      for(int j = 0; j < chunk; j++)
        check(buf[j] == expected);
  }
  check(read(fd, buf, 1) == 0 && close(fd) == 0);
}

static uint
pattern(int lane, int index)
{
  return 0xa5010000u + (lane << 20) + index;
}

static void
verify_disk(int chunk, int clients)
{
  uint words[K/4];
  for(int lane = 0; lane < 2; lane++){
    int fd = open(dest[lane], O_RDONLY);
    check(fd >= 0);
    for(int block = 0; block < LARGE/K; block++){
      check(read(fd, words, K) == K);
      for(int i = 0; i < K/4; i++){
        int index = block*(K/4)+i;
        uint blank = 0x01010101u * (block+1);
        int changed = lane < clients && (chunk == K || index < 256/clients);
        check(words[i] == (changed ? pattern(lane, index) : blank));
      }
    }
    check(read(fd, words, 1) == 0 && close(fd) == 0);
  }
}

static void
worker(int lane, int clients, int chunk, int scans, int ready, int gate)
{
  uint words[K/4];
  int fd = -1;
  if(scans < 0){
    fd = open(dest[lane], O_WRONLY);
    check(fd >= 0);
  } else if(scans > 0){
    scan(0, chunk, 1);
  }
  char token;
  check(write(ready, "r", 1) == 1 && read(gate, &token, 1) == 1);
  if(scans < 0){
    int n = chunk == K ? LARGE/K : 256/clients;
    for(int i = 0; i < n; i++){
      for(int j = 0; j < chunk/4; j++)
        words[j] = pattern(lane, i*(chunk/4)+j);
#ifdef PROJ7_DUAL_RECEIPTS
      if(tracked){
        struct fs_ticket t = { .client = 1 + lane*256 + i, .offset = i*4, .count = 4 };
        check(fs_ticket(fd, TICKET_PREPARE, &t, 0) == 0);
        check(fs_ticket(fd, TICKET_SUBMIT, &t, words) == 4);
        check(fs_ticket(fd, TICKET_STATUS, &t, 0) == 4 && t.state == RECEIPT_COMMITTED);
        check(fs_ticket(fd, TICKET_ACK, &t, 0) == 4);
        continue;
      }
#endif
      check(write(fd, words, chunk) == chunk);
    }
    check(close(fd) == 0);
  } else if(scans == 0){
    scan(1, chunk, 0);
  } else {
    for(int i = 0; i < scans/clients; i++)
      scan(0, chunk, 0);
  }
  exit(0);
}

int
main(int argc, char **argv)
{
  if(argc == 2 && !strcmp(argv[1], "seed")){
    seed("hot", HOT);
    seed("stream", STREAM);
    seed(dest[0], LARGE);
    seed(dest[1], LARGE);
    printf("seeded\n");
    exit(0);
  }
  check(argc == 4);
  int chunk = atoi(argv[2]), clients = atoi(argv[3]);
  check((clients == 1 || clients == 2) && (chunk == 4 || chunk == 512 || chunk == K));
  if(!strcmp(argv[1], "check")){
    verify_disk(chunk, clients);
    printf("checked\n");
    exit(0);
  }
  int scans = !strcmp(argv[1], "write") ? -1 : !strcmp(argv[1], "cold") ? 0 : 128;
#ifdef PROJ7_DUAL_RECEIPTS
  tracked = !strcmp(argv[1], "ticket");
  if(tracked){
    check(chunk == 4);
    scans = -1;
  }
#endif
  int gate[2], ready[2], status;
  check(pipe(gate) == 0 && pipe(ready) == 0);
  for(int lane = 0; lane < clients; lane++){
    int pid = fork();
    check(pid >= 0);
    if(pid == 0){
      close(gate[1]);
      close(ready[0]);
      worker(lane, clients, chunk, scans, ready[1], gate[0]);
    }
  }
  close(ready[1]);
  close(gate[0]);
  char token;
  for(int i = 0; i < clients; i++)
    check(read(ready[0], &token, 1) == 1);
  check(write(1, "READY\n", 6) == 6);
  check(read(0, &token, 1) == 1 && token == '\n');
  check(write(gate[1], "gg", clients) == clients);
  for(int i = 0; i < clients; i++)
    check(wait(&status) > 0 && status == 0);
  check(write(1, "!", 1) == 1);
  check(read(0, &token, 1) == 1 && token == '\n');
  if(scans == 0)
    scan(1, chunk, 1);
  printf(" verified\n");
  exit(0);
}
