// SPDX-License-Identifier: BSD-2-Clause
// Based on BUAA HandsoMeOS 41290d3. See src/NOTICE.md.
#include "types.h"
#include "param.h"
#include "memlayout.h"
#include "riscv.h"
#include "spinlock.h"
#include "sleeplock.h"
#include "defs.h"
#include "fs.h"
#include "buf.h"

void
hal_intr_init(void)
{
  plicinit();
}

void
hal_intr_inithart(void)
{
  plicinithart();
}

int
hal_irq_claim(void)
{
  return plic_claim();
}

void
hal_irq_complete(int irq)
{
  plic_complete(irq);
}

void
hal_irq_mask(int irq, int mask)
{
  if(mask)
    plic_mask(irq);
  else
    plic_unmask(irq);
}

void
hal_disk_init(void)
{
#ifdef USER_BLOCK
  // SVC_BLOCK owns the device and performs its own virtio-mmio init.
#else
  virtio_disk_init();
#endif
}

void
hal_disk_rw(struct buf *b, int write)
{
#ifdef USER_BLOCK
  block_rpc(b, write);
#else
  virtio_disk_rw(b, write);
#endif
}
