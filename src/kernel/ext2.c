// SPDX-License-Identifier: BSD-2-Clause
// Based on BUAA HandsoMeOS 41290d3. See src/NOTICE.md.
#include "types.h"
#include "riscv.h"
#include "defs.h"
#include "param.h"
#include "stat.h"
#include "spinlock.h"
#include "sleeplock.h"
#include "fs.h"
#include "buf.h"
#include "file.h"
#include "vfs.h"
#include "svc.h"

#define EXT2_SUPER_OFFSET 1024
#define EXT2_ROOT_INO     2
#define EXT2_N_BLOCKS     15
#define EXT2_NAME_MAX     255

#define EXT2_S_IFMT       0xF000
#define EXT2_S_IFREG      0x8000
#define EXT2_S_IFDIR      0x4000

#define EXT2_FT_REG_FILE  1
#define EXT2_FT_DIR       2

struct ext2_super {
  uint s_inodes_count;
  uint s_blocks_count;
  uint s_r_blocks_count;
  uint s_free_blocks_count;
  uint s_free_inodes_count;
  uint s_first_data_block;
  uint s_log_block_size;
  int  s_log_frag_size;
  uint s_blocks_per_group;
  uint s_frags_per_group;
  uint s_inodes_per_group;
  uint s_mtime;
  uint s_wtime;
  ushort s_mnt_count;
  ushort s_max_mnt_count;
  ushort s_magic;
  ushort s_state;
  ushort s_errors;
  ushort s_minor_rev_level;
  uint s_lastcheck;
  uint s_checkinterval;
  uint s_creator_os;
  uint s_rev_level;
  ushort s_def_resuid;
  ushort s_def_resgid;
  uint s_first_ino;
  ushort s_inode_size;
  ushort s_block_group_nr;
} __attribute__((packed));

struct ext2_group_desc {
  uint bg_block_bitmap;
  uint bg_inode_bitmap;
  uint bg_inode_table;
  ushort bg_free_blocks_count;
  ushort bg_free_inodes_count;
  ushort bg_used_dirs_count;
} __attribute__((packed));

struct ext2_dinode {
  ushort i_mode;
  ushort i_uid;
  uint i_size;
  uint i_atime;
  uint i_ctime;
  uint i_mtime;
  uint i_dtime;
  ushort i_gid;
  ushort i_links_count;
  uint i_blocks;
  uint i_flags;
  uint i_osd1;
  uint i_block[EXT2_N_BLOCKS];
  uint i_generation;
  uint i_file_acl;
  uint i_dir_acl;
  uint i_faddr;
  uchar i_osd2[12];
} __attribute__((packed));

struct ext2_dirent {
  uint inode;
  ushort rec_len;
  uchar name_len;
  uchar file_type;
  char name[EXT2_NAME_MAX];
} __attribute__((packed));

struct ext2_fs {
  int used;
  uint dev;
  uint block_size;
  uint inode_size;
  struct ext2_super sb;
  struct ext2_group_desc gd;
  // Serializes allocator and free paths (bitmap + in-memory free
  // counters) across CPUs.  Only ever taken after inode locks and
  // before buffer locks.
  struct sleeplock lock;
};

static struct ext2_fs ext2fs;

static struct inode_ops ext2_inode_ops;
static struct fs_ops ext2_fs_ops;
static void ext2_itrunc(struct inode *ip);

static uint
ext2_min(uint a, uint b)
{
  return a < b ? a : b;
}

static uint
ext2_block_offset(struct ext2_fs *fs, uint blockno)
{
  return blockno * fs->block_size;
}

static uint
ext2_align4(uint n)
{
  return (n + 3) & ~3;
}

static int
ext2_namelen(char *name)
{
  int len;

  for(len = 0; len < DIRSIZ && name[len]; len++)
    ;
  return len;
}

static int
ext2_nameeq(char *a, char *b, int blen)
{
  int alen = ext2_namelen(a);

  if(alen != blen)
    return 0;
  return memcmp(a, b, alen) == 0;
}

static int
ext2_read_dinode(struct ext2_fs *fs, uint inum, struct ext2_dinode *di)
{
  uint index, off;

  if(inum == 0 || inum > fs->sb.s_inodes_count)
    return -1;

  index = inum - 1;
  off = ext2_block_offset(fs, fs->gd.bg_inode_table) + index * fs->inode_size;
  return block_read_bytes(fs->dev, off, (uchar*)di, sizeof(*di));
}

