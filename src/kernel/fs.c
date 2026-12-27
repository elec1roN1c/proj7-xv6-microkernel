// Based on MIT xv6 rev5 via BUAA HandsoMeOS 41290d3. See src/NOTICE.md.
// File system implementation.  Five layers:
//   + Blocks: allocator for raw disk blocks.
//   + Log: crash recovery for multi-step updates.
//   + Files: inode allocator, reading, writing, metadata.
//   + Directories: inode with special contents (list of other inodes!)
//   + Names: paths like /usr/rtm/xv6/fs.c for convenient naming.
//
// This file contains the low-level file system manipulation
// routines.  The (higher-level) system call implementations
// are in sysfile.c.

#include "types.h"
#include "riscv.h"
#include "defs.h"
#include "param.h"
#include "stat.h"
#include "spinlock.h"
#include "proc.h"
#include "sleeplock.h"
#include "fs.h"
#include "buf.h"
#include "file.h"
#include "ipc.h"
#include "svc.h"
#include "svcproxy.h"

#define min(a, b) ((a) < (b) ? (a) : (b))
// there should be one superblock per disk device, but we run with
// only one device
struct superblock sb; 

// Read the super block.
static void
readsb(int dev, struct superblock *sb)
{
  struct buf *bp;

  bp = bread(dev, 1);
  memmove(sb, bp->data, sizeof(*sb));
  brelse(bp);
}

// Init fs
void
fsinit(int dev) {
  readsb(dev, &sb);
  if(sb.magic != FSMAGIC)
    panic("invalid file system");
  initlog(dev, &sb);
  fs_write_seed();
  ireclaim(dev);
}

// Zero a block.
static void
bzero(int dev, int bno)
{
  struct buf *bp;

  bp = bread(dev, bno);
  memset(bp->data, 0, BSIZE);
  log_write(bp);
  brelse(bp);
}

// Blocks.

// Free a disk block.
static void
bfree(int dev, uint b)
{
  struct buf *bp;
  int bi, m;

  bp = bread(dev, BBLOCK(b, sb));
  bi = b % BPB;
  m = 1 << (bi % 8);
  if((bp->data[bi/8] & m) == 0)
    panic("freeing free block");
  bp->data[bi/8] &= ~m;
  log_write(bp);
  brelse(bp);
}

// Inodes.
//
// An inode describes a single unnamed file.
// The inode disk structure holds metadata: the file's type,
// its size, the number of links referring to it, and the
// list of blocks holding the file's content.
//
// The inodes are laid out sequentially on disk at block
// sb.inodestart. Each inode has a number, indicating its
// position on the disk.
//
// The kernel keeps a table of in-use inodes in memory
// to provide a place for synchronizing access
// to inodes used by multiple processes. The in-memory
// inodes include book-keeping information that is
// not stored on disk: ip->ref and ip->valid.
//
// An inode and its in-memory representation go through a
// sequence of states before they can be used by the
// rest of the file system code.
//
// * Allocation: an inode is allocated if its type (on disk)
//   is non-zero. ialloc() allocates, and iput() frees if
//   the reference and link counts have fallen to zero.
//
// * Referencing in table: an entry in the inode table
//   is free if ip->ref is zero. Otherwise ip->ref tracks
//   the number of in-memory pointers to the entry (open
//   files and current directories). iget() finds or
//   creates a table entry and increments its ref; iput()
//   decrements ref.
//
// * Valid: the information (type, size, &c) in an inode
//   table entry is only correct when ip->valid is 1.
//   ilock() reads the inode from
//   the disk and sets ip->valid, while iput() clears
//   ip->valid if ip->ref has fallen to zero.
//
// * Locked: file system code may only examine and modify
//   the information in an inode and its content if it
//   has first locked the inode.
//
// Thus a typical sequence is:
//   ip = iget(dev, inum)
//   ilock(ip)
//   ... examine and modify ip->xxx ...
//   iunlock(ip)
//   iput(ip)
//
// ilock() is separate from iget() so that system calls can
// get a long-term reference to an inode (as for an open file)
// and only lock it for short periods (e.g., in read()).
// The separation also helps avoid deadlock and races during
// pathname lookup. iget() increments ip->ref so that the inode
// stays in the table and pointers to it remain valid.
//
// Many internal file system functions expect the caller to
// have locked the inodes involved; this lets callers create
// multi-step atomic operations.
//
// The itable.lock spin-lock protects the allocation of itable
// entries. Since ip->ref indicates whether an entry is free,
// and ip->dev and ip->inum indicate which i-node an entry
// holds, one must hold itable.lock while using any of those fields.
//
// An ip->lock sleep-lock protects all ip-> fields other than ref,
// dev, and inum. One must hold ip->lock to examine or modify inode
// contents. Extended backends may first sample valid with an acquire
// load; its release store is still performed while holding ip->lock.

