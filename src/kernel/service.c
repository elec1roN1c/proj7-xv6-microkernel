#include "types.h"
#include "param.h"
#include "riscv.h"
#include "memlayout.h"
#include "spinlock.h"
#include "proc.h"
#include "defs.h"
#include "elf.h"
#include "svc.h"
#include "syscall.h"

extern char svcprobe_start[], svcprobe_end[], svcsuper_start[], svcsuper_end[];
extern char svcconsole_start[], svcconsole_end[];
#ifdef USER_BLOCK
extern char svcblock_start[], svcblock_end[];
#endif
extern char svcfs_start[], svcfs_end[];
#ifndef SVC_PROBE_BOOT_REQUIRED
#define SVC_PROBE_BOOT_REQUIRED 0
#endif
#define CALL(name) (1ULL << SYS_##name)

struct service {
  int role;
  char *name, *image, *end;
  int boot_required;
  uint64 calls;
  // The slot and spare stack remain reserved for all generations.
  struct proc *process;
  void *spare_stack;
  enum { STARTING, READY, DEAD, APPROVED } state;
  uint user_ticks;
};

static struct service services[] = {
  { SVC_PROBE, "svcprobe", svcprobe_start, svcprobe_end, SVC_PROBE_BOOT_REQUIRED,
    CALL(ipc_recv) | CALL(ipc_reply) },
  { SVC_SUPERVISOR, "svcsuper", svcsuper_start, svcsuper_end, 0,
    CALL(svc_event) | CALL(svc_restart) | CALL(uptime) | CALL(pause) | CALL(svc_waitexit)
  },
  { SVC_CONSOLE, "svcconsole", svcconsole_start, svcconsole_end, 1,
    CALL(dev_map) | CALL(dev_wait) | CALL(dev_ack) |
    CALL(console_readlog) | CALL(console_input) | CALL(console_ctrl) |
    CALL(svc_ready) | CALL(svc_log)
  },
#ifdef USER_BLOCK
  { SVC_BLOCK, "svcblock", svcblock_start, svcblock_end, 1,
    CALL(ipc_recv) | CALL(ipc_data) | CALL(ipc_reply) |
    CALL(dev_map) | CALL(dev_kick) | CALL(dev_wait) | CALL(dev_ack) |
    CALL(svc_ready) | CALL(svc_log)
  },
#endif
  { SVC_FS, "svcfs", svcfs_start, svcfs_end, 1,
    CALL(ipc_recv) | CALL(ipc_data) | CALL(ipc_reply) |
    CALL(fs_read_block) | CALL(fs_write_request)
  },
};
static struct spinlock service_lock;
static unsigned next_event;

static struct service *
forproc(struct proc *p)
{
  for(int i = 0; i < NELEM(services); i++)
    if(services[i].process == p)
      return &services[i];
  return 0;
}

static struct service *
forrole(int role)
{
  for(int i = 0; i < NELEM(services); i++)
    if(services[i].role == role)
      return &services[i];
  return 0;
}

int
svc_allows(struct proc *p, int num)
{
  struct service *s = forproc(p);
  if(!s)
    return 1;
  if(num != SYS_exit && num != SYS_svc_ready &&
     (num <= 0 || num >= 64 || !(s->calls & (1ULL << num))))
    return 0;
  s->user_ticks = 0;
  return 1;
}

// Only this generation's running process updates the counter. A timer
// interrupt in user mode charges one sample. Time blocked in the kernel
// (including console input, disk I/O or a nested IPC) never counts.
void
svc_user_tick(struct proc *p)
{
  struct service *s = forproc(p);
  if(s && ++s->user_ticks >= 8)
    setkilled(p);
}

static void *
directmap(uint64 pa)
{
#ifdef ARCH_LOONGARCH
  pa |= DMWIN_MASK;
#endif
  return (void*)pa;
}

