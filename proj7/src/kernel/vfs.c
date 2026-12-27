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
#include "ipc.h"
#include "svc.h"

static struct {
  struct spinlock lock;
  struct sleeplock oplock;
  struct mount mount[NMOUNT];
} mtable;

// The default backend is the original xv6 filesystem.
static struct inode*
xv6_lookup(struct inode *dp, char *name)
{
  return dirlookup(dp, name);
}

static int
xv6_link(struct inode *ip, struct inode *dp, char *name)
{
  // Check the type before nesting locks. The source may itself be dp.
  ilock(ip);
  int directory = ip->type == T_DIR;
  iunlock(ip);
  if(directory)
    return -1;

  ilock(dp);
  uint64 blocks;
  int slot = fs_link_slot(dp, name, &blocks);
  if(!dp->nlink || slot < 0){
    iunlock(dp);
    return -1;
  }
  ilock(ip);
  int rc = ip->nlink && xv6_claim_slot(dp, slot, blocks, 0) ?
           dirlink(dp, name, ip->inum, slot) : -1;
  if(rc == 0){
    fs_dir_changed(dp->dev);
    ip->nlink++;
    iupdate(ip);
  }
  iunlock(ip);
  iunlock(dp);
  return rc;
}

static struct inode_ops xv6_inode_ops = {
  .trunc = itrunc,
  .lookup = xv6_lookup,
  .create = 0,
  .link = xv6_link,
};

static int
xv6_mount(struct mount *mnt, const struct mount_plan *plan)
{
  if(mnt == 0)
    return -1;
  mnt->root = 0;
  mnt->fs_private = 0;
  return 0;
}

static struct fs_ops xv6_fs_ops = {
  .mount = xv6_mount,
  .unmount = 0,
};

// MOUNTING is reserved but invisible here. Never hold a spinlock or an
// inode lock across IPC. Only a lost endpoint can trigger a fresh probe.
static int
probe_volume(char *type, uint dev, struct mount_plan *plan)
{
  while(!killed(myproc())){
    int pid = svc_wait_ready(SVC_FS);
    if(pid < 0)
      return -1;
    struct ipc_msg m = { .op = SVC_FS_MOUNT, .args = {dev} };
    strncpy((char *)&m.args[1], type, 16);
    if(kipc_call(pid, &m) < 0){
      if(svc_lookup(SVC_FS) != pid)
        continue;
      return -1;
    }
    if(m.sender != pid || m.op != SVC_FS_MOUNT || m.args[0] != dev)
      return -1;
    for(int i = 1; i <= 3; i++)
      if(!m.args[i] || m.args[i] != (uint)m.args[i])
        return -1;
    *plan = (struct mount_plan){m.args[1], m.args[2], m.args[3]};
    return 0;
  }
  return -1;
}

void
vfsinit(void)
{
  struct mount *root;

  initlock(&mtable.lock, "mtable");
  initsleeplock(&mtable.oplock, "mountop");

  root = &mtable.mount[0];
  root->state = MOUNTING;
  root->fstype = FS_XV6;
  root->dev = ROOTDEV;
  root->mountpoint = 0;
  root->root = 0;
  root->fsops = &xv6_fs_ops;
  root->fs_private = 0;

  if(root->fsops->mount(root, 0) < 0)
    panic("vfsinit: xv6 mount");

  root->state = MOUNTED;
}

void
vfs_init_inode(struct inode *ip)
{
  ip->fstype = FS_XV6;
  ip->mnt = &mtable.mount[0];
  ip->ops = &xv6_inode_ops;
}

// oplock pins all published parents. Walk real directory identities before
// locking the proposed mountpoint, so a relative path cannot hide a child.
// There is one ext2 and one FAT32 volume. With either one still available,
// the other can only be mounted under the xv6 root filesystem.
static int
covers_mount(struct inode *mp)
{
  if(mp->dev != ROOTDEV)
    return 0;
  for(int i = 1; i < NMOUNT; i++){
    struct mount *m = &mtable.mount[i];
    if(m->state != MOUNTED || m->parent->dev != ROOTDEV)
      continue;
    struct inode *dp = idup(m->parent);
    // Each xv6 directory owns at least one block. Fail closed on a bad chain.
    for(int left = FSSIZE; dp->inum != ROOTINO; left--){
      if(dp->inum == mp->inum || !left){
        iput(dp);
        return 1;
      }
      ilock(dp);
      struct inode *up = dp->type == T_DIR ? vfs_lookup(dp, "..") : 0;
      iunlockput(dp);
      if(!up)
        return 1;
      dp = up;
    }
    iput(dp);
  }
  return 0;
}

