// Uses the MIT xv6 rev5 redo journal and BUAA HandsoMeOS 41290d3 inode formats. See src/NOTICE.md.
#include "types.h"
#include "riscv.h"
#include "defs.h"
#include "param.h"
#include "spinlock.h"
#include "sleeplock.h"
#include "proc.h"
#include "fs.h"
#include "buf.h"
#include "file.h"
#include "stat.h"
#include "ipc.h"
#include "svc.h"
#include "fsreceipt.h"

// The root I/O writer gate still serializes all submissions. Each pending
// request pins its open description until a caller confirms the decision.
struct root_write {
  struct file *file;
  uint64 id;
  int caller;
  uint offset;
  uint count;
  int active;
  int started;
  int written;
  int offset_settled;
  int ack_applied;
  int decision;
  int slot;
#ifdef PROJ7_PAIR_WRITES
  uint64 partner;
#endif
#ifdef PROJ7_PAIR_ACK
  int confirmed_by_peer;
#endif
};
static struct spinlock request_lock;
static struct root_write pending[RECEIPT_SLOTS];
static uint last_key;
static uint64 boot_receipt_id;

// A single in-boot operation is protected by the existing writer gate.
// The caller pins the parent or file until the admitted operation stops.
// Keep the snapshot off svcfs's small kernel stack during nested VFS calls.
struct mutation {
  struct inode *ip;
  struct inode *created;
  int caller;
  int op;
  uint arg0;
  uint arg1;
  uint count;
  int active;
  int result;
};
static struct mutation current;
_Static_assert(XV6_APPEND <= IPC_KERNEL_MAX, "append exceeds the kernel IPC buffer");
static char snapshot[XV6_APPEND];

void
fs_write_init(void)
{
  initlock(&request_lock, "root write");
}

static void
read_receipts(struct receipts *table)
{
  struct buf *bp = bread(ROOTDEV, RECEIPT_BLOCK);
  memmove(table, bp->data + RECEIPT_OFFSET, sizeof(*table));
  brelse(bp);
}

static void
write_receipt(int index, struct receipt *receipt)
{
  struct buf *bp = bread(ROOTDEV, RECEIPT_BLOCK);
  memmove(bp->data + RECEIPT_OFFSET + index * sizeof(*receipt), receipt, sizeof(*receipt));
#ifdef PROJ7_DUAL_RECEIPTS
  struct receipts *table = (struct receipts *)(bp->data + RECEIPT_OFFSET);
  table->high_key = last_key;
  table->inverse = ~last_key;
#endif
  log_write(bp);
  brelse(bp);
}

void
fs_write_seed(void)
{
  struct receipts table;
  read_receipts(&table);
#ifdef PROJ7_DUAL_RECEIPTS
  if(!valid_table(&table))
    return;
  last_key = table.high_key;
#endif
  for(int i = 0; i < RECEIPT_SLOTS; i++){
    struct receipt *r = &table.slot[i];
    if(valid_receipt(r) && SVC_FILE_KEY(r->id) > last_key){
      last_key = SVC_FILE_KEY(r->id);
      if(RECEIPT_SLOTS == 1)
        boot_receipt_id = r->id;
    }
  }
}

// Only full, aligned runs at EOF can use one receipt for several blocks.
// Paired submissions apply the tighter no-allocation check below.
int
fs_write_eligible(struct inode *ip, uint offset, uint count)
{
  return ip->dev == ROOTDEV && ip->fstype == FS_XV6 && ip->type == T_FILE &&
         offset <= ip->size && receipt_span(offset, count) &&
         (count <= BSIZE || offset == ip->size);
}

// The caller owns the exclusive transaction and the inode lock.
static int
store_write(struct root_write *request, char *bytes, uint64 target)
{
  struct inode *ip = request->file->ip;
  int written = xv6_commit_span(ip, request->offset, target, bytes, request->count);
  if(written != request->count)
    return written == FS_RESELECT ? FS_RESELECT : SVC_NOT_COMMITTED;
  struct receipt receipt = {
    .magic = RECEIPT_MAGIC, .state = RECEIPT_COMMITTED,
    .id = request->id, .inum = ip->inum, .offset = request->offset,
    .count = request->count, .result = written,
  };
  write_receipt(request->slot, &receipt);
  return written;
}

