// Based on MIT xv6 rev5 via BUAA HandsoMeOS 41290d3. See src/NOTICE.md.
//
// Support functions for system calls that involve file descriptors.
//

#include "types.h"
#include "riscv.h"
#include "defs.h"
#include "param.h"
#include "fs.h"
#include "spinlock.h"
#include "sleeplock.h"
#include "file.h"
#include "stat.h"
#include "proc.h"
#include "ipc.h"
#include "svc.h"
#include "svcproxy.h"

struct devsw devsw[NDEV];

// Reads hold inode locks across IPC. Drain them before dispatching a
// serviced write, which takes its inode lock inside the service. Reads of
// different inodes can queue together when no writer holds the gate.
static struct {
  struct spinlock lock;
  int readers;
  // Outstanding tickets include the active writer. Do not let a caller
  // reacquire the single receipt slot ahead of an already queued writer.
  uint64 next_writer;
  uint64 serving;
#ifdef PROJ7_PAIR_WRITES
  struct write_offer *next;
#endif
} root_io;
struct {
  struct spinlock lock;
  struct file file[NFILE];
} ftable;

void
fileinit(void)
{
  initlock(&ftable.lock, "ftable");
  initlock(&root_io.lock, "root io");
  initsleeplock(&fs_creation, "fs creation");
  fs_write_init();
}

void
root_io_enter(int write)
{
  acquire(&root_io.lock);
  if(write){
    uint64 ticket = root_io.next_writer++;
    while(ticket != root_io.serving || root_io.readers)
      sleep(&root_io, &root_io.lock);
  } else {
    while(root_io.next_writer != root_io.serving)
      sleep(&root_io, &root_io.lock);
    root_io.readers++;
  }
  release(&root_io.lock);
}

#ifdef PROJ7_PAIR_WRITES
// Only the immediately following ticket can join. Its owner stays in this
// frame until the current writer leaves, including during service recovery.
static __attribute__((noinline)) int
enter_overwrite(struct file *f, uint64 addr, int n)
{
  char bytes[BSIZE];
  struct write_offer offer = { .file = f, .data = bytes, .count = n };
  acquire(&root_io.lock);
  uint64 ticket = root_io.next_writer++;
  if(ticket != root_io.serving){
    release(&root_io.lock);
    int ready = copyin(myproc()->pagetable, bytes, addr, n) == 0;
    acquire(&root_io.lock);
    while(ticket != root_io.serving){
      if(ready && ticket == root_io.serving + 1)
        root_io.next = &offer;
      sleep(&root_io, &root_io.lock);
    }
  }
  while(root_io.readers)
    sleep(&root_io, &root_io.lock);
  release(&root_io.lock);
  return offer.joined;
}

struct write_offer *
root_next_write(void)
{
  acquire(&root_io.lock);
  struct write_offer *next = root_io.next;
  release(&root_io.lock);
  return next;
}
#endif

void
root_io_leave(int write)
{
  acquire(&root_io.lock);
  if(write){
#ifdef PROJ7_PAIR_WRITES
    root_io.next = 0;
#endif
    root_io.serving++;
  } else
    root_io.readers--;
  // A last reader can only unblock a queued writer. A writer may
  // also have readers waiting, even after serving its final ticket.
  if(!root_io.readers && (write || root_io.next_writer != root_io.serving))
    wakeup(&root_io);
  release(&root_io.lock);
}

// Allocate a file structure.
struct file*
filealloc(void)
{
  struct file *f;

  acquire(&ftable.lock);
  for(f = ftable.file; f < ftable.file + NFILE; f++){
    if(f->ref == 0){
      f->ref = 1;
      f->write_key = 0;
      f->write_serial = 0;
      release(&ftable.lock);
      return f;
    }
  }
  release(&ftable.lock);
  return 0;
}

// Increment ref count for file f.
struct file*
filedup(struct file *f)
{
  acquire(&ftable.lock);
  if(f->ref < 1)
    panic("filedup");
  f->ref++;
  release(&ftable.lock);
  return f;
}

