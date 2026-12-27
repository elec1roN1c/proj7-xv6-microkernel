// Based on MIT xv6 rev5 via BUAA HandsoMeOS 41290d3. See src/NOTICE.md.
#include "vfs.h"

struct file {
  enum { FD_NONE, FD_PIPE, FD_INODE, FD_DEVICE, FD_PROXY, FD_PROXYCTL } type;
  int ref; // reference count
  char readable;
  char writable;
  struct pipe *pipe; // FD_PIPE
  struct svcproxy *proxy; // FD_PROXY or FD_PROXYCTL
  struct inode *ip;  // FD_INODE and FD_DEVICE
  uint off;          // FD_INODE
  uint write_key;    // shared by dup and fork
  uint write_serial;
  short major;       // FD_DEVICE
};

#ifdef PROJ7_PAIR_WRITES
struct write_offer {
  struct file *file;
  char *data;
  uint count;
  int joined;
};
struct write_offer *root_next_write(void);
int fs_finish_pair(void);
#endif

#define major(dev)  ((dev) >> 16 & 0xFFFF)
#define minor(dev)  ((dev) & 0xFFFF)
#define	mkdev(m,n)  ((uint)((m)<<16| (n)))

// in-memory copy of an inode
struct inode {
  uint dev;           // Device number
  uint inum;          // Inode number
  int ref;            // Reference count
  struct sleeplock lock; // protects everything below here
  int valid;          // inode has been read from disk?

  enum fs_type fstype;      // file system type
  struct mount *mnt;        // mount instance
  struct inode_ops *ops;    // inode operation table

  short type;         // copy of disk inode
  short major;
  short minor;
  short nlink;
  uint size;
  uint addrs[NDIRECT+2];   // +1: xv6 single indirect; +2: ext2 double indirect
};

// map major device number to device functions.
struct devsw {
  int (*read)(int, uint64, int);
  int (*write)(int, uint64, int);
};

extern struct devsw devsw[];

#define CONSOLE 1
