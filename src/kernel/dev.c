#include "types.h"
#include "param.h"
#include "memlayout.h"
#include "riscv.h"
#include "spinlock.h"
#include "proc.h"
#include "defs.h"
#include "dev.h"
#include "virtio.h"
#include "svc.h"

// The kernel keeps only the device-independent lifecycle here.  A user
// service owns the device protocol; this file maps its register window
// and DMA arena, turns interrupts into events, and resets the device
// before a replacement generation starts.

struct devslot {
  struct spinlock lock;
  int dev;
  int irq;
  uint64 mmio_pa;
  uint64 mmio_size;
  uint64 mmio_va;
  uint32 mmio_off;
  uint64 common_off;
  uint32 notify_mult;
  uint32 device_off;
  uint64 dma_va;
  int dma_pages;
  void *dma[DEV_DMA_PAGES];
  uint64 dma_pa[DEV_DMA_PAGES];
  int owned_pid;
  volatile int ever_owned;
  int mapped;
  int masked;
  uint32 events;
  int inflight;
};

static struct devslot slots[DEV_MAX];
static int dev_ready;

static uint64
kpa(void *p)
{
#ifdef ARCH_LOONGARCH
  return ((uint64)p) & ~DMWIN_MASK;
#else
  return (uint64)p;
#endif
}

static int
devrole(int dev)
{
  if(dev == DEV_BLOCK)
    return SVC_BLOCK;
  if(dev == DEV_CONSOLE)
    return SVC_CONSOLE;
  return -1;
}

static int
mapdev(pagetable_t pt, uint64 va, uint64 pa, uint64 size)
{
#ifdef ARCH_LOONGARCH
  return mappages(pt, va, size, pa,
                  PTE_P|PTE_W|PTE_PLV|PTE_MAT|PTE_D|PTE_NX);
#else
  return mappages(pt, va, size, pa, PTE_R|PTE_W|PTE_U);
#endif
}

static void
unmapdev(pagetable_t pt, uint64 va, uint64 size)
{
  if(size)
    uvmunmap(pt, va, size / PGSIZE, 0);
}

static uint32
resetstatus(struct devslot *s)
{
#ifdef ARCH_LOONGARCH
  (void)s;
  return virtio_pci_get_status();
#else
  return *(volatile uint32*)(s->mmio_pa + VIRTIO_MMIO_STATUS);
#endif
}

static void
resetdevice(struct devslot *s)
{
  if(s->dev != DEV_BLOCK)
    return;
#ifdef ARCH_LOONGARCH
  virtio_pci_set_status(0);
#else
  *(volatile uint32*)(s->mmio_pa + VIRTIO_MMIO_STATUS) = 0;
#endif
  for(int i = 0; i < 1000000; i++)
    if(resetstatus(s) == 0)
      return;

  // Keep the DMA pages with the old generation until the device releases them.
  printf("dev: reset delayed, retaining DMA for device %d\n", s->dev);
  while(resetstatus(s) != 0)
    sleep(&ticks, &s->lock);
}

static void
notifydevice(struct devslot *s)
{
  if(s->dev != DEV_BLOCK)
    return;
#ifdef ARCH_LOONGARCH
  (void)s;
  virtio_pci_notify(0);
#else
  *(volatile uint32*)(s->mmio_pa + VIRTIO_MMIO_QUEUE_NOTIFY) = 0;
#endif
}

