// Virtio protocol adapted from MIT xv6 rev5 and BUAA HandsoMeOS 41290d3 (PCI). See src/NOTICE.md.
// User-mode virtio-blk service.  The kernel maps a bounded MMIO window
// and a fixed DMA arena; this process initializes the device, submits
// descriptor chains, consumes used-ring completions, and never touches
// the interrupt controller.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/fs.h"
#include "kernel/virtio.h"
#include "kernel/dev.h"
#include "kernel/ipc.h"
#include "kernel/svc.h"
#include "user/user.h"

#define PG 4096
#define QUEUE_PAGE 0
#define REQ_PAGE   3
#define DATA_PAGE  4

static struct dev_info info;
// Both the DMA page and staging area are word aligned. Every transfer is
// an integral number of sectors, including a short acknowledgement.
static uint64 bounce[IPC_KERNEL_MAX / sizeof(uint64)];
static uint16 used_seen;

#ifdef ARCH_LOONGARCH
struct vpci_common {
  uint32 device_feature_select;
  uint32 device_feature;
  uint32 driver_feature_select;
  uint32 driver_feature;
  uint16 msix_config;
  uint16 num_queues;
  uint8 device_status;
  uint8 config_generation;
  uint16 queue_select;
  uint16 queue_size;
  uint16 queue_msix_vector;
  uint16 queue_enable;
  uint16 queue_notify_off;
  uint64 queue_desc;
  uint64 queue_driver;
  uint64 queue_device;
};

static volatile struct vpci_common *
cc(void)
{
  return (volatile struct vpci_common*)(info.mmio_va + info.common_off);
}

static uint8
dev_status(void)
{
  return cc()->device_status;
}

static void
dev_set_status(uint8 status)
{
  cc()->device_status = status;
}

static uint64
dev_features(void)
{
  cc()->device_feature_select = 0;
  uint64 low = cc()->device_feature;
  cc()->device_feature_select = 1;
  return low | ((uint64)cc()->device_feature << 32);
}

static void
dev_set_features(uint64 features)
{
  cc()->driver_feature_select = 0;
  cc()->driver_feature = (uint32)features;
  cc()->driver_feature_select = 1;
  cc()->driver_feature = (uint32)(features >> 32);
}

static void
sel_queue(uint16 q)
{
  cc()->queue_select = q;
}

static uint16
qmax(void)
{
  return cc()->queue_size;
}

static uint16
qready(void)
{
  return cc()->queue_enable;
}

static void
qnum(uint16 n)
{
  cc()->queue_size = n;
}

static void
qaddr(uint64 desc, uint64 avail, uint64 used)
{
  cc()->queue_desc = desc;
  cc()->queue_driver = avail;
  cc()->queue_device = used;
}

static void
qenable(void)
{
  cc()->queue_msix_vector = 0xffff;
  cc()->queue_enable = 1;
}

static void
ackdev(void)
{
  // dev_ack() reads the PCI ISR in the kernel.
}
#else
#define R(off) (*(volatile uint32*)(info.mmio_va + (off)))

static uint8
dev_status(void)
{
  return (uint8)R(VIRTIO_MMIO_STATUS);
}

static void
dev_set_status(uint8 status)
{
  R(VIRTIO_MMIO_STATUS) = status;
}

static uint64
dev_features(void)
{
  return R(VIRTIO_MMIO_DEVICE_FEATURES);
}

static void
dev_set_features(uint64 features)
{
  R(VIRTIO_MMIO_DRIVER_FEATURES) = (uint32)features;
}

static void
sel_queue(uint16 q)
{
  R(VIRTIO_MMIO_QUEUE_SEL) = q;
}

static uint16
qmax(void)
{
  return (uint16)R(VIRTIO_MMIO_QUEUE_NUM_MAX);
}

static uint16
qready(void)
{
  return (uint16)R(VIRTIO_MMIO_QUEUE_READY);
}

static void
qnum(uint16 n)
{
  R(VIRTIO_MMIO_QUEUE_NUM) = n;
}

static void
qaddr(uint64 desc, uint64 avail, uint64 used)
{
  R(VIRTIO_MMIO_QUEUE_DESC_LOW) = (uint32)desc;
  R(VIRTIO_MMIO_QUEUE_DESC_HIGH) = (uint32)(desc >> 32);
  R(VIRTIO_MMIO_DRIVER_DESC_LOW) = (uint32)avail;
  R(VIRTIO_MMIO_DRIVER_DESC_HIGH) = (uint32)(avail >> 32);
  R(VIRTIO_MMIO_DEVICE_DESC_LOW) = (uint32)used;
  R(VIRTIO_MMIO_DEVICE_DESC_HIGH) = (uint32)(used >> 32);
}