static void
resetimage(struct service *s, int boot)
{
  // The ELF is trusted, linked at build time. Never consult a file or disk.
  struct elfhdr *elf = (struct elfhdr*)s->image;
  uint64 length = s->end - s->image;
  if(length < sizeof(*elf) || elf->magic != ELF_MAGIC ||
     elf->phentsize != sizeof(struct proghdr) || elf->phoff > length ||
     elf->phnum > (length - elf->phoff) / sizeof(struct proghdr))
    panic("service ELF");
  struct proghdr *headers = (struct proghdr*)(s->image + elf->phoff);
  struct proc *p = s->process;
  for(int i = 0; i < elf->phnum; i++){
    struct proghdr *h = &headers[i];
    if(h->type != ELF_PROG_LOAD || !h->memsz)
      continue;
    int writable = h->flags & ELF_PROG_FLAG_WRITE;
    if(!boot && !writable)
      continue;
    if(h->vaddr % PGSIZE || h->off > length || h->filesz > length - h->off ||
       h->filesz > h->memsz || h->vaddr >= TRAPFRAME ||
       h->memsz > TRAPFRAME - h->vaddr || (writable && (h->flags & ELF_PROG_FLAG_EXEC)))
      panic("service segment");
    if(boot){
      if(h->vaddr < p->sz)
        panic("overlapping service segments");
      p->sz = uvmalloc(p->pagetable, p->sz, h->vaddr + h->memsz,
                       writable ? PTE_W : PTE_X);
      if(!p->sz)
        panic("service pages");
    }
    for(uint64 off = 0; off < h->memsz; off += PGSIZE){
      uint64 va = h->vaddr + off;
      void *dst = directmap(walkaddr(p->pagetable, va));
      memset(dst, 0, PGSIZE);
      if(off < h->filesz){
        uint64 n = h->filesz - off;
        memmove(dst, s->image + h->off + off, n < PGSIZE ? n : PGSIZE);
      }
#ifdef ARCH_LOONGARCH
      if(writable)
        *walk(p->pagetable, va, 0) |= PTE_NX;
#endif
    }
  }

  if(boot){
    // Guard page, a user stack, and a spare for restart under memory pressure.
    uint64 base = PGROUNDUP(p->sz);
    p->sz = uvmalloc(p->pagetable, base, base + 2*PGSIZE, PTE_W);
    if(!p->sz || !(s->spare_stack = kalloc()))
      panic("service stack");
    uvmclear(p->pagetable, base);
#ifdef ARCH_LOONGARCH
    *walk(p->pagetable, base + PGSIZE, 0) |= PTE_NX;
#endif
  } else {
    pte_t *stack = walk(p->pagetable, p->sz - PGSIZE, 0);
    void *retired = directmap(PTE2PA(*stack));
    memset(s->spare_stack, 0, PGSIZE);
    *stack = PA2PTE(s->spare_stack) | PTE_FLAGS(*stack);
    s->spare_stack = retired;
  }
  s->user_ticks = 0;
  memset(p->trapframe, 0, sizeof(*p->trapframe));
#ifdef ARCH_LOONGARCH
  p->trapframe->era = elf->entry;
#else
  p->trapframe->epc = elf->entry;
#endif
  p->trapframe->sp = p->sz;
}

void
svc_boot(void)
{
  initlock(&service_lock, "services");
  for(int i = 0; i < NELEM(services); i++){
    struct service *s = &services[i];
    if(!(s->process = allocproc()))
      panic("service slot");
    resetimage(s, 1);
    safestrcpy(s->process->name, s->name, sizeof(s->process->name));
    ipcopen(s->process);
    s->process->state = RUNNABLE;
    release(&s->process->lock);
  }
}

static int
ready_pid(struct service *s)
{
  int pid = -1;
  if(s->state == READY){
    acquire(&s->process->lock);
    if(!s->process->killed)
      pid = s->process->pid;
    release(&s->process->lock);
  }
  return pid;
}

int
svc_role(struct proc *p)
{
  struct service *s = forproc(p);
  return s ? s->role : -1;
}

