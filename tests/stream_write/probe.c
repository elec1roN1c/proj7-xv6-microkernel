// SPDX-License-Identifier: BSD-2-Clause
// Test kernel only. Tags 23/31/43/47 are the lengths of the second chunk.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/riscv.h"
#include "kernel/spinlock.h"
#include "kernel/proc.h"
#include "kernel/defs.h"
#include "kernel/ipc.h"
#include "kernel/svc.h"
#include "kernel/svcproxy.h"

extern uint64 __real_sys_ipc_recv(void);
extern uint64 __real_sys_ipc_reply(void);
extern uint64 __real_sys_fs_write_request(void);

static uint64 first[4];
static int used[4][48];

static int
capture(struct ipc_msg *m)
{
  uint64 addr;
  argaddr(0, &addr);
  return svc_role(myproc()) == SVC_FS && !copyin(myproc()->pagetable, (char*)m, addr, sizeof(*m));
}

static int
inject(struct ipc_msg *m, int tag)
{
  int dev = m->op == SVC_FILE_WRITE ? 1 : m->op == SVC_FS_GROW_EXT2 ? 2 :
            m->op == SVC_FS_GROW_FAT32 ? 3 : 0;
  if(!dev || m->args[1] != (dev == 3 ? 512 : 1024) || m->args[2] != tag || used[dev][tag])
    return 0;
  used[dev][tag] = 1;
  printf("stream inject %d %d %lu\n", dev, tag, m->token);
  return dev;
}

uint64
__wrap_sys_ipc_recv(void)
{
  struct ipc_msg m;
  uint64 rc = __real_sys_ipc_recv();
  if(rc == 0 && capture(&m) && m.op >= SVC_FILE_WRITE && m.op != SVC_FS_CREATE){
    printf("stream rx %d %d %lu %d %lu %lu %lu\n", myproc()->pid, m.sender,
           m.token, m.op, m.args[0], m.args[1], m.args[2]);
    if(inject(&m, 23))
      setkilled(myproc());
  }
  return rc;
}

uint64
__wrap_sys_ipc_reply(void)
{
  struct ipc_msg m;
  if(capture(&m) && inject(&m, 31)){
    if(m.args[3] != 31)
      panic("stream result before exit");
    setkilled(myproc());
    return -1;
  }
  return __real_sys_ipc_reply();
}

uint64
__wrap_sys_fs_write_request(void)
{
  struct ipc_msg m;
  if(!capture(&m))
    return __real_sys_fs_write_request();
  if(m.op == SVC_FS_FIRST_WRITE && m.args[0] >= 2 && m.args[0] <= 3)
    first[m.args[0]] = m.args[3];
  if(m.op != SVC_FS_GROW_EXT2 && m.op != SVC_FS_GROW_FAT32)
    return __real_sys_fs_write_request();

  uint64 original = m.args[3], addr;
  int dev;
  if(inject(&m, 43))
    m.args[3] |= 1UL << 32;
  else if((dev = inject(&m, 47)))
    m.args[3] = first[dev];
  argaddr(0, &addr);
  if(m.args[3] != original && copyout(myproc()->pagetable, addr, (char*)&m, sizeof(m)))
    panic("stream proposal");
  int rc = __real_sys_fs_write_request();
  printf("stream admit %lu %lu %lu %d\n", m.token, original, m.args[3], rc);
  return rc;
}