struct {
  struct spinlock lock;
  struct inode inode[NINODE];
} itable;

void
iinit()
{
  int i = 0;
  
  initlock(&itable.lock, "itable");
  for(i = 0; i < NINODE; i++) {
    initsleeplock(&itable.inode[i].lock, "inode");
  }
}

// Claim precisely the inode selected by svcfs. Its type is the allocation
// bit and must still be zero under the buffer lock.
struct inode*
ialloc(struct inode *dp, short type, uint inum, uint off, uint64 blocks)
{
  uint dev = dp->dev;
  if(inum <= ROOTINO || inum >= sb.ninodes)
    return 0;
  struct buf *bp = bread(dev, IBLOCK(inum, sb));
  struct dinode *dip = (struct dinode*)bp->data + inum%IPB;
  if(dip->type || !xv6_claim_slot(dp, off, blocks, type == T_DIR)){
    brelse(bp);
    return 0;
  }
  memset(dip, 0, sizeof(*dip));
  dip->type = type;
  dip->addrs[0] = (ushort)(blocks >> 16);
  log_write(bp);
  brelse(bp);
  return iget(dev, inum);
}

// Copy a modified in-memory inode to disk.
// Must be called after every change to an ip->xxx field
// that lives on disk.
// Caller must hold ip->lock.
void
iupdate(struct inode *ip)
{
  struct buf *bp;
  struct dinode *dip;

  bp = bread(ip->dev, IBLOCK(ip->inum, sb));
  dip = (struct dinode*)bp->data + ip->inum%IPB;
  struct dinode before = *dip;
  dip->type = ip->type;
  dip->major = ip->major;
  dip->minor = ip->minor;
  dip->nlink = ip->nlink;
  dip->size = ip->size;
  // Copy only as many addresses as the on-disk dinode can hold:
  // struct inode carries one extra slot for the ext2 backend's
  // double-indirect pointer, which must not spill into the next
  // dinode in the block.
  memmove(dip->addrs, ip->addrs, sizeof(dip->addrs));
  // An in-place overwrite can leave the entire on-disk inode unchanged.
  // Compare the addresses too, including a newly installed directory block.
  if(memcmp(&before, dip, sizeof(before)) != 0)
    log_write(bp);
  brelse(bp);
}

// Find the inode with number inum on device dev
// and return the in-memory copy. Does not lock
// the inode and does not read it from disk.
struct inode*
iget(uint dev, uint inum)
{
  struct inode *ip, *empty;

  acquire(&itable.lock);

  // Is the inode already in the table?
  empty = 0;
  for(ip = &itable.inode[0]; ip < &itable.inode[NINODE]; ip++){
    if(ip->ref > 0 && ip->dev == dev && ip->inum == inum){
      ip->ref++;
      release(&itable.lock);
      return ip;
    }
    if(empty == 0 && ip->ref == 0)    // Remember empty slot.
      empty = ip;
  }

  // Recycle an inode entry.
  if(empty == 0)
    panic("iget: no inodes");

  ip = empty;
  ip->dev = dev;
  ip->inum = inum;
  ip->ref = 1;
  ip->valid = 0;
  vfs_init_inode(ip);
  release(&itable.lock);

  return ip;
}

