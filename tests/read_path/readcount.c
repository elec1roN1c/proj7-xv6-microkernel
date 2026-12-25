// SPDX-License-Identifier: BSD-2-Clause
// Separate, single-hart observation build. Never linked into production.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/riscv.h"
#include "kernel/spinlock.h"
#include "kernel/proc.h"
#include "kernel/defs.h"
#include "kernel/ipc.h"
#include "kernel/svc.h"

extern uint64 __real_sys_uptime(void);
extern uint64 __real_sys_fs_read_block(void);
extern int __real_kipc_call_buf(int, struct ipc_msg *, void *, int, int);

static int active, device, replies, fetches;

uint64
__wrap_sys_uptime(void)
{
  if(!strncmp(myproc()->name, "readcache", 16)){
    if(active){
      active = 0;
      printf("readcache sample %d %d %d\n", device, replies, fetches);
    } else {
      device = replies = fetches = 0;
      active = 1;
    }
  }
  return __real_sys_uptime();
}

uint64
__wrap_sys_fs_read_block(void)
{
  if(active && svc_role(myproc()) == SVC_FS)
    fetches++;
  return __real_sys_fs_read_block();
}

int
__wrap_kipc_call_buf(int pid, struct ipc_msg *m, void *buf, int n, int dir)
{
  int op = m->op;
  int rc = __real_kipc_call_buf(pid, m, buf, n, dir);
  if(active && dir == IPC_FROM_SERVER && pid == svc_lookup(SVC_FS)){
    int dev = op == SVC_FS_READ_INODE ? ROOTDEV : op == SVC_FS_READ_EXT2_LOGICAL ?
              EXT2DEV : op == SVC_FS_READ_FAT32_LOGICAL ? FAT32DEV : 0;
    if(!dev || (device && device != dev) || rc || m->op != op || m->sender != pid ||
       m->args[2] != n)
      panic("readcache reply");
    device = dev;
    replies++;
  }
  return rc;
}
