#ifndef XV6_IPC_H
#define XV6_IPC_H

#define IPC_TOKEN_KERNEL (1UL << 63)
#define IPC_DATA_MAX 1024
// Larger kernel sends borrow the caller's immutable buffer until return.
#ifdef PROJ7_PAIR_WRITES
#define IPC_KERNEL_MAX (3 * IPC_DATA_MAX)
#else
#define IPC_KERNEL_MAX (2 * IPC_DATA_MAX)
#endif
#define IPC_OP_ERROR (-1)

// kipc_guarded only: the receiver never successfully received this request.
#define IPC_UNDELIVERED (-2)

// The direction is relative to the service receiving the request.
enum ipc_direction { IPC_TO_SERVER = 1, IPC_FROM_SERVER };

// The kernel supplies sender and token on receipt. Echo both in a reply.
// Calls made through the kernel IPC interfaces set IPC_TOKEN_KERNEL.
struct ipc_msg {
  uint64 token;
  int sender;
  int op;
  uint64 args[4];
};

// With an attachment, ipc_data(request, buffer, len) must succeed once
// for a normal reply. It returns 0 on success and requires the exact
// byte count. IPC_OP_ERROR is an explicit service error reply: no data
// is required, args[0] can hold the error, and output is unchanged.
// A delivered call cancelled before reply or missing data returns -1.
// Only kipc_guarded distinguishes cancellation before delivery via -2.

#endif