#ifdef PROJ7_PAIR_WRITES
#ifndef PROJ7_DUAL_RECEIPTS
#error PROJ7_PAIR_WRITES requires PROJ7_DUAL_RECEIPTS
#endif
static char peer_data[BSIZE];

static int
overwrite(struct file *file, uint count)
{
  struct inode *ip = file->ip;
  return fs_write_eligible(ip, file->off, count) && count <= ip->size - file->off;
}
#endif

static int
commit_write(struct root_write *request, struct root_write *peer, uint64 target)
{
  struct inode *ip = request->file->ip;
  int result = SVC_NOT_COMMITTED;
  begin_op_exclusive();
#ifdef PROJ7_DUAL_RECEIPTS
  struct receipts table;
  read_receipts(&table);
  if(!valid_table(&table) || table.slot[request->slot].state == RECEIPT_COMMITTED ||
     table.slot[0].id == request->id || table.slot[1].id == request->id ||
     (peer && (table.slot[1].state == RECEIPT_COMMITTED ||
               table.slot[0].id == peer->id || table.slot[1].id == peer->id))){
    end_op();
    return SVC_RESULT_UNKNOWN;
  }
#endif
  ilock(ip);
#ifdef PROJ7_PAIR_WRITES
  if(peer){
    struct inode *other = peer->file->ip;
    ilock(other);
    // Neither write can allocate or fault after both checks. xv6 has no
    // transaction rollback, so never publish an unexpected partial write.
    uint first = target, second = target >> 32;
    if(overwrite(request->file, request->count) && overwrite(peer->file, peer->count) &&
       xv6_check_span(ip, request->offset, first, request->count) == 0 &&
       xv6_check_span(other, peer->offset, second, peer->count) == 0){
      result = store_write(request, snapshot, first);
      if(result != request->count || store_write(peer, peer_data, second) != peer->count)
        panic("short paired overwrite");
#ifdef PROJ7_FOLD_ACK
      log_defer_pair_clear();
#endif
    }
    iunlock(other);
  } else
#endif
  if(target)
    result = store_write(request, snapshot, target);
  else if(request->count == XV6_APPEND)
    result = FS_RESELECT; // svcfs found no suitable run, nothing was written.
  iunlock(ip);
  end_op();
  return result;
}

static struct receipt_query
query_for(struct root_write *request)
{
  return (struct receipt_query){request->file->ip->inum, request->slot, boot_receipt_id};
}

static int
ack_write(struct root_write *request, long expected, struct root_write *peer)
{
  struct receipts table;
  read_receipts(&table);
  struct receipt_query q = query_for(request);
  int result = receipt_result(&table, &q, request->id, request->offset, request->count);
  if(result == SVC_RESULT_UNKNOWN || result != expected ||
     (result == SVC_NOT_COMMITTED && request->written > 0))
    return SVC_RESULT_UNKNOWN;
  struct receipt *r = &table.slot[q.slot];
#ifdef PROJ7_PAIR_ACK
  if(peer){
    struct receipt_query other = query_for(peer);
    if(result <= 0 || table.slot[1].state != r->state ||
       receipt_result(&table, &other, peer->id, peer->offset, peer->count) != peer->written)
      return SVC_RESULT_UNKNOWN;
  }
#endif
  if(result == SVC_NOT_COMMITTED || r->state == RECEIPT_ACKED)
    return result;

  begin_op_exclusive();
  // Revalidate under the buffer lock. Change only the confirmed state bytes.
  struct buf *bp = bread(ROOTDEV, RECEIPT_BLOCK);
  uchar *base = bp->data + RECEIPT_OFFSET;
  if(memcmp(base, &table, sizeof(table)) != 0){
    result = SVC_RESULT_UNKNOWN;
  } else {
    r->state = RECEIPT_ACKED;
#ifdef PROJ7_PAIR_ACK
    if(peer)
      table.slot[1].state = RECEIPT_ACKED;
#endif
    memmove(base, &table, sizeof(table));
#ifdef PROJ7_SECTOR_ACK
    _Static_assert(RECEIPT_OFFSET + sizeof(table) <= SVC_ACK_BYTES,
                   "receipt table crosses sector boundary");
#endif
#ifdef PROJ7_FOLD_ACK
    log_write_ack(bp);
#elif defined(PROJ7_SECTOR_ACK)
    block_write_ack(bp, 0);
#else
    bwrite(bp);
#endif
  }
  brelse(bp);
  end_op();
  return result;
}

