// SPDX-License-Identifier: BSD-2-Clause
#ifndef XV6_FAT_ORPHAN_H
#define XV6_FAT_ORPHAN_H

// This OEM label opts in only disks made by this project's mkfat32.
// The first sector of reserved block 15 is outside the BPB and both
// FSInfo copies. Both copies of the state fit in a single sector.
#define FAT_ORPHAN_OEM "P7XV6O01"
#define FAT_ORPHAN_BLOCK 15
#define FAT_ORPHAN_SLOTS 50
#define FAT_PER_SECTOR (512 / 4)
_Static_assert(NINODE <= FAT_ORPHAN_SLOTS, "one record per open inode");

struct fat_orphans {
  unsigned int head[FAT_ORPHAN_SLOTS];
  unsigned int removing;  // one-based slot, until the name is durably removed
  unsigned int entry;     // directory byte offset when removing, extra entries when clearing
  unsigned int clearing;  // first cluster of a same-sector run, old records have zero extra
  unsigned int loose[2];  // unlinked write target and optional gap filler
};

struct fat_orphan_disk {
  struct fat_orphans state;
  struct fat_orphans copy;
};

_Static_assert(sizeof(struct fat_orphan_disk) <= 512, "orphan record sector");

static inline int
fat_tracks_orphans(const unsigned char *boot)
{
  for(int i = 0; i < 8; i++)
    if(boot[3+i] != FAT_ORPHAN_OEM[i])
      return 0;
  return 1;
}

static inline int
fat_orphans_valid(const struct fat_orphan_disk *disk, unsigned int clusters)
{
  const struct fat_orphans *s = &disk->state;
  const unsigned char *a = (const unsigned char *)s;
  const unsigned char *b = (const unsigned char *)&disk->copy;
  for(unsigned int i = 0; i < sizeof(*s); i++)
    if(a[i] != b[i])
      return 0;
  if((s->removing && (s->clearing || s->loose[0] || s->loose[1])) ||
     (s->loose[1] && (!s->loose[0] || s->loose[0] == s->loose[1])) ||
     s->removing > FAT_ORPHAN_SLOTS || (!s->removing && !s->clearing && s->entry) ||
     (s->clearing && (s->entry >= FAT_PER_SECTOR - s->clearing % FAT_PER_SECTOR ||
                      s->clearing + s->entry > clusters + 1)) ||
     (s->removing && (!s->head[s->removing-1] || s->entry % 32 ||
                      s->entry < 2080*512 || s->entry >= (2080+clusters)*512)))
    return 0;
  for(int i = 0; i < FAT_ORPHAN_SLOTS; i++){
    unsigned int head = s->head[i];
    if(!head)
      continue;
    if(head <= 2 || head - 2 >= clusters ||
       (s->clearing && head - s->clearing <= s->entry))
      return 0;
    for(int j = 0; j < i; j++)
      if(s->head[j] == head)
        return 0;
  }
  for(int i = 0; i < 3; i++){
    unsigned int c = i == 2 ? s->clearing : s->loose[i];
    if(c && (c <= 2 || c - 2 >= clusters))
      return 0;
  }
  return 1;
}

#endif