// Increment reference count for ip.
// Returns ip to enable ip = idup(ip1) idiom.
struct inode*
idup(struct inode *ip)
{
  acquire(&itable.lock);
  ip->ref++;
  release(&itable.lock);
  return ip;
}

// Return non-zero if mnt has references other than its mount-table root.
int
vfs_mount_busy(struct mount *mnt)
{
  struct inode *ip;
  int refs;

  acquire(&itable.lock);
  for(ip = &itable.inode[0]; ip < &itable.inode[NINODE]; ip++){
    if(ip->ref == 0 || ip->mnt != mnt)
      continue;
    refs = ip->ref - (ip == mnt->root);
    if(refs > 0){
      release(&itable.lock);
      return 1;
    }
  }
  release(&itable.lock);
  return 0;
}

// Lock the given inode.
// Reads the inode from disk if necessary.
void
ilock(struct inode *ip)
{
  struct buf *bp;
  struct dinode *dip;

  if(ip == 0 || ip->ref < 1)
    panic("ilock");

  acquiresleep(&ip->lock);

  if(ip->fstype != FS_XV6)
    return;

  if(ip->valid == 0){
    bp = bread(ip->dev, IBLOCK(ip->inum, sb));
    dip = (struct dinode*)bp->data + ip->inum%IPB;
    ip->type = dip->type;
    ip->major = dip->major;
    ip->minor = dip->minor;
    ip->nlink = dip->nlink;
    ip->size = dip->size;
    // See iupdate(): copy only the on-disk address count.
    memmove(ip->addrs, dip->addrs, sizeof(dip->addrs));
    brelse(bp);
    ip->valid = 1;
    if(ip->type == 0)
      panic("ilock: no type");
  }
}

// Unlock the given inode.
void
iunlock(struct inode *ip)
{
  if(ip == 0 || !holdingsleep(&ip->lock) || ip->ref < 1)
    panic("iunlock");

  releasesleep(&ip->lock);
}

// Drop a reference to an in-memory inode.
// If that was the last reference, the inode table entry can
// be recycled.
// If that was the last reference and the inode has no links
// to it, free the inode (and its content) on disk.
// All calls to iput() must be inside a transaction in
// case it has to free the inode.
void
iput(struct inode *ip)
{
  acquire(&itable.lock);

  if(ip->ref < 1)
    panic("iput");

  if(ip->fstype != FS_XV6){
    if(ip->ref == 1 && ip->valid && ip->nlink == 0){
      // Unlinked inode with no other references: release its
      // on-disk resources through the filesystem's trunc hook.

      // ip->ref == 1 means no other process can have ip locked,
      // so this acquiresleep() won't block (or deadlock).
      acquiresleep(&ip->lock);
      // Publish the cache miss before dropping itable.lock. A concurrent
      // iget may share this inode while truncation frees its disk identity,
      // but its backend lookup must wait for the lock and refill or reject.
      __atomic_store_n(&ip->valid, 0, __ATOMIC_RELEASE);

      release(&itable.lock);

      vfs_itrunc(ip);

      releasesleep(&ip->lock);

      acquire(&itable.lock);
    }

    ip->ref--;
    if(ip->ref == 0){
      ip->valid = 0;
      ip->mnt = 0;
      ip->ops = 0;
    }
    release(&itable.lock);
    return;
  }

  if(ip->ref == 1 && ip->valid && ip->nlink == 0){
    // inode has no links and no other references: truncate and free.

    // ip->ref == 1 means no other process can have ip locked,
    // so this acquiresleep() won't block (or deadlock).
    acquiresleep(&ip->lock);
    __atomic_store_n(&ip->valid, 0, __ATOMIC_RELEASE);

    release(&itable.lock);

    itrunc(ip);
    ip->type = 0;
    iupdate(ip);

    releasesleep(&ip->lock);

    acquire(&itable.lock);
  }

  ip->ref--;
  release(&itable.lock);
}