// Close file f.  (Decrement ref count, close when reaches 0.)
void
fileclose(struct file *f)
{
  struct file ff;

  acquire(&ftable.lock);
  if(f->ref < 1)
    panic("fileclose");
  if(--f->ref > 0){
    release(&ftable.lock);
    return;
  }
  ff = *f;
  f->ref = 0;
  f->type = FD_NONE;
  release(&ftable.lock);

  if(ff.type == FD_PIPE){
    pipeclose(ff.pipe, ff.writable);
  } else if(ff.type == FD_PROXY || ff.type == FD_PROXYCTL){
    proxyclose(ff.proxy, ff.type == FD_PROXYCTL);
  } else if(ff.type == FD_INODE || ff.type == FD_DEVICE){
    begin_op();
    iput(ff.ip);
    end_op();
  }
}

// Get metadata about file f.
// addr is a user virtual address, pointing to a struct stat.
int
filestat(struct file *f, uint64 addr)
{
  struct proc *p = myproc();
  struct stat st = {0};

  if(f->type == FD_INODE || f->type == FD_DEVICE){
    ilock(f->ip);
    stati(f->ip, &st);
    iunlock(f->ip);
    if(copyout(p->pagetable, addr, (char *)&st, sizeof(st)) < 0)
      return -1;
    return 0;
  }
  return -1;
}

// Caller holds the shared I/O gate and inode lock. Only a validated
// reply may populate the caller's buffer or an exec image under construction.
int
read_service_file(struct inode *ip, int user_dst, uint64 addr, uint off, uint n)
{
  union {
    char data[BSIZE];
    struct dirent entry;
  } reply;
  int dir = ip->type == T_DIR && user_dst;
  int translated = dir && ip->fstype != FS_XV6;
  if((ip->type != T_FILE && !dir) ||
     (ip->fstype == FS_XV6 && ip->dev != ROOTDEV) ||
     (ip->fstype == FS_FAT32 && ip->dev != FAT32DEV) ||
     (ip->fstype == FS_EXT2 && ip->dev != EXT2DEV) ||
     (ip->fstype != FS_XV6 && ip->fstype != FS_EXT2 && ip->fstype != FS_FAT32))
    return -1;
  if(translated){
    // Directory size on disk does not describe the translated stream.
    if(n < sizeof(struct dirent) || off % sizeof(struct dirent))
      return 0;
    n = sizeof(struct dirent);
  } else {
    if(off > ip->size || off + n < off)
      return 0;
    if(n > ip->size - off)
      n = ip->size - off;
  }

  for(uint done = 0; done < n;){
    uint offset = off + done;
    uint chunk = BSIZE - offset % BSIZE;
    if(chunk > n - done)
      chunk = n - done;
    if(killed(myproc()))
      return -1;
    int pid = svc_wait_ready(SVC_FS);
    if(pid < 0)
      return -1;
    struct ipc_msg msg = { .op = SVC_FS_READ_INODE, .args = { ip->inum, offset, chunk } };
    if(dir){
      msg.op = SVC_FS_READ_DIR;
      if(ip->fstype == FS_FAT32)
        msg.args[0] = ip->addrs[0];
      msg.args[3] = ip->dev;
    } else if(ip->fstype == FS_EXT2){
      msg.op = SVC_FS_READ_EXT2_LOGICAL;
      msg.args[3] = ip->dev;
    } else if(ip->fstype == FS_FAT32){
      // A sector never crosses a cluster or a buffer-cache boundary.
      uint span = 512 - offset % 512;
      if(chunk > span)
        chunk = span;
      msg.op = SVC_FS_READ_FAT32_LOGICAL;
      msg.args[2] = chunk;
      msg.args[3] = ip->dev;
    }
    struct ipc_msg request = msg;
    if(kipc_call_buf(pid, &msg, reply.data, chunk, IPC_FROM_SERVER) < 0){
      if(svc_lookup(SVC_FS) != pid)
        continue; // A read can be replayed after the service is replaced.
      return -1;
    }
    if(msg.sender != pid || msg.op != request.op ||
       memcmp(msg.args, request.args, sizeof(request.args)) != 0)
      return -1;
    if(translated && !reply.entry.name[0])
      return 0;
    if(either_copyout(user_dst, addr + done, reply.data, chunk) < 0)
      return -1;
    done += chunk;
  }
  return n;
}