static int
commit_span(int op, uint64 target)
{
  struct inode *ip = current.ip;
  int first = op == SVC_FS_FIRST_WRITE;
  uint off = first ? 0 : current.arg1;
  int result = -1;
  begin_op_exclusive();
  ilock(ip);
  if(ip->type == T_FILE && (!first || !ip->size)){
    if(ip->fstype == FS_EXT2)
      result = ext2_commit_span(ip, off, target, snapshot, current.count);
    else if(ip->fstype == FS_FAT32)
      result = fat32_commit_span(ip, off, target, snapshot, current.count);
    else if(first && ip->fstype == FS_XV6)
      result = xv6_commit_span(ip, 0, target, snapshot, current.count);
  }
  iunlock(ip);
  end_op();
  return result > 0 || result == FS_RESELECT ? result : -1;
}

static int
accept_mutation(struct ipc_msg *msg)
{
  // Check the wire shape and the original envelope before accepting the
  // payload. commit_span then checks ownership under the inode lock.
  int create = msg->op == SVC_FS_CREATE;
  uint64 blocks = create ? svc_dir_unpack(msg->args) : 0;
  uint64 target = msg->args[3];
  msg->args[3] = 0;
  acquire(&request_lock);
  if(!current.caller || current.caller != msg->sender || current.op != msg->op ||
     current.active || current.result != SVC_NOT_COMMITTED ||
     current.arg0 != msg->args[0] || current.arg1 != msg->args[1] ||
     current.count != msg->args[2] ||
     (!create && target >> 32 && (msg->op != SVC_FS_SPAN_EXT2 || current.arg1 < NDIRECT*BSIZE)) ||
     (!create && !target) ||
     kipc_accept_request(msg, snapshot, current.count, create) < 0){
    release(&request_lock);
    return SVC_RESULT_UNKNOWN;
  }
  current.active = 1;
  release(&request_lock);

  int result;
  struct inode *created = 0;
  if(msg->op == SVC_FS_CREATE){
    created = fs_create_file(current.ip, snapshot, target, blocks);
    result = created ? 0 : -1;
  } else {
    result = commit_span(msg->op, target);
  }

  acquire(&request_lock);
  current.created = created;
  current.result = result;
  current.active = 0;
  wakeup(&current);
  release(&request_lock);
  return result;
}