// Common idiom: unlock, then put.
void
iunlockput(struct inode *ip)
{
  iunlock(ip);
  iput(ip);
}

void
ireclaim(int dev)
{
  for (int inum = 1; inum < sb.ninodes; inum++) {
    struct inode *ip = 0;
    struct buf *bp = bread(dev, IBLOCK(inum, sb));
    struct dinode *dip = (struct dinode *)bp->data + inum % IPB;
    if (dip->type != 0 && dip->nlink == 0) {  // is an orphaned inode
      printf("ireclaim: orphaned inode %d\n", inum);
      ip = iget(dev, inum);
    }
    brelse(bp);
    if (ip) {
      begin_op();
      ilock(ip);
      iunlock(ip);
      iput(ip);
      end_op();
    }
  }
}

// Inode content
//
// The content (data) associated with each inode is stored
// in blocks on the disk. The first NDIRECT block numbers
// are listed in ip->addrs[].  The next NINDIRECT blocks are
// listed in block ip->addrs[NDIRECT].

// Lookup cannot allocate. Both file and directory growth require a
// complete svcfs proposal, including any new indirect block.
static uint
bmap(struct inode *ip, uint bn)
{
  if(bn >= MAXFILE)
    return 0;
  uint addr = ip->addrs[bn < NDIRECT ? bn : NDIRECT];
  if(bn >= NDIRECT && addr >= sb.size - sb.nblocks && addr < sb.size){
    struct buf *bp = bread(ip->dev, addr);
    addr = ((uint*)bp->data)[bn - NDIRECT];
    brelse(bp);
  }
  return addr >= sb.size - sb.nblocks && addr < sb.size ? addr : 0;
}

// Truncate inode (discard contents).
// Caller must hold ip->lock.
void
itrunc(struct inode *ip)
{
  int i, j;
  struct buf *bp;
  uint *a;

  for(i = 0; i < NDIRECT; i++){
    if(ip->addrs[i]){
      bfree(ip->dev, ip->addrs[i]);
      ip->addrs[i] = 0;
    }
  }

  if(ip->addrs[NDIRECT]){
    bp = bread(ip->dev, ip->addrs[NDIRECT]);
    a = (uint*)bp->data;
    for(j = 0; j < NINDIRECT; j++){
      if(a[j])
        bfree(ip->dev, a[j]);
    }
    brelse(bp);
    bfree(ip->dev, ip->addrs[NDIRECT]);
    ip->addrs[NDIRECT] = 0;
  }

  ip->size = 0;
  iupdate(ip);
}

// Copy stat information from inode.
// Caller must hold ip->lock.
void
stati(struct inode *ip, struct stat *st)
{
  st->dev = ip->dev;
  st->ino = ip->inum;
  st->type = ip->type;
  st->nlink = ip->nlink;
  st->size = ip->size;
}

// Read data from inode.
// Caller must hold ip->lock.
// If user_dst==1, then dst is a user virtual address;
// otherwise, dst is a kernel address.
int
readi(struct inode *ip, int user_dst, uint64 dst, uint off, uint n)
{
  uint tot, m;
  struct buf *bp;

  if(off > ip->size || off + n < off)
    return 0;
  if(off + n > ip->size)
    n = ip->size - off;

  for(tot=0; tot<n; tot+=m, off+=m, dst+=m){
    uint addr = bmap(ip, off/BSIZE);
    if(addr == 0)
      break;
    bp = bread(ip->dev, addr);
    m = min(n - tot, BSIZE - off%BSIZE);
    if(either_copyout(user_dst, dst, bp->data + (off % BSIZE), m) == -1) {
      brelse(bp);
      tot = -1;
      break;
    }
    brelse(bp);
  }
  return tot;
}

