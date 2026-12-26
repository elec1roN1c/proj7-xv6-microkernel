#ifndef XV6_SVCPROXY_H
#define XV6_SVCPROXY_H

// args: stable request ID, starting byte offset, length, signed result.
// Root WRITE receives the inode in args[3]. At admission svcfs substitutes
// the data block (low word) and any new indirect block (high word).
// Paired overwrites instead echo a second staged ID with a nonzero key.
// High 32 bits identify the open description for the kernel's lifetime.
#define SVC_FILE_KEY(id) ((id) >> 32)
#define SVC_FILE_READ   0x4601
#define SVC_FILE_WRITE  0x4602
#define SVC_FILE_STATUS 0x4603
#define SVC_FILE_ACK    0x4604
#ifdef PROJ7_PAIR_ACK
#ifndef PROJ7_PAIR_WRITES
#error PROJ7_PAIR_ACK requires PROJ7_PAIR_WRITES
#endif
// A positive ACK for both members of one guarded WRITE. args[3] is the
// partner ID whose result was independently checked with STATUS.
#define SVC_FILE_ACK_PAIR 0x460f
#endif
// A fresh CREATE names both an object (low word) and a directory byte
// position (upper 31 bits, relative to the parent). A reopen carries
// only the tagged existing identity. Offset zero is not a missing slot.
#define SVC_FS_CREATE 0x4607
#define SVC_FS_REOPEN (1U << 31)
#define SVC_FS_HAS_SLOT (1UL << 63)
#define SVC_FS_SLOT_OFFSET(plan) ((uint)(((plan) & ~SVC_FS_HAS_SLOT) >> 32))
// CREATE, ALLOC and LINK_SLOT use the spare high halves of words 0 and
// 2 for a directory allocation. Keep both original low words and the
// complete epoch intact. xv6/ext2 use four 16-bit numbers (parent data,
// child data, inner and outer index). FAT32 uses one parent cluster.
static inline void
svc_dir_pack(uint64 *args, uint64 blocks)
{
  args[0] |= blocks << 32;
  args[2] |= blocks & ~0xffffffffUL;
}

static inline uint64
svc_dir_unpack(uint64 *args)
{
  uint64 blocks = (args[0] >> 32) | (args[2] & ~0xffffffffUL);
  args[0] = (uint)args[0];
  args[2] = (uint)args[2];
  return blocks;
}

#define SVC_FS_FIRST_WRITE 0x4608 // args: device, file inode, byte count at offset zero
// Mounted writes carry inode (FAT first cluster), file offset, count
// and zero. svcfs selects an existing mapping or proposes a free one.
// The proposal is a FAT cluster or ext2 data block (low 32) plus any
// missing inner (16) and outer (16) tables. 0x4609..0x460c are retired.
#define SVC_FS_SPAN_EXT2  0x460d
#define SVC_FS_SPAN_FAT32 0x460e
#define SVC_NOT_COMMITTED (-2)
// Data-fd result when a delivered WRITE still needs authoritative evidence.
#define SVC_RESULT_UNKNOWN (-3)

#endif