int
svc_lookup(int role)
{
  struct service *s = forrole(role);
  if(!s)
    return -1;
  acquire(&service_lock);
  int pid = ready_pid(s);
  release(&service_lock);
  return pid;
}

int
svc_wait_ready(int role)
{
  struct service *s = forrole(role);
  if(!s)
    return -1;
  acquire(&service_lock);
  int pid;
  while((pid = ready_pid(s)) < 0){
    if(sleepkillable(services, &service_lock) < 0)
      break;
  }
  release(&service_lock);
  return pid;
}

// Kernel-originated I/O may run during exit cleanup.  It waits for the
// replacement generation without honoring the caller's killed flag.
int
svc_wait_ready_kernel(int role)
{
  struct service *s = forrole(role);
  if(!s)
    return -1;
  acquire(&service_lock);
  int pid;
  while((pid = ready_pid(s)) < 0)
    sleep(services, &service_lock);
  release(&service_lock);
  return pid;
}

uint64
sys_svc_ready(void)
{
  struct service *s = forproc(myproc());
  if(!s)
    return -1;
  acquire(&service_lock);
  if(s->state == STARTING){
    s->state = READY;
    wakeup(services);
  }
  release(&service_lock);
  return 0;
}

void
svc_wait_boot(void)
{
  acquire(&service_lock);
  for(;;){
    int pending = 0;
    for(int i = 0; i < NELEM(services); i++)
      if(services[i].boot_required && services[i].state != READY)
        pending = 1;
    if(!pending)
      break;
    sleep(services, &service_lock);
  }
  release(&service_lock);
  for(int i = 0; i < NELEM(services); i++)
    if(services[i].boot_required)
      printf("init: required %s ready\n", services[i].name);
}

uint64
sys_svc_event(void)
{
  struct proc *p = myproc();
  if(p != forrole(SVC_SUPERVISOR)->process)
    return -1;
  acquire(&service_lock);
  for(;;){
    for(int i = 0; i < NELEM(services); i++){
      unsigned pos = next_event++ % NELEM(services);
      if(services[pos].state == DEAD){
        int role = services[pos].role;
        release(&service_lock);
        return role;
      }
    }
    if(sleepkillable(services, &service_lock) < 0){
      release(&service_lock);
      return -1;
    }
  }
}

// Debug output for embedded services, which have no descriptors or
// user library.  The copy is bounded and the kernel console path keeps
// the same serialization as printf().
uint64
sys_svc_log(void)
{
  char buf[128];
  uint64 addr;
  int n;
  argaddr(0, &addr);
  argint(1, &n);
  if(svc_role(myproc()) < 0 || n <= 0 || n > (int)sizeof(buf) - 1)
    return -1;
  if(copyin(myproc()->pagetable, buf, addr, n) < 0)
    return -1;
  buf[n] = 0;
  printf("svc: %s", buf);
  return 0;
}

uint64
sys_svc_restart(void)
{
  int role;
  argint(0, &role);
  struct service *s = forrole(role);
  if(myproc() != forrole(SVC_SUPERVISOR)->process || !s || role == SVC_SUPERVISOR)
    return -1;
  acquire(&service_lock);
  int rc = -1;
  if(s->state == DEAD){
    s->state = APPROVED;
    wakeup(s);
    rc = 0;
  }
  release(&service_lock);
  return rc;
}

void
svc_exit(struct proc *p)
{
  struct service *s = forproc(p);
  if(!s)
    return;
  // Stop lookup before retiring the endpoint. Keep the slot parked until
  // user policy approves a worker restart; only the supervisor self-recovers.
  setkilled(p);
  ipcclose(p);
  dev_release(p);
  acquire(&service_lock);
  if(s->role != SVC_SUPERVISOR){
    s->state = DEAD;
    wakeup(services);
    while(s->state == DEAD)
      sleep(s, &service_lock);
  }
  s->state = STARTING;
  release(&service_lock);
  acquire(&p->lock);
  resetimage(s, 0);
  p->pid = allocpid();
  p->killed = 0;
  ipcopen(p);
  forkret();
  panic("service return");
}