uint64
sys_fs_write_request(void)
{
  struct proc *p = myproc();
  uint64 addr;
  struct ipc_msg msg;

  argaddr(0, &addr);
  if(svc_lookup(SVC_FS) != p->pid ||
     copyin(p->pagetable, (char *)&msg, addr, sizeof(msg)) < 0)
    return SVC_RESULT_UNKNOWN;

  if(msg.op == SVC_FS_CREATE || msg.op == SVC_FS_FIRST_WRITE ||
     msg.op == SVC_FS_SPAN_EXT2 || msg.op == SVC_FS_SPAN_FAT32)
    return accept_mutation(&msg);

  int size = 0;
  if(msg.op == SVC_FILE_WRITE){
    if(!msg.args[2] || msg.args[2] > sizeof(snapshot))
      return SVC_RESULT_UNKNOWN;
    size = msg.args[2];
  } else if(msg.op != SVC_FILE_ACK
#ifdef PROJ7_PAIR_ACK
            && msg.op != SVC_FILE_ACK_PAIR
#endif
           )
    return SVC_RESULT_UNKNOWN;

  acquire(&request_lock);
  struct root_write *request = 0;
  for(int i = 0; i < RECEIPT_SLOTS; i++)
    if(pending[i].file && pending[i].id == msg.args[0])
      request = &pending[i];
  if(!request || request->active || request->caller != msg.sender ||
     request->offset != msg.args[1] ||
     request->count != msg.args[2] || (size && request->started)){
    release(&request_lock);
    return SVC_RESULT_UNKNOWN;
  }
  struct root_write *peer = 0;
  uint64 target = msg.args[3];
  void *attachment = snapshot;
  int length = size;
#ifdef PROJ7_PAIR_ACK
  struct pair_confirmation both;
  if(msg.op == SVC_FILE_ACK_PAIR){
    peer = &pending[1];
    if(request != &pending[0] || !peer->file || peer->active ||
       request->partner != peer->id || target != peer->id || peer->caller != msg.sender ||
       request->written != request->count || peer->written != peer->count){
      release(&request_lock);
      return SVC_RESULT_UNKNOWN;
    }
    attachment = &both;
    length = sizeof(both);
  }
#endif
#ifdef PROJ7_PAIR_WRITES
  struct pair_lookup pair;
  if(size && request->partner){
    peer = &pending[1];
    if(request != &pending[0] || !peer->file || peer->id != request->partner ||
       peer->caller != msg.sender || peer->active || peer->started){
      release(&request_lock);
      return SVC_RESULT_UNKNOWN;
    }
    msg.args[3] = request->partner;
    attachment = &pair;
    length = sizeof(pair);
  } else
#endif
  if(size)
    msg.args[3] = request->file->ip->inum;
  if(kipc_accept_request(&msg, attachment, length, peer != 0) < 0){
    release(&request_lock);
    return SVC_RESULT_UNKNOWN;
  }
  if(peer){
    peer->active = 1;
    if(size)
      peer->started = 1;
  }
  request->active = 1;
  if(size)
    request->started = 1;
  release(&request_lock);

  int result = size ? commit_write(request, peer, target) :
                     ack_write(request, peer ? (long)request->count : (long)msg.args[3], peer);

  acquire(&request_lock);
  if(size){
    request->written = result;
    if(result == FS_RESELECT)
      result = SVC_NOT_COMMITTED;
  } else if(result != SVC_RESULT_UNKNOWN)
    request->ack_applied = 1;
  if(peer){
    if(size)
      peer->written = result > 0 ? (int)peer->count : result;
    peer->active = 0;
    wakeup(peer);
  }
  request->active = 0;
  wakeup(request);
  release(&request_lock);
  return result;
}

static int
exchange(struct root_write *request, int op, uint64 arg3, char *data)
{
  for(;;){
    int pid = svc_wait_ready(SVC_FS);
    if(pid < 0 || killed(myproc()))
      return op == SVC_FILE_WRITE ? SVC_NOT_COMMITTED : SVC_RESULT_UNKNOWN;
    struct ipc_msg msg = {
      .op = op, .args = {request->id, request->offset, request->count, arg3},
    };
    int size = data ? request->count : 0;
    struct receipt_query q;
    void *payload = data;
#ifdef PROJ7_PAIR_WRITES
    struct pair_lookup pair;
    if(data && request->partner){
      struct root_write *peer = &pending[1];
      pair = (struct pair_lookup){request->file->ip->inum, peer->file->ip->inum, peer->offset};
      payload = &pair;
      size = sizeof(pair);
      memmove(snapshot, data, request->count);
    }
#endif
    if(op == SVC_FILE_STATUS){
      q = query_for(request);
      payload = &q;
      size = sizeof(q);
    }
#ifdef PROJ7_PAIR_ACK
    struct pair_confirmation both;
    if(op == SVC_FILE_ACK_PAIR){
      struct root_write *peer = &pending[1];
      both = (struct pair_confirmation){request->file->ip->inum, peer->file->ip->inum,
                                        peer->offset, peer->count};
      payload = &both;
      size = sizeof(both);
    }
#endif
    int rc = kipc_guarded(pid, &msg, payload, size, size ? IPC_TO_SERVER : 0, 0);
    // A delivered WRITE may already be durable. Only STATUS may follow it.
    if(rc == IPC_UNDELIVERED)
      continue;
    if(rc < 0){
      if(op != SVC_FILE_WRITE)
        continue;
      return SVC_RESULT_UNKNOWN;
    }
    long result = (long)msg.args[3];
    if(msg.sender != pid || msg.op != op || msg.args[0] != request->id ||
       msg.args[1] != request->offset || msg.args[2] != request->count ||
       (result != request->count && result != SVC_NOT_COMMITTED))
      return SVC_RESULT_UNKNOWN;
    if(op == SVC_FILE_ACK
#ifdef PROJ7_PAIR_ACK
       || op == SVC_FILE_ACK_PAIR
#endif
      ){
      acquire(&request_lock);
      int applied = request->ack_applied;
      release(&request_lock);
      if(!applied)
        return SVC_RESULT_UNKNOWN;
    }
    return result;
  }
}

