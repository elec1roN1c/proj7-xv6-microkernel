// Based on MIT xv6 rev5 via BUAA HandsoMeOS 41290d3. See src/NOTICE.md.
#define SBRK_ERROR ((char *)-1)

struct stat;
struct ipc_msg;
struct dev_info;

// system calls
int fork(void);
int exit(int) __attribute__((noreturn));
int wait(int*);
int pipe(int*);
int write(int, const void*, int);
int read(int, void*, int);
int close(int);
int kill(int);
int exec(const char*, char**);
int open(const char*, int);
int mknod(const char*, short, short);
int unlink(const char*);
int fstat(int fd, struct stat*);
int link(const char*, const char*);
int mkdir(const char*);
int chdir(const char*);
int dup(int);
int getpid(void);
int mount(const char*, const char*, int);
int umount(const char*);
char* sys_sbrk(int,int);
int pause(int);
int uptime(void);
int ipc_call(int, struct ipc_msg*);
int ipc_recv(struct ipc_msg*);
int ipc_reply(struct ipc_msg*);
int svc_lookup(int);
int ipc_data(struct ipc_msg*, void*, int);
int ipc_xfer(int, struct ipc_msg*, void*, int, int);
int svc_pair(int*);
int svc_bind(int, int);
int svc_waitexit(int);
uint64 svc_key(int);
int svc_restart(int);
int svc_event(void);
int svc_ready(void);
int console_putc(int);
int console_readlog(char*, int);
int console_input(char*, int);
int console_ctrl(int);
int dev_map(int, struct dev_info*);
int dev_kick(int);
int dev_wait(int);
int dev_ack(int, int);
int svc_log(const char*, int);
// Negative on error. FAT32 block zero returns the volume epoch (0 disables reuse).
int fs_read_block(uint, void*, uint);
int fs_write_request(struct ipc_msg*);
#ifdef PROJ7_DUAL_RECEIPTS
struct fs_ticket;
int fs_ticket(int, int, struct fs_ticket*, const void*);
#endif

// ulib.c
int stat(const char*, struct stat*);
char* strcpy(char*, const char*);
void *memmove(void*, const void*, int);
char* strchr(const char*, char c);
int strcmp(const char*, const char*);
char* gets(char*, int max);
uint strlen(const char*);
void* memset(void*, int, uint);
int atoi(const char*);
int memcmp(const void *, const void *, uint);
void *memcpy(void *, const void *, uint);
char* sbrk(int);
char* sbrklazy(int);

// printf.c
void fprintf(int, const char*, ...) __attribute__ ((format (printf, 2, 3)));
void printf(const char*, ...) __attribute__ ((format (printf, 1, 2)));

// umalloc.c
void* malloc(uint);
void free(void*);
