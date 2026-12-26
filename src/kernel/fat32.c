// SPDX-License-Identifier: BSD-2-Clause
// Based on BUAA HandsoMeOS 41290d3. See src/NOTICE.md.
#include "types.h"
#include "riscv.h"
#include "defs.h"
#include "param.h"
#include "stat.h"
#include "fs.h"
#include "spinlock.h"
#include "sleeplock.h"
#include "file.h"
#include "vfs.h"
#include "svc.h"
#include "fat32name.h"
#include "fatorphan.h"

#define FAT32_ROOT_INO   2
#define FAT32_EOC        0x0ffffff8
#define FAT32_MASK       0x0fffffff

#define BPB_BYTSPERSEC   11
#define BPB_SECPERCLUS   13
#define BPB_RSVDSECCNT   14
#define BPB_NUMFATS      16
#define BPB_TOTSEC32     32
#define BPB_FATSZ32      36
#define BPB_ROOTCLUS     44

struct fat32_fs {
  int used;
  uint dev;
  uint bytes_per_sec;
  uint sec_per_clus;
  uint cluster_size;
  uint rsvd_sec;
  uint num_fats;
  uint fat_sz;
  uint total_sec;
  uint root_clus;
  uint data_sec;
  uint data_start_sec;
  uint nclus;
  uint next_free;
  int tracked;
  struct fat_orphan_disk orphans;
  // Serializes FAT allocation and free paths (including the next_free
  // hint) across CPUs.  Only ever taken after inode locks and before
  // buffer locks.
  struct sleeplock lock;
};

static struct fat32_fs fat32fs;
static struct inode_ops fat32_inode_ops;
static struct fs_ops fat32_fs_ops;

static ushort
fat32_get16(uchar *p)
{
  return p[0] | (p[1] << 8);
}

static uint
fat32_get32(uchar *p)
{
  return (uint)p[0] | ((uint)p[1] << 8) |
         ((uint)p[2] << 16) | ((uint)p[3] << 24);
}

static void
fat32_put32(uchar *p, uint v)
{
  p[0] = v & 0xff;
  p[1] = (v >> 8) & 0xff;
  p[2] = (v >> 16) & 0xff;
  p[3] = (v >> 24) & 0xff;
}

static uint
fat32_min(uint a, uint b)
{
  return a < b ? a : b;
}

static uint
fat32_clus_offset(struct fat32_fs *fs, uint clus)
{
  return (fs->data_start_sec + (clus - 2) * fs->sec_per_clus) *
         fs->bytes_per_sec;
}

static uint
fat32_fat_offset(struct fat32_fs *fs, int fatno, uint clus)
{
  return (fs->rsvd_sec + fatno * fs->fat_sz) * fs->bytes_per_sec + clus * 4;
}

static int
fat32_is_eoc(uint v)
{
  return (v & FAT32_MASK) >= FAT32_EOC;
}

static void
fat32_set_cluster(struct fat32_dirent *de, uint clus)
{
  de->clus_hi = clus >> 16;
  de->clus_lo = clus & 0xffff;
}

static int
fat32_read_fat(struct fat32_fs *fs, uint clus, uint *val)
{
  uchar buf[4];

  if(clus < 2 || clus > fs->nclus + 1)
    return -1;
  if(block_read_bytes(fs->dev, fat32_fat_offset(fs, 0, clus),
                      buf, sizeof(buf)) != sizeof(buf))
    return -1;
  *val = fat32_get32(buf) & FAT32_MASK;
  return 0;
}

static int
fat32_write_fat(struct fat32_fs *fs, uint clus, uint val)
{
  uchar buf[4];
  int i;

  if(clus < 2 || clus > fs->nclus + 1)
    return -1;
  fat32_put32(buf, val & FAT32_MASK);
  for(i = 0; i < fs->num_fats; i++){
    if(block_write_bytes(fs->dev, fat32_fat_offset(fs, i, clus),
                         buf, sizeof(buf)) != sizeof(buf))
      return -1;
  }
  return 0;
}

// Only the tagged mkfat32 layout uses this sector. The allocation lock
// serializes updates. During cold recovery the mount is still unpublished.
static void
save_orphans(struct fat32_fs *fs)
{
  struct fat_orphan_disk *d = &fs->orphans;
  d->copy = d->state;
  if(block_write_bytes(fs->dev, FAT_ORPHAN_BLOCK*BSIZE, (uchar*)d, sizeof(*d)) != sizeof(*d))
    panic("FAT orphan record");
}