// Write data to inode.
// Caller must hold ip->lock.
// If user_src==1, then src is a user virtual address;
// otherwise, src is a kernel address.
// Returns the number of bytes successfully written.
// If the return value is less than the requested n,
// there was an error of some kind.
int
writei(struct inode *ip, int user_src, uint64 src, uint off, uint n)
{
  uint tot, m;
  struct buf *bp;

  if(off > ip->size || off + n < off)
    return -1;
  if(off + n > MAXFILE*BSIZE)
    return -1;

  for(tot=0; tot<n; tot+=m, off+=m, src+=m){
    uint addr = bmap(ip, off/BSIZE);
    if(addr == 0)
      break;
    bp = bread(ip->dev, addr);
    m = min(n - tot, BSIZE - off%BSIZE);
    if(either_copyin(bp->data + (off % BSIZE), user_src, src, m) == -1) {
      brelse(bp);
      break;
    }
    log_write(bp);
    brelse(bp);
  }

  if(off > ip->size)
    ip->size = off;

  iupdate(ip);

  return tot;
}

// A full aligned run cannot cross the direct/indirect boundary. Its largest
// transaction has four data blocks, a bitmap, an inode, an index and a receipt.
_Static_assert((NDIRECT * BSIZE) % XV6_APPEND == 0 && XV6_APPEND / BSIZE + 4 <= MAXOPBLOCKS,
               "append must fit one mapping and one transaction");
int
xv6_check_span(struct inode *ip, uint off, uint64 target, uint n)
{
  uint data = target, index = target >> 32, bn = off / BSIZE;
  uint first = sb.size - sb.nblocks;
  uint blocks = n == XV6_APPEND ? XV6_APPEND / BSIZE : 1;
  if(!fs_write_eligible(ip, off, n) || sb.size > BPB ||
     data < first || data >= sb.size || blocks > sb.size - data ||
     (index && (index < first || index >= sb.size ||
                (index >= data && index < data + blocks))))
    return -1;

  int fresh = off == ip->size && off % BSIZE == 0;
  uint ind = ip->addrs[NDIRECT];
  if((index != 0) != (bn == NDIRECT && !ind && fresh))
    return -1;
  if(bn >= NDIRECT && !ind)
    return index ? 0 : -1;
  struct buf *bp = bn < NDIRECT ? 0 : bread(ip->dev, ind);
  uint *map = bp ? (uint*)bp->data + (bn - NDIRECT) : ip->addrs + bn;
  int ok = 1;
  for(uint i = 0; i < blocks; i++)
    if(map[i] != (fresh ? 0 : data + i))
      ok = 0;
  if(bp)
    brelse(bp);
  return ok ? 0 : -1;
}

int
xv6_commit_span(struct inode *ip, uint off, uint64 target, char *src, uint n)
{
  if(xv6_check_span(ip, off, target, n) < 0)
    return -1;
  uint data = target, index = target >> 32, bn = off / BSIZE;
  int fresh = off == ip->size && off % BSIZE == 0;
  uint blocks = n == XV6_APPEND ? XV6_APPEND / BSIZE : 1;
  struct buf *bp;
  if(fresh){
    bp = bread(ip->dev, sb.bmapstart);
    // Reserve all or none. Even the last data bit can race another allocation.
    for(uint i = 0; i < blocks + (index != 0); i++){
      uint b = i == blocks ? index : data + i;
      if(bp->data[b/8] & (1 << (b%8))){
        brelse(bp);
        return FS_RESELECT;
      }
    }
    for(uint b = data; b < data + blocks; b++)
      bp->data[b/8] |= 1 << (b%8);
    if(index)
      bp->data[index/8] |= 1 << (index%8);
    log_write(bp);
    brelse(bp);
    if(bn < NDIRECT){
      for(uint i = 0; i < blocks; i++)
        ip->addrs[bn+i] = data + i;
    } else {
      if(index)
        ip->addrs[NDIRECT] = index;
      bp = bread(ip->dev, ip->addrs[NDIRECT]);
      if(index)
        memset(bp->data, 0, BSIZE);
      for(uint i = 0; i < blocks; i++)
        ((uint*)bp->data)[bn - NDIRECT + i] = data + i;
      log_write(bp);
      brelse(bp);
    }
  }
  for(uint i = 0; i < blocks; i++){
    bp = bread(ip->dev, data + i);
    memmove(bp->data + off % BSIZE, src + i*BSIZE, n < BSIZE ? n : BSIZE);
    if(fresh && n < BSIZE)
      memset(bp->data + n, 0, BSIZE - n);
    log_write(bp);
    brelse(bp);
  }
  if(off + n > ip->size){
    ip->size = off + n;
    iupdate(ip);
  }
  return n;
}

