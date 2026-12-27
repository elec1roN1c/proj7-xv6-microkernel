// Based on MIT xv6 rev5 via BUAA HandsoMeOS 41290d3. See src/NOTICE.md.
#include "types.h"
#include "riscv.h"
#include "defs.h"
#include "param.h"
#include "spinlock.h"
#include "sleeplock.h"
#include "fs.h"
#include "buf.h"
#include "ipc.h"

// Simple logging that allows concurrent FS system calls.
//
// A log transaction contains the updates of multiple FS system
// calls. The logging system only commits when there are
// no FS system calls active. Thus there is never
// any reasoning required about whether a commit might
// write an uncommitted system call's updates to disk.
//
// A system call should call begin_op()/end_op() to mark
// its start and end. Usually begin_op() just increments
// the count of in-progress FS system calls and returns.
// But if it thinks the log is close to running out, it
// sleeps until the last outstanding end_op() commits.
//
// The log is a physical re-do log containing disk blocks.
// The on-disk log format:
//   header block, containing block #s for block A, B, C, ...
//   block A
//   block B
//   block C
//   ...
// Log appends are synchronous.

// Contents of the header block, used for both the on-disk header block
// and to keep track in memory of logged block# before commit.
struct logheader {
  int n;
  int block[LOGBLOCKS];
};

struct log {
  struct spinlock lock;
  int start;
  int outstanding; // how many FS sys calls are executing.
  int committing;  // in commit(), please wait.
  int exclusive;
  int exclusive_waiters;
  int dev;
  struct logheader lh;
};
struct log log;

static void recover_from_log(struct superblock*);
static void commit();

void
initlog(int dev, struct superblock *sb)
{
  if (sizeof(struct logheader) >= BSIZE)
    panic("initlog: too big logheader");

  initlock(&log.lock, "log");
  log.start = sb->logstart;
  log.dev = dev;
  recover_from_log(sb);
}

// Copy committed blocks from log to their home location
static void
install_trans(int recovering)
{
  int tail;

  for (tail = 0; tail < log.lh.n; tail++) {
    if(recovering) {
      printf("recovering tail %d dst %d\n", tail, log.lh.block[tail]);
    }
    struct buf *lbuf = bread(log.dev, log.start+tail+1); // read log block
    struct buf *dbuf = bread(log.dev, log.lh.block[tail]); // read dst
    memmove(dbuf->data, lbuf->data, BSIZE);  // copy block to dst
    bwrite(dbuf);  // write dst to disk
    if(recovering == 0)
      bunpin(dbuf);
    brelse(lbuf);
    brelse(dbuf);
  }
}

// Read the log header from disk into the in-memory log header
static void
read_head(void)
{
  struct buf *buf = bread(log.dev, log.start);
  struct logheader *lh = (struct logheader *) (buf->data);
  int i;
  log.lh.n = lh->n;
  for (i = 0; i < log.lh.n; i++) {
    log.lh.block[i] = lh->block[i];
  }
  brelse(buf);
}

// Write in-memory log header to disk.
// This is the true point at which the
// current transaction commits.
static void
write_head(void)
{
  struct buf *buf = bread(log.dev, log.start);
  struct logheader *hb = (struct logheader *) (buf->data);
  int i;
  hb->n = log.lh.n;
  for (i = 0; i < log.lh.n; i++) {
    hb->block[i] = log.lh.block[i];
  }
  bwrite(buf);
  brelse(buf);
}

static void
recover_from_log(struct superblock *sb)
{
  read_head();
  fs_redo_recover(sb, log.lh.n);
  install_trans(1); // if committed, copy from log to disk
  log.lh.n = 0;
  write_head(); // clear the log
}

// called at the start of each FS system call.
void
begin_op(void)
{
  acquire(&log.lock);
  while(1){
    if(log.exclusive || log.exclusive_waiters){
      sleep(&log, &log.lock);
      continue;
    }
    if(log.committing){
      sleep(&log, &log.lock);
    } else if(log.lh.n + (log.outstanding+1)*MAXOPBLOCKS > LOGBLOCKS){
      // this op might exhaust log space; wait for commit.
      sleep(&log, &log.lock);
    } else {
      log.outstanding += 1;
      release(&log.lock);
      break;
    }
  }
}