// Each run is contained in one sector of each FAT. Clear the mirror
// first: while the primary is intact it still describes the whole run.
static void
clear_run(struct fat32_fs *fs, uint first, uint count)
{
  static uchar zero[512];
  for(int i = 1; i >= 0; i--)
    if(block_write_bytes(fs->dev, fat32_fat_offset(fs, i, first), zero, 4*count) != 4*count)
      panic("FAT orphan clear");
  if(first < fs->next_free)
    fs->next_free = first;
}

static int
release_orphan(struct fat32_fs *fs, int slot)
{
  struct fat_orphans *s = &fs->orphans.state;
  while(s->head[slot]){
    uint first = s->head[slot], last = first, next;
    for(;;){
      if(fat32_read_fat(fs, last, &next) < 0 ||
         (!fat32_is_eoc(next) && (next <= 2 || next - 2 >= fs->nclus ||
                                  (next >= first && next <= last))))
        return -1;
      if(next != last+1 || next % FAT_PER_SECTOR == 0)
        break;
      last = next;
    }
    s->head[slot] = fat32_is_eoc(next) ? 0 : next;
    // An unreused tombstone and the saved intent already identify a
    // single terminal run. Otherwise persist the successor and range
    // before clearing anything. Never infer a successor from zeros.
    if(s->head[slot] || fs->orphans.copy.removing != slot+1){
      s->clearing = first;
      s->entry = last - first;
      save_orphans(fs);
    }
    clear_run(fs, first, last-first+1);
  }
  s->clearing = s->entry = 0;
  save_orphans(fs);
  return 0;
}

enum { NOT_TRACKED, TARGET, GAP };

// The writer gate admits one extending write at a time. It may reserve
// the proposed target before filling a hole left by another handle.
static void
stage_orphan(struct fat32_fs *fs, int role, uint clus)
{
  if(role && fs->tracked){
    fs->orphans.state.loose[role-1] = clus;
    save_orphans(fs);
  }
}

static void
finish_orphan(struct fat32_fs *fs, int role)
{
  if(role && fs->tracked){
    acquiresleep(&fs->lock);
    stage_orphan(fs, role, 0);
    releasesleep(&fs->lock);
  }
}

static int
fat32_init_cluster(struct fat32_fs *fs, uint clus, char *initial, uint pos, uint count)
{
  uchar zero[BSIZE];
  uint off, n;

  for(off = 0; off < fs->cluster_size; off += n){
    n = fat32_min(BSIZE, fs->cluster_size - off);
    memset(zero, 0, n);
    if(initial && pos >= off && pos < off + n)
      memmove(zero + (pos - off), initial, count);
    if(block_write_bytes(fs->dev, fat32_clus_offset(fs, clus) + off,
                         zero, n) != n)
      return -1;
  }
  return 0;
}

static int
fat32_claim_cluster(struct fat32_fs *fs, uint wanted, char *initial, uint pos, uint count, int role)
{
  uint clus, val, start;

  acquiresleep(&fs->lock);

  // Next-free hint: continue where the last allocation stopped
  // instead of rescanning the FAT from cluster 2 every time.
  start = wanted ? wanted : fs->next_free;
  if(start < 2 || start > fs->nclus + 1)
    start = 2;
  clus = start;
  for(;;){
    if(fat32_read_fat(fs, clus, &val) < 0){
      releasesleep(&fs->lock);
      return 0;
    }
    if(wanted && val){
      releasesleep(&fs->lock);
      return FS_RESELECT;
    }
    if(val == 0){
      stage_orphan(fs, role, clus);
      if(fat32_write_fat(fs, clus, FAT32_EOC) < 0){
        stage_orphan(fs, role, 0);
        releasesleep(&fs->lock);
        return 0;
      }
      if(fat32_init_cluster(fs, clus, initial, pos, count) < 0){
        fat32_write_fat(fs, clus, 0);
        stage_orphan(fs, role, 0);
        releasesleep(&fs->lock);
        return 0;
      }
      fs->next_free = clus + 1;
      releasesleep(&fs->lock);
      return clus;
    }
    clus++;
    if(clus > fs->nclus + 1)
      clus = 2;
    if(clus == start){
      releasesleep(&fs->lock);
      return 0;
    }
  }
}

static void
fat32_free_after(struct fat32_fs *fs, uint first)
{
  uint next, cur;

  if(first < 2)
    return;
  if(fat32_read_fat(fs, first, &cur) < 0)
    return;
  fat32_write_fat(fs, first, FAT32_EOC);

  while(!fat32_is_eoc(cur) && cur >= 2){
    if(fat32_read_fat(fs, cur, &next) < 0)
      break;
    fat32_write_fat(fs, cur, 0);
    if(cur < fs->next_free)
      fs->next_free = cur;
    cur = next;
  }
}

