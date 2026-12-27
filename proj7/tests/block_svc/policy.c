// Host-only regression test. Device registers, DMA, clients and replies are in memory.
#define main block_service_main
#include "../../src/user/svcblock.c"
#undef main
#include <assert.h>
extern int puts(const char *);

static uint64 registers[PG / sizeof(uint64)];
static uint64 arena[DEV_DMA_PAGES * PG / sizeof(uint64)];
static int next, transfers, submissions;

static const struct sample {
  int op;
  uint64 token, dev, block;
  long expected_sector;  // -1 means reject before touching data or the queue
  uint count;            // omitted for single-block calls
} cases[] = {
#ifdef PROJ7_SECTOR_ACK
  { SVC_BLOCK_ACK, IPC_TOKEN_KERNEL, ROOTDEV, 1, 2 },
  { SVC_BLOCK_ACK, 0, ROOTDEV, 1, -1 },
  { SVC_BLOCK_ACK, IPC_TOKEN_KERNEL, ROOTDEV, 2, -1 },
  { SVC_BLOCK_ACK, IPC_TOKEN_KERNEL, EXT2DEV, 1, -1 },
  { SVC_BLOCK_ACK, IPC_TOKEN_KERNEL, FAT32DEV, 1, -1 },
#else
  { SVC_BLOCK_ACK, IPC_TOKEN_KERNEL, ROOTDEV, 1, -1 },
#endif
  { SVC_BLOCK_WRITE, IPC_TOKEN_KERNEL, ROOTDEV, FSSIZE-2, 2*(FSSIZE-2), 2 },
  { SVC_BLOCK_WRITE, IPC_TOKEN_KERNEL, ROOTDEV, FSSIZE-3, 2*(FSSIZE-3), 3 },
  { SVC_BLOCK_WRITE, IPC_TOKEN_KERNEL, ROOTDEV, FSSIZE-4, 2*(FSSIZE-4), 4 },
  { SVC_BLOCK_WRITE, IPC_TOKEN_KERNEL, ROOTDEV, FSSIZE-3, -1, 4 },
  { SVC_BLOCK_WRITE, IPC_TOKEN_KERNEL, ROOTDEV, 2, -1, 5 },
  { SVC_BLOCK_WRITE, IPC_TOKEN_KERNEL, FAT32DEV, 2, -1, 4 },
  { SVC_BLOCK_WRITE, IPC_TOKEN_KERNEL, EXT2DEV, 2, -1, 4 },
  { SVC_BLOCK_WRITE, 0, ROOTDEV, 2, -1, 4 },
  { SVC_BLOCK_READ, IPC_TOKEN_KERNEL, ROOTDEV, 2, -1, 4 },
  { SVC_BLOCK_READ,  0, ROOTDEV,  0, 0 },
  { SVC_BLOCK_WRITE, 0, ROOTDEV,  0, -1 },
  { SVC_BLOCK_WRITE, IPC_TOKEN_KERNEL, ROOTDEV, FSSIZE-1, 2*(FSSIZE-1) },
  { SVC_BLOCK_READ,  0, ROOTDEV, FSSIZE, -1 },
  { SVC_BLOCK_READ,  0, EXT2DEV, EXT2SIZE-1, 2*(FAT32START-1) },
  { SVC_BLOCK_WRITE, IPC_TOKEN_KERNEL, EXT2DEV, EXT2SIZE, -1 },
  { SVC_BLOCK_READ,  0, FAT32DEV, FAT32_BLOCKS-1, 2*(FAT32START+FAT32_BLOCKS-1) },
  { SVC_BLOCK_READ,  0, FAT32DEV, FAT32_BLOCKS, -1 },
  { SVC_BLOCK_READ,  0, EXT2DEV, ~(uint64)0, -1 },
  { SVC_BLOCK_READ,  0, ROOTDEV,  1, 2 },
};

int
dev_map(int dev, struct dev_info *d)
{
  assert(dev == DEV_BLOCK);
  d->mmio_va = (uint64)registers;
  d->dma_va = (uint64)arena;
#ifdef ARCH_LOONGARCH
  d->device_off = 0x300;
  cc()->queue_size = NUM;
#else
  R(VIRTIO_MMIO_QUEUE_NUM_MAX) = NUM;
#endif
  // A nonzero high word and a nonstandard PCI offset expose truncation
  // and fixed-address implementations on the host without a huge image.
#ifdef ARCH_LOONGARCH
  registers[0x300 / 8] = 0x12345678a5a5abcdUL;
#else
  registers[0x100 / 8] = 0x12345678a5a5abcdUL;
#endif
  assert(capacity() == 0x12345678a5a5abcdUL);
  return 0;
}

static int
bytes(void)
{
  if(cases[next].op == SVC_BLOCK_ACK)
    return 512;
  return BSIZE * (cases[next].count ? cases[next].count : 1);
}

int
dev_kick(int dev)
{
  assert(dev == DEV_BLOCK && cases[next].expected_sector >= 0);
  assert(req()->sector == (uint64)cases[next].expected_sector);
  assert(req()->type == (cases[next].op == SVC_BLOCK_READ ? VIRTIO_BLK_T_IN : VIRTIO_BLK_T_OUT));
  assert(desc()[1].len == bytes());
  *(uint8 *)(req() + 1) = 0;
  used()->idx++;
  submissions++;
  return 0;
}

int dev_ack(int dev, int event) { return 0; }
int dev_wait(int dev) { return 0; }
int svc_log(const char *s, int len) { return len; }
int svc_ready(void) { return 0; }

int
ipc_data(struct ipc_msg *msg, void *buf, int n)
{
  assert(cases[next].expected_sector >= 0 && n == bytes());
  transfers++;
  return 0;
}

int
ipc_recv(struct ipc_msg *m)
{
  if(next == sizeof(cases) / sizeof(cases[0])){
    puts("PASS: write authority, region limits, sector mapping and stale reply");
    exit(0);
  }
  const struct sample *s = &cases[next];
  *m = (struct ipc_msg){ .op = s->op, .token = s->token, .sender = next + 1,
                         .args = { s->dev, s->block, s->count ? s->count : 1 } };
  transfers = submissions = 0;
  return 0;
}

int
ipc_reply(struct ipc_msg *m)
{
  int valid = cases[next].expected_sector >= 0;
  assert(m->op == (valid ? cases[next].op : IPC_OP_ERROR));
  assert((long)m->args[0] == (valid ? 0 : -1));
  assert(transfers == valid && submissions == valid);
  // The first client withdrew before its reply; the next clients still complete.
  next++;
  return next == 1 ? -1 : 0;
}

int
main(void)
{
  return block_service_main();
}
