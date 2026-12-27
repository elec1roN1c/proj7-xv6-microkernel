// Based on MIT xv6 rev5 via BUAA HandsoMeOS 41290d3. See src/NOTICE.md.
//
// File-system system calls.
// Mostly argument checking, since we don't trust
// user code, and calls into file.c and fs.c.
//

#include "types.h"
#include "riscv.h"
#include "defs.h"
#include "param.h"
#include "stat.h"
#include "spinlock.h"
#include "proc.h"
#include "fs.h"
#include "sleeplock.h"
#include "file.h"
#include "fcntl.h"
#include "svc.h"
#include "svcproxy.h"

// Serialize selection through claim, including local mkdir and mknod.
struct sleeplock fs_creation;

uint64
sys_mount(void)
{
  char fstype[16], path[MAXPATH];
  int dev;

  if(argstr(0, fstype, sizeof(fstype)) < 0 ||
     argstr(1, path, MAXPATH) < 0)
    return -1;
  argint(2, &dev);

  root_io_enter(0);
  int rc = vfs_mount(fstype, path, dev);
  root_io_leave(0);
  return rc;
}

uint64
sys_umount(void)
{
  char path[MAXPATH];

  if(argstr(0, path, MAXPATH) < 0)
    return -1;
  root_io_enter(0);
  int rc = vfs_umount(path);
  root_io_leave(0);
  return rc;
}

// Fetch the nth word-sized system call argument as a file descriptor
// and return both the descriptor and the corresponding struct file.
static int
argfd(int n, int *pfd, struct file **pf)
{
  int fd;
  struct file *f;

  argint(n, &fd);
  if(fd < 0 || fd >= NOFILE || (f=myproc()->ofile[fd]) == 0)
    return -1;
  if(pfd)
    *pfd = fd;
  if(pf)
    *pf = f;
  return 0;
}

// Allocate a file descriptor for the given file.
// Takes over file reference from caller on success.
static int
fdalloc(struct file *f)
{
  int fd;
  struct proc *p = myproc();

  for(fd = 0; fd < NOFILE; fd++){
    if(p->ofile[fd] == 0){
      p->ofile[fd] = f;
      return fd;
    }
  }
  return -1;
}

uint64
sys_dup(void)
{
  struct file *f;
  int fd;

  if(argfd(0, 0, &f) < 0)
    return -1;
  if((fd=fdalloc(f)) < 0)
    return -1;
  filedup(f);
  return fd;
}

uint64
sys_read(void)
{
  struct file *f;
  int n;
  uint64 p;

  argaddr(1, &p);
  argint(2, &n);
  if(argfd(0, 0, &f) < 0)
    return -1;
  return fileread(f, p, n);
}

uint64
sys_write(void)
{
  struct file *f;
  int n;
  uint64 p;
  
  argaddr(1, &p);
  argint(2, &n);
  if(argfd(0, 0, &f) < 0)
    return -1;

  return filewrite(f, p, n);
}

uint64
sys_close(void)
{
  int fd;
  struct file *f;

  if(argfd(0, &fd, &f) < 0)
    return -1;
  myproc()->ofile[fd] = 0;
  fileclose(f);
  return 0;
}

uint64
sys_fstat(void)
{
  struct file *f;
  uint64 st; // user pointer to struct stat

  argaddr(1, &st);
  if(argfd(0, 0, &f) < 0)
    return -1;
  return filestat(f, st);
}

// A path walk can wait for svcfs. Enter before reserving log space so a
// pending service mutation can always acquire the exclusive transaction.
static void
begin_path(void)
{
  root_io_enter(0);
  begin_op();
}

static void
end_path(void)
{
  end_op();
  root_io_leave(0);
}

// Create the path new as a link to the same inode as old.
uint64
sys_link(void)
{
  char name[DIRSIZ], new[MAXPATH], old[MAXPATH];
  struct inode *dp, *ip;
  int r;

  if(argstr(0, old, MAXPATH) < 0 || argstr(1, new, MAXPATH) < 0)
    return -1;

  begin_path();
  if((ip = namei(old)) == 0){
    end_path();
    return -1;
  }

  if((dp = nameiparent(new, name)) == 0){
    iput(ip);
    end_path();
    return -1;
  }
  acquiresleep(&fs_creation);
  r = vfs_link(ip, dp, name);
  releasesleep(&fs_creation);
  iput(dp);
  iput(ip);

  end_path();
  return r;
}

