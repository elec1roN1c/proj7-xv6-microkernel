// Based on MIT xv6 rev5 via BUAA HandsoMeOS 41290d3. See src/NOTICE.md.
struct buf;
struct context;
struct file;
struct inode;
struct mount;
struct pipe;
struct proc;
struct spinlock;
struct sleeplock;
struct stat;
struct superblock;
struct svcproxy;

// bio.c
void            binit(void);
struct buf*     bread(uint, uint);
void            brelse(struct buf*);
void            bwrite(struct buf*);
void            bpin(struct buf*);
void            bunpin(struct buf*);

// fsredo.c
struct receipt;
int             fs_redo_write(struct inode*, uint64, struct receipt*, char*);
void            fs_redo_clear(struct buf*);
void            fs_redo_drain(void);
void            fs_redo_recover(struct superblock*, int);

// fswrite.c
void            fs_write_init(void);
void            fs_write_seed(void);
#ifdef PROJ7_DUAL_RECEIPTS
int             fs_recover_receipt(struct file*, uint64, uint, uint, int, int);
#endif
int             fs_write_eligible(struct inode*, uint, uint);
int             fs_write_request(struct file*, uint64, int);
extern struct sleeplock fs_creation;
struct inode*   fs_create_file(struct inode*, char*, uint64, uint64, uint64);
struct inode*   fs_create_request(struct inode*, char*, uint64);
int             fs_write_span(struct file*, uint64, uint);
int             fs_first_write(struct file*, uint64, uint);

// block.c
int             block_read_bytes(uint, uint, uchar*, uint);
int             block_write_bytes(uint, uint, uchar*, uint);

// hal.c
void            hal_disk_init(void);
void            hal_disk_rw(struct buf*, int);
void            hal_intr_init(void);
void            hal_intr_inithart(void);
int             hal_irq_claim(void);
void            hal_irq_complete(int);
void            hal_irq_mask(int, int);

// blkproxy.c
int             block_rpc(struct buf*, int);
void            block_write_ack(struct buf*);
void            block_write_redo(uint, uint, uchar*, int);

// dev.c
void            dev_init(void);
void            dev_release(struct proc*);
int             dev_ever_owned(int);
void            dev_irq_post(int);
void            dev_klog_post(void);
void            dev_watchdog(void);

// LoongArch platform helpers.
void            apicinit(void);
void            apic_complete(uint64);
void            apic_mask(uint64);
void            apic_unmask(uint64);
uint64          extioi_claim(void);
void            extioi_complete(uint64);
void            extioiinit(void);
void            virtio_pci_init(void);
uint8           virtio_pci_get_status(void);
void            virtio_pci_set_status(uint8);
void            virtio_pci_window(uint64*, uint64*, uint32*);
uint64          virtio_pci_common_pa(void);
uint32          virtio_pci_notify_mult(void);
void            virtio_pci_notify(uint16);
void            virtio_pci_intr_ack(void);

// console.c
void            consoleinit(void);
void            consoleintr(int);
void            consputc(int);

// exec.c
int             kexec(char*, char**);

// file.c
void            root_io_enter(int);
void            root_io_leave(int);
struct file*    filealloc(void);
void            fileclose(struct file*);
struct file*    filedup(struct file*);
void            fileinit(void);
int             fileread(struct file*, uint64, int n);
int             read_service_file(struct inode*, int, uint64, uint, uint);
int             filestat(struct file*, uint64 addr);
int             filewrite(struct file*, uint64, int n);
int             proxyalloc(struct file**, struct file**);
int             proxybind(struct svcproxy*, int);
uint64          proxykey(struct svcproxy*);
void            proxyclose(struct svcproxy*, int);
int             proxyio(struct svcproxy*, uint64, int, int);

