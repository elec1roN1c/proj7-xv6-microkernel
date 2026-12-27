// Test-only journal probe. No user RPCs, admission or offset settlement here.
#include "kernel/types.h"
#include "kernel/riscv.h"
#include "kernel/defs.h"
#include "kernel/param.h"
#include "kernel/spinlock.h"
#include "kernel/sleeplock.h"
#include "kernel/fs.h"
#include "kernel/file.h"
#include "kernel/stat.h"
#include "kernel/buf.h"

extern int consoleread(int, uint64, int);
static char window;
static struct record {
  uint magic, state;
  uint64 id;
  uint ino, off, size;
  int result;
} records[2];
_Static_assert(sizeof(struct record) == 32, "receipt size");

static void
stop(char where)
{
  printf("batch stopped %c\n", where);
  for(;;)
    yield();
}

void
journal_test_cut(char point)
{
  if(window == point)
    stop(point);
}

static void
stage(int i, int shared, int slot)
{
  struct inode *ip = namei(shared || !i ? "/left" : "/right");
  uint off = shared && i ? 4 : 0;
  uint n = i ? 3 : 4;
  if(!ip)
    panic("batch file");
  ilock(ip);
  if(ip->type != T_FILE || !ip->addrs[0] || ip->size != 13 ||
     writei(ip, 0, (uint64)(i ? "BBB" : "AAAA"), off, n) != n)
    panic("batch fixture");
  uint64 id = shared || !i ? (1UL << 32) + i + 1 : (2UL << 32) + 1;
  records[i] = (struct record){0x31525746, 1, id, ip->inum, off, n, n};
  printf("batch lane %d ino %u block %u\n", i, ip->inum, ip->addrs[0]);
  iunlockput(ip);
  struct buf *bp = bread(ROOTDEV, 1);
  memmove(bp->data + 64 + slot * sizeof(struct record), &records[i], sizeof(struct record));
  log_write(bp);
  brelse(bp);
}

static void
ack(int i, int slot)
{
  begin_op_exclusive();
  struct buf *bp = bread(ROOTDEV, 1);
  uchar *p = bp->data + 64 + slot * sizeof(struct record);
  if(memcmp(p, &records[i], sizeof(struct record)))
    panic("batch wrong identity");
  p[4] = 2;
  bwrite(bp);
  brelse(bp);
  end_op();
}

void
journal_test_run(void)
{
  char cmd[3];
  printf("batch ready\n");
  if(consoleread(0, (uint64)cmd, 3) != 3 || cmd[2] != '\n')
    panic("batch command");
  int shared = cmd[0] == 's';
  window = cmd[1];
  begin_op_exclusive();
  stage(0, shared, 0);
  if(window == 't'){  // Sequential single-slot control.
    end_op();
    ack(0, 0);
    begin_op_exclusive();
    stage(1, shared, 0);
    end_op();
    ack(1, 0);
  } else {
    stage(1, shared, window == 'n' ? 0 : 1);  // n deliberately overwrites slot zero.
    end_op();
    if(window == 'l' || window == 'd')
      ack(0, 0);
    if(window == 'r' || window == 'd')
      ack(1, 1);
  }
  stop('f');
}
