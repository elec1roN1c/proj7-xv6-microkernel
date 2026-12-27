// SPDX-License-Identifier: BSD-2-Clause
#ifndef XV6_FSRECEIPT_H
#define XV6_FSRECEIPT_H

#include "svcproxy.h"
#include "ticket.h"

// mkfs reserves the entire superblock. The existing header uses bytes 0..31.
#define RECEIPT_BLOCK 1
#define RECEIPT_OFFSET 64
#define RECEIPT_MAGIC 0x31525746U
#ifdef PROJ7_DUAL_RECEIPTS
#define RECEIPT_SLOTS 2
#else
#define RECEIPT_SLOTS 1
#endif

#ifdef PROJ7_PAIR_WRITES
// Metadata for the peer ID in WRITE. Both clients' bytes stay pinned in the kernel.
struct pair_lookup {
  uint first;
  uint second;
  uint offset; // peer offset, first offset is in the message
};
#ifdef PROJ7_PAIR_ACK
// The two IDs and the leader's range are in the guarded ACK envelope.
struct pair_confirmation {
  uint first, second;
  uint offset, count;
};
#endif
#endif

struct receipt {
  uint magic;
  uint state;
  uint64 id;
  uint inum;
  uint offset;
  uint count;
  int result;
};
_Static_assert(sizeof(struct receipt) == 32, "root write receipt size");

struct receipts {
  struct receipt slot[RECEIPT_SLOTS];
#ifdef PROJ7_DUAL_RECEIPTS
  // A long-lived opener may replace the slot with the largest key.
  // Preserve the allocation frontier in the same journal record.
  uint high_key, inverse;
  uint client[2];  // zero for ordinary write(), otherwise a saved application label
#endif
};

_Static_assert(RECEIPT_OFFSET + sizeof(struct receipts) <= BSIZE, "receipt table bounds");

// STATUS uses a kernel-to-service attachment. The envelope already carries
// the ID, offset and count. No data from the pending write is sent again.
struct receipt_query {
  uint inum;
  uint slot;
  uint64 prior_boot;
};

static inline int
receipt_span(uint64 off, uint64 n)
{
  if(!n || off >= MAXFILE * BSIZE)
    return 0;
  return n <= BSIZE - off % BSIZE ||
         (n == XV6_APPEND && off && !(off % XV6_APPEND) && n <= MAXFILE * BSIZE - off);
}

static inline int
valid_receipt(struct receipt *receipt)
{
#ifdef PROJ7_DUAL_RECEIPTS
  if(receipt->state == RECEIPT_PREPARED)
    return receipt->magic == RECEIPT_MAGIC && SVC_FILE_KEY(receipt->id) &&
           (uint)receipt->id == 1 && receipt->inum && receipt->count <= BSIZE &&
           receipt_span(receipt->offset, receipt->count) && !receipt->result;
#endif
  return receipt->magic == RECEIPT_MAGIC &&
         (receipt->state == RECEIPT_COMMITTED || receipt->state == RECEIPT_ACKED) &&
         SVC_FILE_KEY(receipt->id) && (uint)receipt->id && receipt->inum &&
         receipt_span(receipt->offset, receipt->count) &&
         receipt->result == (int)receipt->count;
}

// An empty slot is all zeroes. Never choose one of two records with the same ID.
static inline int
valid_table(struct receipts *table)
{
#ifdef PROJ7_DUAL_RECEIPTS
  // Pre-frontier images have zeroes in both reserved words.
  if(table->high_key || table->inverse){
    if(!table->high_key || table->inverse != ~table->high_key ||
       SVC_FILE_KEY(table->slot[0].id) > table->high_key ||
       SVC_FILE_KEY(table->slot[1].id) > table->high_key)
      return 0;
  }
#endif
  for(int i = 0; i < RECEIPT_SLOTS; i++){
    struct receipt *r = &table->slot[i];
#ifdef PROJ7_DUAL_RECEIPTS
    if(table->client[i]){
      if(!table->high_key || !r->magic || (uint)r->id != 1 || r->count > BSIZE ||
         (i && table->client[0] == table->client[i] && r->inum == table->slot[0].inum))
        return 0;
    } else if(r->state == RECEIPT_PREPARED)
      return 0;
#endif
    if(!r->magic && !r->state && !r->id && !r->inum &&
       !r->offset && !r->count && !r->result)
      continue;
    if(!valid_receipt(r) || (i && r->id == table->slot[0].id))
      return 0;
  }
  return 1;
}

// svcfs resolves lost replies using the same disk predicate that the
// kernel checks before changing an ACK bit. Only the assigned slot can
// prove absence, and an ID in the other slot is never a negative result.
static inline int
receipt_result(struct receipts *table, struct receipt_query *q,
               uint64 id, uint64 offset, uint64 count)
{
  if(!valid_table(table) || q->slot >= RECEIPT_SLOTS || !q->inum ||
     !SVC_FILE_KEY(id) || !(uint)id || !receipt_span(offset, count))
    return SVC_RESULT_UNKNOWN;
  struct receipt *r = &table->slot[q->slot];
  if(r->id == id){
    if(r->inum != q->inum || r->offset != offset || r->count != count)
      return SVC_RESULT_UNKNOWN;
#ifdef PROJ7_DUAL_RECEIPTS
    if(r->state == RECEIPT_PREPARED)
      return SVC_NOT_COMMITTED;
#endif
    return r->result;
  }
  for(int i = 0; i < RECEIPT_SLOTS; i++)
    if(table->slot[i].id == id)
      return SVC_RESULT_UNKNOWN;
#ifdef PROJ7_DUAL_RECEIPTS
  if(r->state == RECEIPT_PREPARED)
    return SVC_RESULT_UNKNOWN;
#endif
  if(r->state == RECEIPT_COMMITTED && r->id != q->prior_boot)
    return SVC_RESULT_UNKNOWN;
  return SVC_NOT_COMMITTED;
}

#endif
