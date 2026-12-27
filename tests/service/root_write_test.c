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
static int writes, ack_writes, exclusive, change_slot, collisions;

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
fs_create_file(struct inode *dp, char *name, uint64 target, uint64 blocks, uint64 match)
{
  check(0, "unexpected create during receipt recovery");
  return 0;
}

int
ext2_commit_span(struct inode *ip, uint off, uint64 target, char *bytes, uint count)
{
  check(0, "unexpected ext2 allocation during root recovery");
  return -1;
}

int
fat32_commit_span(struct inode *ip, uint off, uint target, char *bytes, uint count)
{
  check(0, "unexpected FAT32 allocation during root recovery");
  return -1;
}

int
block_write_bytes(uint dev, uint off, uchar *src, uint n)
{
  check(0, "root writes must never use the mounted volume write path");
  return -1;
}

int
xv6_commit_span(struct inode *ip, uint off, uint64 target, char *src, uint size)
{
  if(collisions){
    collisions--;
    return FS_RESELECT;
  }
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
kipc_accept_request(struct ipc_msg *msg, void *data, int size, int inspected)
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
    if(lose_ack == 2){
      msg->sender = service.pid; // reply without applying ACK
      return 0;
    }
    if(lose_ack){
      msg->op = IPC_OP_ERROR;
      return 0;
    }
  }
  delivered = msg;
  payload = data;
  running = &service;
  int result;
  if(msg->op == SVC_FILE_STATUS){
    struct receipts table;
    read_receipts(&table);
    check(direction == IPC_TO_SERVER && size == sizeof(struct receipt_query), "query context");
    check(sys_fs_write_request() == SVC_RESULT_UNKNOWN, "STATUS must not enter the mutation path");
    result = receipt_result(&table, data, msg->args[0], msg->args[1], msg->args[2]);
  } else
    result = sys_fs_write_request();
  running = &writer;
  msg->sender = service.pid;
  if(msg->op == SVC_FILE_WRITE && stop_writer)
    writer.killed = 1;
  if(result == SVC_RESULT_UNKNOWN)
    msg->op = IPC_OP_ERROR;
  else
    msg->args[3] = (long)result;
  return 0;
}

static struct receipt
read_receipt(void)
{
  struct receipts table;
  read_receipts(&table);
  return table.slot[0];
}

static int
status(struct root_write *request)
{
  struct receipt_query q = query_for(request);
  struct receipts table;
  read_receipts(&table);
  return receipt_result(&table, &q, request->id, request->offset, request->count);
}

