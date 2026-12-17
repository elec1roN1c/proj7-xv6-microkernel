#ifndef XV6_SVCPROXY_H
#define XV6_SVCPROXY_H

// args: stable request ID, starting byte offset, length, signed result.
// On a paired WRITE, input args[3] binds the second staged request ID.
// High 32 bits identify the open description for the kernel's lifetime.
#define SVC_FILE_KEY(id) ((id) >> 32)
#define SVC_FILE_READ   0x4601
#define SVC_FILE_WRITE  0x4602
#define SVC_FILE_STATUS 0x4603
#define SVC_FILE_ACK    0x4604
#define SVC_FS_WRITE_EXT2 0x4605 // args: mapped block, block offset, length
#define SVC_FS_WRITE_FAT32 0x4606 // args: mapped block, block offset, length
#define SVC_FS_CREATE 0x4607 // args: device, parent inode, fixed name length
#define SVC_FS_FIRST_WRITE 0x4608 // args: device, file inode, byte count at offset zero
#define SVC_NOT_COMMITTED (-2)
// Data-fd result when a delivered WRITE still needs authoritative evidence.
#define SVC_RESULT_UNKNOWN (-3)

#endif
