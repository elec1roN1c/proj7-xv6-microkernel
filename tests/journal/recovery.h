// SPDX-License-Identifier: BSD-2-Clause
#ifndef XV6_JOURNAL_RECOVERY_TEST_H
#define XV6_JOURNAL_RECOVERY_TEST_H

#include "kernel/ipc.h"

// Compiled only into the recovery test kernel and its guest program.
#define SYS_journal_write_test 63

struct completion {
  uint64 id, offset, length;
  long result;
};

struct journal_write {
  struct completion receipt;
  char bytes[IPC_DATA_MAX];
};

// The follow-up write uses the second slot so reboot can check both records.
#define JOURNAL_TEST_RECEIPTS 2

#endif
