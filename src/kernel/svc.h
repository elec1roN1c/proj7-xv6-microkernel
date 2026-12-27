#ifndef XV6_SVC_H
#define XV6_SVC_H

#define SVC_PROBE       1
#define SVC_SUPERVISOR  2
#define SVC_BLOCK       3
#define SVC_FS          4
#define SVC_CONSOLE     5
#define SVC_ROLE_MAX    SVC_CONSOLE

#define SVC_PROBE_ECHO  1
#define SVC_PROBE_EXIT  2
#define SVC_CONSOLE_WRITE 1

#define SVC_BLOCK_READ  1
#define SVC_BLOCK_WRITE 2
#define SVC_BLOCK_PROBE 3
// Kernel-only write of sector zero within the root superblock (count 1).
#define SVC_BLOCK_ACK   4
#define SVC_ACK_BYTES   512
// Test-only: arm the next block request to exit at a selected fault
// point.  The production service does not implement this operation.
#define SVC_BLOCK_ARM   100

#define SVC_CONSOLE_CHUNK 64

// Block requests carry one block, except contiguous root redo writes. args:
// [0] logical device (ROOTDEV/EXT2DEV/FAT32DEV), [1] block number,
// [2] count (redo: 2 to 4 consecutive blocks), [3] caller request id.
// A reply sets args[0] to 0 on success and a negative value on a
// proven device error.  A dead service is reported by IPC failure,
// which the caller must treat as "write result unknown", not failed.

#define SVC_FS_READ_INODE 1 // args: inode number, byte offset, length (within one block)
#define SVC_FS_READ_EXT2  2 // args: mapped block (0 for a hole), block offset, length
#define SVC_FS_READ_FAT32 3 // args: mapped block, block offset, length
#define SVC_FS_READ_EXT2_LOGICAL 4 // args: inode, absolute byte offset, length, EXT2DEV
// Lookup args[0]: parent inode (FAT32 first cluster). args[1]: volume epoch
// in the high word (zero disables caching), directory size below (FAT32 zero).
// Last 16 bytes: little-endian device number and 14 zero-padded name bytes.
// Replies echo parent, epoch/size and device as whole words. args[3] is zero on miss,
// otherwise an inode or (FAT32 first cluster << 32) | directory entry offset.
#define SVC_FS_NAME_OFFSET (2 * sizeof(uint64) + sizeof(ushort))
#define SVC_FS_LOOKUP_EXT2 6
#define SVC_FS_LOOKUP_FAT32 7
#define SVC_FS_LOOKUP_XV6 8
#define SVC_FS_READ_FAT32_LOGICAL 5 // args: first cluster, byte offset, length, FAT32DEV

// Parent inode (FAT first cluster), byte offset, size, device. Root reads
// return raw bytes. Mounted volumes return one xv6 dirent, all zero at EOF.
#define SVC_FS_READ_DIR 9
// Directory identity, version/size, device, zero. Reply word 3 must be 1
// to allow unlink. The service never caches an emptiness result.
#define SVC_FS_EMPTY 10
// Same key as lookup, but exact matches only. Upper 32 bits identify
// the victim, lower 32 bits are an offset *within the parent directory*.
#define SVC_FS_UNLINK_SLOT 11
// mkdir/mknod and hard links carry the same inline name as lookup.
// ALLOC has the node type instead of the directory size. A hard link
// requires no new inode. Both can propose growth blocks (svcproxy.h).
#define SVC_FS_ALLOC 12
// Mount probe: device, 16-byte type name, zero. Reply: device, root,
// inode table block and inode size (ext2) or first data sector and
// sectors per cluster (FAT32). Only the kernel can publish a mount.
#define SVC_FS_MOUNT 13
#define SVC_FS_LINK_SLOT 14
// Uncached name confirmation uses the lookup key and normal hit encoding.
// Only an explicit absence permits insertion. Zero always fails closed.
#define SVC_FS_CHECK_NAME 15
#define SVC_FS_ABSENT (~0UL)

#endif