// fs.c
void            fsinit(int);
int             dirlink(struct inode*, char*, uint, uint);
int             xv6_claim_slot(struct inode*, uint, uint64, int);
int             fs_link_slot(struct inode*, char*, uint64*);
uint64          fs_alloc_slot(struct inode*, char*, short, uint64*);
uint64          fs_name_check(struct inode*, char*);
struct inode*   fs_bind_child(struct inode*, uint64);
struct inode*   xv6_unlink_target(struct inode*, char*, uint*);
struct inode*   ialloc(struct inode*, short, uint, uint, uint64);
struct inode*   iget(uint, uint);
struct inode*   idup(struct inode*);
void            iinit();
void            ilock(struct inode*);
void            iput(struct inode*);
void            iunlock(struct inode*);
void            iunlockput(struct inode*);
void            iupdate(struct inode*);
int             namecmp(const char*, const char*);
struct inode*   namei(char*);
struct inode*   fs_path_child(struct inode*, char*);
struct inode*   nameiparent(char*, char*);
int             readi(struct inode*, int, uint64, uint, uint);
void            stati(struct inode*, struct stat*);
int             xv6_check_span(struct inode*, uint, uint64, uint);
int             xv6_commit_span(struct inode*, uint, uint64, char*, uint);
int             writei(struct inode*, int, uint64, uint, uint);
void            itrunc(struct inode*);
void            ireclaim(int);
int             vfs_mount_busy(struct mount*);

// vfs.c
void            vfsinit(void);
void            vfs_init_inode(struct inode*);
int             vfs_mount(char*, char*, int);
int             vfs_umount(char*);
struct mount*   vfs_mountpoint(struct inode*);
struct inode*   vfs_mounted_root(struct inode*);
struct inode*   vfs_mount_parent(struct inode*);
struct inode*   vfs_create(struct inode*, char*, short, uint, uint, uint64);
int             vfs_unlink(struct inode*, char*);
int             vfs_link(struct inode*, struct inode*, char*);
void            vfs_itrunc(struct inode*);

// ext2.c
void            fs_dir_changed(uint);
uint            fs_volume_epoch(uint);
int             fs_dir_empty(struct inode*);
uint64          fs_directory_query(int, uint, uint, uint, char*);
struct inode*   fat32_bind_child(struct inode*, uint64);
struct inode*   ext2_bind_child(struct inode*, uint64);
int             ext2_commit_span(struct inode*, uint, uint64, char*, uint);
int             fat32_commit_span(struct inode*, uint, uint, char*, uint);
struct fs_ops*  ext2_get_fs_ops(void);

// fat32.c
struct fs_ops*  fat32_get_fs_ops(void);

// ipc.c
struct ipc_msg;
void            ipcinit(void);
void            ipcopen(struct proc*);
void            ipcclose(struct proc*);
int             kipc_call(int, struct ipc_msg*);
int             kipc_call_buf(int, struct ipc_msg*, void*, int, int);
int             kipc_accept_request(struct ipc_msg*, void*, int, int);
int             kipc_guarded(int, struct ipc_msg*, void*, int, int, int*);
int             ipc_alive(int);
void            ipc_cancel_call(int, int);
// service.c
void            svc_boot(void);
void            svc_wait_boot(void);
void            svc_exit(struct proc *);
int             svc_allows(struct proc *, int);
void            svc_user_tick(struct proc *);
int             svc_lookup(int);
int             svc_wait_ready(int);
int             svc_wait_ready_kernel(int);
int             svc_role(struct proc *);

// kalloc.c
void*           kalloc(void);
void            kfree(void *);
void            kinit(void);

// log.c
void            initlog(int, struct superblock*);
void            log_write(struct buf*);
void            begin_op(void);
void            begin_op_exclusive(void);
void            end_op(void);

// pipe.c
int             pipealloc(struct file**, struct file**);
void            pipeclose(struct pipe*, int);
int             piperead(struct pipe*, uint64, int);
int             pipewrite(struct pipe*, uint64, int);

// printf.c
int             printf(char*, ...) __attribute__ ((format (printf, 1, 2)));
void            panic(char*) __attribute__((noreturn));
void            printfinit(void);