static int
ext2_write_dinode(struct ext2_fs *fs, uint inum, struct ext2_dinode *di)
{
  uint index, off;

  if(inum == 0 || inum > fs->sb.s_inodes_count)
    return -1;

  index = inum - 1;
  off = ext2_block_offset(fs, fs->gd.bg_inode_table) + index * fs->inode_size;
  return block_write_bytes(fs->dev, off, (uchar*)di, sizeof(*di));
}

static short
ext2_mode_to_type(ushort mode)
{
  if((mode & EXT2_S_IFMT) == EXT2_S_IFDIR)
    return T_DIR;
  return T_FILE;
}

static int
ext2_supported_mode(ushort mode)
{
  mode &= EXT2_S_IFMT;
  return mode == EXT2_S_IFDIR || mode == EXT2_S_IFREG;
}

static ushort
ext2_type_to_mode(short type)
{
  if(type == T_DIR)
    return EXT2_S_IFDIR | 0755;
  return EXT2_S_IFREG | 0644;
}

static void
ext2_fill_inode(struct inode *ip, struct mount *mnt, struct ext2_dinode *di)
{
  int i;

  ip->fstype = FS_EXT2;
  ip->mnt = mnt;
  ip->ops = &ext2_inode_ops;
  ip->type = ext2_mode_to_type(di->i_mode);
  ip->major = 0;
  ip->minor = 0;
  ip->nlink = di->i_links_count;
  ip->size = di->i_size;
  for(i = 0; i < NDIRECT; i++)
    ip->addrs[i] = di->i_block[i];
  ip->addrs[NDIRECT] = di->i_block[12];
  ip->addrs[NDIRECT+1] = di->i_block[13];
  __atomic_store_n(&ip->valid, 1, __ATOMIC_RELEASE);
}

static struct inode*
ext2_iget(struct mount *mnt, uint inum)
{
  struct ext2_fs *fs = (struct ext2_fs*)mnt->fs_private;
  struct ext2_dinode di;
  struct inode *ip;

  ip = iget(mnt->dev, inum);
  // This reference prevents iput() from clearing valid. The acquire
  // fast path also avoids nesting inode locks during pathname lookup.
  if(__atomic_load_n(&ip->valid, __ATOMIC_ACQUIRE))
    return ip;

  acquiresleep(&ip->lock);
  if(ip->valid){
    releasesleep(&ip->lock);
    return ip;
  }

  // Only a cache miss touches the disk; refilling a live inode
  // would clobber in-memory state that is newer than the dinode.
  if(ext2_read_dinode(fs, inum, &di) < 0)
    goto bad;
  if(di.i_mode == 0)
    goto bad;
  if(!ext2_supported_mode(di.i_mode))
    goto bad;
  // Triple-indirect files are out of scope and refused.
  if(di.i_block[14])
    goto bad;

  ext2_fill_inode(ip, mnt, &di);
  releasesleep(&ip->lock);
  return ip;

bad:
  releasesleep(&ip->lock);
  iput(ip);
  return 0;
}

static int
ext2_sync_inode(struct inode *ip)
{
  struct ext2_fs *fs = (struct ext2_fs*)ip->mnt->fs_private;
  struct ext2_dinode di;
  struct buf *bp;
  uint *indirect;
  uint blocks;
  int i;

  if(ext2_read_dinode(fs, ip->inum, &di) < 0)
    return -1;

  di.i_mode = ext2_type_to_mode(ip->type);
  di.i_size = ip->size;
  di.i_links_count = ip->nlink;
  blocks = 0;
  for(i = 0; i < NDIRECT; i++){
    di.i_block[i] = ip->addrs[i];
    if(ip->addrs[i])
      blocks++;
  }
  di.i_block[12] = ip->addrs[NDIRECT];
  if(ip->addrs[NDIRECT]){
    blocks++;
    bp = bread(fs->dev, ip->addrs[NDIRECT]);
    indirect = (uint*)bp->data;
    for(i = 0; i < fs->block_size / sizeof(uint); i++)
      if(indirect[i])
        blocks++;
    brelse(bp);
  }
  di.i_block[13] = ip->addrs[NDIRECT+1];
  if(ip->addrs[NDIRECT+1]){
    blocks++;
    bp = bread(fs->dev, ip->addrs[NDIRECT+1]);
    indirect = (uint*)bp->data;
    for(i = 0; i < fs->block_size / sizeof(uint); i++){
      if(indirect[i]){
        struct buf *ibp;
        uint *inner;
        int j;

        blocks++;
        ibp = bread(fs->dev, indirect[i]);
        inner = (uint*)ibp->data;
        for(j = 0; j < fs->block_size / sizeof(uint); j++)
          if(inner[j])
            blocks++;
        brelse(ibp);
      }
    }
    brelse(bp);
  }
  di.i_blocks = blocks * (fs->block_size / 512);

  if(ext2_write_dinode(fs, ip->inum, &di) < 0)
    return -1;
  return 0;
}