static void
fat32_free_chain(struct fat32_fs *fs, uint first)
{
  acquiresleep(&fs->lock);
  if(fs->tracked){
    for(int i = 0; i < FAT_ORPHAN_SLOTS; i++){
      if(fs->orphans.state.head[i] == first && first){
        release_orphan(fs, i);
        releasesleep(&fs->lock);
        return;
      }
    }
  }
  fat32_free_after(fs, first);
  if(first >= 2){
    fat32_write_fat(fs, first, 0);
    if(first < fs->next_free)
      fs->next_free = first;
    if(fs->orphans.state.loose[TARGET-1] == first)
      stage_orphan(fs, TARGET, 0);
  }
  releasesleep(&fs->lock);
}

static uint
fat32_cluster_at(struct inode *ip, uint index, int alloc)
{
  struct fat32_fs *fs = (struct fat32_fs*)ip->mnt->fs_private;
  uint clus, next, cur;

  // Walk the chain from the cached position when possible; rescanning
  // from the head for every block makes large files quadratic.
  if(ip->addrs[3] >= 2 && ip->addrs[2] <= index){
    clus = ip->addrs[3];
    cur = ip->addrs[2];
  } else {
    clus = ip->addrs[0];
    cur = 0;
  }
  if(clus < 2)
    return 0;

  while(cur < index){
    if(fat32_read_fat(fs, clus, &next) < 0)
      return 0;
    if(fat32_is_eoc(next)){
      if(!alloc)
        return 0;
      int role = ip->nlink ? NOT_TRACKED : GAP;
      next = fat32_claim_cluster(fs, 0, 0, 0, 0, role);
      if(next == 0)
        return 0;
      if(fat32_write_fat(fs, clus, next) < 0){
        fat32_write_fat(fs, next, 0);
        finish_orphan(fs, role);
        return 0;
      }
      finish_orphan(fs, role);
    }
    clus = next;
    cur++;
  }

  ip->addrs[2] = cur;
  ip->addrs[3] = clus;
  return clus;
}

static void
fat32_fill_inode(struct inode *ip, struct mount *mnt, struct fat32_dirent *de,
                 uint entry_off)
{
  uint clus;

  clus = fat32_first_cluster(de);
  ip->fstype = FS_FAT32;
  ip->mnt = mnt;
  ip->ops = &fat32_inode_ops;
  ip->type = (de->attr & FAT32_ATTR_DIR) ? T_DIR : T_FILE;
  ip->major = 0;
  ip->minor = 0;
  ip->nlink = 1;
  ip->size = (ip->type == T_DIR) ? 0 : de->size;
  ip->addrs[0] = clus;
  ip->addrs[1] = entry_off;
  ip->addrs[2] = 0;   // chain-walk cache
  ip->addrs[3] = 0;
  __atomic_store_n(&ip->valid, 1, __ATOMIC_RELEASE);
}

static struct inode*
fat32_iget(struct mount *mnt, struct fat32_dirent *de, uint entry_off)
{
  struct fat32_fs *fs = (struct fat32_fs*)mnt->fs_private;
  struct inode *ip;
  uint clus;

  clus = fat32_first_cluster(de);
  if(clus < 2)
    return 0;
  if(mnt->root != 0 && clus == fs->root_clus)
    return idup(mnt->root);
  ip = iget(mnt->dev, clus);
  // This reference prevents iput() from clearing valid. The acquire
  // fast path also avoids nesting inode locks during pathname lookup.
  if(__atomic_load_n(&ip->valid, __ATOMIC_ACQUIRE))
    return ip;

  acquiresleep(&ip->lock);
  // Refill only on a cache miss; a live inode may hold in-memory
  // state that is newer than the on-disk directory entry.
  if(!ip->valid)
    fat32_fill_inode(ip, mnt, de, entry_off);
  releasesleep(&ip->lock);
  return ip;
}

