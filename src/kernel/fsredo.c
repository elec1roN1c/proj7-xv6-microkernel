// Small, non-extending root overwrites. The receipt and its redo fit in
// one atomic sector. As with the main journal, device completion is ordered.
#include "types.h"
#include "riscv.h"
#include "defs.h"
#include "param.h"
#include "spinlock.h"
#include "sleeplock.h"
#include "fs.h"
#include "buf.h"
#include "file.h"
#include "svc.h"
#include "fsreceipt.h"

#define REDO_OFFSET 128
#define REDO_MAGIC 0x314f4452U
struct redo {
  uint magic;
  uint block;
  uint64 id;
  uchar bytes[368];
};
_Static_assert(RECEIPT_OFFSET + sizeof(struct receipts) <= REDO_OFFSET &&
               REDO_OFFSET + sizeof(struct redo) == SVC_ACK_BYTES,
               "inline journal must share the receipt sector");

// Only accessed by the exclusive writer, boot recovery or the sole committer.
static uint64 installed;

static void
install(struct receipt *r, struct redo *redo)
{
  struct buf *data = bread(ROOTDEV, redo->block);
  memmove(data->data + r->offset % BSIZE, redo->bytes, r->count);
  bwrite(data); // install overwrite
  brelse(data);
  installed = r->id;
}

// Returns zero to use the physical journal. No allocations or inode changes
// are allowed once the record is published.
int
fs_redo_write(struct inode *ip, uint64 target, struct receipt *r, char *bytes)
{
  if(r->count > sizeof(((struct redo*)0)->bytes) || r->offset + r->count > ip->size)
    return 0;
  if(xv6_check_span(ip, r->offset, target, r->count) < 0)
    return -1;
  if(installed)
    panic("inline redo busy");
  struct buf *bp = bread(ROOTDEV, RECEIPT_BLOCK);
  struct redo *redo = (struct redo*)(bp->data + REDO_OFFSET);
  redo->magic = REDO_MAGIC;
  redo->block = target;
  redo->id = r->id;
  memmove(redo->bytes, bytes, r->count);
  memmove(bp->data + RECEIPT_OFFSET, r, sizeof(*r));
  bwrite(bp); // publish receipt and redo
  install(r, redo);
  brelse(bp);
  return r->count;
}

// The normal ACK retires the redo in the same write as the state change.
void
fs_redo_clear(struct buf *bp)
{
  if(!installed)
    return;
  struct receipt *r = (struct receipt*)(bp->data + RECEIPT_OFFSET);
  if(r->id != installed)
    panic("inline redo replaced");
  memset(bp->data + REDO_OFFSET, 0, sizeof(struct redo));
  installed = 0;
}

// A different transaction (e.g. truncation) could commit before ACK.
// Retire the installed redo first, preserving the caller's COMMITTED receipt.
void
fs_redo_drain(void)
{
  if(installed){
    struct buf *bp = bread(ROOTDEV, RECEIPT_BLOCK);
    fs_redo_clear(bp);
    bwrite(bp);
    brelse(bp);
  }
}

// At boot, replay the patch before orphan reclamation. A second interruption
// can only cause the identical overwrite to be replayed once more.
void
fs_redo_recover(struct superblock *sb, int journal_entries)
{
  struct buf *bp = bread(ROOTDEV, RECEIPT_BLOCK);
  struct redo *redo = (struct redo*)(bp->data + REDO_OFFSET);
  if(!redo->magic){
    brelse(bp);
    return;
  }
  struct receipt *r = (struct receipt*)(bp->data + RECEIPT_OFFSET);
  if(journal_entries || redo->magic != REDO_MAGIC || !valid_receipt(r) ||
     r->state != RECEIPT_COMMITTED || r->id != redo->id ||
     r->count > sizeof(redo->bytes) || r->inum >= sb->ninodes)
    panic("invalid inline redo");

  begin_op_exclusive();
  struct inode *ip = iget(ROOTDEV, r->inum);
  ilock(ip);
  uint indirect = ip->addrs[NDIRECT];
  if(r->offset + r->count > ip->size ||
     (r->offset / BSIZE >= NDIRECT && (indirect < sb->size - sb->nblocks || indirect >= sb->size)) ||
     xv6_check_span(ip, r->offset, redo->block, r->count) < 0)
    panic("invalid inline redo");
  install(r, redo);
  fs_redo_clear(bp);
  bwrite(bp);
  brelse(bp);
  iunlockput(ip);
  end_op();
}
