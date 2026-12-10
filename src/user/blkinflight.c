// Test-only client for block-service generation changes while a block
// request is in flight.  The test build of svcblock honors SVC_BLOCK_ARM
// and exits at one of four points:
//   1 before the available index is published;
//   2 after the available index is published but before dev_kick;
//   3 after dev_kick (the device has the request);
//   4 after a successful completion and device ack, before the IPC reply.
//
// Read scenarios read the same known block (xv6 superblock) after the
// replacement generation is ready.  Write scenarios use the last FAT32
// block as a scratch block, with a pattern unique to each point, write
// a fresh pattern after replacement, and read it back.  The test build
// relaxes the kernel-origin write admission only inside the injected
// copy; production keeps it.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/fs.h"
#include "kernel/ipc.h"
#include "kernel/svc.h"
#include "user/user.h"

#define SCRATCH_DEV FAT32DEV
#define SCRATCH_BLK (FAT32_BLOCKS - 1)
#define POINTS 4

static int
findblock(int old)
{
  for(int i = 0; i < 500; i++){
    int pid = svc_lookup(SVC_BLOCK);
    if(pid > 0 && pid != old)
      return pid;
    pause(1);
  }
  return -1;
}

static int
arm(int pid, int point)
{
  struct ipc_msg m;
  memset(&m, 0, sizeof(m));
  m.op = SVC_BLOCK_ARM;
  m.args[0] = point;
  if(ipc_call(pid, &m) < 0)
    return -1;
  return (int)m.args[0];
}

static int
readblock(int pid, int dev, uint blockno, char *buf)
{
  struct ipc_msg m;
  memset(&m, 0, sizeof(m));
  m.op = SVC_BLOCK_READ;
  m.args[0] = dev;
  m.args[1] = blockno;
  m.args[2] = 1;
  if(ipc_xfer(pid, &m, buf, BSIZE, IPC_FROM_SERVER) < 0)
    return -1;
  return (int)m.args[0];
}

static int
writeblock(int pid, int dev, uint blockno, char *buf)
{
  struct ipc_msg m;
  memset(&m, 0, sizeof(m));
  m.op = SVC_BLOCK_WRITE;
  m.args[0] = dev;
  m.args[1] = blockno;
  m.args[2] = 1;
  if(ipc_xfer(pid, &m, buf, BSIZE, IPC_TO_SERVER) < 0)
    return -1;
  return (int)m.args[0];
}

static void
fill(char *buf, int seed)
{
  for(int i = 0; i < BSIZE; i++)
    buf[i] = (char)(seed + i);
}

static int
readpoint(int point)
{
  char buf[BSIZE];
  int old = findblock(-1);
  if(old < 0 || arm(old, point) < 0)
    return -1;

  int rc = readblock(old, ROOTDEV, 1, buf);
  if(rc >= 0)
    return -1;

  int now = findblock(old);
  if(now < 0 || readblock(now, ROOTDEV, 1, buf) < 0 ||
     ((struct superblock*)buf)->magic != 0x10203040)
    return -1;
  printf("blkinflight: read point=%d old=%d new=%d magic=0x%x\n",
         point, old, now, ((struct superblock*)buf)->magic);
  return 0;
}

static int
writepoint(int point)
{
  char wbuf[BSIZE], rbuf[BSIZE];
  int old = findblock(-1);
  if(old < 0 || arm(old, point) < 0)
    return -1;

  fill(wbuf, 0x5a + point);
  if(writeblock(old, SCRATCH_DEV, SCRATCH_BLK, wbuf) >= 0)
    return -1;

  int now = findblock(old);
  if(now < 0)
    return -1;

  // The in-flight request's outcome is unknown; write a fresh pattern
  // through the replacement and verify the same block reads back.
  // The pattern is unique per point so data left by an earlier point
  // cannot make a missing write look successful.
  fill(wbuf, 0xa5 + point);
  if(readblock(now, SCRATCH_DEV, SCRATCH_BLK, rbuf) < 0)
    return -1;
  if(memcmp(rbuf, wbuf, BSIZE) == 0)
    return -1; // the block already held this point's expected pattern
  if(writeblock(now, SCRATCH_DEV, SCRATCH_BLK, wbuf) < 0 ||
     readblock(now, SCRATCH_DEV, SCRATCH_BLK, rbuf) < 0)
    return -1;
  if(memcmp(wbuf, rbuf, BSIZE) != 0)
    return -1;

  printf("blkinflight: write point=%d old=%d new=%d block=%d\n",
         point, old, now, SCRATCH_BLK);
  return 0;
}

int
main(void)
{
  for(int point = 1; point <= POINTS; point++)
    if(readpoint(point) < 0){
      printf("blkinflight: read point=%d failed\n", point);
      exit(1);
    }

  for(int point = 1; point <= POINTS; point++)
    if(writepoint(point) < 0){
      printf("blkinflight: write point=%d failed\n", point);
      exit(1);
    }

  printf("blkinflight: PASS\n");
  exit(0);
}
