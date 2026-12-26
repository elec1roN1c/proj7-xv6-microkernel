// SPDX-License-Identifier: BSD-2-Clause
// Only one application issues unlink. Synchronization is the real IPC call.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/riscv.h"
#include "kernel/spinlock.h"
#include "kernel/proc.h"
#include "kernel/defs.h"
#include "kernel/ipc.h"
#include "kernel/svc.h"
#include "kernel/fs.h"
#include "kernel/fatorphan.h"

extern uint64 __real_sys_unlink(void);
extern uint64 __real_sys_ipc_reply(void);
extern int __real_block_write_bytes(uint, uint, uchar*, uint);
extern void __real_log_write(struct buf*);

static int watch, edits, slot[4], empty[4], failed;
static struct fat_orphan_disk before, observed;
static int records;

static void
read_record(struct fat_orphan_disk *d)
{
  if(block_read_bytes(FAT32DEV, FAT_ORPHAN_BLOCK * BSIZE, (uchar*)d, sizeof(*d)) != sizeof(*d))
    panic("ns: read orphan record");
}

uint64
__wrap_sys_unlink(void)
{
  char path[MAXPATH];
  int n = argstr(0, path, sizeof(path));
  if(n < 5)
    return __real_sys_unlink();
  int file = !strncmp(path + n - 5, "/keep", 5);
  if(!file && strncmp(path + n - 5, "/gone", 5))
    return __real_sys_unlink();
  edits = records = 0;
  int prior = failed;
  watch = file ? 1 : 2;
  uint64 result = __real_sys_unlink();
  if(failed != prior){
    read_record(&observed);
    if(records != 2 || memcmp(&before, &observed, sizeof(before)))
      panic("ns: orphan rollback");
    printf("ns orphan rollback %d verified\n", records);
  }
  printf("ns end %d %ld %d\n", watch, (long)result, edits);
  watch = 0;
  return result;
}

uint64
__wrap_sys_ipc_reply(void)
{
  struct proc *p = myproc();
  struct ipc_msg m;
  uint64 addr;
  argaddr(0, &addr);
  if(!watch || svc_role(p) != SVC_FS || copyin(p->pagetable, (char*)&m, addr, sizeof(m)) ||
     (m.op != SVC_FS_UNLINK_SLOT && m.op != SVC_FS_EMPTY))
    return __real_sys_ipc_reply();
  int dev = m.args[2];
  if(dev < 1 || dev > 3)
    panic("ns: device");
  int step = 0;
  if(watch == 1 && m.op == SVC_FS_UNLINK_SLOT)
    step = ++slot[dev];
  if(m.op == SVC_FS_EMPTY && m.args[3])
    step = ++empty[dev];
  printf("ns reply %d %d %d %lu %d %lu %d\n", p->pid, m.sender, m.op, m.token, dev, m.args[3], step);
  if(step == 3)
    kexit(1);
  if(step == 1 || step == 2){
    if(m.op == SVC_FS_EMPTY){
      if(step == 1)
        m.args[1] ^= 1UL << 32;
      else
        m.args[3] = 2;
    } else
      m.args[3] ^= step == 1 ? 16 : 1UL << 32;
    if(copyout(p->pagetable, addr, (char*)&m, sizeof(m)))
      panic("ns: inject");
  }
  return __real_sys_ipc_reply();
}

void
__wrap_log_write(struct buf *bp)
{
  if(watch)
    edits++;
  __real_log_write(bp);
}

int
__wrap_block_write_bytes(uint dev, uint off, uchar *data, uint n)
{
  if(watch == 2 && dev == FAT32DEV && off == FAT_ORPHAN_BLOCK * BSIZE && n == sizeof(before)){
    if(!records)
      read_record(&before);
    records++;
  }
  if(watch == 2 && dev == FAT32DEV && n == 32 && data[0] == 0xe5 && !failed){
    read_record(&observed);
    struct fat_orphans *s = &observed.state;
    uint head = ((uint)data[21] << 24) | (data[20] << 16) | (data[27] << 8) | data[26];
    if(records != 1 || !fat_orphans_valid(&observed, FAT32_BLOCKS * 2 - 2080) ||
       !s->removing || s->entry != off || s->head[s->removing-1] != head)
      panic("ns: orphan intent");
    failed = 1;
    printf("ns refused tombstone\n");
    return -1;
  }
  if(watch)
    edits++;
  return __real_block_write_bytes(dev, off, data, n);
}
