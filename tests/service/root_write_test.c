// Host-side tests of the production root write state machine.
// Device storage and IPC delivery are replaced with synchronous fixtures.
#include "../../src/kernel/fswrite.c"

extern int puts(const char *);
extern void exit(int);

static struct buf disk;
static struct proc writer = { .pid = 10 };
static struct proc service = { .pid = 20 };
static struct proc *running = &writer;
static struct ipc_msg *delivered;
static const char *payload;
static int stop_writer, lose_ack;
static uint64 last_ack;
static int writes, ack_writes, exclusive, change_slot;

static void
check(int ok, const char *message)
{
  if(!ok){
    puts(message);
    exit(1);
  }
}

struct proc *myproc(void) { return running; }
int killed(struct proc *p) { return p->killed; }
int svc_lookup(int svc) { return service.pid; }
int svc_wait_ready(int svc) { return service.pid; }
void acquire(struct spinlock *lk) {}
void release(struct spinlock *lk) {}
void wakeup(void *chan) {}
void sleep(void *chan, struct spinlock *lk) { check(0, "unexpected wait"); }
void ilock(struct inode *ip) {}
void iunlock(struct inode *ip) {}
void begin_op_exclusive(void)
{
  check(!exclusive, "nested exclusive operation");
  exclusive = 1;
  if(change_slot)
    disk.data[RECEIPT_OFFSET] ^= 1;
}
void end_op(void) { exclusive = 0; }
void bwrite(struct buf *bp)
{
  check(exclusive && bp == &disk, "ACK outside exclusive operation");
  ack_writes++;
}
void log_write(struct buf *bp) {}
struct buf *bread(uint dev, uint block) { return &disk; }
void brelse(struct buf *bp) {}
struct file *filedup(struct file *f) { f->ref++; return f; }
void fileclose(struct file *f) { f->ref--; }

struct inode*
fs_create_file(struct inode *dp, char *name)
{
  check(0, "unexpected create during receipt recovery");
  return 0;
}

int
block_write_bytes(uint dev, uint off, uchar *src, uint n)
{
  check(0, "root writes must never use the mounted volume write path");
  return -1;
}

int
vfs_writei(struct inode *ip, int user, uint64 src, uint off, uint size)
{
  writes++;
  return size;
}

int
copyin(pagetable_t table, char *dst, uint64 src, uint64 size)
{
  memmove(dst, (char *)src, size);
  return 0;
}

void argaddr(int index, uint64 *addr) { *addr = (uint64)delivered; }

int
kipc_accept_request(struct ipc_msg *msg, void *data, int size)
{
  if(size)
    memmove(data, payload, size);
  return 0;
}

int
kipc_guarded(int pid, struct ipc_msg *msg, void *data, int size, int direction, int *closed)
{
  msg->sender = writer.pid;
  msg->token = IPC_TOKEN_KERNEL;
  if(msg->op == SVC_FILE_ACK){
    last_ack = msg->args[0];
    if(lose_ack){
      msg->op = IPC_OP_ERROR;
      return 0;
    }
  }
  delivered = msg;
  payload = data;
  running = &service;
  int result = sys_fs_write_request();
  running = &writer;
  if(msg->op == SVC_FILE_WRITE && stop_writer)
    writer.killed = 1;
  if(result == SVC_RESULT_UNKNOWN)
    msg->op = IPC_OP_ERROR;
  else
    msg->args[3] = (long)result;
  return 0;
}