static struct inode*
fat32_root_inode(struct mount *mnt)
{
  struct inode *ip;

  ip = iget(mnt->dev, FAT32_ROOT_INO);
  acquiresleep(&ip->lock);
  if(!ip->valid){
    ip->fstype = FS_FAT32;
    ip->mnt = mnt;
    ip->ops = &fat32_inode_ops;
    ip->type = T_DIR;
    ip->major = 0;
    ip->minor = 0;
    ip->nlink = 1;
    ip->size = 0;
    ip->addrs[0] = fat32fs.root_clus;
    ip->addrs[1] = 0;
    ip->addrs[2] = 0;   // chain-walk cache
    ip->addrs[3] = 0;
    __atomic_store_n(&ip->valid, 1, __ATOMIC_RELEASE);
  }
  releasesleep(&ip->lock);
  return ip;
}

static int
fat32_read_entry(struct fat32_fs *fs, uint off, struct fat32_dirent *de)
{
  return block_read_bytes(fs->dev, off, (uchar*)de, sizeof(*de)) ==
         sizeof(*de) ? 0 : -1;
}

static int
fat32_write_entry(struct fat32_fs *fs, uint off, struct fat32_dirent *de)
{
  return block_write_bytes(fs->dev, off, (uchar*)de, sizeof(*de)) ==
         sizeof(*de) ? 0 : -1;
}

static int
fat32_find_entry(struct inode *dp, uchar name83[11],
                 struct fat32_dirent *out, uint *entry_off)
{
  struct fat32_fs *fs = (struct fat32_fs*)dp->mnt->fs_private;
  struct fat32_dirent de;
  uint clus, next, pos, off;

  if(dp->type != T_DIR)
    return -1;

  clus = dp->addrs[0];
  while(clus >= 2){
    for(pos = 0; pos < fs->cluster_size; pos += sizeof(de)){
      off = fat32_clus_offset(fs, clus) + pos;
      if(fat32_read_entry(fs, off, &de) < 0)
        return -1;
      if(de.name[0] == 0x00)
        return -1;
      if(fat32_is_valid_entry(&de) && memcmp(de.name, name83, 11) == 0){
        if(out)
          *out = de;
        if(entry_off)
          *entry_off = off;
        return 0;
      }
    }
    if(fat32_read_fat(fs, clus, &next) < 0 || fat32_is_eoc(next))
      break;
    clus = next;
  }
  return -1;
}

static int
fat32_remove_entry(struct fat32_fs *fs, uint entry_off)
{
  struct fat32_dirent de;

  if(!entry_off || fat32_read_entry(fs, entry_off, &de) < 0)
    return -1;
  de.name[0] = 0xe5;
  return fat32_write_entry(fs, entry_off, &de);
}

// Register the first cluster before deleting the directory entry.
// On a cut in between, the still-live entry cancels the intent. Until
// slot reuse, the tombstone itself confirms the deletion. The next
// record write folds in that confirmation (copy is the durable state).
static int
detach_orphan(struct fat32_fs *fs, uint off, uint head)
{
  if(!fs->tracked)
    return fat32_remove_entry(fs, off);
  struct fat_orphans *s = &fs->orphans.state;
  acquiresleep(&fs->lock);
  int result = -1;
  for(int i = 0; i < FAT_ORPHAN_SLOTS; i++){
    if(s->head[i])
      continue;
    s->head[i] = head;
    s->removing = i + 1;
    s->entry = off;
    save_orphans(fs);
    result = fat32_remove_entry(fs, off);
    if(result < 0)
      s->head[i] = 0;
    s->removing = s->entry = 0;
    if(result < 0)
      save_orphans(fs);
    break;
  }
  releasesleep(&fs->lock);
  return result;
}

static int
recover_orphans(struct fat32_fs *fs)
{
  struct fat_orphan_disk *disk = &fs->orphans;
  if(block_read_bytes(fs->dev, FAT_ORPHAN_BLOCK*BSIZE, (uchar*)disk, sizeof(*disk)) != sizeof(*disk) ||
     !fat_orphans_valid(disk, fs->nclus))
    return -1;
  struct fat_orphans *s = &disk->state;
  if(s->removing){
    struct fat32_dirent de;
    uint *head = &s->head[s->removing-1];
    if(fat32_read_entry(fs, s->entry, &de) < 0 || fat32_first_cluster(&de) != *head)
      return -1;
    uint value;
    if(fat32_read_fat(fs, *head, &value) < 0)
      return -1;
    // svcfs accepts a zero head only after both copies were cleared.
    if(de.name[0] != 0xe5 || !value)
      *head = 0;
    s->removing = s->entry = 0;
    save_orphans(fs);
  }
  if(s->clearing){
    clear_run(fs, s->clearing, s->entry+1);
    s->clearing = s->entry = 0;
    save_orphans(fs);
  }
  for(int i = 0; i < FAT_ORPHAN_SLOTS; i++)
    if(s->head[i] && release_orphan(fs, i) < 0)
      return -1;
  // A loose target may already have joined a recovered chain. Repeating
  // a clear here is safe because no allocator can run before publication.
  for(int i = 1; i >= 0; i--){
    if(s->loose[i]){
      fat32_write_fat(fs, s->loose[i], 0);
      s->loose[i] = 0;
      save_orphans(fs);
    }
  }
  return 0;
}