uint64
sys_unlink(void)
{
  struct inode *ip, *dp;
  struct dirent de;
  char name[DIRSIZ], path[MAXPATH];
  uint off;

  if(argstr(0, path, MAXPATH) < 0)
    return -1;

  begin_path();
  if((dp = nameiparent(path, name)) == 0){
    end_path();
    return -1;
  }

  ilock(dp);

  // Cannot unlink "." or "..".
  if(namecmp(name, ".") == 0 || namecmp(name, "..") == 0)
    goto bad;

  fs_dir_changed(dp->dev);
  if(dp->fstype != FS_XV6){
    if(vfs_unlink(dp, name) < 0)
      goto bad;
    iunlockput(dp);
    end_path();
    return 0;
  }

  if((ip = xv6_unlink_target(dp, name, &off)) == 0)
    goto bad;
  ilock(ip);

  if(vfs_mountpoint(ip) != 0){
    // Cannot unlink a directory that is used as a mount point.
    iunlockput(ip);
    goto bad;
  }

  if(ip->nlink < 1)
    panic("unlink: nlink < 1");
  if(ip->type == T_DIR && !fs_dir_empty(ip)){
    iunlockput(ip);
    goto bad;
  }

  memset(&de, 0, sizeof(de));
  if(writei(dp, 0, (uint64)&de, off, sizeof(de)) != sizeof(de))
    panic("unlink: writei");
  if(ip->type == T_DIR){
    dp->nlink--;
    iupdate(dp);
  }
  iunlockput(dp);

  ip->nlink--;
  iupdate(ip);
  iunlockput(ip);

  end_path();

  return 0;

bad:
  iunlockput(dp);
  end_path();
  return -1;
}

// Consumes the locked parent and returns a locked inode on success.
static struct inode*
create_at(struct inode *dp, char *name, short type, short major, short minor,
          uint64 target, uint64 blocks, uint64 match)
{
  struct inode *ip;
  // A cwd can stay referenced after unlink. Do not populate an orphan.
  if(!dp->nlink || !(uint)target){
    iunlockput(dp);
    return 0;
  }

  // A separately resolved name must agree with the CREATE proposal.
  // Neither a missing reply nor a stale hit may authorize O_TRUNC.
  if(match != SVC_FS_ABSENT){
    uint64 id = dp->dev == FAT32DEV ? match >> 32 : match;
    if(type != T_FILE || !id || id >= SVC_FS_REOPEN || blocks ||
       target != (SVC_FS_REOPEN | id) || !(ip = fs_bind_child(dp, match))){
      iunlockput(dp);
      return 0;
    }
    iunlockput(dp);
    ilock(ip);
    if(ip->inum == id && (ip->type == T_FILE || ip->type == T_DEVICE))
      return ip;
    iunlockput(ip);
    return 0;
  }

  uint slot = SVC_FS_SLOT_OFFSET(target);
  if((target & SVC_FS_REOPEN) || !(target & SVC_FS_HAS_SLOT)){
    iunlockput(dp);
    return 0;
  }
  fs_dir_changed(dp->dev);
  if(dp->fstype != FS_XV6){
    ip = vfs_create(dp, name, type, (uint)target, slot, blocks);
    iunlockput(dp);
    if(ip)
      ilock(ip);
    return ip;
  }

  if((ip = ialloc(dp, type, (uint)target, slot, blocks)) == 0){
    iunlockput(dp);
    return 0;
  }

  ilock(ip);
  ip->major = major;
  ip->minor = minor;
  ip->nlink = 1;
  iupdate(ip);

  if(type == T_DIR){  // Create . and .. entries.
    // No ip->nlink++ for ".": avoid cyclic ref count.
    if(dirlink(ip, ".", ip->inum, 0) < 0 ||
       dirlink(ip, "..", dp->inum, sizeof(struct dirent)) < 0)
      goto fail;
  }

  if(dirlink(dp, name, ip->inum, slot) < 0)
    goto fail;

  if(type == T_DIR){
    // now that success is guaranteed:
    dp->nlink++;  // for ".."
    iupdate(dp);
  }

  iunlockput(dp);

  return ip;

 fail:
  // something went wrong. de-allocate ip.
  ip->nlink = 0;
  iupdate(ip);
  iunlockput(ip);
  iunlockput(dp);
  return 0;
}