// Do not group a request with other operations when its reply requires a
// completed commit. Callers must enter without an inode or buffer lock.
void
begin_op_exclusive(void)
{
  acquire(&log.lock);
  log.exclusive_waiters++;
  while(log.outstanding || log.committing)
    sleep(&log, &log.lock);
  log.exclusive_waiters--;
  log.exclusive = 1;
  log.outstanding = 1;
  release(&log.lock);
}

#ifdef PROJ7_JOURNAL_RECOVERY_TEST
void
journal_test_begin(void)
{
  begin_op_exclusive();
}
#endif

// called at the end of each FS system call.
// commits if this was the last outstanding operation.
void
end_op(void)
{
  int do_commit = 0;

  acquire(&log.lock);
  log.outstanding -= 1;
  if(log.committing)
    panic("log.committing");
  if(log.outstanding == 0){
    do_commit = 1;
    log.committing = 1;
  } else {
    // begin_op() may be waiting for log space,
    // and decrementing log.outstanding has decreased
    // the amount of reserved space.
    wakeup(&log);
  }
  release(&log.lock);

  if(do_commit){
    // call commit w/o holding locks, since not allowed
    // to sleep with locks.
    commit();
    acquire(&log.lock);
    log.committing = 0;
    log.exclusive = 0;
    wakeup(&log);
    release(&log.lock);
  }
}

// Copy modified blocks from cache to log.
static void
write_log(void)
{
  // One committer owns this page. Only adjacent redo slots can share
  // a request. The header and home writes remain separate barriers.
  int count = 1;
  for(int first = 0; first < log.lh.n; first += count){
#ifdef USER_BLOCK
    static uchar redo[IPC_KERNEL_MAX];
    if(log.exclusive){
      count = log.lh.n - first;
      if(count > IPC_KERNEL_MAX / BSIZE)
        count = IPC_KERNEL_MAX / BSIZE;
    }
#endif
    for(int i = 0; i < count; i++){
      struct buf *to = bread(log.dev, log.start + first + i + 1);
      struct buf *from = bread(log.dev, log.lh.block[first + i]);
      memmove(to->data, from->data, BSIZE);
#ifdef USER_BLOCK
      if(count > 1)
        memmove(redo + i * BSIZE, to->data, BSIZE);
      else
#endif
        bwrite(to);
      brelse(from);
      brelse(to);
    }
#ifdef USER_BLOCK
    if(count > 1)
      block_write_redo(log.dev, log.start + first + 1, redo, count);
#endif
  }
}

static void
commit()
{
  if (log.lh.n > 0) {
    fs_redo_drain();
    write_log();     // Write modified blocks from cache to log
#ifdef PROJ7_JOURNAL_TEST
    extern void journal_test_cut(char);
    journal_test_cut('b');
#endif
    write_head();    // Write header to disk -- the real commit
#ifdef PROJ7_JOURNAL_TEST
    journal_test_cut('a');
#endif
    install_trans(0); // Now install writes to home locations
    log.lh.n = 0;
    write_head();    // Erase the transaction from the log
  }
}

// Caller has modified b->data and is done with the buffer.
// Record the block number and pin in the cache by increasing refcnt.
// commit()/write_log() will do the disk write.
//
// log_write() replaces bwrite(); a typical use is:
//   bp = bread(...)
//   modify bp->data[]
//   log_write(bp)
//   brelse(bp)
void
log_write(struct buf *b)
{
  int i;

  acquire(&log.lock);
  if (log.lh.n >= LOGBLOCKS)
    panic("too big a transaction");
  if (log.outstanding < 1)
    panic("log_write outside of trans");

  for (i = 0; i < log.lh.n; i++) {
    if (log.lh.block[i] == b->blockno)   // log absorption
      break;
  }
  log.lh.block[i] = b->blockno;
  if (i == log.lh.n) {  // Add new block to log?
    bpin(b);
    log.lh.n++;
  }
  release(&log.lock);
}

