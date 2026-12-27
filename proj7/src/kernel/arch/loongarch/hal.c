// Based on the BUAA HandsoMeOS 41290d3 port derived from xv6-loongarch-exp. See src/NOTICE.md.
#include "types.h"
#include "param.h"
#include "memlayout.h"
#include "riscv.h"
#include "spinlock.h"
#include "sleeplock.h"
#include "defs.h"
#include "fs.h"
#include "buf.h"

// Both device slots modify the same LS7A mask register.
static struct spinlock mask_lock;

void
hal_intr_init(void)
{
  initlock(&mask_lock, "irq mask");
  apicinit();
  extioiinit();
}

void
hal_intr_inithart(void)
{
}

int
hal_irq_claim(void)
{
  // EXTIOI reports pending interrupts as a bitmask.
  return extioi_claim();
}

void
hal_irq_complete(int irq)
{
  // The virtio-pci interrupt is level-triggered and routed through
  // the LS7A APIC, so it must be cleared there as well.  The UART is
  // edge-triggered and needs no APIC clear.  Every interrupt is
  // acknowledged at the EXTIOI.
  if(irq & (1UL << VIRTIO0_IRQ))
    apic_complete(1UL << VIRTIO0_IRQ);
  extioi_complete(irq);
}

void
hal_irq_mask(int irq, int mask)
{
  // A driver can acknowledge on any hart. QEMU 8.2 exposes the EXTIOI
  // window only on harts 0..3, so leave its boot routes enabled and
  // mask the source at the globally accessible LS7A controller.
  uint64 bit = 1UL << irq;
  acquire(&mask_lock);
  if(mask)
    apic_mask(bit);
  else
    apic_unmask(bit);
  release(&mask_lock);
}

void
hal_disk_init(void)
{
#ifdef USER_BLOCK
  // Discover the PCI device and assign BARs; SVC_BLOCK performs the
  // virtio queue initialization itself.
  virtio_pci_init();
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
