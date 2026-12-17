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
// [2] count (redo: 2, or 3 with paired writes), [3] caller request id.
// A reply sets args[0] to 0 on success and a negative value on a
// proven device error.  A dead service is reported by IPC failure,
// which the caller must treat as "write result unknown", not failed.

#define SVC_FS_READ_INODE 1 // args: inode number, byte offset, length (within one block)
#define SVC_FS_READ_EXT2  2 // args: mapped block (0 for a hole), block offset, length
#define SVC_FS_READ_FAT32 3 // args: mapped block, block offset, length
#define SVC_FS_READ_EXT2_LOGICAL 4 // args: inode, absolute byte offset, length, EXT2DEV
// IPC_TO_SERVER: one zero-padded DIRSIZ component. args: parent inode,
// directory byte size, EXT2DEV, result inode (zero when absent).
#define SVC_FS_LOOKUP_EXT2 6
// Same component buffer. args: parent cluster, zero, FAT32DEV,
// result (first cluster in high 32 bits, entry offset in low 32; zero if absent).
#define SVC_FS_LOOKUP_FAT32 7
// Same request and result as ext2, with ROOTDEV.
#define SVC_FS_LOOKUP_XV6 8
#define SVC_FS_READ_FAT32_LOGICAL 5 // args: first cluster, byte offset, length, FAT32DEV

#endif