// Directories

int
namecmp(const char *s, const char *t)
{
  return strncmp(s, t, DIRSIZ);
}

// The service nominates a slot. Re-read just that slot under the parent
// lock and bind both its exact name and its inode before changing it.
struct inode*
xv6_unlink_target(struct inode *dp, char *name, uint *off)
{
  struct dirent de;
  uint64 slot = fs_directory_query(SVC_FS_UNLINK_SLOT, dp->inum, dp->size, dp->dev, name);
  uint ino = slot >> 32;
  *off = slot;
  if(!ino || ino >= sb.ninodes || *off >= dp->size || *off % sizeof(de) ||
     readi(dp, 0, (uint64)&de, *off, sizeof(de)) != sizeof(de) ||
     de.inum != ino || namecmp(name, de.name))
    return 0;
  return iget(dp->dev, ino);
}

// The caller holds the parent and has checked the source link or the new
// inode. Validate every bit before reserving any of them, in one log op.
int
xv6_claim_slot(struct inode *dp, uint off, uint64 blocks, int child)
{
  struct dirent de;
  if(off > dp->size || off >= MAXFILE * BSIZE || off % sizeof(de) || sb.size > BPB)
    return 0;
  uint bn = off / BSIZE;
  int grow = off == dp->size && off % BSIZE == 0;
  int index = bn >= NDIRECT && !dp->addrs[NDIRECT];
  uint chosen[] = {(ushort)blocks, (ushort)(blocks >> 16), blocks >> 32};
  if((chosen[0] != 0) != grow || (chosen[1] != 0) != child ||
     (chosen[2] != 0) != index || (index && (!grow || bn != NDIRECT)))
    return 0;

  if(grow){
    if(bmap(dp, bn))
      return 0;
  } else if(off == dp->size){
    if(!bmap(dp, bn))
      return 0;
  } else if(readi(dp, 0, (uint64)&de, off, sizeof(de)) != sizeof(de) || de.inum)
    return 0;
  if(!blocks)
    return 1;

  struct buf *bp = bread(dp->dev, sb.bmapstart);
  for(int i = 0; i < 3; i++){
    uint b = chosen[i];
    if(!b)
      continue;
    if(b < sb.size - sb.nblocks || b >= sb.size || (bp->data[b/8] & (1 << (b%8))) ||
       (i > 0 && b == chosen[0]) || (i == 2 && b == chosen[1])){
      brelse(bp);
      return 0;
    }
  }
  for(int i = 0; i < 3; i++){
    uint b = chosen[i];
    if(b)
      bp->data[b/8] |= 1 << (b%8);
  }
  log_write(bp);
  brelse(bp);
  if(child)
    bzero(dp->dev, chosen[1]);
  if(grow){
    bzero(dp->dev, chosen[0]);
    if(bn < NDIRECT)
      dp->addrs[bn] = chosen[0];
    else {
      if(index)
        dp->addrs[NDIRECT] = chosen[2];
      bp = bread(dp->dev, dp->addrs[NDIRECT]);
      if(index)
        memset(bp->data, 0, BSIZE);
      ((uint*)bp->data)[bn - NDIRECT] = chosen[0];
      log_write(bp);
      brelse(bp);
    }
  }
  return 1;
}

// Caller validated the slot, or is initializing a private dot entry.
int
dirlink(struct inode *dp, char *name, uint inum, uint off)
{
  struct dirent de;
  strncpy(de.name, name, DIRSIZ);
  de.inum = inum;
  if(writei(dp, 0, (uint64)&de, off, sizeof(de)) != sizeof(de))
    return -1;

  return 0;
}

