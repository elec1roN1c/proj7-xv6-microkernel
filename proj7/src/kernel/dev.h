#ifndef XV6_DEV_H
#define XV6_DEV_H

// Devices that can be owned by a user-mode service.  The kernel keeps
// only a fixed, auditable set of responsibilities: map the register
// window and DMA pages, route interrupts as events, and reset the
// device when the owning service dies.
#define DEV_BLOCK    0
#define DEV_CONSOLE  1
#define DEV_MAX      2

// Event bits returned by dev_wait().
#define DEV_EV_IRQ   1
#define DEV_EV_KLOG  2

// Fixed kernel-owned DMA arena.  The layout is shared by the block
// service: three queue pages, one request/status page, and eight
// one-block data buffers.
#define DEV_DMA_PAGES 12

struct dev_info {
  uint64 mmio_va;    // mapped device register window
  uint32 mmio_off;   // register offset inside the first mapped page
  uint32 mmio_size;
  uint64 dma_va;     // mapped DMA arena
  uint32 dma_pages;
  uint32 irq;
  uint64 dma_pa[DEV_DMA_PAGES];
  // LoongArch virtio-pci: common configuration offset inside the
  // mapped window.  Zero on RISC-V virtio-mmio.
  uint64 common_off;
  uint32 notify_mult;
  uint32 device_off;  // PCI device-specific configuration in the same window
};

#endif
