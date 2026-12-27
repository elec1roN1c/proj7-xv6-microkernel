// Exercise the user-mode block service without going through the
// kernel VFS.  The checks read the first superblock of each of the
// three file-system regions on the single virtio disk.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/fs.h"
#include "kernel/ipc.h"
#include "kernel/svc.h"
#include "user/user.h"

static int
findblock(void)
{
  for(int i = 0; i < 100; i++){
    int pid = svc_lookup(SVC_BLOCK);
    if(pid > 0)
      return pid;
    pause(1);
  }
  return -1;
}

static int
readblock(int pid, int dev, uint blockno, char *buf)
{
  struct ipc_msg m;
  memset(&m, 0, sizeof(m));
  m.op = SVC_BLOCK_READ;
  m.args[0] = dev;
  m.args[1] = blockno;
  m.args[2] = 1;
  if(ipc_xfer(pid, &m, buf, BSIZE, IPC_FROM_SERVER) < 0)
    return -1;
  return (int)m.args[0];
}

int
main(void)
{
  int pid = findblock();
  if(pid < 0){
    printf("blkprobe: block service missing\n");
    exit(1);
  }

  struct ipc_msg probe;
  memset(&probe, 0, sizeof(probe));
  probe.op = SVC_BLOCK_PROBE;
  probe.args[0] = ROOTDEV;
  if(ipc_call(pid, &probe) < 0 || probe.args[0] != 0){
    printf("blkprobe: probe failed\n");
    exit(1);
  }
  printf("blkprobe: service=%d capacity=%lu sectors\n", pid, probe.args[1]);

  char buf[BSIZE];

  if(readblock(pid, ROOTDEV, 1, buf) < 0){
    printf("blkprobe: xv6 read failed\n");
    exit(1);
  }
  struct superblock *sb = (struct superblock*)buf;
  uint xv6magic = sb->magic;
  printf("blkprobe: xv6 magic=0x%x size=%d\n", xv6magic, sb->size);

  if(readblock(pid, EXT2DEV, 1, buf) < 0){
    printf("blkprobe: ext2 read failed\n");
    exit(1);
  }
  uint16 ext2magic = *(uint16*)(buf + 0x38);
  printf("blkprobe: ext2 magic=0x%x\n", ext2magic);

  if(readblock(pid, FAT32DEV, 0, buf) < 0){
    printf("blkprobe: fat32 read failed\n");
    exit(1);
  }
  uint16 fatsig = *(uint16*)(buf + 510);
  printf("blkprobe: fat32 sig=0x%x\n", fatsig);

  if(xv6magic != 0x10203040 || ext2magic != 0xef53 || fatsig != 0xaa55){
    printf("blkprobe: FAIL\n");
    exit(1);
  }
  printf("blkprobe: PASS\n");
  exit(0);
}