static int
create_node(char *path, short type, short major, short minor)
{
  char name[DIRSIZ];
  begin_path();
  struct inode *dp = nameiparent(path, name);
  if(!dp){
    end_path();
    return -1;
  }
  acquiresleep(&fs_creation);
  ilock(dp);
  uint64 blocks = 0;
  uint64 target = fs_alloc_slot(dp, name, type, &blocks);
  uint64 match = target ? fs_name_check(dp, name) : 0;
  // No more svcfs calls here. Keep fs_creation and the log reservation
  // through publication. A data writer can plan concurrently but must
  // wait for end_op() and revalidate its bitmap before committing.
  int fat = dp->dev == FAT32DEV;
  if(!fat)
    root_io_leave(0);
  struct inode *ip = create_at(dp, name, type, major, minor, target, blocks, match);
  if(ip)
    iunlockput(ip);
  releasesleep(&fs_creation);
  if(fat)
    root_io_leave(0);
  end_op();
  return ip ? 0 : -1;
}

// Only invoked by an admitted CREATE. Transfer a reference, never a lock,
// across the service boundary. The caller keeps its own parent reference.
struct inode*
fs_create_file(struct inode *dp, char *name, uint64 target, uint64 blocks, uint64 match)
{
  begin_op_exclusive();
  idup(dp);
  ilock(dp);
  struct inode *ip = create_at(dp, name, T_FILE, 0, 0, target, blocks, match);
  if(ip)
    iunlock(ip);
  end_op();
  return ip;
}

uint64
sys_open(void)
{
  char path[MAXPATH];
  int fd = -1, omode;
  struct file *f;
  struct inode *ip;

  argint(1, &omode);
  if(argstr(0, path, MAXPATH) < 0)
    return -1;

  // O_TRUNC can remove the selected block between WRITE dispatch and
  // commit. Take the gate before beginning a log operation or locking
  // the inode, so the service can finish its exclusive transaction.
  int modifying = (omode & (O_CREATE | O_TRUNC)) != 0;
  root_io_enter(modifying);
  begin_op();

  if(omode & O_CREATE){
    // Resolve relative paths in the caller. Pin the mount by retaining
    // the parent, but drop the log reservation before waiting for svcfs.
    char name[DIRSIZ] = {0};
    struct inode *dp = nameiparent(path, name);
    if(!dp)
      goto out;
    end_op();
    acquiresleep(&fs_creation);
    // svcfs enters fs_create_file during admission and cannot call itself.
    // Check first. The exclusive I/O gate and fs_creation exclude all
    // namespace mutations until the admitted operation has stopped.
    ilock(dp);
    uint64 match = fs_name_check(dp, name);
    iunlock(dp);
    ip = match ? fs_create_request(dp, name, match) : 0;
    releasesleep(&fs_creation);
    begin_op();
    iput(dp);
    if(!ip)
      goto out;
    ilock(ip);
  } else {
    ip = namei(path);
    if(!ip)
      goto out;
    ilock(ip);
    if(ip->type == T_DIR && omode != O_RDONLY){
      iunlockput(ip);
      goto out;
    }
  }

  if(ip->type == T_DEVICE && (ip->major < 0 || ip->major >= NDEV)){
    iunlockput(ip);
    goto out;
  }

  if((f = filealloc()) == 0 || (fd = fdalloc(f)) < 0){
    if(f)
      fileclose(f);
    iunlockput(ip);
    goto out;
  }

  if(ip->type == T_DEVICE){
    f->type = FD_DEVICE;
    f->major = ip->major;
  } else {
    f->type = FD_INODE;
    f->off = 0;
  }
  f->ip = ip;
  f->readable = !(omode & O_WRONLY);
  f->writable = (omode & O_WRONLY) || (omode & O_RDWR);

  if((omode & O_TRUNC) && ip->type == T_FILE){
    vfs_itrunc(ip);
  }

  iunlock(ip);
out:
  end_op();
  root_io_leave(modifying);
  return fd;
}

