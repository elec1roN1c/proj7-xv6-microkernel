#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "user/user.h"

#define FIXTURE "/b-read-benchmark"
#define FILE_BYTES (16 * 1024)
#define MIN_READ 512

static char data[1024];

static void
fail(const char *stage)
{
  fprintf(2, "vfsbench: FAIL %s\n", stage);
  exit(1);
}

static void
prepare(void)
{
  int fd = open(FIXTURE, O_WRONLY | O_CREATE | O_TRUNC);
  if(fd < 0)
    fail("prepare open");
  for(int off = 0; off < FILE_BYTES; off += MIN_READ){
    memset(data, 31 + off / MIN_READ, MIN_READ);
    if(write(fd, data, MIN_READ) != MIN_READ)
      fail("prepare write");
  }
  close(fd);
  printf("vfsbench: fixture ready\n");
}

static void
scan(int size, int verify)
{
  int fd = open(FIXTURE, O_RDONLY);
  if(fd < 0)
    fail("read open");
  for(int off = 0; off < FILE_BYTES; off += size){
    if(read(fd, data, size) != size)
      fail("short read");
    if(verify){
      for(int i = 0; i < size; i++){
        if(data[i] != 31 + (off + i) / MIN_READ)
          fail("fixture contents");
      }
    }
  }
  if(read(fd, data, size) != 0)
    fail("EOF");
  close(fd);
}

int
main(int argc, char **argv)
{
  if(argc == 2 && strcmp(argv[1], "prepare") == 0){
    prepare();
    exit(0);
  }
  if(argc != 3)
    fail("usage: vfsbench prepare | vfsbench CHUNK SCANS");
  int size = atoi(argv[1]);
  int scans = atoi(argv[2]);
  if((size != 512 && size != 1024) || scans < 1)
    fail("invalid workload");

  scan(size, 1);
  int start = uptime();
  for(int i = 0; i < scans; i++)
    scan(size, 0);
  int ticks = uptime() - start;
  printf("vfsbench: PASS bytes_per_scan=%d chunk=%d scans=%d ticks=%d\n",
         FILE_BYTES, size, scans, ticks);
  exit(0);
}
