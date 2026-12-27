// SPDX-License-Identifier: BSD-2-Clause
// Only the test image links these wrappers. One foreground reader, one svcfs.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/riscv.h"
#include "kernel/spinlock.h"
#include "kernel/proc.h"
#include "kernel/defs.h"
#include "kernel/ipc.h"
#include "kernel/svc.h"

extern uint64 __real_sys_ipc_recv(void);
extern uint64 __real_sys_ipc_data(void);
extern uint64 __real_sys_ipc_reply(void);

enum { INODE = 1, OFFSET, LENGTH, DEVICE, OPCODE, ERROR_REPLY, SHORT_DATA,
       EXIT_RECV, BAD_SECOND, EXIT_REPLY, NO_DATA, BAD_ELF };
static int trial, fault, replay;
static struct ipc_msg last;

uint64
__wrap_sys_ipc_recv(void)
{
  uint64 addr;
  argaddr(0, &addr);
  uint64 rc = __real_sys_ipc_recv();
  struct proc *p = myproc();
  if(rc || svc_role(p) != SVC_FS)
    return rc;
  struct ipc_msg m;
  if(copyin(p->pagetable, (char *)&m, addr, sizeof(m)) < 0)
    panic("aread recv");
  fault = 0;
  if(m.op != SVC_FS_READ_EXT2_LOGICAL)
    return rc;
  if(replay){
    if(m.sender != last.sender || m.token == last.token ||
       memcmp(m.args, last.args, sizeof(m.args)))
      panic("aread replay");
    printf("aread replay %d pid %d token %lu\n", trial, p->pid, m.token);
    replay = 0;
    return rc;
  }
  // After the ordinary cases, reject the first mounted ELF header only.
  if(trial == NO_DATA && m.args[1] == 0 && m.args[2] == 64){
    last = m;
    fault = ++trial;
    return rc;
  }
  // The alias reads use different lengths or offsets.
  if(!((m.args[1] == 0 && m.args[2] == 4) ||
       (m.args[1] == 12288 && m.args[2] == 5)))
    return rc;
  last = m;
  fault = ++trial;
  printf("aread inject %d pid %d token %lu inode %lu off %lu len %lu dev %lu\n",
         trial, p->pid, m.token, m.args[0], m.args[1], m.args[2], m.args[3]);
  if(fault == EXIT_RECV){
    replay = 1;
    setkilled(p);
  }
  return rc;
}

uint64
__wrap_sys_ipc_data(void)
{
  struct proc *p = myproc();
  if(svc_role(p) != SVC_FS || !fault)
    return __real_sys_ipc_data();
  if(fault == NO_DATA){
    printf("aread skipped attachment\n");
    return 0; // The service proceeds to a normal reply without transferring.
  }
  if(fault == SHORT_DATA)
    p->trapframe->a2--;
  uint64 rc = __real_sys_ipc_data();
  if((fault == SHORT_DATA && rc != (uint64)-1) || (fault != SHORT_DATA && rc != 0))
    panic("aread attachment");
  printf("aread data %d rc %d\n", trial, (int)rc);
  return rc;
}

uint64
__wrap_sys_ipc_reply(void)
{
  struct proc *p = myproc();
  if(svc_role(p) != SVC_FS || !fault)
    return __real_sys_ipc_reply();
  if(fault == EXIT_REPLY){
    replay = 1;
    setkilled(p);
    return -1;
  }
  uint64 addr;
  argaddr(0, &addr);
  struct ipc_msg m;
  if(copyin(p->pagetable, (char *)&m, addr, sizeof(m)) < 0 ||
     m.token != last.token || m.op != (fault == SHORT_DATA ? IPC_OP_ERROR : last.op))
    panic("aread reply");
  // Keep the staged payload intact. Corrupt just one reply field.
  if(fault >= INODE && fault <= DEVICE)
    m.args[fault - INODE] ^= 1UL << 32;
  else if(fault == OPCODE)
    m.op = SVC_FS_READ_EXT2;
  else if(fault == ERROR_REPLY)
    m.op = IPC_OP_ERROR;
  else if(fault == BAD_SECOND)
    m.args[1]++;
  else if(fault == BAD_ELF){
    m.args[3]++;
    printf("aread invalid ELF device\n");
  }
  if(copyout(p->pagetable, addr, (char *)&m, sizeof(m)) < 0)
    panic("aread copy");
  return __real_sys_ipc_reply();
}
