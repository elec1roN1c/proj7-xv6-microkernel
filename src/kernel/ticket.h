// SPDX-License-Identifier: BSD-2-Clause
#ifndef XV6_TICKET_H
#define XV6_TICKET_H

#define RECEIPT_COMMITTED 1
#define RECEIPT_ACKED     2
#define RECEIPT_PREPARED  3

// Writable xv6 file only. All operations leave the descriptor offset alone.
// PREPARE takes a nonzero application label, offset and count. FIND takes
// a slot (0 or 1), optionally filtered by label. Both return a ticket.
// Keep the full identity for subsequent calls, never just a slot number.
struct fs_ticket {
  uint64 id;
  uint slot, client, inum, offset, count, state;
  int result;
};

#define TICKET_PREPARE 1
#define TICKET_FIND    2
#define TICKET_SUBMIT  3
#define TICKET_STATUS  4
#define TICKET_ACK     5
#define TICKET_CANCEL  6

#endif