static int
ext2_write_super(struct ext2_fs *fs)
{
  return block_write_bytes(fs->dev, EXT2_SUPER_OFFSET, (uchar*)&fs->sb,
                           sizeof(fs->sb));
}

static int
ext2_write_group(struct ext2_fs *fs)
{
  uint gd_block = fs->sb.s_first_data_block + 1;

  return block_write_bytes(fs->dev, ext2_block_offset(fs, gd_block),
                           (uchar*)&fs->gd, sizeof(fs->gd));
}

static int
ext2_test_bit(uchar *buf, uint bit)
{
  return (buf[bit / 8] & (1 << (bit % 8))) != 0;
}

static void
ext2_set_bit(uchar *buf, uint bit)
{
  buf[bit / 8] |= 1 << (bit % 8);
}

static void
ext2_clear_bit(uchar *buf, uint bit)
{
  buf[bit / 8] &= ~(1 << (bit % 8));
}

// svcfs supplies the complete data/index plan. Directory edits pick their
// own blocks here. In either case check the whole set before touching disk.
static int
ext2_reserve(struct ext2_fs *fs, uint *blocks, int need, uint64 plan)
{
  uint start = fs->sb.s_first_data_block;
  uint limit = ext2_min(fs->sb.s_blocks_count, EXT2SIZE);
  uint64 first = fs->gd.bg_inode_table +
                 ((uint64)fs->sb.s_inodes_count * fs->inode_size + BSIZE - 1) / BSIZE;
  uint proposed[3] = {(uint)plan, (ushort)(plan >> 32), plan >> 48};
  int rc = -1;

  acquiresleep(&fs->lock);
  struct buf *bp = bread(fs->dev, fs->gd.bg_block_bitmap);
  if(plan){
    for(int i = 0; i < 3; i++){
      uint b = proposed[i];
      if(i >= need){
        if(b)
          goto out;
        continue;
      }
      if(b < first || b < start || b >= limit ||
         b == fs->gd.bg_block_bitmap || b == fs->gd.bg_inode_bitmap)
        goto out;
      for(int j = 0; j < i; j++)
        if(proposed[j] == b)
          goto out;
      if(ext2_test_bit(bp->data, b - start)){
        rc = FS_RESELECT;
        goto out;
      }
      blocks[i] = b;
    }
  } else {
    int found = 0;
    for(uint b = start; b < limit && found < need; b++)
      if(!ext2_test_bit(bp->data, b - start))
        blocks[found++] = b;
    if(found != need)
      goto out;
  }
  if(fs->sb.s_free_blocks_count < need || fs->gd.bg_free_blocks_count < need)
    goto out;
  for(int i = 0; i < need; i++)
    ext2_set_bit(bp->data, blocks[i] - start);
  bwrite(bp);
  fs->sb.s_free_blocks_count -= need;
  fs->gd.bg_free_blocks_count -= need;
  rc = 0;
out:
  brelse(bp);
  if(rc == 0){
    ext2_write_super(fs);
    ext2_write_group(fs);
  }
  releasesleep(&fs->lock);
  return rc;
}

static void
ext2_free_block(struct ext2_fs *fs, uint blockno)
{
  struct buf *bp;
  uchar *bitmap;
  uint bit;

  if(blockno == 0)
    return;
  acquiresleep(&fs->lock);
  bp = bread(fs->dev, fs->gd.bg_block_bitmap);
  bitmap = (uchar*)bp->data;
  bit = blockno - fs->sb.s_first_data_block;
  if(ext2_test_bit(bitmap, bit)){
    ext2_clear_bit(bitmap, bit);
    bwrite(bp);
    fs->sb.s_free_blocks_count++;
    fs->gd.bg_free_blocks_count++;
    ext2_write_super(fs);
    ext2_write_group(fs);
  }
  brelse(bp);
  releasesleep(&fs->lock);
}

