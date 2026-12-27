// SPDX-License-Identifier: BSD-2-Clause
// Based on BUAA HandsoMeOS 41290d3. See src/NOTICE.md.
#include "types.h"
#include "riscv.h"
#include "defs.h"
#include "spinlock.h"
#include "sleeplock.h"
#include "fs.h"
#include "buf.h"
#include "param.h"
#include "proc.h"
#include "svc.h"

// Keep the existing buffer cache coherent while writes are still in the kernel.
uint64
sys_fs_read_block(void)
{
  int block, dev;
  uint64 dst;
  argint(0, &block);
  argaddr(1, &dst);
  argint(2, &dev);
  // Only FAT32 needs its boot record at block zero to locate the FAT.
  if(svc_lookup(SVC_FS) != myproc()->pid || block < 0 ||
     (block == 0 && dev != FAT32DEV) ||
     !((dev == ROOTDEV && block < FSSIZE) ||
       (dev == EXT2DEV && block < EXT2SIZE) ||
       (dev == FAT32DEV && block < FAT32_BLOCKS)))
    return -1;

  struct buf *bp = bread(dev, block);
  int result = copyout(myproc()->pagetable, dst, (char *)bp->data, BSIZE);
  brelse(bp);
  // Reading the FAT32 boot record also versions the service's cursors.
  if(!result && block == 0)
    return fs_volume_epoch(dev);
  return result;
}

static uint
block_min(uint a, uint b)
{
  return a < b ? a : b;
}

int
block_read_bytes(uint dev, uint off, uchar *dst, uint n)
{
  struct buf *bp;
  uint m, tot;

  if(dst == 0 && n != 0)
    return -1;

  for(tot = 0; tot < n; tot += m, off += m){
    bp = bread(dev, off / BSIZE);
    m = block_min(n - tot, BSIZE - off % BSIZE);
    memmove(dst + tot, bp->data + off % BSIZE, m);
    brelse(bp);
  }

  return tot;
}

int
block_write_bytes(uint dev, uint off, uchar *src, uint n)
{
  struct buf *bp;
  uint m, tot;

  if(src == 0 && n != 0)
    return -1;

  for(tot = 0; tot < n; tot += m, off += m){
    bp = bread(dev, off / BSIZE);
    m = block_min(n - tot, BSIZE - off % BSIZE);
    memmove(bp->data + off % BSIZE, src + tot, m);
    bwrite(bp);
    brelse(bp);
  }

  return tot;
}