static int
fat32_find_free_entry(struct inode *dp, uint *entry_off)
{
  struct fat32_fs *fs = (struct fat32_fs*)dp->mnt->fs_private;
  struct fat32_dirent de;
  uint clus, next, pos, off, newclus;
  uint fragments[20], used = 0;

  clus = dp->addrs[0];
  while(clus >= 2){
    for(pos = 0; pos < fs->cluster_size; pos += sizeof(de)){
      off = fat32_clus_offset(fs, clus) + pos;
      if(fat32_read_entry(fs, off, &de) < 0)
        return -1;
      if(de.name[0] == 0x00 || de.name[0] == 0xe5){
        // A matching 8.3 checksum could resurrect a deleted long name.
        // Only this run, immediately preceding a free slot, is orphaned.
        for(uint i = 0; i < used; i++)
          if(fat32_remove_entry(fs, fragments[i]) < 0)
            return -1;
        *entry_off = used ? fragments[0] : off;
        return 0;
      }
      if((de.attr & FAT32_ATTR_LFN) == FAT32_ATTR_LFN){
        if(used == 20)
          return -1;
        fragments[used++] = off;
      } else
        used = 0;
    }
    if(fat32_read_fat(fs, clus, &next) < 0)
      return -1;
    if(fat32_is_eoc(next))
      break;
    clus = next;
  }

  newclus = fat32_claim_cluster(fs, 0, 0, 0, 0, NOT_TRACKED);
  if(newclus == 0)
    return -1;
  if(fat32_write_fat(fs, clus, newclus) < 0){
    fat32_write_fat(fs, newclus, 0);
    return -1;
  }
  *entry_off = fat32_clus_offset(fs, newclus);
  return 0;
}

static int
fat32_add_entry(struct inode *dp, uchar name83[11], uchar attr,
                uint clus, uint size, uint *entry_off)
{
  struct fat32_fs *fs = (struct fat32_fs*)dp->mnt->fs_private;
  struct fat32_dirent de;

  if(fat32_find_free_entry(dp, entry_off) < 0)
    return -1;

  // Do not overwrite the only durable evidence of an open deletion.
  if(fs->tracked){
    acquiresleep(&fs->lock);
    if(fs->orphans.copy.removing && fs->orphans.copy.entry == *entry_off)
      save_orphans(fs);
    releasesleep(&fs->lock);
  }
  memset(&de, 0, sizeof(de));
  memmove(de.name, name83, 11);
  de.attr = attr;
  fat32_set_cluster(&de, clus);
  de.size = size;
  return fat32_write_entry(fs, *entry_off, &de);
}

static int
fat32_sync_inode(struct inode *ip)
{
  struct fat32_fs *fs = (struct fat32_fs*)ip->mnt->fs_private;
  struct fat32_dirent de;

  if(ip->addrs[1] == 0)
    return 0;
  if(fat32_read_entry(fs, ip->addrs[1], &de) < 0)
    return -1;
  de.size = ip->type == T_DIR ? 0 : ip->size;
  fat32_set_cluster(&de, ip->addrs[0]);
  return fat32_write_entry(fs, ip->addrs[1], &de);
}

