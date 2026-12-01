#ifndef XV6_IPC_H
#define XV6_IPC_H

// The kernel supplies sender and token on receipt. Echo both in a reply.
struct ipc_msg {
  uint64 token;
  int sender;
  int op;
  uint64 args[4];
};

#endif
