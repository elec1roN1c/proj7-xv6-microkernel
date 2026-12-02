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
#define SVC_FS_READ_INODE 1 // args: inode number, byte offset, length (within one block)

#define SVC_CONSOLE_CHUNK 64

#endif