// Paths

// Copy the next path element from path into name.
// Return a pointer to the element following the copied one.
// The returned path has no leading slashes,
// so the caller can check *path=='\0' to see if the name is the last one.
// If no name to remove, return 0.
//
// Examples:
//   skipelem("a/bb/c", name) = "bb/c", setting name = "a"
//   skipelem("///a//bb", name) = "bb", setting name = "a"
//   skipelem("a", name) = "", setting name = "a"
//   skipelem("", name) = skipelem("////", name) = 0
//
static char*
skipelem(char *path, char *name)
{
  char *s;
  int len;

  while(*path == '/')
    path++;
  if(*path == 0)
    return 0;
  s = path;
  while(*path != '/' && *path != 0)
    path++;
  len = path - s;
  if(len >= DIRSIZ)
    memmove(name, s, DIRSIZ);
  else {
    memmove(name, s, len);
    name[len] = 0;
  }
  while(*path == '/')
    path++;
  return path;
}

// Bump under the parent lock before a namespace edit, or before publishing
// a new mount. Unrelated edits can evict hits but cannot resurrect a name.
// On wrap, leave that volume uncached until reboot.
static uint epoch[] = { [ROOTDEV] = 1, [EXT2DEV] = 1, [FAT32DEV] = 1 };

void
fs_dir_changed(uint dev)
{
  uint old = __atomic_load_n(&epoch[dev], __ATOMIC_RELAXED);
  while(old && !__atomic_compare_exchange_n(&epoch[dev], &old, old + 1, 0,
                                           __ATOMIC_RELEASE, __ATOMIC_RELAXED))
    ;
}

// Zero means uncached. Keep the sign bit clear for syscall returns.
uint
fs_volume_epoch(uint dev)
{
  uint value = __atomic_load_n(&epoch[dev], __ATOMIC_ACQUIRE);
  return value >> 31 ? 0 : value;
}

// The caller holds the shared I/O gate and the parent lock. The service
// uses raw cache reads only. A missing or invalid reply cannot fall through
// to the old directory scan.
static uint64
directory_request(int op, uint parent, uint size, uint dev, char *name, uint64 *blocks)
{
  uint64 stamp = (uint64)fs_volume_epoch(dev) << 32 | size;
  _Static_assert(SVC_FS_NAME_OFFSET + DIRSIZ == sizeof(((struct ipc_msg *)0)->args),
                 "lookup name must fit in the IPC arguments");
  while(!killed(myproc())){
    int pid = svc_wait_ready(SVC_FS);
    if(pid < 0)
      return 0;
    struct ipc_msg msg = { .op = op,
                           .args = {parent, stamp, dev, 0} };
    if(name)
      strncpy((char *)&msg.args + SVC_FS_NAME_OFFSET, name, DIRSIZ);
    if(kipc_call(pid, &msg) < 0){
      if(svc_lookup(SVC_FS) != pid)
        continue;
      return 0;
    }
    if(blocks)
      *blocks = svc_dir_unpack(msg.args);
    if(msg.sender != pid || msg.op != op ||
       msg.args[0] != parent || msg.args[1] != stamp || msg.args[2] != dev)
      return 0;
    return msg.args[3];
  }
  return 0;
}

uint64
fs_directory_query(int op, uint parent, uint size, uint dev, char *name)
{
  return directory_request(op, parent, size, dev, name, 0);
}

uint64
fs_alloc_slot(struct inode *dp, char *name, short type, uint64 *blocks)
{
  uint parent = dp->dev == FAT32DEV ? dp->addrs[0] : dp->inum;
  return directory_request(SVC_FS_ALLOC, parent, type, dp->dev, name, blocks);
}