#ifdef PROJ7_DUAL_RECEIPTS
// Caller holds an open file reference and no inode lock. A live request
// keeps its pin until a matching ACK. Recovery after reboot only borrows
// the supplied file and must not advance its offset.
int
fs_recover_receipt(struct file *file, uint64 id, uint off, uint count, int op, int expected)
{
  if(file->type != FD_INODE || file->ip->dev != ROOTDEV || !id ||
     (op != SVC_FILE_STATUS && op != SVC_FILE_ACK))
    return SVC_RESULT_UNKNOWN;

  root_io_enter(1);
  struct receipts table;
  read_receipts(&table);
  int result = SVC_RESULT_UNKNOWN;
  if(!valid_table(&table))
    goto done;
  for(int i = 0; i < RECEIPT_SLOTS; i++){
    struct receipt *r = &table.slot[i];
    if(r->id != id)
      continue;
    if(r->inum != file->ip->inum || r->offset != off || r->count != count ||
       (op == SVC_FILE_ACK && r->result != expected))
      break;
    struct root_write *p = &pending[i];
    int live = p->file != 0;
    if(live && (p->file != file || p->id != id || p->written != r->result ||
                !p->offset_settled))
      break;

    acquire(&request_lock);
    if(!live)
      *p = (struct root_write){
        .file = file, .id = id, .offset = off, .count = count, .slot = i, .started = 1,
      };
    p->caller = myproc()->pid;
    release(&request_lock);
    result = exchange(p, op, expected, 0);
    if(result != r->result)
      result = SVC_RESULT_UNKNOWN;
    acquire(&request_lock);
    while(p->active)
      sleep(p, &request_lock);
    p->caller = 0;
    int settled = op == SVC_FILE_ACK && result == r->result;
    if(!live || settled)
      *p = (struct root_write){0};
    release(&request_lock);
    if(live && settled)
      fileclose(file);
    break;
  }
done:
  root_io_leave(1);
  return result;
}
#endif

static int
finish_write(struct root_write *request, int result)
{
  // A cancelled sender may return from IPC before the service leaves the
  // transaction. Quiesce it before updating the shared offset or the owner.
  acquire(&request_lock);
  while(request->active)
    sleep(request, &request_lock);
  request->caller = myproc()->pid;
  int written = request->written;
  release(&request_lock);

  if(request->decision == SVC_RESULT_UNKNOWN){
    if(result == SVC_RESULT_UNKNOWN)
      result = exchange(request, SVC_FILE_STATUS, 0, 0);
    // For a live kernel, the service's completed transaction must agree
    // with the reply before the receipt can be acknowledged.
    if(result == (written > 0 ? written : SVC_NOT_COMMITTED))
      request->decision = result;
  }
  int decision = request->decision;
  int acknowledged = 0;
#ifdef PROJ7_PAIR_ACK
  // The next ticket cannot leave its offer until this writer releases
  // the gate. Keep its file pinned and settle its offset on its own turn.
  acknowledged = request->confirmed_by_peer;
  if(request == &pending[0] && request->partner && decision > 0){
    struct root_write *peer = &pending[1];
    if(peer->file && peer->id == request->partner && peer->caller == myproc()->pid &&
       peer->written > 0 &&
       exchange(request, SVC_FILE_ACK_PAIR, peer->id, 0) == decision){
      peer->decision = peer->written;
      peer->confirmed_by_peer = 1;
      acknowledged = 1;
    }
  }
#endif
  if(!acknowledged && decision != SVC_RESULT_UNKNOWN)
    acknowledged = exchange(request, SVC_FILE_ACK, decision, 0) == decision;

  acquire(&request_lock);
  while(request->active)
    sleep(request, &request_lock);
  request->caller = 0;
  if(request->written > 0 && !request->offset_settled){
    request->file->off += request->written;
    request->offset_settled = 1;
  }
  struct file *file = request->file;
  if(acknowledged)
    request->file = 0;
  release(&request_lock);
  if(acknowledged)
    fileclose(file);
  return acknowledged ? decision : SVC_RESULT_UNKNOWN;
}