void
dev_init(void)
{
  for(int i = 0; i < DEV_MAX; i++){
    struct devslot *s = &slots[i];
    memset(s, 0, sizeof(*s));
    initlock(&s->lock, "dev");
    s->dev = i;
    s->dma_pages = i == DEV_BLOCK ? DEV_DMA_PAGES : 0;
    s->mmio_va = MAXVA - 0x200000;
    s->dma_va = MAXVA - 0x400000;
  }

  // The console service owns the UART register window: input, line
  // editing and output all go through the service.  The kernel keeps
  // only a bounded output ring and the panic/early-boot fallback.
  {
    struct devslot *c = &slots[DEV_CONSOLE];
    c->irq = UART0_IRQ;
#ifdef ARCH_LOONGARCH
    c->mmio_pa = ((uint64)UART0) & ~DMWIN_MASK;
#else
    c->mmio_pa = UART0;
#endif
    // The 16550 lives inside a page; user mappings are page-granular,
    // so expose the in-page offset separately.
    c->mmio_off = c->mmio_pa & (PGSIZE - 1);
    c->mmio_pa -= c->mmio_off;
    c->mmio_size = PGSIZE;
  }

#ifdef USER_BLOCK
#ifdef ARCH_LOONGARCH
  {
    struct devslot *s = &slots[DEV_BLOCK];
    s->irq = VIRTIO0_IRQ;
    virtio_pci_window(&s->mmio_pa, &s->mmio_size, &s->device_off);
    s->mmio_size = PGROUNDUP(s->mmio_size);
    s->common_off = virtio_pci_common_pa() - s->mmio_pa;
    s->notify_mult = virtio_pci_notify_mult();
  }
#else
  {
    struct devslot *s = &slots[DEV_BLOCK];
    s->irq = VIRTIO0_IRQ;
    s->mmio_pa = VIRTIO0;
    s->mmio_size = PGSIZE;
  }
#endif
  for(int d = 0; d < DEV_MAX; d++){
    struct devslot *s = &slots[d];
    for(int i = 0; i < s->dma_pages; i++){
      s->dma[i] = kalloc();
      if(!s->dma[i])
        panic("dev dma");
      memset(s->dma[i], 0, PGSIZE);
      s->dma_pa[i] = kpa(s->dma[i]);
    }
  }
#endif
  dev_ready = 1;
}

// Called from svc_exit after the endpoint is retired.  The device must
// stop touching the old queues before a replacement generation maps
// them again.
void
dev_release(struct proc *p)
{
  for(int i = 0; i < DEV_MAX; i++){
    struct devslot *s = &slots[i];
    acquire(&s->lock);
    if(s->owned_pid != p->pid){
      release(&s->lock);
      continue;
    }
    if(!s->masked){
      hal_irq_mask(s->irq, 1);
      s->masked = 1;
    }
    resetdevice(s);
    for(int j = 0; j < s->dma_pages; j++)
      if(s->dma[j])
        memset(s->dma[j], 0, PGSIZE);
    s->events = 0;
    s->inflight = 0;
    s->owned_pid = 0;
    unmapdev(p->pagetable, s->mmio_va, s->mmio_size);
    unmapdev(p->pagetable, s->dma_va, s->dma_pages * PGSIZE);
    s->mapped = 0;
    release(&s->lock);
  }
}

int
dev_ever_owned(int dev)
{
  if(dev < 0 || dev >= DEV_MAX)
    return 0;
  return __atomic_load_n(&slots[dev].ever_owned, __ATOMIC_ACQUIRE);
}

// Backstop for the LoongArch INTx chain, which can swallow a completion
// interrupt.  The timer does not use that chain, so it posts a poll
// event while a request is in flight and no interrupt is pending.  The
// service rechecks the used ring; the kernel never reads the queue.
void
dev_watchdog(void)
{
  if(!dev_ready)
    return;
  struct devslot *s = &slots[DEV_BLOCK];
  acquire(&s->lock);
  if(s->owned_pid && s->inflight && !(s->events & DEV_EV_IRQ)){
    s->events |= DEV_EV_IRQ;
    wakeup(s);
  }
  release(&s->lock);
}

// Kernel console output is buffered while the console service owns the
// UART; this wakes the current generation to drain it.
void
dev_klog_post(void)
{
  if(!dev_ready)
    return;
  struct devslot *s = &slots[DEV_CONSOLE];
  acquire(&s->lock);
  if(s->owned_pid){
    s->events |= DEV_EV_KLOG;
    wakeup(s);
  }
  release(&s->lock);
}

void
dev_irq_post(int dev)
{
  if(!dev_ready || dev < 0 || dev >= DEV_MAX)
    return;
  struct devslot *s = &slots[dev];
  acquire(&s->lock);
  // The UART is edge-triggered on LoongArch: masking it while the
  // service runs would drop the next character's edge.  Keep it
  // enabled and let repeated RX interrupts re-post the event; the
  // line is only masked when the service dies.
  if(dev != DEV_CONSOLE && !s->masked){
    hal_irq_mask(s->irq, 1);
    s->masked = 1;
  }
  s->events |= DEV_EV_IRQ;
  wakeup(s);
  release(&s->lock);
}