static int
ext2_claim_inode(struct ext2_fs *fs, short type, uint inum)
{
  uint first = fs->sb.s_first_ino ? fs->sb.s_first_ino : 11;
  if(inum < first || inum > fs->sb.s_inodes_count || inum > fs->sb.s_inodes_per_group ||
     inum > BSIZE * 8)
    return -1;
  acquiresleep(&fs->lock);
  struct buf *bp = bread(fs->dev, fs->gd.bg_inode_bitmap);
  if(ext2_test_bit(bp->data, inum - 1)){
    brelse(bp);
    releasesleep(&fs->lock);
    return -1;
  }
  ext2_set_bit(bp->data, inum - 1);
  bwrite(bp);
  brelse(bp);
  if(fs->sb.s_free_inodes_count)
    fs->sb.s_free_inodes_count--;
  if(fs->gd.bg_free_inodes_count)
    fs->gd.bg_free_inodes_count--;
  if(type == T_DIR)
    fs->gd.bg_used_dirs_count++;
  ext2_write_super(fs);
  ext2_write_group(fs);
  releasesleep(&fs->lock);
  return 0;
}

static void
ext2_free_inode(struct ext2_fs *fs, uint inum, short type)
{
  struct buf *bp;
  uchar *bitmap;
  struct ext2_dinode di;
  uint bit;

  if(inum == 0)
    return;
  acquiresleep(&fs->lock);
  bp = bread(fs->dev, fs->gd.bg_inode_bitmap);
  bitmap = (uchar*)bp->data;
  bit = inum - 1;
  if(ext2_test_bit(bitmap, bit)){
    ext2_clear_bit(bitmap, bit);
    bwrite(bp);
    fs->sb.s_free_inodes_count++;
    fs->gd.bg_free_inodes_count++;
    if(type == T_DIR && fs->gd.bg_used_dirs_count)
      fs->gd.bg_used_dirs_count--;
    ext2_write_super(fs);
    ext2_write_group(fs);
  }
  brelse(bp);

  memset(&di, 0, sizeof(di));
  ext2_write_dinode(fs, inum, &di);
  releasesleep(&fs->lock);
}

// Level 0 is the data block. Higher levels hold its index blocks.
// slot[i] names the pointer in the parent, or in the inode at the top.
struct ext2_path {
  uint block[3], slot[3];
  int level;
};

static struct ext2_path
ext2_walk(struct inode *ip, uint bn)
{
  struct ext2_path p = {0};
  if(bn < NDIRECT)
    p.slot[0] = bn;
  else if(bn < NDIRECT + NINDIRECT){
    p.level = 1;
    p.slot[1] = NDIRECT;
    p.slot[0] = bn - NDIRECT;
  } else {
    bn -= NDIRECT + NINDIRECT;
    if(bn >= NINDIRECT * NINDIRECT){
      p.level = -1;
      return p;
    }
    p.level = 2;
    p.slot[2] = NDIRECT + 1;
    p.slot[1] = bn / NINDIRECT;
    p.slot[0] = bn % NINDIRECT;
  }
  p.block[p.level] = ip->addrs[p.slot[p.level]];
  for(int i = p.level; i > 0 && p.block[i]; i--){
    struct buf *bp = bread(ip->dev, p.block[i]);
    p.block[i-1] = ((uint*)bp->data)[p.slot[i-1]];
    brelse(bp);
  }
  return p;
}

// Called under the inode lock. Publish the new branch bottom up. A caller
// creating a directory entry initializes its entire block before unlock.
static int
ext2_install(struct inode *ip, struct ext2_path *p, uint64 plan,
             char *src, uint off, uint count)
{
  if(p->level < 0 || p->block[0])
    return -1;
  int need = 1;
  while(need <= p->level && !p->block[need])
    need++;
  int rc = ext2_reserve(ip->mnt->fs_private, p->block, need, plan);
  if(rc < 0)
    return rc;
  if(src){
    struct buf *bp = bread(ip->dev, p->block[0]);
    memset(bp->data, 0, BSIZE);
    memmove(bp->data + off, src, count);
    bwrite(bp);
    brelse(bp);
  }
  for(int i = 0; i < need; i++){
    if(i == p->level){
      ip->addrs[p->slot[i]] = p->block[i];
      break;
    }
    struct buf *bp = bread(ip->dev, p->block[i+1]);
    if(i + 1 < need)
      memset(bp->data, 0, BSIZE);
    ((uint*)bp->data)[p->slot[i]] = p->block[i];
    bwrite(bp);
    brelse(bp);
  }
  return 0;
}

