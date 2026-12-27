// SPDX-License-Identifier: BSD-2-Clause
// Test kernel only. The guest toggles stops around unlink, growth, last
// close or a cold mount. Wait only after the device completed a FAT write.
#include "kernel/types.h"
#include "kernel/riscv.h"
#include "kernel/defs.h"
#include "kernel/param.h"
#include "kernel/spinlock.h"
#include "kernel/sleeplock.h"
#include "kernel/fs.h"
#include "kernel/buf.h"

uint64 __real_sys_getpid(void);
void __real_hal_disk_rw(struct buf*, int);
int consoleread(int, uint64, int);
static int enabled;
static uint number;

uint64
__wrap_sys_getpid(void)
{
  __atomic_xor_fetch(&enabled, 1, __ATOMIC_SEQ_CST);
  return __real_sys_getpid();
}

void
__wrap_hal_disk_rw(struct buf *b, int write)
{
  __real_hal_disk_rw(b, write);
  if(write && b->dev == FAT32DEV && __atomic_load_n(&enabled, __ATOMIC_ACQUIRE)){
    char buf[2];
    printf("orphan disk %d %d\n", ++number, b->blockno);
    if(consoleread(0, (uint64)buf, 2) != 2 || buf[0] != 'g' || buf[1] != '\n')
      panic("orphan resume");
  }
}