uint64
sys_dev_map(void)
{
  int dev;
  uint64 addr;
  struct dev_info info;
  argint(0, &dev);
  argaddr(1, &addr);
  if(dev < 0 || dev >= DEV_MAX || !addr)
    return -1;
  struct proc *p = myproc();
  if(svc_role(p) != devrole(dev))
    return -1;

  struct devslot *s = &slots[dev];
  acquire(&s->lock);
  if(s->owned_pid && s->owned_pid != p->pid){
    release(&s->lock);
    return -1;
  }
  if(!s->mmio_size){
    release(&s->lock);
    return -1;
  }
  if(!s->mapped){
    int mapped_dma = 0;
    if(mapdev(p->pagetable, s->mmio_va, s->mmio_pa, s->mmio_size) < 0)
      goto bad;
    for(int i = 0; i < s->dma_pages; i++){
      if(mapdev(p->pagetable, s->dma_va + (uint64)i*PGSIZE,
                s->dma_pa[i], PGSIZE) < 0)
        goto bad;
      mapped_dma = i + 1;
    }
    s->mapped = 1;
    s->owned_pid = p->pid;
    __atomic_store_n(&s->ever_owned, 1, __ATOMIC_RELEASE);
    s->events = 0;
    s->inflight = 0;
    goto fill;
  bad:
    unmapdev(p->pagetable, s->mmio_va, s->mmio_size);
    if(mapped_dma)
      unmapdev(p->pagetable, s->dma_va, (uint64)mapped_dma*PGSIZE);
    release(&s->lock);
    return -1;
  }
  s->owned_pid = p->pid;
  __atomic_store_n(&s->ever_owned, 1, __ATOMIC_RELEASE);

fill:
  // The previous generation died with the line masked.  Its device was
  // reset before the replacement mapped it, so re-enable the line now:
  // the replacement's first completion must reach the kernel.
  if(s->masked){
    hal_irq_mask(s->irq, 0);
    s->masked = 0;
  }
  memset(&info, 0, sizeof(info));
  info.mmio_va = s->mmio_va;
  info.mmio_off = s->mmio_off;
  info.mmio_size = s->mmio_size;
  info.dma_va = s->dma_va;
  info.dma_pages = s->dma_pages;
  info.irq = s->irq;
  info.common_off = s->common_off;
  info.notify_mult = s->notify_mult;
  info.device_off = s->device_off;
  for(int i = 0; i < s->dma_pages; i++)
    info.dma_pa[i] = s->dma_pa[i];
  release(&s->lock);

  if(copyout(p->pagetable, addr, (char*)&info, sizeof(info)) < 0)
    return -1;
  return 0;
}

uint64
sys_dev_kick(void)
{
  int dev;
  argint(0, &dev);
  if(dev < 0 || dev >= DEV_MAX)
    return -1;
  struct proc *p = myproc();
  struct devslot *s = &slots[dev];
  acquire(&s->lock);
  if(s->owned_pid != p->pid || !s->mapped){
    release(&s->lock);
    return -1;
  }
  notifydevice(s);
  s->inflight = 1;
  release(&s->lock);
  return 0;
}

uint64
sys_dev_wait(void)
{
  int dev;
  argint(0, &dev);
  if(dev < 0 || dev >= DEV_MAX)
    return -1;
  struct devslot *s = &slots[dev];
  acquire(&s->lock);
  while(s->events == 0){
    if(sleepkillable(s, &s->lock) < 0){
      release(&s->lock);
      return -1;
    }
  }
  uint32 events = s->events;
  release(&s->lock);
  return events;
}

uint64
sys_dev_ack(void)
{
  int dev, mask;
  argint(0, &dev);
  argint(1, &mask);
  if(dev < 0 || dev >= DEV_MAX)
    return -1;
  struct proc *p = myproc();
  struct devslot *s = &slots[dev];
  acquire(&s->lock);
  if(s->owned_pid != p->pid){
    release(&s->lock);
    return -1;
  }
  s->events &= ~(uint32)mask;
  if(mask & DEV_EV_IRQ){
    s->inflight = 0;
#ifdef ARCH_LOONGARCH
    // Reading the ISR acknowledges the virtio-pci device line before
    // the APIC/EXTIOI line is unmasked.
    if(dev == DEV_BLOCK)
      virtio_pci_intr_ack();
#endif
    // The console line stays enabled while the service lives; it is
    // masked only in dev_release and re-enabled at dev_map.
    if(s->masked){
      hal_irq_mask(s->irq, 0);
      s->masked = 0;
    }
  }
  release(&s->lock);
  return 0;
}