struct inode*
ext2_lookup_readonly(struct inode *dp, char *name)
{
  struct ext2_fs *fs = dp->mnt->fs_private;
  uint64 ino = fs_directory_query(SVC_FS_LOOKUP_EXT2, dp->inum, dp->size, dp->dev, name);
  if(!ino || ino > fs->sb.s_inodes_count)
    return 0;
  return ext2_iget(dp->mnt, ino);
}

static struct inode*
ext2_lookup(struct inode *dp, char *name)
{
  struct ext2_fs *fs = (struct ext2_fs*)dp->mnt->fs_private;
  uchar buf[BSIZE];
  struct ext2_dirent *de;
  uint off, bno, pos, alias;

  if(dp->type != T_DIR)
    return 0;

  // Path components are truncated to DIRSIZ characters by the namei
  // layer, so a query of exactly DIRSIZ chars may be the truncation of
  // a longer on-disk name.  Remember the first such alias candidate;
  // an exact short match always wins.
  alias = 0;
  for(off = 0; off < dp->size; off += fs->block_size){
    bno = ext2_walk(dp, off / fs->block_size).block[0];
    if(bno == 0)
      continue;
    if(block_read_bytes(fs->dev, ext2_block_offset(fs, bno),
                        buf, fs->block_size) < 0)
      return 0;
    for(pos = 0; pos < fs->block_size; ){
      de = (struct ext2_dirent*)(buf + pos);
      if(de->rec_len < 8 || pos + de->rec_len > fs->block_size)
        break;
      if(de->inode != 0){
        if(de->name_len <= DIRSIZ){
          if(ext2_nameeq(name, de->name, de->name_len))
            return ext2_iget(dp->mnt, de->inode);
        } else if(alias == 0 && ext2_namelen(name) == DIRSIZ &&
                  memcmp(name, de->name, DIRSIZ) == 0){
          alias = de->inode;
        }
      }
      pos += de->rec_len;
    }
  }

  if(alias)
    return ext2_iget(dp->mnt, alias);

  return 0;
}

// Check the proposed offset against one parent block, including record
// boundaries. A truncated lookup alias never authorizes removing a name.
static struct inode*
ext2_unlink_target(struct inode *dp, char *name, uint *entry_off)
{
  uint64 slot = fs_directory_query(SVC_FS_UNLINK_SLOT, dp->inum, dp->size, dp->dev, name);
  struct ext2_fs *fs = dp->mnt->fs_private;
  uint ino = slot >> 32, off = slot;
  if(!ino || ino > fs->sb.s_inodes_count || off >= dp->size || off % 4)
    return 0;
  uint bno = ext2_walk(dp, off / BSIZE).block[0];
  if(!bno)
    return 0;
  struct buf *bp = bread(fs->dev, bno);
  int valid = 0;
  for(uint pos = 0; pos <= off % BSIZE && pos + 8 <= BSIZE; ){
    struct ext2_dirent *de = (void*)(bp->data + pos);
    if(de->rec_len < 8 || de->rec_len % 4 || pos + de->rec_len > BSIZE ||
       de->name_len > de->rec_len - 8)
      break;
    if(pos == off % BSIZE && de->inode == ino &&
       ext2_nameeq(name, de->name, de->name_len)){
      *entry_off = ext2_block_offset(fs, bno) + pos;
      valid = 1;
      break;
    }
    pos += de->rec_len;
  }
  brelse(bp);
  return valid ? ext2_iget(dp->mnt, ino) : 0;
}

static int
ext2_remove_dirent(struct ext2_fs *fs, uint entry_off)
{
  struct ext2_dirent de;

  if(block_read_bytes(fs->dev, entry_off, (uchar*)&de, 8) < 0)
    return -1;
  de.inode = 0;
  return block_write_bytes(fs->dev, entry_off, (uchar*)&de, 8) == 8 ? 0 : -1;
}

// Under the parent lock, bind a proposed insertion to a record boundary.
// A free record can be reused. An occupied one may be split at its exact
// aligned length. block == 0 denotes growth at the end of the directory.
struct ext2_slot {
  uint block, base, pos;
};

