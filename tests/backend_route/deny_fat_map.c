// Test kernels only. Existing overwrite requests still need a kernel map.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/riscv.h"
#include "kernel/spinlock.h"
#include "kernel/proc.h"
#include "kernel/defs.h"
#include "kernel/syscall.h"

extern int __real_fat32_file_read_span(struct inode *, uint, uint *, uint *, uint *);

int
__wrap_fat32_file_read_span(struct inode *ip, uint off, uint *block,
                           uint *start, uint *count)
{
  if(myproc()->trapframe->a7 == SYS_write)
    return __real_fat32_file_read_span(ip, off, block, start, count);
  printf("fat map denied %d %u\n", myproc()->pid, off);
  return -1;
}