static int
fat32_mount(struct mount *mnt, const struct mount_plan *plan)
{
  uchar boot[BSIZE];
  if(fat32fs.used || block_read_bytes(mnt->dev, 0, boot, sizeof(boot)) < 0)
    return -1;

  // The service checked format and root chain. Rebind all writable
  // ranges to this BPB and do the products in 64 bits before narrowing.
  uint reserved = fat32_get16(boot + BPB_RSVDSECCNT);
  uint copies = boot[BPB_NUMFATS], sectors = fat32_get32(boot + BPB_FATSZ32);
  uint total = fat32_get32(boot + BPB_TOTSEC32);
  if(fat32_get16(boot + 510) != 0xaa55 || fat32_get16(boot + BPB_BYTSPERSEC) != 512 ||
     plan->stride != boot[BPB_SECPERCLUS] || !plan->stride ||
     !reserved || !copies || !sectors ||
     plan->start != reserved + (uint64)copies * sectors ||
     plan->start >= total || total > FAT32_BLOCKS * (BSIZE / 512))
    return -1;
  uint clusters = (total - plan->start) / plan->stride;
  if(plan->root != fat32_get32(boot + BPB_ROOTCLUS) || plan->root < 2 ||
     plan->root - 2 >= clusters || (uint64)sectors * 512 < (clusters + 2) * 4)
    return -1;

  int tracked = fat_tracks_orphans(boot);
  if(tracked && (plan->root != 2 || plan->stride != 1 || reserved != 32 ||
                 copies != 2 || sectors != 1024 || total != FAT32_BLOCKS * 2))
    return -1;
  fat32fs.tracked = tracked;
  fat32fs.bytes_per_sec = 512;
  fat32fs.sec_per_clus = plan->stride;
  fat32fs.rsvd_sec = reserved;
  fat32fs.num_fats = copies;
  fat32fs.total_sec = total;
  fat32fs.fat_sz = sectors;
  fat32fs.root_clus = plan->root;
  fat32fs.data_start_sec = plan->start;
  fat32fs.data_sec = total - plan->start;
  fat32fs.cluster_size = 512 * plan->stride;
  fat32fs.nclus = clusters;
  fat32fs.used = 1;
  fat32fs.dev = mnt->dev;
  fat32fs.next_free = 2;
  initsleeplock(&fat32fs.lock, "fat32fs");
  if(tracked && recover_orphans(&fat32fs) < 0){
    memset(&fat32fs, 0, sizeof(fat32fs));
    return -1;
  }
  mnt->fs_private = &fat32fs;
  mnt->root = fat32_root_inode(mnt);
  if(mnt->root == 0){
    memset(&fat32fs, 0, sizeof(fat32fs));
    mnt->fs_private = 0;
    return -1;
  }

  return 0;
}

static void
fat32_unmount(struct mount *mnt)
{
  memset(&fat32fs, 0, sizeof(fat32fs));
  mnt->fs_private = 0;
}

// Long-name fallback of fat32_lookup: scan the directory for an LFN
// chain whose assembled name matches the query.
static struct inode*
fat32_lookup_lfn(struct inode *dp, char *name)
{
  struct fat32_fs *fs = (struct fat32_fs*)dp->mnt->fs_private;
  struct fat32_dirent de;
  struct fat32_lfn st;
  char lname[DIRSIZ];
  uint clus, next, pos, off;
  int llen, qlen;

  qlen = fat32_namelen(name);
  memset(&st, 0, sizeof(st));
  clus = dp->addrs[0];
  while(clus >= 2){
    for(pos = 0; pos < fs->cluster_size; pos += sizeof(de)){
      off = fat32_clus_offset(fs, clus) + pos;
      if(fat32_read_entry(fs, off, &de) < 0)
        return 0;
      if(de.name[0] == 0x00)
        return 0;
      if(de.name[0] == 0xe5){
        fat32_lfn_reset(&st);   // deleted entry breaks a chain
        continue;
      }
      if((de.attr & FAT32_ATTR_LFN) == FAT32_ATTR_LFN){
        fat32_lfn_feed(&st, &de);
        continue;
      }
      if(de.attr & FAT32_ATTR_VOL){
        fat32_lfn_reset(&st);
        continue;
      }
      if(fat32_lfn_take(&st, &de, lname, &llen) &&
         fat32_lfn_match(name, qlen, lname, llen))
        return fat32_iget(dp->mnt, &de, off);
    }
    if(fat32_read_fat(fs, clus, &next) < 0 || fat32_is_eoc(next))
      break;
    clus = next;
  }
  return 0;
}

// Map one span under the inode lock. A FAT cluster may start halfway
// through a cache block, and adjacent clusters need not be contiguous.
int
fat32_file_read_span(struct inode *ip, uint off, uint *block, uint *start, uint *count)
{
  struct fat32_fs *fs = ip->mnt->fs_private;
  uint clus = fat32_cluster_at(ip, off / fs->cluster_size, 0);
  uint within = off % fs->cluster_size;
  uint64 disk = 0;
  if(clus){
    if(clus < 2 || clus - 2 >= fs->nclus)
      return -1;
    disk = ((uint64)fs->data_start_sec + (uint64)(clus - 2) * fs->sec_per_clus) *
           fs->bytes_per_sec + within;
    if(disk >= (uint64)FAT32_BLOCKS * BSIZE)
      return -1;
  }
  *block = disk / BSIZE;
  *start = disk % BSIZE;
  *count = fat32_min(*count, fs->cluster_size - within);
  *count = fat32_min(*count, BSIZE - *start);
  return 0;
}

