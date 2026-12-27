// SPDX-License-Identifier: BSD-2-Clause
// Based on BUAA HandsoMeOS 41290d3. See src/NOTICE.md.
#ifndef XV6_VFS_H
#define XV6_VFS_H

#include "types.h"

struct inode;
struct mount;

// Internal-only. The selected data block or cluster was occupied under the volume
// lock and no state was changed. Never infer this result from a reply.
#define FS_RESELECT (-4)
// No part of the aligned append was written. Try individual blocks.
#define FS_SPLIT (-5)

enum fs_type {
  FS_NONE = 0,
  FS_XV6 = 1,
  FS_EXT2,
  FS_FAT32,
};

enum mount_state {
  MOUNT_FREE = 0,
  MOUNTING,
  MOUNTED,
  MOUNT_UNMOUNTING,
};

#define NMOUNT 8

// Per-inode operations. Each filesystem backend provides its own table.
struct inode_ops {
  void (*trunc)(struct inode *ip);
  struct inode *(*lookup)(struct inode *dp, char *name);
  struct inode *(*create)(struct inode *dp, char *name, short type, uint target, uint slot, uint64 blocks);
  int  (*unlink)(struct inode *dp, char *name);
  int  (*link)(struct inode *ip, struct inode *dp, char *name);
};

// svcfs nominates a layout. Check it against the volume before publishing.
struct mount_plan {
  uint root, start, stride;
};

// The boot-time xv6 root has no external mount plan.
struct fs_ops {
  int (*mount)(struct mount *mnt, const struct mount_plan *plan);
  void (*unmount)(struct mount *mnt);
};

struct mount {
  enum mount_state state;
  int readers;            // pins pointers until idup() completes
  enum fs_type fstype;
  uint dev;
  struct inode *mountpoint;
  struct inode *parent;
  struct inode *root;
  struct fs_ops *fsops;
  void *fs_private;
};

#endif