// Called with the root writer gate held. A retry on the same open file
// must settle its old offset before it may issue a new request.
static int
select_slot(struct file *file)
{
  for(int i = 0; i < RECEIPT_SLOTS; i++){
    struct root_write *p = &pending[i];
    if(p->file && (RECEIPT_SLOTS == 1 || p->file == file) &&
       finish_write(p, SVC_RESULT_UNKNOWN) == SVC_RESULT_UNKNOWN)
      return -1;
  }
  if(RECEIPT_SLOTS == 1)
    return 0;

  struct receipts table;
  read_receipts(&table);
  if(!valid_table(&table))
    return -1;
  for(int i = 0; i < RECEIPT_SLOTS; i++)
    if(!pending[i].file && table.slot[i].state != RECEIPT_COMMITTED)
      return i;

  // A dead caller may have no remaining aliases. Retry its decision, never
  // retire a record left by a previous boot without an explicit matching ACK.
  for(int i = 0; i < RECEIPT_SLOTS; i++)
    if(pending[i].file && finish_write(&pending[i], SVC_RESULT_UNKNOWN) != SVC_RESULT_UNKNOWN)
      return i;
  return -1;
}

static struct root_write *
register_write(struct file *file, int count, int slot)
{
  if(!file->write_key){
    if(last_key == 0xffffffffU)
      return 0;
    file->write_key = ++last_key;
  }
  if(file->write_serial == 0xffffffffU)
    return 0;
  filedup(file);
  acquire(&request_lock);
  struct root_write *request = &pending[slot];
  *request = (struct root_write){
    .slot = slot,
    .file = file, .id = ((uint64)file->write_key << 32) | ++file->write_serial,
    .caller = myproc()->pid, .offset = file->off, .count = count,
    .decision = SVC_RESULT_UNKNOWN,
  };
  release(&request_lock);
  return request;
}

#ifdef PROJ7_PAIR_WRITES
// The first ticket sends one guarded WRITE. The second ticket later gets
// its own result by ID, even if the original service never replied.
static uint64
join_next(struct root_write *leader)
{
  struct write_offer *next = root_next_write();
  if(!next || leader->slot || pending[1].file || next->file->ip == leader->file->ip)
    return 0;
  struct receipts table;
  read_receipts(&table);
  if(!valid_table(&table) || table.slot[1].state == RECEIPT_COMMITTED)
    return 0;
  ilock(leader->file->ip);
  int ok = overwrite(leader->file, leader->count);
  iunlock(leader->file->ip);
  ilock(next->file->ip);
  ok = ok && overwrite(next->file, next->count);
  iunlock(next->file->ip);
  if(!ok)
    return 0;

  struct root_write *peer = register_write(next->file, next->count, 1);
  if(!peer)
    return 0;
  memmove(peer_data, next->data, next->count);
  next->joined = 1;
  return peer->id;
}

int
fs_finish_pair(void)
{
  int result = finish_write(&pending[1], SVC_RESULT_UNKNOWN);
  return result == SVC_NOT_COMMITTED ? -1 : result;
}
#endif

