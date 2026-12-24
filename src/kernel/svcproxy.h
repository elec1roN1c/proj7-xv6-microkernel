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
#define SVC_FS_CREATE 0x4607 // args: device, parent inode, fixed name length, proposed identity
#define SVC_FS_FIRST_WRITE 0x4608 // args: device, file inode, byte count at offset zero
// 0x4605/6 retired. Send inode (FAT: first cluster), file offset, count,
// zero. svcfs supplies the volume byte position in args[3] at admission.
#define SVC_FS_WRITE_EXT2 0x4609
#define SVC_FS_WRITE_FAT32 0x460a
// Growth or a sparse extent. The service supplies a data block (ext2)
// or cluster (FAT32) in the final word. The kernel validates the claim.
#define SVC_FS_GROW_EXT2 0x460b
#define SVC_FS_GROW_FAT32 0x460c
#define SVC_NOT_COMMITTED (-2)
// Data-fd result when a delivered WRITE still needs authoritative evidence.
#define SVC_RESULT_UNKNOWN (-3)

#endif