static int
ext2_check_slot(struct inode *dp, char *name, uint off, struct ext2_slot *slot)
{
  uint len = ext2_namelen(name);
  if(!len || len > EXT2_NAME_MAX || off > dp->size || off % 4 || dp->size % BSIZE)
    return -1;
  struct ext2_path path = ext2_walk(dp, off / BSIZE);
  if(path.level < 0)
    return -1;
  *slot = (struct ext2_slot){.block = path.block[0], .pos = off % BSIZE};
  if(off == dp->size)
    return slot->block ? -1 : 0;
  if(!slot->block)
    return -1;

  struct buf *bp = bread(dp->dev, slot->block);
  int ok = 0;
  for(uint pos = 0; pos <= slot->pos && pos + 8 <= BSIZE; ){
    struct ext2_dirent *de = (void*)(bp->data + pos);
    if(de->rec_len < 8 || de->rec_len % 4 || pos + de->rec_len > BSIZE ||
       de->name_len > de->rec_len - 8)
      break;
    uint used = de->inode ? ext2_align4(8 + de->name_len) : 0;
    if(pos + used == slot->pos && used + ext2_align4(8 + len) <= de->rec_len){
      slot->base = pos;
      ok = 1;
      break;
    }
    pos += de->rec_len;
  }
  brelse(bp);
  return ok ? 0 : -1;
}

static int
ext2_dir_add(struct inode *dp, char *name, uint inum, uchar type, struct ext2_slot *slot)
{
  uint bno = slot->block;
  if(!bno){
    struct ext2_path path = ext2_walk(dp, dp->size / BSIZE);
    if(ext2_install(dp, &path, 0, 0, 0, 0) < 0)
      return -1;
    bno = path.block[0];
  }
  struct buf *bp = bread(dp->dev, bno);
  struct ext2_dirent *de = (void*)(bp->data + slot->pos);
  if(!slot->block){
    memset(bp->data, 0, BSIZE);
    de->rec_len = BSIZE;
  } else if(slot->pos != slot->base){
    struct ext2_dirent *prev = (void*)(bp->data + slot->base);
    uint used = slot->pos - slot->base;
    de->rec_len = prev->rec_len - used;
    prev->rec_len = used;
  }
  de->inode = inum;
  de->name_len = ext2_namelen(name);
  de->file_type = type;
  memmove(de->name, name, de->name_len);
  bwrite(bp);
  brelse(bp);
  if(!slot->block){
    dp->size += BSIZE;
    ext2_sync_inode(dp);
  }
  return 0;
}

static int
ext2_init_dir(struct ext2_fs *fs, uint inum, uint parent, uint bno)
{
  struct buf *bp;
  struct ext2_dirent *de;
  uint dotlen;

  bp = bread(fs->dev, bno);
  memset(bp->data, 0, BSIZE);

  dotlen = ext2_align4(8 + 1);
  de = (struct ext2_dirent*)bp->data;
  de->inode = inum;
  de->rec_len = dotlen;
  de->name_len = 1;
  de->file_type = EXT2_FT_DIR;
  memmove(de->name, ".", 1);

  de = (struct ext2_dirent*)(bp->data + dotlen);
  de->inode = parent;
  de->rec_len = fs->block_size - dotlen;
  de->name_len = 2;
  de->file_type = EXT2_FT_DIR;
  memmove(de->name, "..", 2);

  bwrite(bp);
  brelse(bp);
  return 0;
}

static struct inode*
ext2_create(struct inode *dp, char *name, short type, uint inum, uint off)
{
  struct ext2_fs *fs = (struct ext2_fs*)dp->mnt->fs_private;
  struct ext2_dinode di;
  uint bno = 0;

  if(type != T_FILE && type != T_DIR)
    return 0;

  struct ext2_slot slot;
  if(ext2_check_slot(dp, name, off, &slot) < 0 || ext2_claim_inode(fs, type, inum) < 0)
    return 0;

  memset(&di, 0, sizeof(di));
  di.i_mode = ext2_type_to_mode(type);
  di.i_links_count = type == T_DIR ? 2 : 1;

  if(type == T_DIR){
    if(ext2_reserve(fs, &bno, 1, 0) < 0){
      ext2_free_inode(fs, inum, type);
      return 0;
    }
    if(ext2_init_dir(fs, inum, dp->inum, bno) < 0){
      ext2_free_block(fs, bno);
      ext2_free_inode(fs, inum, type);
      return 0;
    }
    di.i_size = fs->block_size;
    di.i_blocks = fs->block_size / 512;
    di.i_block[0] = bno;
  }

  if(ext2_write_dinode(fs, inum, &di) < 0){
    if(type == T_DIR)
      ext2_free_block(fs, bno);
    ext2_free_inode(fs, inum, type);
    return 0;
  }

  if(ext2_dir_add(dp, name, inum,
                  type == T_DIR ? EXT2_FT_DIR : EXT2_FT_REG_FILE, &slot) < 0){
    if(type == T_DIR)
      ext2_free_block(fs, bno);
    ext2_free_inode(fs, inum, type);
    return 0;
  }

  if(type == T_DIR){
    dp->nlink++;
    ext2_sync_inode(dp);
  }

  return ext2_iget(dp->mnt, inum);
}