// Keep the new cluster private while its contents are initialized. The
// inode is locked. A stale proposal must not overwrite an unrelated file.
int
fat32_commit_span(struct inode *ip, uint off, uint target, char *bytes, uint count)
{
  struct fat32_fs *fs = ip->mnt->fs_private;
  uint index = off / fs->cluster_size;
  uint within = off % fs->cluster_size;
  if(!count || count > 512 - off % 512 || index >= fs->nclus ||
     target < 2 || target - 2 >= fs->nclus)
    return -1;
  uint old = fat32_cluster_at(ip, index, 0);
  if(old){
    if(old != target || block_write_bytes(ip->dev, fat32_clus_offset(fs, old) + within,
                                         (uchar*)bytes, count) != count)
      return -1;
  } else {
    if(!index)
      return -1;
    int role = ip->nlink ? NOT_TRACKED : TARGET;
    int claimed = fat32_claim_cluster(fs, target, bytes, within, count, role);
    if(claimed == FS_RESELECT)
      return FS_RESELECT;
    if(claimed != target)
      return -1;
    // An alias may still point beyond a truncate. Preserve the backend's
    // zero-filled intermediate clusters before linking the chosen extent.
    uint prev = fat32_cluster_at(ip, index - 1, 1), next;
    if(!prev || fat32_read_fat(fs, prev, &next) < 0 || !fat32_is_eoc(next) ||
       fat32_write_fat(fs, prev, target) < 0){
      fat32_free_chain(fs, target);
      return -1;
    }
    finish_orphan(fs, role);
    ip->addrs[2] = index;
    ip->addrs[3] = target;
  }
  if(off + count > ip->size)
    ip->size = off + count;
  return fat32_sync_inode(ip) < 0 ? -1 : count;
}

static void
fat32_itrunc(struct inode *ip)
{
  struct fat32_fs *fs = (struct fat32_fs*)ip->mnt->fs_private;

  // A cursor in svcfs must not survive shortening or reusing a chain.
  fs_dir_changed(ip->dev);
  if(ip->nlink == 0){
    // Called from iput() after the last close of an unlinked file
    // or empty directory: the directory entry is already gone, so
    // release the whole cluster chain instead of keeping the first
    // cluster around.
    fat32_free_chain(fs, ip->addrs[0]);
    ip->addrs[0] = 0;
    ip->addrs[2] = 0;
    ip->addrs[3] = 0;
    ip->size = 0;
    return;
  }

  if(ip->type != T_FILE)
    return;
  acquiresleep(&fs->lock);
  fat32_free_after(fs, ip->addrs[0]);
  releasesleep(&fs->lock);
  fat32_init_cluster(fs, ip->addrs[0], 0, 0, 0);
  ip->addrs[2] = 0;
  ip->addrs[3] = 0;
  ip->size = 0;
  fat32_sync_inode(ip);
}

struct inode*
fat32_lookup_readonly(struct inode *dp, char *name)
{
  struct fat32_fs *fs = dp->mnt->fs_private;
  struct fat32_dirent de;
  uint64 result = fs_directory_query(SVC_FS_LOOKUP_FAT32, dp->addrs[0], 0, dp->dev, name);
  uint off = result, cluster = result >> 32;
  if(cluster < 2 || cluster - 2 >= fs->nclus || off % sizeof(de) ||
     off < fs->data_start_sec * fs->bytes_per_sec ||
     off >= fs->total_sec * fs->bytes_per_sec ||
     fat32_read_entry(fs, off, &de) < 0 || !fat32_is_valid_entry(&de) ||
     fat32_first_cluster(&de) != cluster)
    return 0;
  return fat32_iget(dp->mnt, &de, off);
}

static struct inode*
fat32_lookup(struct inode *dp, char *name)
{
  uchar name83[11];
  struct fat32_dirent de;
  uint entry_off;

  if(namecmp(name, ".") == 0)
    return idup(dp);
  if(namecmp(name, "..") == 0){
    memset(name83, ' ', sizeof(name83));
    name83[0] = '.';
    name83[1] = '.';
    if(fat32_find_entry(dp, name83, &de, &entry_off) == 0)
      return fat32_iget(dp->mnt, &de, entry_off);
    return idup(dp);
  }
  if(fat32_name83(name, name83) == 0 &&
     fat32_find_entry(dp, name83, &de, &entry_off) == 0)
    return fat32_iget(dp->mnt, &de, entry_off);
  // Not found by the 8.3 name (or no 8.3 form): try long names.
  return fat32_lookup_lfn(dp, name);
}

