// Warm path lookup and descriptor lifecycle only. Verify contents outside timing.
#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "user/user.h"

static void
check(int ok)
{
  if(!ok){
    printf("bench FAIL\n");
    exit(1);
  }
}

static void
verify(char *path, char expect)
{
  char c;
  int fd = open(path, O_RDONLY);
  check(fd >= 0 && read(fd, &c, 1) == 1 && c == expect && close(fd) == 0);
}

// Short runs may finish before the second client gets a scheduler turn.
#define COUNT 1024
static uint ticks[COUNT];
static char hex[8 * COUNT + 1];

static void
seed(void)
{
  char *volumes[] = {"/", "/mnt", "/fat"};
  for(int i = 0; i < 3; i++){
    check(chdir(volumes[i]) == 0);
    for(int j = 0; j < 6; j++){
      if(j > 0)
        check(mkdir("d") == 0 && chdir("d") == 0);
      if(j == 0 || j == 5){
        char b = 'a' + 2*i + (j == 5);
        int fd = open("q", O_CREATE | O_WRONLY);
        check(fd >= 0 && write(fd, &b, 1) == 1 && close(fd) == 0);
      }
    }
  }
  printf("seeded\n");
}

static void
batch(char *path, int n)
{
  for(int i = 0; i < n; i++){
    uint start = uptime();
    int fd = open(path, O_RDONLY);
    ticks[i] = (uint)uptime() - start;
    check(fd >= 0 && close(fd) == 0);
  }
}

int
main(int argc, char **argv)
{
  if(argc == 2 && strcmp(argv[1], "seed") == 0){
    seed();
    exit(0);
  }
  check(argc == 4);
  int clients = atoi(argv[3]);
  check(clients == 1 || clients == 2);
  int n = COUNT / clients;
  uint span[2];
  int start[2], done[2], pid = 0, status;
  char c;
  verify(argv[1], argv[2][0]);
  if(n == COUNT / 2){
    check(pipe(start) == 0 && pipe(done) == 0 && (pid = fork()) >= 0);
    if(!pid){
      close(start[1]);
      close(done[0]);
      check(write(done[1], "r", 1) == 1 && read(start[0], &c, 1) == 1);
      span[0] = uptime();
      batch(argv[1], n);
      span[1] = uptime();
      check(write(done[1], "d", 1) == 1 && read(start[0], &c, 1) == 1);
      check(write(done[1], span, sizeof(span)) == sizeof(span));
      check(write(done[1], ticks, sizeof(ticks)/2) == sizeof(ticks)/2);
      verify(argv[1], argv[2][0]);
      exit(0);
    }
    close(start[0]);
    close(done[1]);
    check(read(done[0], &c, 1) == 1 && c == 'r');
  }

  printf("READY\n");
  check(read(0, &c, 1) == 1 && c == '\n');
  if(pid)
    check(write(start[1], "s", 1) == 1);
  span[0] = uptime();
  batch(argv[1], n);
  span[1] = uptime();
  if(pid)
    check(read(done[0], &c, 1) == 1 && c == 'd');
  check(write(1, "!", 1) == 1 && read(0, &c, 1) == 1 && c == '\n');

  if(pid){
    check(write(start[1], "a", 1) == 1);
    uint child[2];
    check(read(done[0], child, sizeof(child)) == sizeof(child));
    // Both loops must be in flight together. The low clock word may wrap.
    if((int)(span[1] - child[0]) <= 0 || (int)(child[1] - span[0]) <= 0){
      printf("serial spans %u %u %u %u\n", span[0], span[1], child[0], child[1]);
      check(0);
    }
    printf("overlap %u %u %u %u\n", span[0], span[1], child[0], child[1]);
    int pos = sizeof(ticks) / 2;
    while(pos < sizeof(ticks)){
      int got = read(done[0], (char*)ticks + pos, sizeof(ticks) - pos);
      check(got > 0);
      pos += got;
    }
    check(wait(&status) == pid && status == 0);
  }
  verify(argv[1], argv[2][0]);
  for(int i = 0; i < COUNT; i++)
    for(int j = 0; j < 8; j++)
      hex[i*8+j] = "0123456789abcdef"[(ticks[i] >> (28-4*j)) & 15];
  hex[8*COUNT] = '\n';
  check(write(1, hex, sizeof(hex)) == sizeof(hex));
  printf("verified\n");
  exit(0);
}