static int
ext2_unlink(struct inode *dp, char *name)
{
  struct ext2_fs *fs = (struct ext2_fs*)dp->mnt->fs_private;
  uint entry_off;
  struct inode *ip = ext2_unlink_target(dp, name, &entry_off);
  if(ip == 0)
    return -1;

  ilock(ip);
  if(ip->type == T_DIR && !fs_dir_empty(ip)){
    iunlockput(ip);
    return -1;
  }

  if(vfs_mountpoint(ip) != 0){
    // Cannot unlink a directory that is used as a mount point.
    iunlockput(ip);
    return -1;
  }

  if(ext2_remove_dirent(fs, entry_off) < 0){
    iunlockput(ip);
    return -1;
  }

  if(ip->type == T_DIR){
    dp->nlink--;
    ext2_sync_inode(dp);
    ip->nlink = 0;
  } else if(ip->nlink > 0){
    ip->nlink--;
  }

  // Only drop the link count here. Blocks and the inode itself are
  // released by iput() once the last open reference goes away.
  ext2_sync_inode(ip);
  iunlockput(ip);
  return 0;
}

static int
ext2_link(struct inode *ip, struct inode *dp, char *name)
{
  if(ip->type != T_FILE || dp->type != T_DIR)
    return -1;

  ilock(dp);
  struct ext2_slot slot;
  int off = fs_link_slot(dp, name);
  if(!dp->nlink || off < 0 || ext2_check_slot(dp, name, off, &slot) < 0){
    iunlock(dp);
    return -1;
  }
  ilock(ip);
  if(!ip->nlink){
    iunlock(ip);
    iunlock(dp);
    return -1;
  }
  ip->nlink++;
  if(ext2_sync_inode(ip) < 0){
    ip->nlink--;
    iunlock(ip);
    iunlock(dp);
    return -1;
  }
  iunlock(ip);

  fs_dir_changed(dp->dev);
  if(ext2_dir_add(dp, name, ip->inum, EXT2_FT_REG_FILE, &slot) < 0){
    iunlock(dp);
    ilock(ip);
    ip->nlink--;
    ext2_sync_inode(ip);
    iunlock(ip);
    return -1;
  }
  iunlock(dp);

  return 0;
}

// A mapped overwrite must name the existing block and no new tables.
int
ext2_commit_span(struct inode *ip, uint off, uint64 target, char *bytes, uint count)
{
  if(!target || !count || count > BSIZE - off % BSIZE)
    return -1;
  uint index = off / BSIZE;
  struct ext2_path path = ext2_walk(ip, index);
  uint old = path.block[0];
  if(old){
    struct ext2_fs *fs = ip->mnt->fs_private;
    if(old != target || old >= fs->sb.s_blocks_count || old >= EXT2SIZE ||
       block_write_bytes(ip->dev, old * BSIZE + off % BSIZE, (uchar*)bytes, count) != count)
      return -1;
    if(off + count <= ip->size)
      return count;
  } else {
    int rc = ext2_install(ip, &path, target, bytes, off % BSIZE, count);
    if(rc < 0)
      return rc;
  }
  uint size = ip->size;
  if(off + count > size)
    ip->size = off + count;
  if(ext2_sync_inode(ip) < 0){
    ip->size = size;
    if(!old && index < NDIRECT){
      ip->addrs[index] = 0;
      ext2_free_block(ip->mnt->fs_private, path.block[0]);
    }
    return -1;
  }
  return count;
}