// Read from file f.
// addr is a user virtual address.
int
fileread(struct file *f, uint64 addr, int n)
{
  int r = 0;

  if(f->readable == 0)
    return -1;

  if(f->type == FD_PIPE){
    r = piperead(f->pipe, addr, n);
  } else if(f->type == FD_PROXY){
    r = proxyio(f->proxy, addr, n, 0);
  } else if(f->type == FD_DEVICE){
    if(f->major < 0 || f->major >= NDEV || !devsw[f->major].read)
      return -1;
    r = devsw[f->major].read(1, addr, n);
  } else if(f->type == FD_INODE){
    // A root write in svcfs may wait for log operations that need a
    // mounted inode. Acquire the shared gate before locking the inode.
    root_io_enter(0);
    ilock(f->ip);
    r = read_service_file(f->ip, 1, addr, f->off, n);
    if(r > 0)
      f->off += r;
    iunlock(f->ip);
    root_io_leave(0);
  } else {
    panic("fileread");
  }

  return r;
}

// One write ticket covers every piece of one syscall. Keep a mapped
// overwrite pinned across IPC, but release the inode before asking svcfs
// for an operation that takes its own transaction and inode lock.
static int
write_chunk(struct file *f, uint64 addr, uint n)
{
  struct inode *ip = f->ip;
  ilock(ip);
  if(ip->type != T_FILE || f->off + n < f->off){
    iunlock(ip);
    return -1;
  }
  if(!f->off && !ip->size){
    iunlock(ip);
    return fs_first_write(f, addr, n);
  }
  if(ip->fstype == FS_XV6){
    int ok = fs_write_eligible(ip, f->off, n);
    iunlock(ip);
    if(!ok)
      return n == XV6_APPEND ? FS_SPLIT : -1;
    return fs_write_request(f, addr, n);
  }

  if(f->off < ip->size && n <= ip->size - f->off){
    uint block = 0, start = f->off % BSIZE, span = n;
    int rc = ip->fstype == FS_EXT2 ? ext2_file_read_block(ip, f->off, &block) :
             fat32_file_read_span(ip, f->off, &block, &start, &span);
    if(rc < 0 || span != n){
      iunlock(ip);
      return -1;
    }
    if(block){
      rc = fs_mapped_overwrite(f, addr, n, block, start);
      iunlock(ip);
      return rc;
    }
  }
  iunlock(ip);
  return fs_grow_file(f, addr, n);
}

// Write to file f.
// addr is a user virtual address.
int
filewrite(struct file *f, uint64 addr, int n)
{
  int ret = 0;

  if(f->writable == 0)
    return -1;

  if(f->type == FD_PIPE){
    ret = pipewrite(f->pipe, addr, n);
  } else if(f->type == FD_PROXY){
    ret = proxyio(f->proxy, addr, n, 1);
  } else if(f->type == FD_DEVICE){
    if(f->major < 0 || f->major >= NDEV || !devsw[f->major].write)
      return -1;
    ret = devsw[f->major].write(1, addr, n);
  } else if(f->type == FD_INODE){
    if(n <= 0)
      return n < 0 ? -1 : 0;
    int root = f->ip->dev == ROOTDEV;
    if(!root && f->ip->dev != EXT2DEV && f->ip->dev != FAT32DEV)
      return -1;
#ifdef PROJ7_PAIR_WRITES
    if(root && n <= BSIZE){
      if(enter_overwrite(f, addr, n)){
        ret = fs_finish_pair();
        root_io_leave(1);
        return ret;
      }
    } else
#endif
      root_io_enter(1);

    // Try one aligned page at EOF. Only an unstarted call or a verified
    // rejection without a free run can fall back to individual blocks.
    int unit = f->ip->dev == FAT32DEV ? 512 : BSIZE;
    int batch = root;
    while(ret < n){
      int count = unit - f->off % unit;
      if(batch && f->off && !(f->off % XV6_APPEND) && n - ret >= XV6_APPEND)
        count = XV6_APPEND;
      if(count > n - ret)
        count = n - ret;
      int r = write_chunk(f, addr + ret, count);
      if(r != count){
        if(r == FS_SPLIT && count == XV6_APPEND){
          batch = 0;
          continue;
        }
        // An acknowledged prefix has already advanced the shared offset.
        if(!ret || r == SVC_RESULT_UNKNOWN)
          ret = r;
        break;
      }
      ret += r;
    }
    root_io_leave(1);
  } else {
    panic("filewrite");
  }

  return ret;
}
