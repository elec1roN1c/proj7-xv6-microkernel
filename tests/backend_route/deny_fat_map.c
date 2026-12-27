// Test kernels only. Deny pre-mapping for reads, exec and writes alike.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/riscv.h"
#include "kernel/spinlock.h"
#include "kernel/proc.h"
#include "kernel/defs.h"

int
__wrap_fat32_file_read_span(struct inode *ip, uint off, uint *block,
                           uint *start, uint *count)
{
  printf("fat map denied %d %u\n", myproc()->pid, off);
  return -1;
}