static void
ext2_itrunc(struct inode *ip)
{
  struct ext2_fs *fs = (struct ext2_fs*)ip->mnt->fs_private;
  struct buf *bp;
  uint *indirect;
  int i;

  for(i = 0; i < NDIRECT; i++){
    if(ip->addrs[i]){
      ext2_free_block(fs, ip->addrs[i]);
      ip->addrs[i] = 0;
    }
  }

  if(ip->addrs[NDIRECT]){
    bp = bread(fs->dev, ip->addrs[NDIRECT]);
    indirect = (uint*)bp->data;
    for(i = 0; i < fs->block_size / sizeof(uint); i++)
      if(indirect[i])
        ext2_free_block(fs, indirect[i]);
    brelse(bp);
    ext2_free_block(fs, ip->addrs[NDIRECT]);
    ip->addrs[NDIRECT] = 0;
  }

  if(ip->addrs[NDIRECT+1]){
    bp = bread(fs->dev, ip->addrs[NDIRECT+1]);
    indirect = (uint*)bp->data;
    for(i = 0; i < fs->block_size / sizeof(uint); i++){
      if(indirect[i]){
        struct buf *ibp;
        uint *inner;
        int j;

        ibp = bread(fs->dev, indirect[i]);
        inner = (uint*)ibp->data;
        for(j = 0; j < fs->block_size / sizeof(uint); j++)
          if(inner[j])
            ext2_free_block(fs, inner[j]);
        brelse(ibp);
        ext2_free_block(fs, indirect[i]);
      }
    }
    brelse(bp);
    ext2_free_block(fs, ip->addrs[NDIRECT+1]);
    ip->addrs[NDIRECT+1] = 0;
  }

  ip->size = 0;
  ext2_sync_inode(ip);

  // Truncating an inode whose link count reached zero (called from
  // iput() after the last close of an unlinked file) also releases
  // the inode itself; O_TRUNC on a linked file keeps it.
  if(ip->nlink == 0)
    ext2_free_inode(fs, ip->inum, ip->type);
}

static int
ext2_mount(struct mount *mnt, const struct mount_plan *plan)
{
  struct ext2_super sb;
  struct ext2_group_desc gd;
  // Retain the original headers for allocator updates. Never use a
  // proposed disk address as a pointer before checking its binding.
  if(ext2fs.used || plan->root != EXT2_ROOT_INO ||
     block_read_bytes(mnt->dev, EXT2_SUPER_OFFSET, (uchar*)&sb, sizeof(sb)) < 0 ||
     sb.s_magic != 0xef53 || sb.s_first_data_block != 1 || sb.s_log_block_size != 0 ||
     sb.s_blocks_count > EXT2SIZE || sb.s_inodes_count > BSIZE * 8 ||
     plan->stride != (sb.s_inode_size ? sb.s_inode_size : 128) ||
     plan->stride < sizeof(struct ext2_dinode) || BSIZE % plan->stride ||
     block_read_bytes(mnt->dev, 2 * BSIZE, (uchar*)&gd, sizeof(gd)) < 0 ||
     plan->start != gd.bg_inode_table || plan->start >= sb.s_blocks_count ||
     (uint64)sb.s_inodes_count * plan->stride > (sb.s_blocks_count - plan->start) * BSIZE ||
     gd.bg_block_bitmap <= 2 || gd.bg_block_bitmap >= plan->start ||
     gd.bg_inode_bitmap <= 2 || gd.bg_inode_bitmap >= plan->start ||
     gd.bg_block_bitmap == gd.bg_inode_bitmap)
    return -1;

  memset(&ext2fs, 0, sizeof(ext2fs));
  ext2fs.used = 1;
  ext2fs.dev = mnt->dev;
  ext2fs.block_size = BSIZE;
  ext2fs.inode_size = plan->stride;
  ext2fs.sb = sb;
  ext2fs.gd = gd;
  initsleeplock(&ext2fs.lock, "ext2fs");

  mnt->fs_private = &ext2fs;
  mnt->root = ext2_iget(mnt, plan->root);
  if(mnt->root == 0){
    memset(&ext2fs, 0, sizeof(ext2fs));
    mnt->fs_private = 0;
    return -1;
  }

  return 0;
}

static void
ext2_unmount(struct mount *mnt)
{
  memset(&ext2fs, 0, sizeof(ext2fs));
  mnt->fs_private = 0;
}

static struct inode_ops ext2_inode_ops = {
  .trunc = ext2_itrunc,
  .lookup = ext2_lookup,
  .create = ext2_create,
  .unlink = ext2_unlink,
  .link = ext2_link,
};

static struct fs_ops ext2_fs_ops = {
  .mount = ext2_mount,
  .unmount = ext2_unmount,
};

struct fs_ops*
ext2_get_fs_ops(void)
{
  return &ext2_fs_ops;
}
