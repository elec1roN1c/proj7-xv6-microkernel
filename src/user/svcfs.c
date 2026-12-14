#include "kernel/types.h"
#include "kernel/fs.h"
#include "kernel/ipc.h"
#include "kernel/param.h"
#include "kernel/stat.h"
#include "kernel/svc.h"
#include "kernel/svcproxy.h"
#include "user/user.h"

static union {
  uchar data[BSIZE];
  struct superblock super;
  struct dinode inodes[IPB];
  uint indirect[NINDIRECT];
} block;
static struct superblock root;

static int
load_superblock(void)
{
  if(root.size)
    return 0;
  if(fs_read_block(1, block.data, ROOTDEV) < 0)
    return -1;
  struct superblock *s = &block.super;
  if(s->magic != FSMAGIC || s->size > FSSIZE || s->nblocks >= s->size ||
     s->inodestart < 2 || s->inodestart >= s->bmapstart ||
     s->bmapstart >= s->size - s->nblocks)
    return -1;
  root = *s;
  return 0;
}

static int
valid_data_block(uint number)
{
  return number >= root.size - root.nblocks && number < root.size;
}

static int
read_request(struct ipc_msg *request)
{
  uint64 inum = request->args[0];
  uint64 offset = request->args[1];
  uint64 len = request->args[2];
  if(load_superblock() < 0 || !inum || inum >= root.ninodes ||
     inum / IPB >= root.bmapstart - root.inodestart ||
     offset >= MAXFILE * BSIZE || !len || len > BSIZE - offset % BSIZE)
    return -1;

  if(fs_read_block(IBLOCK(inum, root), block.data, ROOTDEV) < 0)
    return -1;
  struct dinode *inode = &block.inodes[inum % IPB];
  if(inode->type != T_FILE || offset + len > inode->size)
    return -1;

  uint index = offset / BSIZE;
  uint number;
  if(index < NDIRECT){
    number = inode->addrs[index];
  } else {
    number = inode->addrs[NDIRECT];
    if(!valid_data_block(number) || fs_read_block(number, block.data, ROOTDEV) < 0)
      return -1;
    number = block.indirect[index - NDIRECT];
  }
  if(!valid_data_block(number) || fs_read_block(number, block.data, ROOTDEV) < 0)
    return -1;
  return ipc_data(request, block.data + offset % BSIZE, len);
}

static int
read_mapped_request(struct ipc_msg *request, uint dev)
{
  uint64 number = request->args[0], offset = request->args[1], len = request->args[2];
  uint limit = dev == EXT2DEV ? EXT2SIZE : FAT32_BLOCKS;
  if(number >= limit || offset >= BSIZE || !len || len > BSIZE - offset)
    return -1;
  if(number == 0){
    for(uint i = 0; i < len; i++)
      block.data[offset + i] = 0;
  } else if(fs_read_block(number, block.data, dev) < 0){
    return -1;
  }
  return ipc_data(request, block.data + offset, len);
}

int
main(void)
{
  if(svc_ready() < 0)
    exit(1);
  for(;;){
    struct ipc_msg request;
    if(ipc_recv(&request) < 0)
      exit(1);
    if(!(request.token & IPC_TOKEN_KERNEL))
      request.op = IPC_OP_ERROR;
    else if(request.op == SVC_FS_READ_INODE){
      if(read_request(&request) < 0)
        request.op = IPC_OP_ERROR;
    } else if(request.op == SVC_FS_READ_EXT2 || request.op == SVC_FS_READ_FAT32){
      uint dev = request.op == SVC_FS_READ_EXT2 ? EXT2DEV : FAT32DEV;
      if(read_mapped_request(&request, dev) < 0)
        request.op = IPC_OP_ERROR;
    } else if(request.op == SVC_FS_CREATE || request.op == SVC_FS_FIRST_WRITE){
      uint64 dev = request.args[0], len = request.args[2];
      if((dev != ROOTDEV && dev != EXT2DEV && dev != FAT32DEV) ||
         !request.args[1] || !len || len > BSIZE ||
         (request.op == SVC_FS_CREATE && len != DIRSIZ))
        request.op = IPC_OP_ERROR;
      else
        request.args[3] = (long)fs_write_request(&request);
    } else if(request.op == SVC_FS_WRITE_EXT2 || request.op == SVC_FS_WRITE_FAT32 ||
              request.op == SVC_FILE_WRITE ||
              request.op == SVC_FILE_STATUS || request.op == SVC_FILE_ACK){
      int result = fs_write_request(&request);
      if(result == SVC_RESULT_UNKNOWN)
        request.op = IPC_OP_ERROR;
      else
        request.args[3] = (long)result;
    } else
      request.op = IPC_OP_ERROR;
    ipc_reply(&request);
  }
}