int
vfs_mount(char *fstype, char *path, int dev)
{
  enum fs_type type;
  struct fs_ops *ops;
  struct inode *mp, *parent;
  struct mount *mnt;
  char name[DIRSIZ];
  int free, i;

  if(fstype == 0 || path == 0 || dev <= 0)
    return -1;

  // Keep the device-to-backend binding fixed in the kernel. The service
  // decides whether the requested type and the on-disk format are supported.
  if(dev == EXT2DEV){
    type = FS_EXT2;
    ops = ext2_get_fs_ops();
  } else if(dev == FAT32DEV){
    type = FS_FAT32;
    ops = fat32_get_fs_ops();
  } else
    return -1;

  if(path[0] == '/' && path[1] == '\0')
    return -1;

  // Serialize the complete path-resolution and publication sequence.
  // mtable.lock remains a short-held spinlock and never covers disk I/O.
  acquiresleep(&mtable.oplock);
  begin_op();

  if((parent = nameiparent(path, name)) == 0){
    end_op();
    releasesleep(&mtable.oplock);
    return -1;
  }

  // nameiparent() cannot provide the real parent for these aliases.
  if(namecmp(name, ".") == 0 || namecmp(name, "..") == 0){
    iput(parent);
    end_op();
    releasesleep(&mtable.oplock);
    return -1;
  }

  // Resolve the final component in the parent we just found. Besides
  // avoiding a second path walk, this keeps parent and mp in one view.
  ilock(parent);
  mp = fs_path_child(parent, name);
  iunlock(parent);
  if(mp == 0 || covers_mount(mp)){
    if(mp)
      iput(mp);
    iput(parent);
    end_op();
    releasesleep(&mtable.oplock);
    return -1;
  }

  // Keep mp locked until MOUNTING is visible. Unlink takes the same
  // ip->lock then mtable.lock order and will observe either outcome.
  ilock(mp);
  if((mp->dev == ROOTDEV && mp->inum == ROOTINO) ||
     mp->type != T_DIR || mp->nlink < 1){
    iunlockput(mp);
    iput(parent);
    end_op();
    releasesleep(&mtable.oplock);
    return -1;
  }

  free = -1;
  acquire(&mtable.lock);
  for(i = 1; i < NMOUNT; i++){
    mnt = &mtable.mount[i];
    if(mnt->state == MOUNT_FREE){
      if(free < 0)
        free = i;
      continue;
    }
    if(mnt->fstype == type ||
       (mnt->mountpoint != 0 &&
        mnt->mountpoint->dev == mp->dev &&
        mnt->mountpoint->inum == mp->inum) ||
       (mnt->state == MOUNTED && mnt->root != 0 &&
        mnt->root->dev == mp->dev &&
        mnt->root->inum == mp->inum)){
      free = -1;
      break;
    }
  }

  if(free < 0){
    release(&mtable.lock);
    iunlockput(mp);
    iput(parent);
    end_op();
    releasesleep(&mtable.oplock);
    return -1;
  }

  mnt = &mtable.mount[free];
  memset(mnt, 0, sizeof(*mnt));
  mnt->fstype = type;
  mnt->dev = dev;
  mnt->mountpoint = mp;
  mnt->parent = parent;
  mnt->root = 0;
  mnt->fsops = ops;
  mnt->fs_private = 0;
  mnt->state = MOUNTING;
  release(&mtable.lock);
  iunlock(mp);

  struct mount_plan plan;
  if(probe_volume(fstype, dev, &plan) < 0 || ops->mount(mnt, &plan) < 0){
    acquire(&mtable.lock);
    memset(mnt, 0, sizeof(*mnt));
    release(&mtable.lock);
    iput(mp);
    iput(parent);
    end_op();
    releasesleep(&mtable.oplock);
    return -1;
  }

  fs_dir_changed(dev);
  acquire(&mtable.lock);
  mnt->state = MOUNTED;
  release(&mtable.lock);

  end_op();
  releasesleep(&mtable.oplock);
  return 0;
}

