// Disk layouts and lookup rules from BUAA HandsoMeOS 41290d3 and MIT xv6 rev5. See src/NOTICE.md.
#include "kernel/types.h"
#include "kernel/fs.h"
#include "kernel/fat32name.h"
#include "kernel/ipc.h"
#include "kernel/param.h"
#include "kernel/fatorphan.h"
#include "kernel/stat.h"
#include "kernel/svc.h"
#include "kernel/fsreceipt.h"
#include "user/user.h"

static union {
  uchar data[BSIZE];
  struct fat_orphan_disk orphans;
  struct superblock super;
  struct {
    uchar prefix[RECEIPT_OFFSET];
    struct receipts table;
  } journal;
  struct dinode inodes[IPB];
  struct dirent entries[BSIZE / sizeof(struct dirent)];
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

static struct dinode*
root_inode(uint64 inum)
{
  if(load_superblock() < 0 || !inum || inum >= root.ninodes ||
     inum / IPB >= root.bmapstart - root.inodestart ||
     fs_read_block(IBLOCK(inum, root), block.data, ROOTDEV) < 0)
    return 0;
  return &block.inodes[inum % IPB];
}

// The address array may alias block. Read the selected pointer before I/O.
static int
root_number(uint *addrs, uint index)
{
  if(index >= MAXFILE)
    return -1;
  uint number = addrs[index < NDIRECT ? index : NDIRECT];
  if(index >= NDIRECT && number){
    if(!valid_data_block(number) || fs_read_block(number, block.data, ROOTDEV) < 0)
      return -1;
    number = block.indirect[index - NDIRECT];
  }
  return !number || valid_data_block(number) ? (int)number : -1;
}

static int
root_fetch(uint *addrs, uint index, uchar *data)
{
  int number = root_number(addrs, index);
  return number > 0 ? fs_read_block(number, data, ROOTDEV) : -1;
}

// Low word: data block. High word: a new indirect block, only if needed.
// xv6 files are dense. Never turn a broken mapping below EOF into growth.
static uint64
root_extent(uint64 inum, uint64 off, uint blocks)
{
  struct dinode *ip = root_inode(inum);
  if(!ip || ip->type != T_FILE || off > ip->size || off >= MAXFILE * BSIZE)
    return 0;
  uint size = ip->size;
  int index = off / BSIZE >= NDIRECT && !ip->addrs[NDIRECT];
  int number = root_number(ip->addrs, off / BSIZE);
  if(number > 0)
    return blocks == 1 ? number : 0;
  if(number < 0 || off != size || off % BSIZE || root.size > BPB ||
     fs_read_block(root.bmapstart, block.data, ROOTDEV) < 0)
    return 0;
  uint data = 0, run = 0;
  for(uint b = root.size - root.nblocks; b < root.size; b++){
    if(block.data[b / 8] & (1 << (b % 8))){
      run = 0;
      continue;
    }
    if(blocks > 1){
      if(++run == blocks + index)
        return (index ? (uint64)b << 32 : 0) | (b + 1 - run);
      continue;
    }
    if(!index)
      return b;
    if(data)
      return ((uint64)b << 32) | data;
    data = b;
  }
  return 0;
}

static uint64
root_target(uint64 inum, uint64 off)
{
  return root_extent(inum, off, 1);
}

// Consume the inline component before reusing the last two words for the reply.
static int
lookup_name(struct ipc_msg *request, uint dev, char *name)
{
  if((ushort)request->args[2] != dev)
    return -1;
  char *bytes = (char *)&request->args + SVC_FS_NAME_OFFSET;
  for(int i = 0; i < DIRSIZ; i++)
    name[i] = bytes[i];
  request->args[2] = dev;
  request->args[3] = 0;
  return name[0] ? 0 : -1;
}

// CREATE uses a private scan, with args[1] free for a prospective slot.
// Remember the first usable one but keep looking for a later duplicate.
static void
offer_slot(struct ipc_msg *query, uint off)
{
  if(query->op == SVC_FS_CREATE && !query->args[1])
    query->args[1] = SVC_FS_HAS_SLOT | ((uint64)off << 32);
}

static int
scan_root(struct ipc_msg *request, char *name)
{
  uint addrs[NDIRECT + 1];
  struct dinode *inode = root_inode(request->args[0]);
  if(!inode || inode->type != T_DIR)
    return -1;
  uint size = inode->size;
  if((request->op != SVC_FS_CREATE && size != request->args[1]) ||
     size > MAXFILE * BSIZE || size % sizeof(struct dirent))
    return -1;
  for(uint i = 0; i <= NDIRECT; i++)
    addrs[i] = inode->addrs[i];
  for(uint off = 0; off < size; off += sizeof(struct dirent)){
    if(off % BSIZE == 0 && root_fetch(addrs, off / BSIZE, block.data) < 0)
      return -1;
    struct dirent *de = &block.entries[off % BSIZE / sizeof(struct dirent)];
    if(!de->inum){
      offer_slot(request, off);
      continue;
    }
    if(!name){
      if(de->name[0] == '.' && (!de->name[1] ||
         (de->name[1] == '.' && !de->name[2])))
        continue;
      return 1;
    }
    uint n = 0;
    while(n < DIRSIZ && de->name[n] == name[n]){
      if(!name[n])
        break;
      n++;
    }
    if(n == DIRSIZ || (!name[n] && !de->name[n])){
      if(de->inum >= root.ninodes)
        return -1;
      request->args[3] = request->op == SVC_FS_UNLINK_SLOT ?
                         ((uint64)de->inum << 32) | off : de->inum;
      break;
    }
  }
  if(request->op == SVC_FS_CREATE && !request->args[1] && !(size % BSIZE))
    request->args[2] = 1 + (size / BSIZE >= NDIRECT && !addrs[NDIRECT]);
  offer_slot(request, size);
  return 0;
}

static int
read_request(struct ipc_msg *request, uchar *data)
{
  uint64 offset = request->args[1], len = request->args[2];
  if(offset >= MAXFILE * BSIZE || !len || len > BSIZE - offset % BSIZE)
    return -1;
  struct dinode *inode = root_inode(request->args[0]);
  int type = request->op == SVC_FS_READ_DIR ? T_DIR : T_FILE;
  if(!inode || inode->type != type || offset + len > inode->size ||
     root_fetch(inode->addrs, offset / BSIZE, data) < 0)
    return -1;
  return ipc_data(request, data + offset % BSIZE, len);
}

static int
read_data(struct ipc_msg *request, uint dev, uint64 number, uint64 offset, uchar *data)
{
  uint64 len = request->args[2];
  uint limit = dev == EXT2DEV ? EXT2SIZE : FAT32_BLOCKS;
  if(number >= limit || offset >= BSIZE || !len || len > BSIZE - offset)
    return -1;
  if(number == 0){
    // The embedded service links only its syscall stubs.
    for(uint i = 0; i < BSIZE; i++)
      data[i] = 0;
  } else if(fs_read_block(number, data, dev) < 0){
    return -1;
  }
  return ipc_data(request, data + offset, len);
}


// Each fs_read_block replaces block.data, so keep only decoded values.
static uint
disk_u16(uint pos)
{
  return block.data[pos] | ((uint)block.data[pos + 1] << 8);
}

static uint
disk_u32(uint pos)
{
  return disk_u16(pos) | (disk_u16(pos + 2) << 16);
}

struct ext2_layout {
  uint blocks, inodes, stride, table, bitmap, imap, first_ino;
};

static int
ext2_layout_load(struct ext2_layout *fs)
{
  // The mounted volume uses 1 KiB blocks and one block group.
  if(fs_read_block(1, block.data, EXT2DEV) < 0)
    return -1;
  uint inodes = disk_u32(0), blocks = disk_u32(4);
  uint first = disk_u32(20), stride = disk_u16(88);
  uint first_ino = disk_u32(84);
  if(!stride)
    stride = 128;
  if(disk_u16(56) != 0xef53 || disk_u32(24) != 0 || first != 1 ||
     blocks <= first + 1 || blocks > EXT2SIZE || blocks > disk_u32(32) ||
     !inodes || inodes > disk_u32(40) ||
     stride < 128 || BSIZE % stride)
    return -1;

  if(fs_read_block(first + 1, block.data, EXT2DEV) < 0)
    return -1;
  uint table = disk_u32(8); // bg_inode_table
  if(table <= first + 1 || table >= blocks ||
     (uint64)inodes * stride > (uint64)(blocks - table) * BSIZE)
    return -1;
  *fs = (struct ext2_layout){blocks, inodes, stride, table, disk_u32(0),
                            disk_u32(4), first_ino ? first_ino : 11};
  return 0;
}

// Return the inode's offset in block.data, which the caller must decode
// before fetching any other block.
static int
ext2_inode(uint64 inum, uint mode, uint *limit, uint *bitmap)
{
  struct ext2_layout fs;
  if(!inum || ext2_layout_load(&fs) < 0 || inum > fs.inodes)
    return -1;
  *limit = fs.blocks;
  *bitmap = fs.bitmap;
  uint64 pos = (uint64)fs.table * BSIZE + (inum - 1) * fs.stride;
  if(fs_read_block(pos / BSIZE, block.data, EXT2DEV) < 0)
    return -1;
  uint base = pos % BSIZE;
  if((disk_u16(base) & 0xf000) != mode)
    return -1;
  return base;
}

static uint
ext2_slot(uint index)
{
  if(index < NDIRECT)
    return index;
  return index < NDIRECT + NINDIRECT ? NDIRECT : NDIRECT + 1;
}

static int
ext2_resolve(uint number, uint index, uint blocks, uint *needed)
{
  uint slot = ext2_slot(index);
  if(slot >= NDIRECT)
    index -= NDIRECT;
  // A missing pointer at any level denotes a sparse range.
  if(slot == NDIRECT + 1 && !number && needed)
    (*needed)++;
  if(slot == NDIRECT + 1 && number){
    index -= NINDIRECT;
    if(number >= blocks || fs_read_block(number, block.data, EXT2DEV) < 0)
      return -1;
    number = disk_u32(4 * (index / NINDIRECT));
    index %= NINDIRECT;
  }
  if(slot >= NDIRECT && !number && needed)
    (*needed)++;
  if(slot >= NDIRECT && number){
    if(number >= blocks || fs_read_block(number, block.data, EXT2DEV) < 0)
      return -1;
    number = disk_u32(4 * index);
  }
  if(number >= blocks)
    return -1;
  return number;
}

// Pick one disjoint set. The child block is needed only for a new
// subdirectory. An ext2 data write uses the same layout with no child.
static uint64
free_blocks(uint first, uint limit, uint origin, uint need, int child)
{
  uint64 plan = 0;
  uint found = 0;
  for(uint b = first; b < limit; b++){
    uint i = b - origin;
    if(block.data[i/8] & (1 << (i%8)))
      continue;
    uint shift = found == need ? 16 : !found ? 0 : found == 1 ? 32 : 48;
    plan |= (uint64)b << shift;
    if(++found == need + child)
      return plan;
  }
  return 0;
}

// Propose all missing blocks together, from data up to the outer table.
static uint64
ext2_write_target(uint64 inum, uint64 offset, int first)
{
  uint blocks, bitmap;
  if(offset / BSIZE >= NDIRECT + NINDIRECT + NINDIRECT * NINDIRECT)
    return 0;
  int base = ext2_inode(inum, 0x8000, &blocks, &bitmap);
  if(base < 0 || (first && disk_u32(base + 4)))
    return 0;
  uint index = offset / BSIZE;
  uint needed = 1;
  int existing = ext2_resolve(disk_u32(base + 40 + 4 * ext2_slot(index)), index, blocks, &needed);
  if(existing)
    return existing > 0 ? existing : 0;
  if(bitmap <= 2 || bitmap >= blocks || fs_read_block(bitmap, block.data, EXT2DEV) < 0)
    return 0;
  // Bit zero represents s_first_data_block (1 on this volume).
  return free_blocks(1, blocks, 1, needed, 0);
}

static int
map_ext2(struct ipc_msg *request, uint *position)
{
  uint64 inum = request->args[0], offset = request->args[1];
  uint64 len = request->args[2];
  if(request->args[3] != EXT2DEV || !inum ||
     offset / BSIZE >= NDIRECT + NINDIRECT + NINDIRECT * NINDIRECT ||
     !len || len > BSIZE - offset % BSIZE)
    return -1;

  uint blocks, bitmap;
  int base = ext2_inode(inum, 0x8000, &blocks, &bitmap);
  if(base < 0)
    return -1;
  uint size = disk_u32(base + 4);
  if(offset >= size || len > size - offset)
    return -1;

  uint index = offset / BSIZE;
  int number = ext2_resolve(disk_u32(base + 40 + 4 * ext2_slot(index)), index, blocks, 0);
  if(number < 0)
    return -1;
  *position = number * BSIZE + offset % BSIZE;
  return 0;
}

// A named lookup prefers an exact match over a truncated alias. Directory
// reads instead select a live entry by ordinal under the same parent lock.
static int
scan_ext2(struct ipc_msg *request, char *name, struct dirent *out)
{
  uint blocks, bitmap, refs[NDIRECT + 2];
  if(!request->args[0])
    return -1;
  int empty = request->op == SVC_FS_EMPTY;
  uint len = 0, seen = 0;
  while(name && len < DIRSIZ && name[len])
    len++;
  int base = ext2_inode(request->args[0], 0x4000, &blocks, &bitmap);
  if(base < 0)
    return -1;
  uint size = disk_u32(base + 4);
  if(((name || empty) && request->op != SVC_FS_CREATE && size != request->args[1]) ||
     size % BSIZE || size / BSIZE > blocks)
    return -1;
  for(uint i = 0; i < NDIRECT + 2; i++)
    refs[i] = disk_u32(base + 40 + 4 * i);

  uint alias = 0;
  for(uint i = 0; i < size / BSIZE; i++){
    int b = ext2_resolve(refs[ext2_slot(i)], i, blocks, 0);
    if(!b && !empty)
      continue;
    if(b <= 0 || fs_read_block(b, block.data, EXT2DEV) < 0)
      return -1;
    for(uint pos = 0; pos < BSIZE; ){
      if(BSIZE - pos < 8)
        return -1;
      uint ino = disk_u32(pos), span = disk_u16(pos + 4), n = block.data[pos + 6];
      if(span < 8 || span % 4 || span > BSIZE - pos || n > span - 8)
        return -1;
      uint used = ino ? (8+n+3) & ~3U : 0;
      if(span - used >= ((8+len+3) & ~3U))
        offer_slot(request, i*BSIZE + pos + used);
      if(ino && empty){
        uchar *p = block.data + pos + 8;
        if(!((n == 1 && p[0] == '.') || (n == 2 && p[0] == '.' && p[1] == '.')))
          return 1;
      } else if(ino && out){
        if(seen++ == request->args[1] / sizeof(*out)){
          if(!n || !block.data[pos + 8])
            return -1;
          out->inum = ino;
          for(uint j = 0; j < n && j < DIRSIZ; j++)
            out->name[j] = block.data[pos + 8 + j];
          return 0;
        }
      } else if(ino && (n == len || (len == DIRSIZ && n > len))){
        uint j = 0;
        while(j < len && block.data[pos + 8 + j] == (uchar)name[j])
          j++;
        if(j == len && n == len){
          request->args[3] = request->op == SVC_FS_UNLINK_SLOT ?
                             ((uint64)ino << 32) | (i * BSIZE + pos) : ino;
          return 0;
        }
        if(j == len && !alias && request->op != SVC_FS_UNLINK_SLOT)
          alias = ino;
      }
      pos += span;
    }
  }
  if(name)
    request->args[3] = alias;
  if(request->op == SVC_FS_CREATE && !alias && !request->args[1]){
    uint index = size / BSIZE, need = 1;
    if(ext2_resolve(refs[ext2_slot(index)], index, blocks, &need) != 0)
      return -1;
    request->args[2] = need;
  }
  offer_slot(request, size);
  return 0;
}

struct fat_layout {
  uint spc, reserved, data, clusters, epoch;
};

static int
fat_layout_load(struct fat_layout *fs)
{
  int epoch = fs_read_block(0, block.data, FAT32DEV);
  if(epoch < 0)
    return -1;
  uint spc = block.data[13], reserved = disk_u16(14), copies = block.data[16];
  uint total = disk_u32(32), sectors = disk_u32(36);
  uint64 data = reserved + (uint64)copies * sectors;
  for(uint i = 0; i < 5; i++)
    if(block.data[82+i] != "FAT32"[i])
      return -1;
  if(disk_u16(510) != 0xaa55 ||
     disk_u16(11) != 512 || !spc || (spc & (spc - 1)) ||
     !reserved || !copies || !sectors || disk_u16(17) || disk_u16(19) ||
     disk_u16(22) || data >= total || total > FAT32_BLOCKS * (BSIZE / 512))
    return -1;
  uint clusters = (total - data) / spc;
  if(!clusters || (uint64)sectors * 512 < (clusters + 2) * 4)
    return -1;
  *fs = (struct fat_layout){spc, reserved, data, clusters, epoch};
  return 0;
}

static int
fat_next(struct fat_layout *fs, uint cluster, uint *loaded, uint *next)
{
  uint pos = fs->reserved * 512 + cluster * 4;
  if(*loaded != pos / BSIZE){
    *loaded = pos / BSIZE;
    if(fs_read_block(*loaded, block.data, FAT32DEV) < 0)
      return -1;
  }
  *next = disk_u32(pos % BSIZE) & 0x0fffffff;
  if(*next >= 0x0ffffff8)
    return 0;
  if(*next < 2 || *next - 2 >= fs->clusters || *next == cluster)
    return -1;
  return 1;
}

// Validate the recovery targets against all reachable files before any
// writes. This runs only for a nonempty project-format recovery record.
static uchar orphan_targets[(FAT32_BLOCKS * 2 + 7) / 8];
static uchar pending_dirs[sizeof(orphan_targets)];

static int
mark_orphan(struct fat_layout *fs, uint c, int chain)
{
  uint loaded = FAT32_BLOCKS, next;
  for(uint n = 0; c && n < fs->clusters; n++){
    if(c <= 2 || c - 2 >= fs->clusters)
      return -1;
    uint bit = c - 2;
    if(orphan_targets[bit/8] & (1 << (bit%8)))
      return chain ? -1 : 0;
    orphan_targets[bit/8] |= 1 << (bit%8);
    if(!chain)
      return 0;
    int rc = fat_next(fs, c, &loaded, &next);
    if(rc < 0)
      return -1;
    if(!rc)
      return 0;
    c = next;
  }
  return c ? -1 : 0;
}

static int
check_orphan_ownership(struct fat_layout *fs, uint root, struct fat_orphans *s)
{
  if(!s->removing && !s->clearing && !s->loose[0]){
    int any = 0;
    for(int i = 0; i < FAT_ORPHAN_SLOTS; i++)
      any |= s->head[i] != 0;
    if(!any)
      return 0;
  }
  for(uint i = 0; i < sizeof(orphan_targets); i++)
    pending_dirs[i] = orphan_targets[i] = 0;
  int skip = -1;
  if(s->removing){
    if(fs_read_block(s->entry / BSIZE, block.data, FAT32DEV) < 0)
      return -1;
    struct fat32_dirent *de = (void *)(block.data + s->entry % BSIZE);
    if(fat32_first_cluster(de) != s->head[s->removing-1])
      return -1;
    if(de->name[0] != 0xe5){
      if(!fat32_is_valid_entry(de))
        return -1;
      skip = s->removing - 1;
    } else {
      // Only the pending tombstone permits a completed terminal clear.
      // The mirror must have reached zero before the primary. Still
      // exclude this head from all other chains and live files.
      uint head = s->head[s->removing-1], pos = fs->reserved*512 + head*4;
      if(fs_read_block(pos / BSIZE, block.data, FAT32DEV) < 0)
        return -1;
      if(!(disk_u32(pos % BSIZE) & 0x0fffffff)){
        pos += (fs->data - fs->reserved)/2 * 512;
        if(fs_read_block(pos / BSIZE, block.data, FAT32DEV) < 0 ||
           (disk_u32(pos % BSIZE) & 0x0fffffff) || mark_orphan(fs, head, 0) < 0)
          return -1;
        skip = s->removing - 1;
      }
    }
  }
  // The cursor has already left the chain. Mark it first so even an
  // interior overlap is refused. A loose allocation may have just joined.
  if(s->clearing)
    for(uint i = 0; i <= s->entry; i++)
      if(mark_orphan(fs, s->clearing+i, 0) < 0)
        return -1;
  for(int i = 0; i < FAT_ORPHAN_SLOTS; i++)
    if(i != skip && s->head[i] && mark_orphan(fs, s->head[i], 1) < 0)
      return -1;
  if((s->loose[0] && mark_orphan(fs, s->loose[0], 0) < 0) ||
     (s->loose[1] && mark_orphan(fs, s->loose[1], 0) < 0))
    return -1;

  // One pending bit per cluster covers the whole volume. Once visited,
  // directory clusters share the exclusion map with recovery targets.
  uint d = root - 2;
  pending_dirs[d/8] |= 1 << (d%8);
  for(;;){
    while(d < fs->clusters && !(pending_dirs[d/8] & (1 << (d%8))))
      d++;
    if(d == fs->clusters)
      break;
    pending_dirs[d/8] &= ~(1 << (d%8));
    uint c = d + 2, loaded = FAT32_BLOCKS;
    int ended = 0;
    for(uint steps = 0; steps < fs->clusters; steps++){
      if(c < 2 || c - 2 >= fs->clusters)
        return -1;
      uint bit = c - 2;
      if(orphan_targets[bit/8] & (1 << (bit%8)))
        return -1;
      orphan_targets[bit/8] |= 1 << (bit%8);
      uint pos = (fs->data + bit) * 512;
      if(fs_read_block(pos / BSIZE, block.data, FAT32DEV) < 0)
        return -1;
      struct fat32_dirent entries[16];
      for(uint i = 0; i < sizeof(entries); i++) ((uchar*)entries)[i] = block.data[pos % BSIZE + i];
      for(int j = 0; j < 16; j++){
        struct fat32_dirent *de = &entries[j];
        if(!de->name[0])
          ended = 1;
        if(ended || !fat32_is_valid_entry(de) || de->name[0] == '.')
          continue;
        uint first = fat32_first_cluster(de);
        if(first < 2 || first - 2 >= fs->clusters)
          return -1;
        if(de->attr & FAT32_ATTR_DIR){
          uint b = first - 2;
          if((orphan_targets[b/8] | pending_dirs[b/8]) & (1 << (b%8)))
            return -1;
          pending_dirs[b/8] |= 1 << (b%8);
          if(b < d)
            d = b;
        } else {
          uint file = first, fileload = FAT32_BLOCKS;
          for(uint k = 0; ; k++){
            if(k >= fs->clusters || file < 2 || file - 2 >= fs->clusters)
              return -1;
            uint b = file - 2, next;
            if(orphan_targets[b/8] & (1 << (b%8)))
              return -1;
            int rc = fat_next(fs, file, &fileload, &next);
            if(rc < 0)
              return -1;
            if(!rc)
              break;
            file = next;
          }
          loaded = FAT32_BLOCKS;
        }
      }
      loaded = FAT32_BLOCKS; // Directory reads replace the shared block.
      uint next;
      int rc = fat_next(fs, c, &loaded, &next);
      if(rc < 0)
        return -1;
      if(!rc)
        break;
      if(steps + 1 == fs->clusters)
        return -1;
      c = next;
    }
  }
  return 0;
}

// Probe only an unexposed volume. The VFS serializes mount publication,
// so a replacement service can repeat this read-only operation.
static int
probe_volume(struct ipc_msg *m)
{
  uint64 dev = m->args[0];
  if((dev != EXT2DEV && dev != FAT32DEV) || m->args[3])
    return -1;
  const char *type = dev == EXT2DEV ? "ext2" : "fat32";
  char *name = (char *)&m->args[1];
  for(int i = 0; ; i++){
    if(name[i] != type[i])
      return -1;
    if(!type[i])
      break;
  }

  if(dev == EXT2DEV){
    struct ext2_layout fs;
    if(ext2_layout_load(&fs) < 0 || fs.inodes < 2 || fs.inodes > BSIZE * 8 ||
       fs.bitmap <= 2 || fs.bitmap >= fs.table || fs.imap <= 2 ||
       fs.imap >= fs.table || fs.imap == fs.bitmap)
      return -1;
    // Inode 2 must be allocated and must name a directory.
    if(fs_read_block(fs.imap, block.data, EXT2DEV) < 0 || !(block.data[0] & 2) ||
       fs_read_block(fs.table + fs.stride / BSIZE, block.data, EXT2DEV) < 0 ||
       (disk_u16(fs.stride % BSIZE) & 0xf000) != 0x4000)
      return -1;
    m->args[1] = 2;
    m->args[2] = fs.table;
    m->args[3] = fs.stride;
  } else {
    struct fat_layout fs;
    if(fat_layout_load(&fs) < 0)
      return -1;
    uint root = disk_u32(44), loaded = FAT32_BLOCKS, next;
    // Recovery belongs only to the marked project format. Never interpret
    // an ordinary FAT32 volume's reserved space as an orphan record.
    if(fat_tracks_orphans(block.data)){
      if(root != 2 || fs.spc != 1 || fs.reserved != 32 || fs.data != 2080 ||
         fs.clusters != FAT32_BLOCKS * 2 - 2080 || block.data[16] != 2 ||
         fs_read_block(FAT_ORPHAN_BLOCK, block.data, FAT32DEV) < 0 ||
         !fat_orphans_valid(&block.orphans, fs.clusters))
        return -1;
      struct fat_orphans state = block.orphans.state;
      if(check_orphan_ownership(&fs, root, &state) < 0)
        return -1;
    }
    if(root < 2 || root - 2 >= fs.clusters || fat_next(&fs, root, &loaded, &next) < 0)
      return -1;
    m->args[1] = root;
    m->args[2] = fs.data;
    m->args[3] = fs.spc;
  }
  return 0;
}

// The hint selects a scan start only. Re-read the FAT on every proposal;
// an intervening directory edit may consume a previously free cluster.
static uint
fat_candidate(struct fat_layout *fs)
{
  static uint hint = 2;
  uint cluster = hint - 2 < fs->clusters ? hint : 2;
  uint loaded = FAT32_BLOCKS;
  for(uint i = 0; i < fs->clusters; i++){
    uint pos = fs->reserved * 512 + cluster * 4;
    if(loaded != pos / BSIZE){
      loaded = pos / BSIZE;
      if(fs_read_block(loaded, block.data, FAT32DEV) < 0)
        return 0;
    }
    if(!(disk_u32(pos % BSIZE) & 0x0fffffff)){
      hint = cluster + 1;
      return cluster;
    }
    if(++cluster == fs->clusters + 2)
      cluster = 2;
  }
  return 0;
}

// New objects need an inode (xv6/ext2) or their first cluster (FAT).
// Zero forbids allocation but still allows O_CREATE to open an existing file.
static uint
new_object(uint64 dev)
{
  if(dev == ROOTDEV){
    if(load_superblock() < 0 || root.ninodes > (root.bmapstart - root.inodestart) * IPB)
      return 0;
    for(uint i = ROOTINO + 1; i < root.ninodes; i++){
      if((i == ROOTINO + 1 || !(i % IPB)) &&
         fs_read_block(IBLOCK(i, root), block.data, ROOTDEV) < 0)
        return 0;
      if(!block.inodes[i % IPB].type)
        return i;
    }
  } else if(dev == EXT2DEV){
    struct ext2_layout fs;
    if(ext2_layout_load(&fs) < 0 || fs.imap <= 2 || fs.imap >= fs.blocks ||
       fs.inodes > BSIZE * 8 || fs_read_block(fs.imap, block.data, EXT2DEV) < 0)
      return 0;
    for(uint i = fs.first_ino - 1; i < fs.inodes; i++)
      if(!(block.data[i / 8] & (1 << (i % 8))))
        return i + 1;
  } else if(dev == FAT32DEV){
    struct fat_layout fs;
    if(fat_layout_load(&fs) == 0)
      return fat_candidate(&fs);
  }
  return 0;
}

// A cursor remembers a cluster actually read from this chain. Appends
// preserve that prefix. Truncate, unlink and mount invalidate the epoch.
// A proposal that may be rejected by the allocator is never cached.
static uint
fat_walk(struct fat_layout *fs, uint64 first, uint64 offset, int grow)
{
  static struct cursor {
    uint first, epoch, index, cluster;
  } cursors[16];
  if(first < 2 || offset >= (uint64)FAT32_BLOCKS * BSIZE ||
     fat_layout_load(fs) < 0 || first - 2 >= fs->clusters)
    return 0;
  uint index = offset / 512 / fs->spc;
  if(index >= fs->clusters)
    return 0;
  struct cursor *c = &cursors[first % 16];
  if(!fs->epoch || c->epoch != fs->epoch || c->first != first || c->index > index)
    *c = (struct cursor){first, fs->epoch, 0, first};
  uint loaded = FAT32_BLOCKS;
  while(c->index < index){
    uint next;
    int rc = fat_next(fs, c->cluster, &loaded, &next);
    if(rc < 0 || next == first)
      return 0;
    if(rc == 0)
      return grow ? fat_candidate(fs) : 0;
    c->cluster = next;
    c->index++;
  }
  return c->cluster;
}

static uint
fat_write_target(uint64 first, uint64 offset)
{
  struct fat_layout fs;
  return fat_walk(&fs, first, offset, 1);
}

static int
map_fat32(struct ipc_msg *request, uint *position)
{
  struct fat_layout fs;
  uint64 offset = request->args[1], len = request->args[2];
  if(request->args[3] != FAT32DEV || !len || len > 512 - offset % 512)
    return -1;
  uint cluster = fat_walk(&fs, request->args[0], offset, 0);
  if(!cluster)
    return -1;
  *position = (fs.data + (cluster - 2) * fs.spc) * 512 + offset % (fs.spc * 512);
  return 0;
}

// Moved from the BUAA FAT32 backend (BSD-2-Clause).
static void
fat32_name_from83(struct fat32_dirent *de, char *name)
{
  int i, n;

  n = 0;
  for(i = 0; i < 8 && de->name[i] != ' '; i++)
    name[n++] = fat32_tolower(de->name[i]);
  if(de->name[8] != ' '){
    name[n++] = '.';
    for(i = 8; i < 11 && de->name[i] != ' '; i++)
      name[n++] = fat32_tolower(de->name[i]);
  }
  name[n] = 0;
}

static int
scan_fat32(struct ipc_msg *request, char *name, struct dirent *out)
{
  struct fat_layout fs;
  struct fat32_lfn st = {0};
  char lname[DIRSIZ];
  uchar shortname[11];
  uint64 first = request->args[0];
  if(first < 2 || (name && request->args[1]) ||
     fat_layout_load(&fs) < 0 || first - 2 >= fs.clusters)
    return -1;
  uint seen = 0;
  int shortok = name && fat32_name83(name, shortname) == 0;
  int len = name ? fat32_namelen(name) : 0, llen;
  uint cluster = first;
  for(uint i = 0; i < fs.clusters; i++){
    uint start = (fs.data + (cluster - 2) * fs.spc) * 512;
    for(uint pos = start; pos < start + fs.spc * 512; pos += 512){
      if(fs_read_block(pos / BSIZE, block.data, FAT32DEV) < 0)
        return -1;
      for(uint j = 0; j < 512; j += sizeof(struct fat32_dirent)){
        struct fat32_dirent *de = (void*)(block.data + pos % BSIZE + j);
        if(!de->name[0] || de->name[0] == 0xe5)
          offer_slot(request, i * fs.spc * 512 + pos - start + j);
        if(!de->name[0])
          return 0;
        if(de->name[0] != 0xe5 && (de->attr & FAT32_ATTR_LFN) == FAT32_ATTR_LFN){
          fat32_lfn_feed(&st, de);
          continue;
        }
        if(!fat32_is_valid_entry(de)){
          fat32_lfn_reset(&st);
          continue;
        }
        if(request->op == SVC_FS_EMPTY){
          if(de->name[0] != '.')
            return 1;
          for(int n = de->name[1] == '.' ? 2 : 1; n < 11; n++)
            if(de->name[n] != ' ')
              return 1;
          continue;
        }
        if(out){
          int longname = fat32_lfn_take(&st, de, lname, &llen);
          if(seen++ != request->args[1] / sizeof(*out))
            continue;
          out->inum = fat32_first_cluster(de);
          if(longname){
            for(int k = 0; k < llen && k < DIRSIZ; k++)
              out->name[k] = lname[k];
          } else
            fat32_name_from83(de, out->name);
          return out->name[0] ? 0 : -1;
        }
        uint64 result = ((uint64)fat32_first_cluster(de) << 32) | (pos + j);
        // A later exact short name takes priority over the first LFN match.
        if(shortok){
          uint n = 0;
          while(n < 11 && de->name[n] == shortname[n])
            n++;
          if(n == 11){
            if(request->op == SVC_FS_UNLINK_SLOT)
              result = (result & ~0xffffffffUL) | (i * fs.spc * 512 + pos - start + j);
            request->args[3] = result;
            return 0;
          }
        }
        if(request->op != SVC_FS_UNLINK_SLOT &&
           fat32_lfn_take(&st, de, lname, &llen) && !request->args[3] &&
           fat32_lfn_match(name, len, lname, llen)){
          request->args[3] = result;
          if(!shortok)
            return 0;
        }
      }
    }
    uint loaded = FAT32_BLOCKS;
    int rc = fat_next(&fs, cluster, &loaded, &cluster);
    if(rc == 0 && request->op == SVC_FS_CREATE && !request->args[1])
      request->args[2] = 1;
    if(rc == 0)
      offer_slot(request, (i+1) * fs.spc * 512);
    if(rc <= 0)
      return rc;
    if(cluster == first)
      return -1;
  }
  return -1;
}

// The scanners return early on a live non-dot entry. An unreadable or
// malformed directory cannot authorize removal.
static int
empty_directory(struct ipc_msg *m)
{
  uint64 dev = m->args[2], stamp = m->args[1];
  if(m->args[3])
    return -1;
  m->args[1] = (uint)stamp;
  int rc = dev == ROOTDEV ? scan_root(m, 0) :
           dev == EXT2DEV ? scan_ext2(m, 0, 0) :
           dev == FAT32DEV && !m->args[1] ? scan_fat32(m, 0, 0) : -1;
  m->args[1] = stamp;
  if(rc < 0)
    return -1;
  m->args[3] = rc == 0;
  return 0;
}

static int
read_directory(struct ipc_msg *request)
{
  uint64 dev = request->args[3];
  if(dev == ROOTDEV)
    return read_request(request, block.data);
  struct dirent de = {0};
  if(request->args[1] % sizeof(de) || request->args[2] != sizeof(de))
    return -1;
  int rc = dev == EXT2DEV ? scan_ext2(request, 0, &de) :
           dev == FAT32DEV ? scan_fat32(request, 0, &de) : -1;
  if(rc < 0)
    return -1;
  return ipc_data(request, &de, sizeof(de));
}

// The cache belongs to this single-threaded service. Only successful
// logical file reads can populate it, never directories or raw requests.
// The kernel clamps reads to EOF, even after O_TRUNC. Regrowing a file,
// reusing an inode and modifying data all pass through submit_mutation() below.
static uint cached;

static int
submit_mutation(struct ipc_msg *request)
{
#ifdef PROJ7_PAIR_ACK
  // Verify both identities against a single coherent snapshot. The kernel
  // still rechecks the live requests and the table under the buffer lock.
  if(request->op == SVC_FILE_ACK_PAIR){
    struct pair_confirmation both;
    if(ipc_data(request, &both, sizeof(both)) < 0 ||
       fs_read_block(RECEIPT_BLOCK, block.data, ROOTDEV) < 0)
      return SVC_RESULT_UNKNOWN;
    struct receipts *table = &block.journal.table;
    struct receipt_query a = {both.first, 0, 0}, b = {both.second, 1, 0};
    uint64 *args = request->args;
    if(!args[2] || args[2] > BSIZE || !both.count || both.count > BSIZE ||
       receipt_result(table, &a, args[0], args[1], args[2]) != (int)args[2] ||
       receipt_result(table, &b, args[3], both.offset, both.count) != (int)both.count ||
       table->slot[0].state != table->slot[1].state)
      return SVC_RESULT_UNKNOWN;
  }
#endif
  // Invalidate before admission, including paired writes and lost replies.
  cached = 0;
  return fs_write_request(request);
}

static int
read_file(struct ipc_msg *m, uint dev)
{
  // 16 KiB payload budget. FAT sectors can start in either half of a block.
  enum { SLOTS = 16 };
  static struct line {
    uint inode, base; // Only after full-width validation by the volume mapper.
    ushort dev, start;
    uchar data[BSIZE];
  } lines[SLOTS];
  uint64 off = m->args[1], len = m->args[2];
  uint unit = dev == FAT32DEV ? 512 : BSIZE;
  uint skip = off % unit;
  if(m->args[3] != (dev == ROOTDEV ? 0 : dev) || !len || len > unit - skip)
    return -1;
  uint index = (m->args[0] + off / unit) % SLOTS;
  struct line *e = &lines[index];
  uint bit = 1U << index;
  if((cached & bit) && e->dev == dev && e->inode == m->args[0] && e->base == off - skip)
    return ipc_data(m, e->data + e->start + skip, len);

  // Admit a block only once a sector-sized or larger read validates its
  // last byte. A short tail cannot expose bytes outside the file.
  int fill = len >= 512 && skip + len == unit;
  uchar *data = fill ? e->data : block.data;
  if(fill)
    cached &= ~bit;
  uint pos = off;
  int rc;
  if(dev == ROOTDEV){
    rc = read_request(m, data);
  } else {
    rc = dev == EXT2DEV ? map_ext2(m, &pos) : map_fat32(m, &pos);
    if(rc == 0)
      rc = read_data(m, dev, pos / BSIZE, pos % BSIZE, data);
  }
  if(rc == 0 && fill){
    e->inode = m->args[0];
    e->base = off - skip;
    e->dev = dev;
    e->start = pos % BSIZE - skip;
    cached |= bit;
  }
  return rc;
}

// Only svcfs owns this table. Service replacement clears its writable pages.
// Keep the entire wire key (including device and all 14 bytes) on collisions.
static int
lookup_request(struct ipc_msg *m, uint dev)
{
  static struct entry {
    uint64 parent, stamp, lo, hi, result;
  } cache[64];
  uint64 parent = m->args[0], stamp = m->args[1];
  uint64 lo = m->args[2], hi = m->args[3];
  char name[DIRSIZ + 1] = {0};
  if((dev != ROOTDEV && dev != EXT2DEV && dev != FAT32DEV) || lookup_name(m, dev, name) < 0)
    return -1;
  uint hash = parent * 31 + dev;
  for(int i = 0; i < DIRSIZ && name[i]; i++)
    hash = hash * 33 + (uchar)name[i];
  struct entry *e = &cache[hash % 64];
  int cacheable = (stamp >> 32) && m->op != SVC_FS_UNLINK_SLOT;
  if(cacheable && e->stamp == stamp && e->parent == parent &&
     e->lo == lo && e->hi == hi){
    m->args[3] = e->result;
    return 0;
  }

  m->args[1] = (uint)stamp;
  int rc = dev == ROOTDEV ? scan_root(m, name) :
           dev == EXT2DEV ? scan_ext2(m, name, 0) : scan_fat32(m, name, 0);
  m->args[1] = stamp;
  if(rc == 0 && cacheable && m->args[3])
    *e = (struct entry){ parent, stamp, lo, hi, m->args[3] };
  return rc;
}

// Resolve names, including aliases, before consulting the free map.
// A full volume can still reopen an existing object or add a hard link.
static uint64
plan_entry(struct ipc_msg *m, uint64 dev, uint64 parent, char *name)
{
  int link = m->op == SVC_FS_LINK_SLOT;
  int child = m->op == SVC_FS_ALLOC && (uint)m->args[1] == T_DIR && dev != FAT32DEV;
  struct ipc_msg query = { .op = SVC_FS_CREATE, .args = {parent} };
  int rc = dev == ROOTDEV ? scan_root(&query, name) :
           dev == EXT2DEV ? scan_ext2(&query, name, 0) :
           dev == FAT32DEV ? scan_fat32(&query, name, 0) : -1;
  if(rc < 0)
    return 0;
  uint id = dev == FAT32DEV ? query.args[3] >> 32 : query.args[3];
  if(id)
    return link ? 0 : SVC_FS_REOPEN | id;
  if(!link && !(id = new_object(dev)))
    return 0;

  uint need = query.args[2];
  if(need || child){
    uint64 blocks;
    if(dev == ROOTDEV){
      if(root.size > BPB || fs_read_block(root.bmapstart, block.data, ROOTDEV) < 0)
        return 0;
      blocks = free_blocks(root.size - root.nblocks, root.size, 0, need, child);
    } else if(dev == EXT2DEV){
      struct ext2_layout fs;
      if(ext2_layout_load(&fs) < 0 || fs.bitmap <= 2 || fs.bitmap >= fs.blocks ||
         fs_read_block(fs.bitmap, block.data, EXT2DEV) < 0)
        return 0;
      blocks = free_blocks(1, fs.blocks, 1, need, child);
    } else {
      struct fat_layout fs;
      if(fat_layout_load(&fs) < 0)
        return 0;
      blocks = fat_candidate(&fs);
      if(blocks == id)
        return 0;
    }
    if(!blocks)
      return 0;
    svc_dir_pack(m->args, blocks);
  }
  return query.args[1] | id;
}

static int
create_file(struct ipc_msg *m)
{
  char name[DIRSIZ];
  if(!m->args[1] || m->args[2] != sizeof(name) || m->args[3] ||
     ipc_data(m, name, sizeof(name)) < 0 || !name[0])
    return -1;
  m->args[3] = plan_entry(m, m->args[0], m->args[1], name);
  m->args[3] = (long)submit_mutation(m);
  svc_dir_unpack(m->args);
  return 0;
}

static int
place_data(struct ipc_msg *m)
{
  int first = m->op == SVC_FS_FIRST_WRITE;
  uint64 dev = first ? m->args[0] :
               m->op == SVC_FS_SPAN_EXT2 ? EXT2DEV : FAT32DEV;
  uint64 inode = m->args[first ? 1 : 0], off = first ? 0 : m->args[1];
  uint unit = dev == FAT32DEV ? 512 : BSIZE;
  if(!inode || !m->args[2] || m->args[2] > unit - off % unit || m->args[3])
    return -1;
  uint64 target = dev == ROOTDEV ? root_target(inode, off) :
                  dev == EXT2DEV ? ext2_write_target(inode, off, first) :
                  dev == FAT32DEV ? fat_write_target(inode, off) : 0;
  if(!target)
    return -1;
  m->args[3] = target;
  m->args[3] = (long)submit_mutation(m);
  return 0;
}

// A replacement has no access to the previous process's address space.
// Consult the coherent superblock snapshot, without invoking a mutation.
static int
write_status(struct ipc_msg *m)
{
  struct receipt_query q;
  if(m->args[3] || ipc_data(m, &q, sizeof(q)) < 0 ||
     fs_read_block(RECEIPT_BLOCK, block.data, ROOTDEV) < 0)
    return SVC_RESULT_UNKNOWN;
  return receipt_result(&block.journal.table, &q, m->args[0], m->args[1], m->args[2]);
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
    else if(request.op == SVC_FS_MOUNT){
      if(probe_volume(&request) < 0)
        request.op = IPC_OP_ERROR;
    } else if(request.op == SVC_FS_READ_INODE){
      if(read_file(&request, ROOTDEV) < 0)
        request.op = IPC_OP_ERROR;
    } else if(request.op == SVC_FS_EMPTY){
      if(empty_directory(&request) < 0)
        request.op = IPC_OP_ERROR;
    } else if(request.op == SVC_FS_READ_DIR){
      if(read_directory(&request) < 0)
        request.op = IPC_OP_ERROR;
    } else if(request.op == SVC_FS_UNLINK_SLOT){
      if(lookup_request(&request, (ushort)request.args[2]) < 0)
        request.op = IPC_OP_ERROR;
    } else if(request.op == SVC_FS_LOOKUP_XV6){
      if(lookup_request(&request, ROOTDEV) < 0)
        request.op = IPC_OP_ERROR;
    } else if(request.op == SVC_FS_LOOKUP_FAT32){
      if(lookup_request(&request, FAT32DEV) < 0)
        request.op = IPC_OP_ERROR;
    } else if(request.op == SVC_FS_LOOKUP_EXT2){
      if(lookup_request(&request, EXT2DEV) < 0)
        request.op = IPC_OP_ERROR;
    } else if(request.op == SVC_FS_READ_EXT2_LOGICAL){
      if(read_file(&request, EXT2DEV) < 0)
        request.op = IPC_OP_ERROR;
    } else if(request.op == SVC_FS_READ_FAT32_LOGICAL){
      if(read_file(&request, FAT32DEV) < 0)
        request.op = IPC_OP_ERROR;
    } else if(request.op == SVC_FS_READ_EXT2 || request.op == SVC_FS_READ_FAT32){
      uint dev = request.op == SVC_FS_READ_EXT2 ? EXT2DEV : FAT32DEV;
      if(read_data(&request, dev, request.args[0], request.args[1], block.data) < 0)
        request.op = IPC_OP_ERROR;
    } else if(request.op == SVC_FS_ALLOC || request.op == SVC_FS_LINK_SLOT){
      char name[DIRSIZ];
      uint dev = (ushort)request.args[2];
      if(lookup_name(&request, dev, name) < 0)
        request.op = IPC_OP_ERROR;
      else
        request.args[3] = plan_entry(&request, dev, request.args[0], name);
    } else if(request.op == SVC_FS_CREATE){
      if(create_file(&request) < 0)
        request.op = IPC_OP_ERROR;
    } else if(request.op == SVC_FS_FIRST_WRITE || request.op == SVC_FS_SPAN_EXT2 ||
              request.op == SVC_FS_SPAN_FAT32){
      if(place_data(&request) < 0)
        request.op = IPC_OP_ERROR;
    } else if(request.op == SVC_FILE_WRITE ||
#ifdef PROJ7_PAIR_ACK
              request.op == SVC_FILE_ACK_PAIR ||
#endif
              request.op == SVC_FILE_STATUS || request.op == SVC_FILE_ACK){
      if(request.op == SVC_FILE_WRITE){
#ifdef PROJ7_PAIR_WRITES
        if(request.args[3] >> 32){
          struct pair_lookup pair;
          uint64 first = 0, second = 0;
          if(ipc_data(&request, &pair, sizeof(pair)) == 0){
            first = root_target(pair.first, request.args[1]);
            second = root_target(pair.second, pair.offset);
          }
          request.args[3] = first < FSSIZE && second < FSSIZE ? first | (second << 32) : 0;
        } else
#endif
          request.args[3] = root_extent(request.args[3], request.args[1],
                                        request.args[2] == XV6_APPEND ? XV6_APPEND / BSIZE : 1);
      }
      int result = request.op == SVC_FILE_STATUS ? write_status(&request) :
                   submit_mutation(&request);
      if(result == SVC_RESULT_UNKNOWN)
        request.op = IPC_OP_ERROR;
      else
        request.args[3] = (long)result;
    } else
      request.op = IPC_OP_ERROR;
    ipc_reply(&request);
  }
}
