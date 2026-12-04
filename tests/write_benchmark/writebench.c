#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "user/user.h"

// Each file fits one 1 KiB xv6 data block. Each write replaces one word.
enum { WORDS = 256 };
static const char *paths[] = { "/wb-a", "/wb-b" };
static const uint blank = 0xcccccccc;

static void
check(int ok, const char *reason)
{
  if(!ok){
    fprintf(2, "writebench: FAIL %s\n", reason);
    exit(1);
  }
}

static uint
word(int lane, int index)
{
  return 0xa5010000u + (lane << 12) + index;
}

static void
prepare(void)
{
  uint block[WORDS];
  for(int i = 0; i < WORDS; i++)
    block[i] = blank;
  for(int lane = 0; lane < 2; lane++){
    int fd = open(paths[lane], O_CREATE | O_TRUNC | O_WRONLY);
    check(fd >= 0 && write(fd, block, sizeof(block)) == sizeof(block), "prepare block");
    close(fd);
  }
}

static void
verify(int clients)
{
  uint block[WORDS];
  for(int lane = 0; lane < 2; lane++){
    int fd = open(paths[lane], O_RDONLY);
    check(fd >= 0 && read(fd, block, sizeof(block)) == sizeof(block), "read full block");
    int changed = lane < clients ? WORDS / clients : 0;
    for(int i = 0; i < WORDS; i++)
      check(block[i] == (i < changed ? word(lane, i) : blank), "word mismatch");
    check(read(fd, block, 1) == 0, "expected EOF");
    close(fd);
  }
}

static void
run(int clients)
{
  int gate[2], ready[2];
  check(pipe(gate) == 0 && pipe(ready) == 0, "create pipes");
  for(int lane = 0; lane < clients; lane++){
    int pid = fork();
    check(pid >= 0, "fork");
    if(pid == 0){
      close(gate[1]);
      close(ready[0]);
      int fd = open(paths[lane], O_WRONLY);
      check(fd >= 0 && write(ready[1], "r", 1) == 1, "open existing file");
      close(ready[1]);
      char token;
      check(read(gate[0], &token, 1) == 1, "start gate");
      for(int i = 0; i < WORDS / clients; i++){
        uint value = word(lane, i);
        check(write(fd, &value, sizeof(value)) == sizeof(value), "four-byte write");
      }
      close(fd);
      exit(0);
    }
  }
  close(gate[0]);
  close(ready[1]);
  char token;
  for(int i = 0; i < clients; i++)
    check(read(ready[0], &token, 1) == 1, "worker ready");
  close(ready[0]);
  int ticks = uptime();
  check(write(gate[1], "gg", clients) == clients, "release workers");
  close(gate[1]);
  for(int i = 0; i < clients; i++){
    int status;
    check(wait(&status) > 0 && status == 0, "worker exit");
  }
  printf("writebench: clients=%d writes=%d bytes=%d ticks=%d\n",
         clients, WORDS, (int)(WORDS * sizeof(uint)), uptime() - ticks);
}

int
main(int argc, char **argv)
{
  if(argc == 2 && strcmp(argv[1], "prepare") == 0){
    prepare();
    printf("writebench: prepared\n");
  } else {
    check(argc == 3 && (strcmp(argv[2], "1") == 0 || strcmp(argv[2], "2") == 0),
          "usage: writebench prepare | run 1|2 | check 1|2");
    int clients = atoi(argv[2]);
    if(strcmp(argv[1], "run") == 0)
      run(clients);
    else {
      check(strcmp(argv[1], "check") == 0, "unknown command");
      verify(clients);
      printf("writebench: verified clients=%d\n", clients);
    }
  }
  exit(0);
}