static void
qenable(void)
{
  R(VIRTIO_MMIO_QUEUE_READY) = 1;
}

static void
ackdev(void)
{
  R(VIRTIO_MMIO_INTERRUPT_ACK) = R(VIRTIO_MMIO_INTERRUPT_STATUS) & 0x3;
}
#endif

// Virtio 1.2 sections 2.5 and 5.2.4. Read the two halves of the sector
// count under one configuration generation, including after driver reset.
static uint64
capacity(void)
{
#ifdef ARCH_LOONGARCH
  volatile uint8 *generation = &cc()->config_generation;
  volatile uint32 *config = (volatile uint32*)(info.mmio_va + info.device_off);
#else
  volatile uint32 *generation = &R(0xfc);
  volatile uint32 *config = &R(0x100);
#endif
  uint32 version, low, high;
  do {
    version = *generation;
    __sync_synchronize();
    low = config[0];
    high = config[1];
    __sync_synchronize();
  } while(version != *generation);
  return low | ((uint64)high << 32);
}

static int
logmsg(const char *s)
{
  int n = 0;
  while(s[n])
    n++;
  return svc_log(s, n);
}

static void
fail(const char *s)
{
  logmsg(s);
  exit(1);
}

static volatile struct virtq_desc *
desc(void)
{
  return (volatile struct virtq_desc*)(info.dma_va + QUEUE_PAGE*PG);
}

static volatile struct virtq_avail *
avail(void)
{
  return (volatile struct virtq_avail*)(info.dma_va + (QUEUE_PAGE+1)*PG);
}

static volatile struct virtq_used *
used(void)
{
  return (volatile struct virtq_used*)(info.dma_va + (QUEUE_PAGE+2)*PG);
}

static struct virtio_blk_req *
req(void)
{
  return (struct virtio_blk_req*)(info.dma_va + REQ_PAGE*PG);
}

static uint64 *
data(void)
{
  return (uint64*)(info.dma_va + DATA_PAGE*PG);
}

static void
initdev(void)
{
  uint32 status = 0;

  dev_set_status(0);
  for(int i = 0; i < 1000000 && dev_status() != 0; i++)
    ;
  if(dev_status() != 0)
    fail("svcblock: reset did not complete\n");

  status |= VIRTIO_CONFIG_S_ACKNOWLEDGE;
  dev_set_status(status);
  status |= VIRTIO_CONFIG_S_DRIVER;
  dev_set_status(status);

  uint64 features = dev_features();
#ifdef ARCH_LOONGARCH
  features &= (1ULL << VIRTIO_F_VERSION_1);
#else
  features &= ~(1ULL << VIRTIO_BLK_F_RO);
  features &= ~(1ULL << VIRTIO_BLK_F_SCSI);
  features &= ~(1ULL << VIRTIO_BLK_F_CONFIG_WCE);
  features &= ~(1ULL << VIRTIO_BLK_F_MQ);
  features &= ~(1ULL << VIRTIO_F_ANY_LAYOUT);
  features &= ~(1ULL << VIRTIO_RING_F_EVENT_IDX);
  features &= ~(1ULL << VIRTIO_RING_F_INDIRECT_DESC);
#endif
  dev_set_features(features);

  status |= VIRTIO_CONFIG_S_FEATURES_OK;
  dev_set_status(status);
  if(!(dev_status() & VIRTIO_CONFIG_S_FEATURES_OK))
    fail("svcblock: FEATURES_OK\n");

  sel_queue(0);
  if(qready())
    fail("svcblock: queue ready\n");
  if(qmax() < NUM)
    fail("svcblock: queue short\n");
  qnum(NUM);
  qaddr(info.dma_pa[0], info.dma_pa[1], info.dma_pa[2]);
  qenable();

  status |= VIRTIO_CONFIG_S_DRIVER_OK;
  dev_set_status(status);
  used_seen = 0;
}

