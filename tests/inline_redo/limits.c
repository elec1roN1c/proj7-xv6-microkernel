// Verify the transition between short overwrites, full redo and file growth.
#include "kernel/types.h"
#include "kernel/fs.h"
#include "kernel/fcntl.h"
#include "user/user.h"

static char expected[(NDIRECT + 2) * BSIZE], actual[sizeof(expected)];
static const struct { int off, len; } cases[] = {
  {0, 1}, {400, 368}, {400, 369}, {1022, 4}, {NDIRECT * BSIZE, 368},
  {(NDIRECT + 1) * BSIZE - 4, 4}, {(NDIRECT + 1) * BSIZE - 2, 4},
  {(NDIRECT + 1) * BSIZE, 4},
};

static void
check(int ok)
{
  if(!ok){
    printf("limits FAIL\n");
    exit(1);
  }
}

int
main(int argc, char **argv)
{
  int size = (NDIRECT + 1) * BSIZE;
  int cold = argc == 2 && strcmp(argv[1], "cold") == 0;
  for(int i = 0; i < size; i++)
    expected[i] = i * 7 + 3;
  if(!cold){
    int fd = open("bytes", O_CREATE | O_RDWR | O_TRUNC);
    check(fd >= 0 && write(fd, expected, size) == size && close(fd) == 0);
  }
  for(int i = 0; i < sizeof(cases) / sizeof(cases[0]); i++){
    int off = cases[i].off, n = cases[i].len;
    for(int j = 0; j < n; j++)
      expected[off + j] = i * 19 + 5 + j;
    if(cold)
      continue;
    int fd = open("bytes", O_RDWR);
    check(fd >= 0 && (!off || read(fd, actual, off) == off));
    check(write(fd, expected + off, n) == n && close(fd) == 0);
    if(off + n > size)
      size = off + n;
    fd = open("bytes", O_RDONLY);
    check(fd >= 0 && read(fd, actual, sizeof(actual)) == size);
    check(memcmp(actual, expected, size) == 0 && close(fd) == 0);
    printf("limits off=%d size=%d ok\n", off, n);
  }
  if(cold){
    int fd = open("bytes", O_RDONLY);
    size += 4;
    check(fd >= 0 && read(fd, actual, sizeof(actual)) == size);
    check(memcmp(actual, expected, size) == 0 && close(fd) == 0);
  }
  printf("limits %s PASS\n", cold ? "cold" : "live");
  exit(0);
}