static void
test_receipt_classification(void)
{
  struct inode inode = { .inum = 42 };
  struct file file = { .ip = &inode };
  struct root_write request = { .file = &file, .id = 0x200000003UL, .offset = 4, .count = 4 };
  struct receipt record = {0};

  write_receipt(&record);
  check(resolve_write(&request, SVC_FILE_STATUS, 0) == SVC_NOT_COMMITTED,
        "an empty slot should prove no commit");
  record.count = 4;
  write_receipt(&record);
  check(resolve_write(&request, SVC_FILE_STATUS, 0) == SVC_RESULT_UNKNOWN,
        "a nonempty slot without valid magic should remain unknown");

  record = (struct receipt){ RECEIPT_MAGIC, RECEIPT_ACKED, 0x300000002UL, 43, 0, 2, 2 };
  write_receipt(&record);
  check(resolve_write(&request, SVC_FILE_STATUS, 0) == SVC_NOT_COMMITTED,
        "an unrelated acknowledged record may precede this request");
  record.state = RECEIPT_COMMITTED;
  write_receipt(&record);
  check(resolve_write(&request, SVC_FILE_STATUS, 0) == SVC_RESULT_UNKNOWN,
        "a different unacknowledged request may still need recovery");
  record.state = 9;
  write_receipt(&record);
  check(resolve_write(&request, SVC_FILE_STATUS, 0) == SVC_RESULT_UNKNOWN,
        "an invalid old record should remain unknown");

  record = (struct receipt){ RECEIPT_MAGIC, RECEIPT_COMMITTED, request.id, 42, 4, 4, 4 };
  write_receipt(&record);
  check(resolve_write(&request, SVC_FILE_STATUS, 0) == 4, "matching commit");
  check(resolve_write(&request, SVC_FILE_ACK, 3) == SVC_RESULT_UNKNOWN && !ack_writes,
        "wrong result must not acknowledge");
  change_slot = 1;
  check(resolve_write(&request, SVC_FILE_ACK, 4) == SVC_RESULT_UNKNOWN && !ack_writes &&
        !exclusive && read_receipt().magic != RECEIPT_MAGIC, "changed receipt must not be overwritten");
  change_slot = 0;
  write_receipt(&record);
  disk.data[BSIZE-1] = 0xab;
  uchar expected[BSIZE];
  memmove(expected, disk.data, BSIZE);
  expected[RECEIPT_OFFSET + 4] = RECEIPT_ACKED;
  check(resolve_write(&request, SVC_FILE_ACK, 4) == 4 && read_receipt().state == RECEIPT_ACKED,
        "acknowledgment is persisted");
  check(resolve_write(&request, SVC_FILE_ACK, 4) == 4, "acknowledgment can be retried");
  check(ack_writes == 1 && !exclusive && !memcmp(disk.data, expected, BSIZE),
        "ACK must change only its state byte, once");
  record.offset++;
  write_receipt(&record);
  check(resolve_write(&request, SVC_FILE_STATUS, 0) == SVC_RESULT_UNKNOWN,
        "a matching ID with different metadata should remain unknown");
}

static void
test_cross_caller_recovery(void)
{
  struct inode inode = { .dev = ROOTDEV, .inum = 42, .fstype = FS_XV6, .type = T_FILE, .size = 8 };
  struct inode other_inode = { .dev = ROOTDEV, .inum = 43, .fstype = FS_XV6, .type = T_FILE, .size = 4 };
  struct file shared = { .ip = &inode, .off = 4, .ref = 2 };
  struct file other = { .ip = &other_inode, .off = 0, .ref = 1 };
  struct receipt empty = {0};
  write_receipt(&empty);

  stop_writer = 1;
  check(fs_write_request(&shared, (uint64)"tail", 4) == SVC_RESULT_UNKNOWN,
        "the original writer lost its ACK");
  struct receipt original = read_receipt();
  check(original.state == RECEIPT_COMMITTED && shared.off == 8, "settle the committed offset once");

  fileclose(&shared); // The original writer exits. Its alias remains open.
  writer = (struct proc){ .pid = 11 };
  stop_writer = 0;
  lose_ack = 1;
  check(fs_write_request(&other, (uint64)"?", 1) == SVC_RESULT_UNKNOWN,
        "another file cannot use the slot while the prior ACK remains unresolved");
  check(last_ack == original.id && read_receipt().id == original.id && writes == 1,
        "the replacement caller must retry the original ACK without another write");

  writer.pid = 12;
  lose_ack = 0;
  check(fs_write_request(&shared, (uint64)"!", 1) == 1, "the alias can resume");
  struct receipt alias = read_receipt();
  check(alias.id == original.id + 1 && alias.offset == 8 && shared.off == 9 &&
        shared.ref == 1 && writes == 2,
        "the alias uses the original description and only advances its offset once");
  check(fs_write_request(&other, (uint64)"?", 1) == 1 && read_receipt().inum == 43 && writes == 3,
        "after acknowledgment a different file can use the receipt slot");
}

int
main(int argc, char **argv)
{
  if(argc == 1 || argv[1][0] == 'r')
    test_receipt_classification();
  if(argc == 1 || argv[1][0] == 'c')
    test_cross_caller_recovery();
  puts("root write tests passed");
  return 0;
}
