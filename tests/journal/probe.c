// Linked only into kernel-journal-test. Run before init opens the console.
#include "kernel/types.h"
#include "kernel/riscv.h"
#include "kernel/defs.h"
#include "kernel/stat.h"
#include "kernel/spinlock.h"
#include "kernel/sleeplock.h"
#include "kernel/fs.h"
#include "kernel/file.h"

static char cut_point;

void
journal_test_cut(char point)
{
  if (cut_point != point)
    return;

  printf("journal-test: %s header\n", point == 'a' ? "after" : "before");
  // Keep the transaction parked, but let svcconsole drain the marker
  // even on a single CPU. The host stops QEMU after receiving it.
  for (;;)
    yield();
}

static void
overwrite(char *path, const char *data, uint len)
{
  struct inode *ip = namei(path);
  if (ip == 0)
    panic("journal-test file missing");
  ilock(ip);
  if (ip->type != T_FILE || ip->size != len || ip->addrs[0] == 0)
    panic("journal-test expected preallocated file");
  if (writei(ip, 0, (uint64)data, 0, len) != len)
    panic("journal-test short write");
  iunlockput(ip);
}

void
journal_test_run(void)
{
  char mode;

  begin_op();
  struct inode *ip = namei("/b-window");
  if (ip == 0)
    panic("journal-test window missing");
  ilock(ip);
  if (readi(ip, 0, (uint64)&mode, 0, 1) != 1)
    panic("journal-test window read");
  iunlockput(ip);
  end_op();

  if (mode != 'b' && mode != 'a' && mode != 's')
    panic("journal-test invalid window");
  begin_op();
  overwrite("/b-data", "tail\n", 5);
  if (mode == 's') {
    // Negative control: make data visible before the receipt's transaction.
    end_op();
    begin_op();
  }
  overwrite("/b-receipt", "written\n", 8);
  cut_point = mode == 'a' ? 'a' : 'b';
  end_op();
  panic("journal-test missed cut");
}