static void
test_receipt_classification(void)
{
  struct inode inode = { .inum = 42 };
  struct file file = { .ip = &inode };
  struct root_write request = { .file = &file, .id = 0x200000003UL, .offset = 4, .count = 4 };
  struct receipt record = {0};

  write_receipt(0, &record);
  check(status(&request) == SVC_NOT_COMMITTED,
        "an empty slot should prove no commit");
  record.count = 4;
  write_receipt(0, &record);
  check(status(&request) == SVC_RESULT_UNKNOWN,
        "a nonempty slot without valid magic should remain unknown");

  record = (struct receipt){ RECEIPT_MAGIC, RECEIPT_ACKED, 0x300000002UL, 43, 0, 2, 2 };
  write_receipt(0, &record);
  check(status(&request) == SVC_NOT_COMMITTED,
        "an unrelated acknowledged record may precede this request");
  record.state = RECEIPT_COMMITTED;
  write_receipt(0, &record);
  check(status(&request) == SVC_RESULT_UNKNOWN,
        "a different unacknowledged request may still need recovery");
  record.state = 9;
  write_receipt(0, &record);
  check(status(&request) == SVC_RESULT_UNKNOWN,
        "an invalid old record should remain unknown");

  record = (struct receipt){ RECEIPT_MAGIC, RECEIPT_COMMITTED, request.id, 42, 4, 4, 4 };
  write_receipt(0, &record);
  check(status(&request) == 4, "matching commit");
  check(ack_write(&request, 3) == SVC_RESULT_UNKNOWN && !ack_writes,
        "wrong result must not acknowledge");
  change_slot = 1;
  check(ack_write(&request, 4) == SVC_RESULT_UNKNOWN && !ack_writes &&
        !exclusive && read_receipt().magic != RECEIPT_MAGIC, "changed receipt must not be overwritten");
  change_slot = 0;
  write_receipt(0, &record);
  disk.data[BSIZE-1] = 0xab;
  uchar expected[BSIZE];
  memmove(expected, disk.data, BSIZE);
  expected[RECEIPT_OFFSET + 4] = RECEIPT_ACKED;
  check(ack_write(&request, 4) == 4 && read_receipt().state == RECEIPT_ACKED,
        "acknowledgment is persisted");
  check(ack_write(&request, 4) == 4, "acknowledgment can be retried");
  check(ack_writes == 1 && !exclusive && !memcmp(disk.data, expected, BSIZE),
        "ACK must change only its state byte, once");
  record.offset++;
  write_receipt(0, &record);
  check(status(&request) == SVC_RESULT_UNKNOWN,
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
  write_receipt(0, &empty);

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

  lose_ack = 2;
  check(fs_write_request(&other, (uint64)"?", 1) == SVC_RESULT_UNKNOWN &&
        read_receipt().state == RECEIPT_COMMITTED && writes == 1, "unapplied ACK freed the slot");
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

#ifdef PROJ7_DUAL_RECEIPTS
static int gated;
void root_io_enter(int write) { check(write && !gated++, "recovery gate"); }
void root_io_leave(int write) { check(write && gated-- == 1, "unbalanced gate"); }

static void
test_dual(void)
{
  struct inode ip = { .dev = ROOTDEV, .inum = 42, .fstype = FS_XV6, .type = T_FILE, .size = 16 };
  struct file f[3];
  for(int i = 0; i < 3; i++)
    f[i] = (struct file){.type = FD_INODE, .ip = &ip, .ref = 1};
  struct receipt pair[2] = {
    {RECEIPT_MAGIC, RECEIPT_COMMITTED, 0x200000001UL, 42, 0, 4, 4},
    {RECEIPT_MAGIC, RECEIPT_COMMITTED, 0x700000001UL, 42, 4, 3, 3},
  };
  memmove(disk.data + RECEIPT_OFFSET, pair, sizeof(pair));
  fs_write_seed();
  check(last_key == 7, "seed must include the second slot");
  check(fs_write_request(&f[2], (uint64)"new", 3) < 0 && !writes && !ack_writes &&
        !memcmp(disk.data + RECEIPT_OFFSET, pair, sizeof(pair)), "full table changed");
  struct root_write a = {.file=&f[0], .id=pair[0].id, .count=4};
  struct root_write b = {.slot=1, .file=&f[1], .id=pair[1].id, .offset=4, .count=3};
  check(status(&a) == 4 &&
        status(&b) == 3, "independent results");
  check(ack_write(&b, 4) == SVC_RESULT_UNKNOWN && !ack_writes, "wrong length");
  b.offset++;
  check(status(&b) == SVC_RESULT_UNKNOWN, "wrong offset");
  b.offset--;
  change_slot = 1;
  check(ack_write(&b, 3) == SVC_RESULT_UNKNOWN && !ack_writes &&
        !exclusive, "table changed before ACK");
  change_slot = 0;
  memmove(disk.data + RECEIPT_OFFSET, pair, sizeof(pair));
  check(ack_write(&b, 3) == 3 &&
        ack_write(&b, 3) == 3 && ack_writes == 1, "duplicate ACK");
  check(fs_write_request(&f[2], (uint64)"new", 3) == 3 && f[2].write_key == 8 &&
        writes == 1 && ack_writes == 2, "reuse second slot");
  check(ack_write(&b, 3) == SVC_RESULT_UNKNOWN &&
        !memcmp(disk.data + RECEIPT_OFFSET, pair, sizeof(pair[0])) &&
        status(&a) == 4 && ack_writes == 2, "late ACK");

  memmove(disk.data + RECEIPT_OFFSET + 32, pair, 32);
  check(ack_write(&a, 4) == SVC_RESULT_UNKNOWN && ack_writes == 2,
        "ambiguous ID");
  disk.data[RECEIPT_OFFSET + 32] ^= 1;
  check(fs_write_request(&f[0], (uint64)"x", 1) < 0 && writes == 1, "corrupt table");
  memset(disk.data, 0, BSIZE);
  lose_ack = 1;
  check(fs_write_request(&f[0], (uint64)"ab", 2) == SVC_RESULT_UNKNOWN && f[0].off == 2,
        "first lost ACK");
  check(fs_write_request(&f[1], (uint64)"c", 1) == SVC_RESULT_UNKNOWN && f[1].off == 1 &&
        writes == 3, "second lost ACK");
  check(fs_write_request(&f[2], (uint64)"x", 1) < 0 && writes == 3, "both contexts busy");
  uint64 id = pending[1].id;
  check(fs_recover_receipt(&f[1], id, 0, 1, SVC_FILE_STATUS, 0) == 1 &&
        fs_recover_receipt(&f[0], id, 0, 1, SVC_FILE_STATUS, 0) == SVC_RESULT_UNKNOWN,
        "only the owning open file may recover a live request");
  check(fs_recover_receipt(&f[1], id, 0, 1, SVC_FILE_ACK, 1) == SVC_RESULT_UNKNOWN &&
        f[1].ref == 2, "failed recovery lost the pin");
  lose_ack = 0;
  check(fs_recover_receipt(&f[1], id, 0, 1, SVC_FILE_ACK, 1) == 1 &&
        f[1].ref == 1 && f[0].ref == 2 && f[1].off == 1, "explicit ACK settled twice");
  lose_ack = 1;
  check(fs_write_request(&f[1], (uint64)"!", 1) == SVC_RESULT_UNKNOWN &&
        f[1].off == 2 && f[0].off == 2, "second slot reuse");
  struct receipts old, now;
  read_receipts(&old);
  lose_ack = 0;
  check(old.slot[1].id == id+1 && old.slot[1].state == RECEIPT_COMMITTED &&
        fs_recover_receipt(&f[1], id, 0, 1, SVC_FILE_ACK, 1) == SVC_RESULT_UNKNOWN,
        "stale ACK accepted");
  read_receipts(&now);
  check(!memcmp(&old, &now, sizeof(old)) && f[1].ref == 2 && !gated, "stale ACK changed slot");
  check(fs_write_request(&f[0], (uint64)"!", 1) == 1 && f[0].off == 3 && f[0].ref == 1 &&
        writes == 5 && !exclusive, "first alias settled twice");
  check(fs_recover_receipt(&f[1], id+1, 1, 1, SVC_FILE_ACK, 1) == 1 &&
        f[1].ref == 1 && f[1].off == 2 && !gated, "final release");
  puts("dual receipts: PASS");
}
#endif

static void
test_collision(void)
{
  struct inode ip = { .dev = ROOTDEV, .inum = 47, .fstype = FS_XV6, .type = T_FILE, .size = BSIZE };
  struct file f = { .ip = &ip, .ref = 1, .off = BSIZE };
  int before = writes;
  collisions = 3;
  check(fs_write_request(&f, (uint64)"x", 1) == -1 && collisions == 1 &&
        f.write_serial == 2 && f.off == BSIZE && writes == before && f.ref == 1,
        "collision must retry once, under a new ID, without advancing");
  lose_ack = 2;
  check(fs_write_request(&f, (uint64)"x", 1) == SVC_RESULT_UNKNOWN &&
        f.write_serial == 3 && f.off == BSIZE && f.ref == 2 && writes == before,
        "a forged negative ACK cannot enable a retry");
  lose_ack = 0;
  check(fs_write_request(&f, (uint64)"x", 1) == 1 &&
        f.write_serial == 4 && f.off == BSIZE+1 && writes == before+1 && f.ref == 1,
        "negative recovery must release the pin before resuming");
}

static void
test_aligned_append(void)
{
  static char page[XV6_APPEND];
  struct inode ip = { .dev = ROOTDEV, .inum = 73, .fstype = FS_XV6, .type = T_FILE, .size = 12*BSIZE };
  struct file f = { .ip = &ip, .ref = 1, .off = ip.size };
  check(fs_write_eligible(&ip, f.off, sizeof(page)) &&
        !fs_write_eligible(&ip, f.off - BSIZE, sizeof(page)) &&
        !fs_write_eligible(&ip, f.off - sizeof(page), sizeof(page)) &&
        !receipt_span(0, sizeof(page)) && !receipt_span(f.off, sizeof(page)-1) &&
        !receipt_span(MAXFILE*BSIZE, sizeof(page)), "append shape");
  int before = writes;
  collisions = 1;
  lose_ack = 2;
  check(fs_write_request(&f, (uint64)page, sizeof(page)) == SVC_RESULT_UNKNOWN &&
        writes == before && f.off == ip.size && f.ref == 2, "no split after missing ACK");
  lose_ack = 0;
  collisions = 1;
  check(fs_write_request(&f, (uint64)page, sizeof(page)) == FS_SPLIT &&
        writes == before && f.off == ip.size && f.ref == 1, "split only after verified refusal");
  check(fs_write_request(&f, (uint64)page, sizeof(page)) == sizeof(page) && writes == before+1 &&
        f.off == ip.size + sizeof(page) && f.ref == 1, "one receipt for the entire append");
  struct receipt rec = read_receipt();
  check(valid_receipt(&rec) && rec.state == RECEIPT_ACKED && rec.offset == 12*BSIZE &&
        rec.count == sizeof(page) && rec.inum == ip.inum, "append identity");
}

int
main(int argc, char **argv)
{
#ifdef PROJ7_DUAL_RECEIPTS
  if(argc == 1 || argv[1][0] == 'd'){
    test_dual();
    test_collision();
    test_aligned_append();
    return 0;
  }
#endif
  if(argc == 1 || argv[1][0] == 'r')
    test_receipt_classification();
  if(argc == 1 || argv[1][0] == 'c')
    test_cross_caller_recovery();
  test_collision();
  test_aligned_append();
  puts("root write tests passed");
  return 0;
}