static struct inode*
fat32_create(struct inode *dp, char *name, short type, uint clus)
{
  struct fat32_fs *fs = (struct fat32_fs*)dp->mnt->fs_private;
  struct fat32_dirent de;
  struct inode tmp;
  uchar name83[11], dot[11], dotdot[11];
  uchar attr;
  uint entry_off, dot_off;

  if(type != T_FILE && type != T_DIR)
    return 0;
  if(fat32_name83(name, name83) < 0)
    return 0;

  if(clus < 2 || clus - 2 >= fs->nclus ||
     fat32_claim_cluster(fs, clus, 0, 0, 0, NOT_TRACKED) != clus)
    return 0;

  attr = type == T_DIR ? FAT32_ATTR_DIR : FAT32_ATTR_ARCH;
  if(fat32_add_entry(dp, name83, attr, clus, 0, &entry_off) < 0){
    fat32_write_fat(fs, clus, 0);
    return 0;
  }

  if(type == T_DIR){
    memset(&tmp, 0, sizeof(tmp));
    tmp.mnt = dp->mnt;
    tmp.type = T_DIR;
    tmp.addrs[0] = clus;

    memset(dot, ' ', sizeof(dot));
    memset(dotdot, ' ', sizeof(dotdot));
    dot[0] = '.';
    dotdot[0] = '.';
    dotdot[1] = '.';
    if(fat32_add_entry(&tmp, dot, FAT32_ATTR_DIR, clus, 0, &dot_off) < 0){
      if(fat32_remove_entry(fs, entry_off) == 0)
        fat32_write_fat(fs, clus, 0);
      return 0;
    }
    if(fat32_add_entry(&tmp, dotdot, FAT32_ATTR_DIR, dp->addrs[0], 0,
                       &dot_off) < 0){
      if(fat32_remove_entry(fs, entry_off) == 0)
        fat32_write_fat(fs, clus, 0);
      return 0;
    }
  }

  memset(&de, 0, sizeof(de));
  memmove(de.name, name83, sizeof(name83));
  de.attr = attr;
  fat32_set_cluster(&de, clus);
  de.size = 0;
  return fat32_iget(dp->mnt, &de, entry_off);
}

static int
fat32_unlink(struct inode *dp, char *name)
{
  struct fat32_fs *fs = (struct fat32_fs*)dp->mnt->fs_private;
  struct fat32_dirent de;
  struct inode *ip;
  uchar name83[11];
  uint entry_off;

  if(fat32_name83(name, name83) < 0)
    return -1;
  uint64 slot = fs_directory_query(SVC_FS_UNLINK_SLOT, dp->addrs[0], 0, dp->dev, name);
  uint off = slot, id = slot >> 32;
  if(id < 2 || id - 2 >= fs->nclus || off % sizeof(de) || off / fs->cluster_size >= fs->nclus)
    return -1;
  uint cluster = fat32_cluster_at(dp, off / fs->cluster_size, 0);
  if(cluster < 2 || cluster - 2 >= fs->nclus)
    return -1;
  entry_off = fat32_clus_offset(fs, cluster) + off % fs->cluster_size;
  if(fat32_read_entry(fs, entry_off, &de) < 0 || !fat32_is_valid_entry(&de) ||
     fat32_first_cluster(&de) != id || memcmp(de.name, name83, 11))
    return -1;

  ip = fat32_iget(dp->mnt, &de, entry_off);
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

  if(detach_orphan(fs, entry_off, id) < 0){
    iunlockput(ip);
    return -1;
  }

  // The slot is reusable now. Appends through a still-open descriptor
  // must not sync its old cluster and size into a newly created entry.
  // iput() keeps the chain alive until the last close.
  ip->addrs[1] = 0;
  ip->nlink = 0;
  iunlockput(ip);
  return 0;
}

static int
fat32_link(struct inode *ip, struct inode *dp, char *name)
{
  (void)ip;
  (void)dp;
  (void)name;
  return -1;
}

static struct inode_ops fat32_inode_ops = {
  .trunc = fat32_itrunc,
  .lookup = fat32_lookup,
  .create = fat32_create,
  .unlink = fat32_unlink,
  .link = fat32_link,
};

static struct fs_ops fat32_fs_ops = {
  .mount = fat32_mount,
  .unmount = fat32_unmount,
};

struct fs_ops*
fat32_get_fs_ops(void)
{
  return &fat32_fs_ops;
}
