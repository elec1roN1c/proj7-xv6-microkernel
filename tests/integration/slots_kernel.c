// Only the private kernel-journal-recovery build exposes this test adapter.
#include "kernel/types.h"
#include "kernel/riscv.h"
#include "kernel/defs.h"
#include "kernel/param.h"
#include "kernel/spinlock.h"
#include "kernel/proc.h"

uint64
sys_journal_write_test(void)
{
  int fd, off, count, op, expected;
  uint64 id;
  argint(0, &fd);
  argaddr(1, &id);
  argint(2, &off);
  argint(3, &count);
  argint(4, &op);
  argint(5, &expected);
  if(fd < 0 || fd >= NOFILE || !myproc()->ofile[fd])
    return -1;
  return fs_recover_receipt(myproc()->ofile[fd], id, off, count, op, expected);
}
