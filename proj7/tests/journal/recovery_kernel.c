// SPDX-License-Identifier: BSD-2-Clause
#include "kernel/types.h"
#include "kernel/riscv.h"
#include "kernel/defs.h"
#include "kernel/param.h"
#include "kernel/spinlock.h"
#include "kernel/proc.h"
#include "kernel/fs.h"
#include "kernel/sleeplock.h"
#include "kernel/file.h"
#include "kernel/stat.h"
#include "recovery.h"

extern void journal_test_begin(void);

static struct inode *
test_inode(int fd)
{
  if(fd < 0 || fd >= NOFILE)
    return 0;
  struct file *f = myproc()->ofile[fd];
  if(!f || f->type != FD_INODE || !f->writable ||
     f->ip->dev != ROOTDEV || f->ip->fstype != FS_XV6)
    return 0;
  return f->ip;
}

// Both files are ordinary, preallocated xv6 files in the private test image.
// Validate both before the first modification. With block zero allocated
// for each file, neither writei needs a new allocation or copies from userspace.
uint64
sys_journal_write_test(void)
{
  int data_fd, receipt_fd;
  uint64 addr;
  argint(0, &data_fd);
  argint(1, &receipt_fd);
  argaddr(2, &addr);
  struct inode *data = test_inode(data_fd);
  struct inode *receipt = test_inode(receipt_fd);
  if(!data || !receipt || data == receipt)
    return -1;

  struct journal_write request;
  struct completion *r = &request.receipt;
  if(copyin(myproc()->pagetable, (char *)r, addr, sizeof(*r)) < 0 ||
     !r->id || r->offset >= BSIZE || !r->length || r->length > BSIZE - r->offset ||
     r->result != (long)r->length ||
     copyin(myproc()->pagetable, request.bytes, addr + sizeof(*r), r->length) < 0)
    return -1;

  uint slot = r->length == 1 ? 1 : 0;
  journal_test_begin();
  ilock(data);
  ilock(receipt);
  int result = -1;
  if(data->type == T_FILE && data->addrs[0] && r->offset <= data->size &&
     receipt->type == T_FILE && receipt->addrs[0] &&
     receipt->size == JOURNAL_TEST_RECEIPTS * sizeof(*r)){
    if(writei(data, 0, (uint64)request.bytes, r->offset, r->length) != r->length ||
       writei(receipt, 0, (uint64)r, slot * sizeof(*r), sizeof(*r)) != sizeof(*r))
      panic("journal recovery test: preallocated write");
    result = r->length;
  }
  iunlock(receipt);
  iunlock(data);
  end_op();
  return result;
}
