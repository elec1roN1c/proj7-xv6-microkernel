// SPDX-License-Identifier: BSD-2-Clause
// This observer runs only in kernel-claim. chdir selects the test client.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/riscv.h"
#include "kernel/spinlock.h"
#include "kernel/proc.h"
#include "kernel/defs.h"
#include "kernel/ipc.h"
#include "kernel/svc.h"
#include "kernel/svcproxy.h"

extern uint64 __real_sys_chdir(void);
extern uint64 __real_sys_link(void);
extern uint64 __real_sys_mkdir(void);
extern uint64 __real_sys_ipc_recv(void);
extern uint64 __real_sys_ipc_reply(void);
extern uint64 __real_sys_fs_write_request(void);
extern uint64 __real_sys_fs_read_block(void);

static int client, step, dev, reads;
static uint64 token, used;
static int rejecting;

static uint64
deny_slot(uint64 (*call)(void))
{
  if(myproc()->pid != client || step != 14)
    return call();
  rejecting = 1;
  uint64 rc = call();
  rejecting = 0;
  return rc;
}

uint64 __wrap_sys_link(void) { return deny_slot(__real_sys_link); }
uint64 __wrap_sys_mkdir(void) { return deny_slot(__real_sys_mkdir); }

extern void __real_hal_disk_rw(struct buf *, int);

void
__wrap_hal_disk_rw(struct buf *b, int write)
{
  if(write && rejecting)
    panic("claim: disk write on refused proposal");
  __real_hal_disk_rw(b, write);
}

uint64
__wrap_sys_chdir(void)
{
  uint64 rc = __real_sys_chdir();
  if(!rc && !strncmp(myproc()->name, "nscase", sizeof(myproc()->name))){
    client = myproc()->pid;
    step = 0;
  }
  return rc;
}

static int
message(struct ipc_msg *m)
{
  uint64 addr;
  argaddr(0, &addr);
  return svc_role(myproc()) == SVC_FS &&
         !copyin(myproc()->pagetable, (char*)m, addr, sizeof(*m)) && m->sender == client;
}

uint64
__wrap_sys_ipc_recv(void)
{
  uint64 rc = __real_sys_ipc_recv();
  struct ipc_msg m;
  if(!rc && message(&m) && (m.op == SVC_FS_ALLOC || m.op == SVC_FS_LINK_SLOT ||
                             m.op == SVC_FS_CREATE)){
    dev = m.op == SVC_FS_CREATE ? m.args[0] : (ushort)m.args[2];
    token = m.token;
    reads = 0;
  }
  return rc;
}

uint64
__wrap_sys_fs_read_block(void)
{
  int volume;
  argint(2, &volume);
  uint64 rc = __real_sys_fs_read_block();
  if((long)rc >= 0 && volume == dev && svc_role(myproc()) == SVC_FS)
    reads++;
  return rc;
}

static void
observe(struct ipc_msg *m, uint64 proposed)
{
  if(m->token != token || !reads)
    panic("claim: missing service reads");
  printf("choice %d %d %d %lu %d %d %lu %lu\n", dev, myproc()->pid, client,
         token, reads, step, proposed, m->args[3]);
}

uint64
__wrap_sys_ipc_reply(void)
{
  struct ipc_msg m;
  if(message(&m) && (m.op == SVC_FS_ALLOC || m.op == SVC_FS_LINK_SLOT)){
    uint64 proposed = m.args[3];
    if(rejecting){
      uint64 addr;
      argaddr(0, &addr);
      m.args[3] = (1UL << 63) | (uint)proposed;
      if(copyout(myproc()->pagetable, addr, (char*)&m, sizeof(m)))
        panic("claim: node slot");
    }
    observe(&m, proposed);
  }
  return __real_sys_ipc_reply();
}

uint64
__wrap_sys_fs_write_request(void)
{
  struct ipc_msg m;
  if(message(&m) && m.op == SVC_FS_CREATE){
    uint64 addr, proposed = m.args[3];
    argaddr(0, &addr);
    step++;
    if(step == 1)
      used = proposed;
    else if(step == 2)
      m.args[3] = (proposed & ~0xffffffffUL) | (uint)used; // occupied ID, valid slot
    else if(step == 3)
      m.args[3] = 0;               // no free object
    // Step 4 keeps the tagged existing identity.
    else if(step == 5)
      m.args[3] |= 1UL << 32;      // truncated identity would look valid
    else if(step == 6)
      m.args[3] = used;            // stale miss on an existing name
    else if(step == 7)
      m.args[3] = proposed ^ 1;    // tagged but wrong identity
    else if(step == 8)
      m.args[3] = 0;               // service could not resolve the name
    else if(step == 9)
      m.args[3] = SVC_FS_REOPEN | (uint)used; // tagged hit on a missing name
    else if(step == 11)
      m.args[3] = (uint)proposed;  // omit the slot
    else if(step == 12)
      m.args[3] = (1UL << 63) | (uint)proposed; // occupied dot entry
    else if(step == 13)
      m.args[3] = (used & ~0xffffffffUL) | (uint)proposed; // another live name
    else if(step == 14)
      m.args[3] = 0xffffffe000000000UL | (uint)proposed; // past the end
    observe(&m, proposed);
    if(copyout(myproc()->pagetable, addr, (char*)&m, sizeof(m)))
      panic("claim: proposal");
    rejecting = step != 1 && step != 4 && step != 10;
    uint64 rc = __real_sys_fs_write_request();
    if(rejecting && (long)rc >= 0)
      panic("claim: invalid proposal accepted");
    rejecting = 0;
    return rc;
  }
  return __real_sys_fs_write_request();
}
