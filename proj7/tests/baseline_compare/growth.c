// SPDX-License-Identifier: BSD-2-Clause
// One BUAA-built application per ISA, with the byte pattern ready before timing.
#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "user/user.h"

static uint words[128 * 1024 / sizeof(uint)];
static uint actual[4096 / sizeof(uint)];

static void
check(int ok)
{
  if(!ok){
    fprintf(2, "growth FAIL\n");
    exit(1);
  }
}

static void
gate(char *marker)
{
  char c;
  check(write(1, marker, strlen(marker)) == strlen(marker) &&
        read(0, &c, 1) == 1 && c == '\n');
}

int
main(int argc, char **argv)
{
  char *dirs[] = {"", "/", "/mnt", "/fat"};
  check(argc == 5);
  int dev = atoi(argv[2]), round = atoi(argv[3]), chunk = atoi(argv[4]);
  check(dev >= 1 && dev <= 3 && round >= 1 && round <= 6 && !chdir(dirs[dev]));
  check(chunk == 512 || chunk == 4096);
  char *name = chunk == 512 ? "g512" : "g4096";
  uint tag = 0xa0000000U | dev << 24 | round << 20 | (chunk == 4096) << 16;
  for(int i = 0; i < sizeof(words)/sizeof(uint); i++)
    words[i] = tag | i;

  if(!strcmp(argv[1], "run")){
    check(open(name, O_RDONLY) < 0);
    gate("READY\n");
    int fd = open(name, O_CREATE | O_RDWR);
    check(fd >= 0);
    gate("+");
    for(int pos = 0; pos < sizeof(words); pos += chunk)
      check(write(fd, (char*)words + pos, chunk) == chunk);
    check(!close(fd));
    gate("!");
  } else {
    check(!strcmp(argv[1], "check"));
    int fd = open(name, O_RDONLY);
    check(fd >= 0);
    for(int pos = 0; pos < sizeof(words); pos += chunk)
      check(read(fd, actual, chunk) == chunk && !memcmp(actual, (char*)words + pos, chunk));
    check(!read(fd, actual, 1) && !close(fd));
  }
  printf("growth %s %d %d %d PASS\n", argv[1], dev, round, chunk);
  exit(0);
}