int
vfs_umount(char *path)
{
  struct inode *mp = 0, *parent = 0;
  struct inode *root, *mountpoint, *mntparent;
  struct fs_ops *ops;
  struct mount *mnt = 0;
  char name[DIRSIZ];
  int i;

  if(path == 0 || (path[0] == '/' && path[1] == '\0'))
    return -1;

  acquiresleep(&mtable.oplock);
  begin_op();

  if((parent = nameiparent(path, name)) == 0)
    goto bad;
  if(namecmp(name, ".") == 0 || namecmp(name, "..") == 0)
    goto bad;

  ilock(parent);
  mp = fs_path_child(parent, name);
  iunlock(parent);
  if(mp == 0)
    goto bad;

  ilock(mp);
  acquire(&mtable.lock);
  for(i = 1; i < NMOUNT; i++){
    if(mtable.mount[i].state == MOUNTED &&
       mtable.mount[i].mountpoint == mp){
      mnt = &mtable.mount[i];
      break;
    }
  }
  if(mnt == 0 || mnt->readers != 0 || mnt->root == 0 || mnt->fsops == 0 ||
     mnt->fsops->unmount == 0){
    release(&mtable.lock);
    iunlock(mp);
    goto bad;
  }
  mnt->state = MOUNT_UNMOUNTING;
  release(&mtable.lock);

  // Once UNMOUNTING is visible, no new path can enter this mount.
  // Existing open files, cwd references and path walks make it busy.
  if(vfs_mount_busy(mnt)){
    acquire(&mtable.lock);
    mnt->state = MOUNTED;
    release(&mtable.lock);
    iunlock(mp);
    goto bad;
  }

  root = mnt->root;
  mountpoint = mnt->mountpoint;
  mntparent = mnt->parent;
  ops = mnt->fsops;

  iput(root);
  ops->unmount(mnt);

  acquire(&mtable.lock);
  memset(mnt, 0, sizeof(*mnt));
  release(&mtable.lock);
  iunlock(mp);

  // Drop the path walk's references and the mount table's references.
  iput(mp);
  iput(mountpoint);
  iput(parent);
  iput(mntparent);
  end_op();
  releasesleep(&mtable.oplock);
  return 0;

bad:
  if(mp != 0)
    iput(mp);
  if(parent != 0)
    iput(parent);
  end_op();
  releasesleep(&mtable.oplock);
  return -1;
}

// A MOUNTING entry is already busy: unlink must not invalidate its
// mount point while the backend is initialized. Mount calls are
// serialized separately by mtable.oplock.
struct mount*
vfs_mountpoint(struct inode *ip)
{
  struct mount *mnt;
  int i;

  if(ip == 0)
    return 0;

  acquire(&mtable.lock);
  for(i = 1; i < NMOUNT; i++){
    mnt = &mtable.mount[i];
    if(mnt->state != MOUNT_FREE &&
       mnt->mountpoint != 0 &&
       mnt->mountpoint->dev == ip->dev &&
       mnt->mountpoint->inum == ip->inum){
      release(&mtable.lock);
      return mnt;
    }
  }
  release(&mtable.lock);

  return 0;
}

// Return a referenced mounted root. MOUNTING entries remain hidden until
// their backend initialization has completed and the mount is published.
struct inode*
vfs_mounted_root(struct inode *ip)
{
  struct inode *root = 0;
  struct mount *mnt;
  int i;

  if(ip == 0)
    return 0;

  acquire(&mtable.lock);
  for(i = 1; i < NMOUNT; i++){
    mnt = &mtable.mount[i];
    if(mnt->state == MOUNTED &&
       mnt->mountpoint != 0 &&
       mnt->mountpoint->dev == ip->dev &&
       mnt->mountpoint->inum == ip->inum){
      root = mnt->root;
      mnt->readers++;
      break;
    }
  }
  release(&mtable.lock);

  if(root != 0){
    root = idup(root);
    acquire(&mtable.lock);
    mnt->readers--;
    release(&mtable.lock);
  }
  return root;
}

struct inode*
vfs_lookup(struct inode *dp, char *name)
{
  struct mount *mnt;
  struct inode *parent;
  int i;

  if(dp == 0 || dp->ops == 0 || dp->ops->lookup == 0)
    return 0;

  if(namecmp(name, "..") == 0){
    acquire(&mtable.lock);
    for(i = 1; i < NMOUNT; i++){
      mnt = &mtable.mount[i];
      if((mnt->state == MOUNTED || mnt->state == MOUNT_UNMOUNTING) &&
         mnt->root != 0 && mnt->parent != 0 &&
         mnt->root->dev == dp->dev && mnt->root->inum == dp->inum){
        parent = mnt->parent;
        mnt->readers++;
        release(&mtable.lock);
        parent = idup(parent);
        acquire(&mtable.lock);
        mnt->readers--;
        release(&mtable.lock);
        return parent;
      }
    }
    release(&mtable.lock);
  }

  return dp->ops->lookup(dp, name);
}

struct inode*
vfs_create(struct inode *dp, char *name, short type, uint target, uint slot, uint64 blocks)
{
  if(dp == 0 || dp->ops == 0 || dp->ops->create == 0)
    return 0;
  return dp->ops->create(dp, name, type, target, slot, blocks);
}

int
vfs_unlink(struct inode *dp, char *name)
{
  if(dp == 0 || dp->ops == 0 || dp->ops->unlink == 0)
    return -1;
  return dp->ops->unlink(dp, name);
}

int
vfs_link(struct inode *ip, struct inode *dp, char *name)
{
  if(ip == 0 || dp == 0 || ip->ops == 0 || ip->ops->link == 0)
    return -1;
  if(ip->fstype != dp->fstype || ip->dev != dp->dev)
    return -1;
  return ip->ops->link(ip, dp, name);
}

void
vfs_itrunc(struct inode *ip)
{
  if(ip == 0 || ip->ops == 0 || ip->ops->trunc == 0)
    return;
  ip->ops->trunc(ip);
}