static int
blockio(int write, uint64 block, int bytes)
{
  struct virtio_blk_req *h = req();
  uint8 *st = (uint8*)(h + 1);
  volatile struct virtq_desc *d = desc();
  volatile struct virtq_avail *a = avail();
  volatile struct virtq_used *u = used();

  h[0].type = write ? VIRTIO_BLK_T_OUT : VIRTIO_BLK_T_IN;
  h[0].reserved = 0;
  h[0].sector = block * (BSIZE / 512);
  st[0] = 0xff;

  d[0].addr = info.dma_pa[REQ_PAGE];
  d[0].len = sizeof(struct virtio_blk_req);
  d[0].flags = VRING_DESC_F_NEXT;
  d[0].next = 1;
  d[1].addr = info.dma_pa[DATA_PAGE];
  d[1].len = bytes;
  d[1].flags = (write ? 0 : VRING_DESC_F_WRITE) | VRING_DESC_F_NEXT;
  d[1].next = 2;
  d[2].addr = info.dma_pa[REQ_PAGE] + sizeof(struct virtio_blk_req);
  d[2].len = 1;
  d[2].flags = VRING_DESC_F_WRITE;
  d[2].next = 0;

  a->ring[a->idx % NUM] = 0;
  __sync_synchronize();
  a->idx += 1;
  __sync_synchronize();

  if(dev_kick(DEV_BLOCK) < 0)
    return -2;

  for(;;){
    if(dev_wait(DEV_BLOCK) < 0)
      return -2;
    __sync_synchronize();
    if(u->idx != used_seen)
      break;
  }

  while(used_seen != u->idx){
    int id = u->ring[used_seen % NUM].id;
    used_seen += 1;
    if(id == 0)
      break;
  }

  int status = st[0];
  ackdev();
  if(dev_ack(DEV_BLOCK, DEV_EV_IRQ) < 0)
    return -2;

  return status == 0 ? 0 : -1;
}

static int
handle(struct ipc_msg *m)
{
  if(m->op == SVC_BLOCK_PROBE){
    m->args[0] = 0;
    m->args[1] = capacity();
    return 0;
  }
  uint64 count = m->args[2];
  int redo = m->op == SVC_BLOCK_WRITE && m->args[0] == ROOTDEV &&
             count >= 2 && count <= sizeof(bounce) / BSIZE &&
             m->args[1] <= FSSIZE - count;
  int ack = 0;
#ifdef PROJ7_SECTOR_ACK
  ack = m->op == SVC_BLOCK_ACK && m->args[0] == ROOTDEV &&
        m->args[1] == 1 && count == 1;
#endif
  if((m->op != SVC_BLOCK_READ && m->op != SVC_BLOCK_WRITE && !ack) ||
     (count != 1 && !redo)){
    logmsg("svcblock: bad request\n");
    return -1;
  }

  int write = m->op == SVC_BLOCK_WRITE || ack;
  if(write && !(m->token & IPC_TOKEN_KERNEL))
    return -1;

  uint64 dev = m->args[0], block = m->args[1];
  if(dev == EXT2DEV && block < EXT2SIZE){
    block += FSSIZE;
  } else if(dev == FAT32DEV && block < FAT32_BLOCKS){
    block += FAT32START;
  } else if(dev != ROOTDEV || block >= FSSIZE){
    return -1;
  }
  _Static_assert(sizeof(bounce) <= PG, "journal redo exceeds DMA page");
  int bytes = ack ? SVC_ACK_BYTES : count * BSIZE;
  if(write){
    if(ipc_data(m, bounce, bytes) < 0){
      logmsg("svcblock: write data\n");
      return -1;
    }
    for(int i = 0; i < bytes / (int)sizeof(uint64); i++)
      data()[i] = bounce[i];
  }

  int rc = blockio(write, block, bytes);
  if(rc < 0){
    logmsg(rc == -2 ? "svcblock: transport\n" : "svcblock: device\n");
    return -1;
  }

  if(!write){
    for(int i = 0; i < BSIZE / (int)sizeof(uint64); i++)
      bounce[i] = data()[i];
    if(ipc_data(m, bounce, BSIZE) < 0){
      logmsg("svcblock: read data\n");
      return -1;
    }
  }
  m->args[0] = 0;
  return 0;
}

int
main(void)
{
  if(dev_map(DEV_BLOCK, &info) < 0)
    fail("svcblock: dev_map\n");
  logmsg("svcblock: mapped\n");
  initdev();
  if(svc_ready() < 0)
    fail("svcblock: ready\n");
  logmsg("svcblock: ready\n");

  for(;;){
    struct ipc_msg m;
    if(ipc_recv(&m) < 0)
      exit(1);
    if(handle(&m) < 0){
      m.op = IPC_OP_ERROR;
      m.args[0] = -1;
    }
    // A caller may have cancelled after delivery. Its reply is then stale.
    ipc_reply(&m);
  }
}