// A hard link needs a name slot but no free inode. Keep the duplicate
// check under the same parent lock as the subsequent slot validation.
int
fs_link_slot(struct inode *dp, char *name, uint64 *blocks)
{
  uint64 plan = directory_request(SVC_FS_LINK_SLOT, dp->inum, dp->size, dp->dev, name, blocks);
  if(!(plan & SVC_FS_HAS_SLOT) || (uint)plan)
    return -1;
  if(fs_name_check(dp, name) != SVC_FS_ABSENT)
    return -1;
  return SVC_FS_SLOT_OFFSET(plan);
}

// The unlink caller pins and locks both parent and victim. Only a
// matching, explicit "empty" reply permits a directory removal.
int
fs_dir_empty(struct inode *ip)
{
  int fat = ip->fstype == FS_FAT32;
  return fs_directory_query(SVC_FS_EMPTY, fat ? ip->addrs[0] : ip->inum,
                            fat ? 0 : ip->size, ip->dev, 0) == 1;
}

// No name scan in the kernel. Bind the returned identity only, with an
// extra on-disk entry/cluster consistency check for FAT32.
struct inode*
fs_bind_child(struct inode *dp, uint64 result)
{
  if(!result || result == SVC_FS_ABSENT)
    return 0;
  if(dp->fstype == FS_XV6)
    return result < sb.ninodes ? iget(dp->dev, result) : 0;
  if(dp->fstype == FS_EXT2)
    return ext2_bind_child(dp, result);
  if(dp->fstype == FS_FAT32)
    return fat32_bind_child(dp, result);
  return 0;
}

// Unlike a read-only lookup, a failed check must not permit creation.
uint64
fs_name_check(struct inode *dp, char *name)
{
  int fat = dp->fstype == FS_FAT32;
  return fs_directory_query(SVC_FS_CHECK_NAME, fat ? dp->addrs[0] : dp->inum,
                            fat ? 0 : dp->size, dp->dev, name);
}

// The parent is locked. Only self and crossing out of a mounted root
// depend on live kernel objects rather than the on-disk directory.
struct inode*
fs_path_child(struct inode *ip, char *name)
{
  if(!namecmp(name, "."))
    return idup(ip);
  if(!namecmp(name, "..")){
    struct inode *up = vfs_mount_parent(ip);
    return up ? up : fs_bind_child(ip, fs_name_check(ip, name));
  }
  int fat = ip->fstype == FS_FAT32;
  int op = fat ? SVC_FS_LOOKUP_FAT32 :
           ip->fstype == FS_EXT2 ? SVC_FS_LOOKUP_EXT2 : SVC_FS_LOOKUP_XV6;
  uint64 result = fs_directory_query(op, fat ? ip->addrs[0] : ip->inum,
                                     fat ? 0 : ip->size, ip->dev, name);
  return fs_bind_child(ip, result);
}

// Look up and return the inode for a path name.
// If parent != 0, return the inode for the parent and copy the final
// path element into name, which must have room for DIRSIZ bytes.
// Must be called inside a transaction since it calls iput().
static struct inode*
namex(char *path, int nameiparent, char *name)
{
  struct inode *ip, *next, *root;

  if(*path == '/')
    ip = iget(ROOTDEV, ROOTINO);
  else
    ip = idup(myproc()->cwd);

  while((path = skipelem(path, name)) != 0){
    ilock(ip);
    if(ip->type != T_DIR){
      iunlockput(ip);
      return 0;
    }
    if(nameiparent && *path == '\0'){
      // Stop one level early.
      iunlock(ip);
      return ip;
    }
    next = fs_path_child(ip, name);
    if(next == 0){
      iunlockput(ip);
      return 0;
    }
    iunlockput(ip);
    if((root = vfs_mounted_root(next)) != 0){
      iput(next);
      next = root;
    }
    ip = next;
  }
  if(nameiparent){
    iput(ip);
    return 0;
  }
  return ip;
}

struct inode*
namei(char *path)
{
  char name[DIRSIZ];
  return namex(path, 0, name);
}

struct inode*
nameiparent(char *path, char *name)
{
  return namex(path, 1, name);
}
