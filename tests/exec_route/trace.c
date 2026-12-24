// Test image only. The shell runs one foreground fixture at a time.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/riscv.h"
#include "kernel/spinlock.h"
#include "kernel/proc.h"
#include "kernel/defs.h"
#include "kernel/sleeplock.h"
#include "kernel/fs.h"
#include "kernel/file.h"
#include "kernel/ipc.h"
#include "kernel/svc.h"

extern int __real_kexec(char *, char **);
extern uint64 __real_sys_ipc_recv(void);
extern int __real_kipc_guarded(int, struct ipc_msg *, void *, int, int, int *);

static int app, inject;

int
__wrap_kexec(char *path, char **argv)
{
  if(strncmp(path, "/init", MAXPATH) && strncmp(path, "/go", MAXPATH) &&
     strncmp(path, "/mnt/go", MAXPATH) && strncmp(path, "/fat/go", MAXPATH))
    return __real_kexec(path, argv);
  app = myproc()->pid;
  inject = argv[1] && !strncmp(argv[1], "RETRY", MAXPATH);
  printf("elf begin %d %s\n", app, path);
  int rc = __real_kexec(path, argv);
  printf("elf end %d %d\n", app, rc);
  app = 0;
  return rc;
}

uint64
__wrap_sys_ipc_recv(void)
{
  uint64 addr;
  argaddr(0, &addr);
  uint64 rc = __real_sys_ipc_recv();
  struct proc *p = myproc();
  if(rc == 0 && app && svc_role(p) == SVC_FS){
    struct ipc_msg m;
    if(copyin(p->pagetable, (char *)&m, addr, sizeof(m)) < 0)
      panic("exec trace copy");
    if(m.sender == app){
      printf("elf token %lu\n", m.token);
      printf("elf fs %d %d %d %lu %lu %lu %lu\n",
             p->pid, m.sender, m.op, m.args[0], m.args[1], m.args[2], m.args[3]);
      // Header reads are 64 and 56 bytes. Interrupt a segment before reply.
      if(inject && (m.op == SVC_FS_READ_INODE || m.op == SVC_FS_READ_EXT2_LOGICAL ||
                    m.op == SVC_FS_READ_FAT32_LOGICAL) && m.args[2] >= 512){
        inject = 0;
        printf("elf kill %d\n", p->pid);
        kkill(p->pid);
      }
    }
  }
  return rc;
}

int
__wrap_kipc_guarded(int pid, struct ipc_msg *m, void *buf, int n, int dir, int *closed)
{
  struct proc *p = myproc();
  uint64 dev = m->args[0], block = m->args[1];
  int watch = app && m->op == SVC_BLOCK_READ && n == 1024 &&
              svc_role(p) == SVC_FS && pid == svc_lookup(SVC_BLOCK);
  int rc = __real_kipc_guarded(pid, m, buf, n, dir, closed);
  if(watch && rc == 0 && m->sender == pid && m->op == SVC_BLOCK_READ && m->args[0] == 0)
    printf("elf blk %d %d %lu %lu\n", p->pid, pid, dev, block);
  return rc;
}

int __real_ext2_file_read_block(struct inode *ip, uint off, uint *block);

int
__wrap_ext2_file_read_block(struct inode *ip, uint off, uint *block)
{
  int rc = __real_ext2_file_read_block(ip, off, block);
  if(rc == 0)
    printf("route map %d %u %u %u\n", myproc()->pid, ip->inum, off, *block);
  return rc;
}