int
fs_write_request(struct file *file, uint64 addr, int count)
{
  char data[BSIZE];
  if(count <= 0 || (count > BSIZE && count != XV6_APPEND))
    return -1;
  int slot = select_slot(file);
  if(slot < 0)
    return SVC_RESULT_UNKNOWN;
  // The writer gate pins the large attachment until the guarded call and
  // any admitted operation have both stopped. Never put a page on the stack.
  char *payload = count == XV6_APPEND ? snapshot : data;
  if(copyin(myproc()->pagetable, payload, addr, count) < 0)
    return count == XV6_APPEND ? FS_SPLIT : -1;
  // A concurrent directory allocation may claim the proposed bit first.
  // Retry once with a new ID only after a verified negative ACK. Neither a
  // lost reply nor the service's untrusted result can cause a second write.
  for(int attempt = 0; attempt < 2; attempt++){
    struct root_write *request = register_write(file, count, slot);
    if(!request)
      return -1;
    uint64 peer = 0;
#ifdef PROJ7_PAIR_WRITES
    request->partner = peer = join_next(request);
#endif
    int result = exchange(request, SVC_FILE_WRITE, peer ? peer : file->ip->inum, payload);
    result = finish_write(request, result);
    if(result != SVC_NOT_COMMITTED)
      return result;
    if(request->written != FS_RESELECT)
      break;
    if(count == XV6_APPEND)
      return FS_SPLIT;
  }
  return -1;
}

// The caller holds the writer gate. Retry only an undelivered request.
// Even if the sender is killed, wait for an admitted operation before
// releasing a parent reference, settling an offset or reusing the slot.
static int
dispatch_mutation(struct inode *ip, int op, uint a, uint b, char *data, uint count)
{
  struct proc *p = myproc();
  acquire(&request_lock);
  current = (struct mutation){
    .ip = ip, .caller = p->pid, .op = op, .arg0 = a, .arg1 = b,
    .count = count, .result = SVC_NOT_COMMITTED,
  };
  release(&request_lock);
  while(!killed(p)){
    int pid = svc_wait_ready(SVC_FS);
    if(pid < 0)
      break;
    struct ipc_msg msg = { .op = op, .args = {a, b, count} };
    if(kipc_guarded(pid, &msg, data, count, IPC_TO_SERVER, 0) != IPC_UNDELIVERED)
      break;
  }

  acquire(&request_lock);
  current.caller = 0;
  while(current.active)
    sleep(&current, &request_lock);
  int result = current.result;
  release(&request_lock);
  return result == SVC_NOT_COMMITTED ? -1 : result;
}

struct inode*
fs_create_request(struct inode *dp, char *name)
{
  uint parent = dp->fstype == FS_FAT32 ? dp->addrs[0] : dp->inum;
  if(dispatch_mutation(dp, SVC_FS_CREATE, dp->dev, parent, name, DIRSIZ) < 0)
    return 0;
  return current.created;
}

static int
dispatch_write(struct file *file, uint64 addr, uint count, int op, uint a, uint b)
{
  char data[BSIZE];
  if(!count || count > BSIZE || copyin(myproc()->pagetable, data, addr, count) < 0)
    return -1;
  int result = dispatch_mutation(file->ip, op, a, b, data, count);
  // mkdir can allocate between the service scan and bitmap lock. Only
  // a proven collision may resubmit the same bytes with a fresh token.
  if(result == FS_RESELECT){
    result = dispatch_mutation(file->ip, op, a, b, data, count);
    if(result == FS_RESELECT)
      return -1;
  }
  if(result > 0)
    file->off += result;
  return result;
}

int
fs_write_span(struct file *file, uint64 addr, uint count)
{
  int op = file->ip->dev == EXT2DEV ? SVC_FS_SPAN_EXT2 : SVC_FS_SPAN_FAT32;
  return dispatch_write(file, addr, count, op, file->ip->inum, file->off);
}

int
fs_first_write(struct file *file, uint64 addr, uint count)
{
  return dispatch_write(file, addr, count, SVC_FS_FIRST_WRITE, file->ip->dev, file->ip->inum);
}