// proc.c
struct proc*    allocproc(void);
int             allocpid(void);
void            forkret(void);
int             cpuid(void);
void            kexit(int);
int             kfork(void);
int             growproc(int);
void            proc_mapstacks(pagetable_t);
pagetable_t     proc_pagetable(struct proc *);
void            proc_freepagetable(pagetable_t, uint64);
int             kkill(int);
int             killed(struct proc*);
void            setkilled(struct proc*);
struct cpu*     mycpu(void);
struct proc*    myproc();
void            procinit(void);
void            scheduler(void) __attribute__((noreturn));
void            sched(void);
void            sleep(void*, struct spinlock*);
int             sleepkillable(void*, struct spinlock*);
void            userinit(void);
int             kwait(uint64);
void            wakeup(void*);
void            yield(void);
int             either_copyout(int user_dst, uint64 dst, void *src, uint64 len);
int             either_copyin(void *dst, int user_src, uint64 src, uint64 len);
void            procdump(void);

// swtch.S
void            swtch(struct context*, struct context*);

// spinlock.c
void            acquire(struct spinlock*);
int             holding(struct spinlock*);
void            initlock(struct spinlock*, char*);
void            release(struct spinlock*);
void            push_off(void);
void            pop_off(void);

// sleeplock.c
void            acquiresleep(struct sleeplock*);
void            releasesleep(struct sleeplock*);
int             holdingsleep(struct sleeplock*);
void            initsleeplock(struct sleeplock*, char*);

// string.c
int             memcmp(const void*, const void*, uint);
void*           memmove(void*, const void*, uint);
void*           memset(void*, int, uint);
char*           safestrcpy(char*, const char*, int);
int             strlen(const char*);
int             strncmp(const char*, const char*, uint);
char*           strncpy(char*, const char*, int);

// syscall.c
void            argint(int, int*);
int             argstr(int, char*, int);
void            argaddr(int, uint64 *);
int             fetchstr(uint64, char*, int);
int             fetchaddr(uint64, uint64*);
void            syscall();

// trap.c
extern uint     ticks;
void            trapinit(void);
void            trapinithart(void);
extern struct spinlock tickslock;
void            prepare_return(void);

// uart.c
void            uartinit(void);
void            uartintr(void);
void            uartputc_sync(int);
int             uartgetc(void);

// vm.c
void            kvminit(void);
void            kvminithart(void);
void            kvmmap(pagetable_t, uint64, uint64, uint64, int);
int             mappages(pagetable_t, uint64, uint64, uint64, uint64);
pagetable_t     uvmcreate(void);
uint64          uvmalloc(pagetable_t, uint64, uint64, int);
uint64          uvmdealloc(pagetable_t, uint64, uint64);
int             uvmcopy(pagetable_t, pagetable_t, uint64);
void            uvmfree(pagetable_t, uint64);
void            uvmunmap(pagetable_t, uint64, uint64, int);
void            uvmclear(pagetable_t, uint64);
pte_t *         walk(pagetable_t, uint64, int);
uint64          walkaddr(pagetable_t, uint64);
int             copyout(pagetable_t, uint64, char *, uint64);
int             copyin(pagetable_t, char *, uint64, uint64);
int             copyinstr(pagetable_t, char *, uint64, uint64);
int             ismapped(pagetable_t, uint64);
uint64          vmfault(pagetable_t, uint64, int);

// plic.c
void            plicinit(void);
void            plicinithart(void);
int             plic_claim(void);
void            plic_complete(int);
void            plic_mask(int);
void            plic_unmask(int);

// virtio_disk.c
void            virtio_disk_init(void);
void            virtio_disk_rw(struct buf *, int);
void            virtio_disk_intr(void);
int             virtio_disk_pending(void);
void            virtio_disk_watchdog(void);

// number of elements in fixed-size array
#define NELEM(x) (sizeof(x)/sizeof((x)[0]))