uint64
sys_mkdir(void)
{
  char path[MAXPATH];

  if(argstr(0, path, MAXPATH) < 0)
    return -1;
  return create_node(path, T_DIR, 0, 0);
}

uint64
sys_mknod(void)
{
  char path[MAXPATH];
  int major, minor;

  argint(1, &major);
  argint(2, &minor);
  if(argstr(0, path, MAXPATH) < 0)
    return -1;
  return create_node(path, T_DEVICE, major, minor);
}

uint64
sys_chdir(void)
{
  char path[MAXPATH];
  struct inode *ip;
  struct proc *p = myproc();
  
  begin_path();
  if(argstr(0, path, MAXPATH) < 0 || (ip = namei(path)) == 0){
    end_path();
    return -1;
  }
  ilock(ip);
  if(ip->type != T_DIR){
    iunlockput(ip);
    end_path();
    return -1;
  }
  iunlock(ip);
  iput(p->cwd);
  end_path();
  p->cwd = ip;
  return 0;
}

uint64
sys_exec(void)
{
  char path[MAXPATH], *argv[MAXARG];
  int i;
  uint64 uargv, uarg;

  argaddr(1, &uargv);
  if(argstr(0, path, MAXPATH) < 0) {
    return -1;
  }
  memset(argv, 0, sizeof(argv));
  for(i=0;; i++){
    if(i >= NELEM(argv)){
      goto bad;
    }
    if(fetchaddr(uargv+sizeof(uint64)*i, (uint64*)&uarg) < 0){
      goto bad;
    }
    if(uarg == 0){
      argv[i] = 0;
      break;
    }
    argv[i] = kalloc();
    if(argv[i] == 0)
      goto bad;
    if(fetchstr(uarg, argv[i], PGSIZE) < 0)
      goto bad;
  }

  int ret = kexec(path, argv);

  for(i = 0; i < NELEM(argv) && argv[i] != 0; i++)
    kfree(argv[i]);

  return ret;

 bad:
  for(i = 0; i < NELEM(argv) && argv[i] != 0; i++)
    kfree(argv[i]);
  return -1;
}

static int
fdpair(int (*allocpair)(struct file**, struct file**))
{
  uint64 fdarray; // user pointer to array of two integers
  struct file *rf, *wf;
  int fd0, fd1;
  struct proc *p = myproc();

  argaddr(0, &fdarray);
  if(allocpair(&rf, &wf) < 0)
    return -1;
  fd0 = -1;
  if((fd0 = fdalloc(rf)) < 0 || (fd1 = fdalloc(wf)) < 0){
    if(fd0 >= 0)
      p->ofile[fd0] = 0;
    fileclose(rf);
    fileclose(wf);
    return -1;
  }
  if(copyout(p->pagetable, fdarray, (char*)&fd0, sizeof(fd0)) < 0 ||
     copyout(p->pagetable, fdarray+sizeof(fd0), (char *)&fd1, sizeof(fd1)) < 0){
    p->ofile[fd0] = 0;
    p->ofile[fd1] = 0;
    fileclose(rf);
    fileclose(wf);
    return -1;
  }
  return 0;
}

uint64
sys_pipe(void)
{
  return fdpair(pipealloc);
}

uint64
sys_svc_pair(void)
{
  return fdpair(proxyalloc);
}

uint64
sys_svc_bind(void)
{
  struct file *f;
  int pid;
  argint(1, &pid);
  if(argfd(0, 0, &f) < 0 || f->type != FD_PROXYCTL)
    return -1;
  return proxybind(f->proxy, pid);
}

uint64
sys_svc_key(void)
{
  struct file *f;
  if(argfd(0, 0, &f) < 0 || f->type != FD_PROXYCTL)
    return -1;
  return proxykey(f->proxy);
}
