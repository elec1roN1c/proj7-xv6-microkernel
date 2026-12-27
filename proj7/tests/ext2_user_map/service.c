// SPDX-License-Identifier: BSD-2-Clause
// Run the real svcfs dispatch loop against small, mutable xv6, ext2 and FAT32 volumes.
#include <assert.h>
#include <setjmp.h>
#define main service_main
#include "user/svcfs.c"
#undef main

static uchar disk[64][1024];
static uint fail_block;
static int transfers, reads, fat_epoch;
static struct ipc_msg sent, reply;
static struct receipt_query query;
static const char *expected;
static jmp_buf done;

static void
put32(uchar *p, uint value)
{
  for(int i = 0; i < 4; i++)
    p[i] = value >> (8 * i);
}

int svc_ready(void) { return 0; }
int fs_write_request(struct ipc_msg *m) { assert(0); }

int
fs_read_block(uint b, void *buf, uint dev)
{
  assert((((dev == 1 || dev == 2) && b > 0) || dev == 3) && b < 64);
  reads++;
  if(b == fail_block)
    return -1;
  memmove(buf, disk[b], 1024);
  return dev == FAT32DEV && b == 0 ? fat_epoch : 0;
}

int
ipc_recv(struct ipc_msg *m)
{
  *m = sent;
  return 0;
}

int
ipc_data(struct ipc_msg *m, void *data, int len)
{
  if(sent.op == SVC_FILE_STATUS){
    assert(len == sizeof(query) && ++transfers == 1);
    memmove(data, &query, sizeof(query));
    return 0;
  }
  assert(sent.op != SVC_FS_LOOKUP_XV6 && sent.op != SVC_FS_LOOKUP_EXT2 &&
         sent.op != SVC_FS_LOOKUP_FAT32);
  assert(expected && ++transfers == 1 && len == sent.args[2]);
  assert(memcmp(data, expected, len) == 0);
  return 0;
}

int
ipc_reply(struct ipc_msg *m)
{
  reply = *m;
  longjmp(done, 1);
}

static void
check(struct ipc_msg m, const char *want)
{
  sent = m;
  expected = want;
  transfers = reads = 0;
  if(setjmp(done) == 0)
    service_main();
  assert(reply.op == (want ? sent.op : IPC_OP_ERROR));
  assert(transfers == !!want);
  assert(reply.sender == sent.sender && reply.token == sent.token);
  if(want)
    assert(memcmp(reply.args, sent.args, sizeof(sent.args)) == 0);
}

static void
status(int result)
{
  sent = (struct ipc_msg){IPC_TOKEN_KERNEL | 9, 37, SVC_FILE_STATUS, {0x100000001UL, 4, 4}};
  transfers = reads = 0;
  if(setjmp(done) == 0)
    service_main();
  assert(transfers == 1 && reads == 1 && reply.token == sent.token);
  if(result == SVC_RESULT_UNKNOWN)
    assert(reply.op == IPC_OP_ERROR);
  else
    assert(reply.op == SVC_FILE_STATUS && (long)reply.args[3] == result);
}

static void
receipt_checks(void)
{
  struct receipts table = {0};
  uchar *slot = disk[RECEIPT_BLOCK] + RECEIPT_OFFSET;
  query = (struct receipt_query){42, RECEIPT_SLOTS - 1, 0};
  memmove(slot, &table, sizeof(table));
  fail_block = 64;
  status(SVC_NOT_COMMITTED);
  struct receipt *r = &table.slot[query.slot];
  *r = (struct receipt){RECEIPT_MAGIC, RECEIPT_COMMITTED, 0x100000001UL, 42, 4, 4, 4};
  memmove(slot, &table, sizeof(table));
  status(4);
  query.inum++;
  status(SVC_RESULT_UNKNOWN);
  query.inum--;
  r->state = RECEIPT_ACKED;
  memmove(slot, &table, sizeof(table));
  status(4);
  fail_block = RECEIPT_BLOCK;
  status(SVC_RESULT_UNKNOWN);
  fail_block = 64;
#ifdef PROJ7_DUAL_RECEIPTS
  query.slot = 0;
  status(SVC_RESULT_UNKNOWN);
  query.slot = 1;
  table.slot[0] = *r;
  memmove(slot, &table, sizeof(table));
  status(SVC_RESULT_UNKNOWN);
#endif
  slot[0] ^= 1;
  status(SVC_RESULT_UNKNOWN);
}

static void
listing(uint dev, uint ino, uint off, uint n, const void *want)
{
  check((struct ipc_msg){IPC_TOKEN_KERNEL | 7, 37, SVC_FS_READ_DIR, {ino, off, n, dev}}, want);
}

static void
check_directory(int op, uint parent, uint64 size, uint dev, const char *query, long result)
{
  sent = (struct ipc_msg){IPC_TOKEN_KERNEL | 7, 37, op, {parent, size, dev, 0}};
  // Independent wire encoding: 16-bit device, then a 14-byte name.
  for(int i = 0; i < DIRSIZ; i++)
    sent.args[2 + (i+2)/8] |= (uint64)(uchar)query[i] << (8*((i+2)%8));
  transfers = reads = 0;
  if(setjmp(done) == 0)
    service_main();
  assert(!transfers && reply.token == sent.token);
  assert(reply.op == (result < 0 ? IPC_OP_ERROR : op));
  if(result >= 0)
    assert(reply.args[0] == parent && reply.args[1] == size &&
           reply.args[2] == dev && reply.args[3] == result);
}

static void
empty(uint dev, uint ino, uint size, int answer)
{
  uint64 stamp = (3UL << 32) | size;
  sent = (struct ipc_msg){IPC_TOKEN_KERNEL | 19, 37, 10, {ino, stamp, dev}};
  transfers = reads = 0;
  if(setjmp(done) == 0)
    service_main();
  assert(!transfers && reply.token == sent.token);
  assert(reply.op == (answer < 0 ? IPC_OP_ERROR : 10));
  if(answer >= 0)
    assert(reply.args[0] == ino && reply.args[1] == stamp &&
           reply.args[2] == dev && reply.args[3] == answer);
}

static void
candidate(uint dev, uint type, uint expected, uint64 blocks)
{
  uint parent = dev == ROOTDEV ? 1 : dev == EXT2DEV ? 10 : 2;
  sent = (struct ipc_msg){IPC_TOKEN_KERNEL | 23, 37, 12,
                          {parent, 1UL << 32 | type, dev | ('z' << 16)}};
  transfers = reads = 0;
  if(setjmp(done) == 0)
    service_main();
  assert(reads && !transfers && reply.op == 12 && reply.token == sent.token);
  assert(svc_dir_unpack(reply.args) == blocks);
  assert(reply.args[0] == parent && reply.args[1] == sent.args[1] && reply.args[2] == dev);
  assert(reply.args[3] == (expected ? (1UL << 63) | expected : 0));
}

static void
check_lookup(int result)
{
  check_directory(SVC_FS_LOOKUP_EXT2, 10, 1024, EXT2DEV, "abcdefghijklmn", result);
}

static void
directory_checks(uchar *di)
{
  put32(di, 0x41ed);
  put32(di + 4, 1024);
  put32(di + 40, 40);
  uchar *de = disk[40];
  put32(de, 11);
  put32(de + 4, 24 | (15 << 16));
  memmove(de + 8, "abcdefghijklmno", 15);
  put32(de + 24, 12);
  put32(de + 28, 1000 | (14 << 16));
  memmove(de + 32, "abcdefghijklmn", 14);
  empty(EXT2DEV, 10, 1024, 0);
  empty(EXT2DEV, 10, 512, -1);
  listing(EXT2DEV, 10, 0, 16, &(struct dirent){11, "abcdefghijklmn"});
  listing(EXT2DEV, 10, 16, 16, &(struct dirent){12, "abcdefghijklmn"});
  listing(EXT2DEV, 10, 32, 16, &(struct dirent){0});
  listing(EXT2DEV, 10, 1, 16, 0);
  listing(EXT2DEV, 10, 0, 17, 0);
  listing(4, 10, 0, 16, 0);
  uint64 stamp = (1UL << 32) | 1024;
  check_directory(SVC_FS_LOOKUP_EXT2, 10, stamp, EXT2DEV, "abcdefghijklmn", 12);
  assert(reads);
  check_directory(SVC_FS_LOOKUP_EXT2, 10, stamp, EXT2DEV, "abcdefghijklmn", 12);
  assert(!reads);
  // 'n' and '.' differ by 64, so the two names share a direct-mapped slot.
  check_directory(SVC_FS_LOOKUP_EXT2, 10, stamp, EXT2DEV, "abcdefghijklm.", 0);
  assert(reads);
  check_directory(SVC_FS_LOOKUP_EXT2, 10, stamp, EXT2DEV, "abcdefghijklm.", 0);
  assert(reads); // misses are not cached
  check_lookup(12);
  check_directory(11, 10, stamp, EXT2DEV, "abcdefghijklmn", (12L << 32) | 24);
  assert(reads); // generation zero

  put32(de + 24, 0);
  stamp += 1UL << 32;
  fail_block = 40;
  check_directory(SVC_FS_LOOKUP_EXT2, 10, stamp, EXT2DEV, "abcdefghijklmn", -1);
  fail_block = ~0U;
  check_directory(SVC_FS_LOOKUP_EXT2, 10, stamp, EXT2DEV, "abcdefghijklmn", 11);
  assert(reads);
  check_lookup(11);
  check_directory(11, 10, stamp, EXT2DEV, "abcdefghijklmn", 0); // no truncated unlink
  put32(de, 0);
  check_lookup(0);
  empty(EXT2DEV, 10, 1024, 1);
  for(int i = 0; i < 5; i++){
    put32(de + 4, (uint[]){0, 4, 23, 1028, 24 | (17 << 16)}[i]);
    check_lookup(-1);
    empty(EXT2DEV, 10, 1024, -1);
    listing(EXT2DEV, 10, 0, 16, 0);
  }
  put32(di + 40, 64);
  check_lookup(-1);
  put32(di + 40, 40);
  put32(di + 4, 2048);
  check_lookup(-1);
}

static void
allocation_checks(uchar *di)
{
  // The fixture starts data numbering at 1 and ends at 63. The unused
  // final bit must not be offered on a full disk.
  put32(di + 4, 0);
  memset(di + 40, 0, 15 * sizeof(uint));
  put32(disk[2], 3);
  put32(disk[2] + 4, 4);
  memset(disk[4], 0xff, 2);
  put32(di, 0x41ed);
  memset(disk[3], 0xff, 8);
  disk[3][7] = 0xbf; // just block 63, needed by the empty parent
  candidate(EXT2DEV, T_FILE, 0, 0);
  disk[4][1] = 0x7f;
  candidate(EXT2DEV, T_FILE, 16, 63);
  disk[4][0] = 0;
  candidate(EXT2DEV, T_FILE, 16, 63); // skip reserved inodes
  candidate(EXT2DEV, T_DIR, 0, 0); // no child block
  disk[3][7] = 0x9f;
  candidate(EXT2DEV, T_DIR, 16, (63UL << 16) | 62);
  fail_block = 4;
  candidate(EXT2DEV, T_FILE, 0, 0);
  put32(di, 0x81a4);
  fail_block = 0;
  memset(disk[3], 0xff, 8);
  disk[3][7] = 0x7f;
  assert(ext2_write_target(10, 0, 1) == 0);
  disk[3][7] = 0x3f;
  assert(ext2_write_target(10, 0, 1) == 63);
  disk[3][2] = 0xfb;
  assert(ext2_write_target(10, 0, 1) == 19);
  assert(ext2_write_target(10, 12*BSIZE, 0) == (63UL << 32 | 19));
  assert(!ext2_write_target(10, 268*BSIZE, 0));
  disk[3][3] = 0xfe;
  assert(ext2_write_target(10, 268*BSIZE, 0) == (63UL << 48 | 25UL << 32 | 19));
  fail_block = 3;
  assert(ext2_write_target(10, 0, 1) == 0);
  fail_block = 0;
  put32(di + 40, 42);
  assert(ext2_write_target(10, 0, 1) == 42);
  put32(di + 4, 1);
  assert(ext2_write_target(10, 0, 1) == 0);
}

static void
check_fat_lookup(long result)
{
  static const char query[DIRSIZ] = "ab";
  check_directory(SVC_FS_LOOKUP_FAT32, 2, 0, FAT32DEV, query, result);
}

static void
check_root_lookup(int result)
{
  check_directory(SVC_FS_LOOKUP_XV6, 1, 12 * BSIZE + 16, ROOTDEV, "abcdefghijklmn", result);
}

static void
root_directory_checks(void)
{
  memset(disk, 0, sizeof(disk));
  fail_block = 64;
  struct superblock sb = {.magic=FSMAGIC, .size=64, .nblocks=56, .ninodes=32,
                          .inodestart=3, .bmapstart=5};
  memmove(disk[1], &sb, sizeof(sb));
  uchar *di = disk[3] + 64;
  put32(di, T_DIR);
  put32(di + 8, 12 * BSIZE + 16);
  for(uint i = 0; i <= NDIRECT; i++)
    put32(di + 12 + i * 4, 8 + i);
  put32(disk[20], 21);
  disk[21][0] = 15;
  memmove(disk[21] + 2, "abcdefghijklmn", 14);
  candidate(ROOTDEV, T_FILE, 2, 0);
  for(int i = 2; i < 31; i++)
    put32(disk[3 + i/IPB] + (i%IPB) * sizeof(struct dinode), T_FILE);
  candidate(ROOTDEV, T_FILE, 31, 0);
  put32(disk[4] + 15 * sizeof(struct dinode), T_FILE);
  candidate(ROOTDEV, T_FILE, 0, 0);
  // One free block suffices for a direct extent, two for a new index.
  uchar *file = disk[3] + 128;
  memset(disk[5], 0xff, 8);
  assert(!root_target(2, 0));
  disk[5][4] &= ~8;
  assert(root_target(2, 0) == 35);
  put32(file + 8, 12 * BSIZE);
  assert(!root_target(2, 12 * BSIZE));
  disk[5][6] &= ~1;
  assert(root_target(2, 12 * BSIZE) == (48UL << 32 | 35));
  // Scattered bits allow a single block but no aligned append transaction.
  disk[5][6] = 0xf0;
  assert(!root_extent(2, 12 * BSIZE, 4)); // no fifth bit for the new index
  disk[5][6] = 0xe0;
  assert(root_extent(2, 12 * BSIZE, 4) == (52UL << 32 | 48));
  disk[5][6] = 0xfe;
  assert(!root_target(2, 12 * BSIZE + 1));
  assert(!root_target(2, 0)); // Existing hole is not a fresh extent.
  put32(file + 12, 8);
  assert(root_target(2, 0) == 8);
  put32(file + 12 + NDIRECT * 4, 29);
  assert(root_target(2, 12 * BSIZE) == 35);
  put32(disk[29], 32);
  put32(file + 8, 12 * BSIZE + 1);
  assert(root_target(2, 12 * BSIZE) == 32);
  fail_block = 29;
  assert(!root_target(2, 12 * BSIZE));
  fail_block = 64;
  assert(!root_target(1, 0));
  check_root_lookup(15);
  check_directory(11, 1, 12 * BSIZE + 16, ROOTDEV, "abcdefghijklmn", (15L << 32) | (12 * BSIZE));
  empty(ROOTDEV, 1, 12 * BSIZE + 16, 0);
  listing(ROOTDEV, 1, 12 * BSIZE, 16, disk[21]);
  listing(ROOTDEV, 1, 12 * BSIZE + 7, 9, disk[21] + 7);
  listing(ROOTDEV, 1, 12 * BSIZE + 7, 10, 0);
  check_directory(SVC_FS_LOOKUP_XV6, 1, 12 * BSIZE + 16, EXT2DEV, "abcdefghijklmn", -1);
  check_directory(SVC_FS_LOOKUP_XV6, 1, 12 * BSIZE + 16, ROOTDEV, "abcdefghijklmo", 0);
  check_directory(SVC_FS_LOOKUP_XV6, 1, 12 * BSIZE + 16, ROOTDEV, "abcdefghijklmn", 15);
  disk[21][0] = 32;
  check_root_lookup(-1);
  disk[21][0] = 0;
  check_root_lookup(0);
  empty(ROOTDEV, 1, 12 * BSIZE + 16, 1);
  put32(disk[20], 5); // metadata cannot be directory data
  check_root_lookup(-1);
  put32(disk[20], 21);
  for(int i = 0; i < 4; i++){
    fail_block = (uint[]){3, 8, 20, 21}[i];
    check_root_lookup(-1);
    empty(ROOTDEV, 1, 12 * BSIZE + 16, -1);
  }
  fail_block = 64;
  put32(di + 8, 12 * BSIZE);
  check_root_lookup(-1);
  put32(di + 8, 12 * BSIZE + 16);
  put32(di, T_FILE);
  check_root_lookup(-1);
}

static void
fat_directory_checks(void)
{
  // Start an LFN at the end of cluster 2, finish in nonadjacent cluster 7.
  uchar *lfn = disk[2] + 480, *entry = disk[4] + 512;
  memset(disk[2], 0, 512);
  memset(entry, 0, 512);
  for(int i = 0; i < 480; i += 32)
    disk[2][i] = 0xe5;
  lfn[0] = 0x41;
  lfn[1] = 'A';
  lfn[3] = 'b';
  lfn[11] = 0x0f;
  lfn[13] = 84; // checksum of the padded short name OTHER
  memmove(entry, "OTHER      ", 11);
  entry[26] = 9;
  static const char alias[DIRSIZ] = "ab", exact[DIRSIZ] = "other";
  check_directory(11, 2, 0, FAT32DEV, alias, 0);
  check_directory(11, 2, 0, FAT32DEV, exact, (9L << 32) | 512);
  empty(FAT32DEV, 2, 0, 0);
  check_fat_lookup((9L << 32) | 4608);
  memmove(entry + 32, "AB         ", 11);
  entry[32 + 26] = 10;
  check_fat_lookup((10L << 32) | 4640); // exact short name wins
  entry[32] = 0xe5;
  check_fat_lookup((9L << 32) | 4608);
  listing(FAT32DEV, 2, 0, 16, &(struct dirent){9, "Ab"});
  listing(FAT32DEV, 2, 16, 16, &(struct dirent){0});
  lfn[13]++;
  listing(FAT32DEV, 2, 0, 16, &(struct dirent){9, "other"});
  check_fat_lookup(0);
  lfn[13]--;
  for(int i = 0; i < 5; i++){
    lfn[0] = (uchar[]){0x40, 0x55, 0xc1, 0xe5, 1}[i];
    check_fat_lookup(0);
  }
  lfn[0] = 0x41;
  for(int i = 0; i < 4; i++){
    fail_block = (uint[]){0, 1, 2, 4}[i];
    check_fat_lookup(-1);
    empty(FAT32DEV, 2, 0, -1);
  }
  fail_block = 64;
  put32(disk[1] + 8, 2);
  check_fat_lookup(-1);
  empty(FAT32DEV, 2, 0, -1);
  put32(disk[1] + 8, 0x0fffffff);
  check_fat_lookup(0);
  empty(FAT32DEV, 2, 0, 1);
  empty(4, 2, 0, -1);
}

static void
fat32_checks(void)
{
  uchar *boot = disk[0];
  put32(boot + 11, 512);
  boot[13] = 1;
  boot[14] = 2;
  boot[16] = 2;
  put32(boot + 32, 128);
  put32(boot + 36, 1);
  memmove(boot + 82, "FAT32", 5);
  boot[510] = 0x55;
  boot[511] = 0xaa;
  // Sectors 4, 9 and 12 form a non-contiguous three-cluster file.
  put32(disk[1] + 8, 0xf0000007);
  put32(disk[1] + 28, 10);
  memmove(disk[2] + 509, "abc", 3);
  memmove(disk[4] + 512, "def", 3);
  memmove(disk[6], "ghi", 3);
  fail_block = 64;
  disk[2][0] = 0;
  candidate(FAT32DEV, T_FILE, 3, 0);
  struct ipc_msg m = {IPC_TOKEN_KERNEL | 3, 37, 5, {2, 509, 3, 3}};
  check(m, "abc");
  m.args[1] = 512;
  check(m, "def");
  m.args[1] = 1024;
  check(m, "ghi");
  for(int i = 0; i < 3; i++){
    fail_block = (uint[]){0, 1, 6}[i];
    check(m, 0);
  }
  fail_block = 64;
  for(int i = 0; i < 4; i++){
    struct ipc_msg wide = m;
    wide.args[i] += 1UL << 32;
    check(wide, 0);
  }
  for(int i = 0; i < 6; i++){
    put32(disk[1] + 28, (uint[]){0, 2, 7, 126, 0x0ffffff7, 0x0fffffff}[i]);
    check(m, 0);
  }
  put32(disk[1] + 28, 10);
  // An exact hit saves the FAT fetch. Truncate/remount invalidates it
  // even when first cluster, offset and file length are unchanged.
  fat_epoch = 7;
  check(m, "ghi");
  assert(reads == 3);
  check(m, "ghi");
  assert(reads == 2);
  put32(disk[1] + 28, 12);
  memmove(disk[7], "new", 3);
  fat_epoch++;
  check(m, "new");
  assert(reads == 3);
  // A growth suggestion must never become a cursor before installation.
  put32(disk[1] + 48, 0x0fffffff);
  uint proposal = fat_write_target(2, 1536);
  assert(proposal && proposal != 14);
  put32(disk[1] + 48, 14);
  memmove(disk[8], "alt", 3);
  m.args[1] = 1536;
  check(m, "alt");
  m.args[1] = 512;
  check(m, "def");
  fat_epoch = 0;
  put32(disk[1] + 28, 10);
  m.args[1] = 1024;
  check(m, "ghi");
  assert(reads == 3);
  m.args[1] = 511;
  check(m, 0);
  m.args[1] = 512;
  boot[13] = 2;
  memmove(disk[2] + 512, "xyz", 3);
  check(m, "xyz");
  boot[13] = 3;
  check(m, 0);
  boot[13] = 1;
  put32(boot + 36, 0xffffffff);
  check(m, 0);
  put32(boot + 36, 1);
  boot[510] = 0;
  check(m, 0);
  boot[510] = 0x55;
  fat_directory_checks();
}

// Count actual calls by the production mapper, excluding the boot
// record per request. Hold the chain and offsets fixed, vary only epoch.
static int
sequential_fat_reads(int epoch)
{
  struct ipc_msg m = {IPC_TOKEN_KERNEL | 4, 37, SVC_FS_READ_FAT32_LOGICAL, {2, 0, 512, FAT32DEV}};
  fat_epoch = epoch;
  reads = 0;
  for(uint i = 0; i < 2048; i++){
    uint pos;
    m.args[1] = 512 * i;
    assert(map_fat32(&m, &pos) == 0 && pos == (38 + i) * 512);
  }
  return reads - 2048;
}

static void
fat_cursor_cost(void)
{
  fail_block = 64;
  put32(disk[0] + 32, 2048 + 38);
  put32(disk[0] + 36, 18);
  for(uint i = 2; i <= 2049; i++)
    put32(disk[1 + i/256] + 4*(i%256), i == 2049 ? 0x0fffffff : i + 1);
  int cold = sequential_fat_reads(0);
  int warm = sequential_fat_reads(11);
  printf("FAT32 2048 offsets: %d -> %d table reads\n", cold, warm);
  assert(warm == 2047 && cold == 9223);
}

// Validate the full wire key even after a hit. The second half proves the
// block ends before EOF. Block 16 is a hole colliding with block zero.
static void
cached_slices(struct ipc_msg m)
{
  static char zero[1024];
  m.args[1] = 512;
  m.args[2] = 512;
  check(m, (char *)disk[23] + 512);
  assert(reads);
  m.args[1] = 0;
  m.args[2] = 1024;
  check(m, (char *)disk[23]);
  assert(!reads);
  for(int i = 0; i < 4; i++){
    struct ipc_msg wide = m;
    wide.args[i] += 1UL << 32;
    check(wide, 0);
  }
  struct ipc_msg user = m;
  user.token = 1;
  check(user, 0);
  assert(!reads);
  m.args[1] = 16*1024 + 512;
  m.args[2] = 512;
  check(m, zero);
  assert(reads);
  m.args[1] -= 512;
  m.args[2] = 1024;
  check(m, zero);
  assert(!reads);
  m.args[1] = 0;
  fail_block = 23;
  check(m, 0);
  fail_block = 0;
}

static void
probe(uint64 dev, const char *type, uint root, uint start, uint stride)
{
  sent = (struct ipc_msg){IPC_TOKEN_KERNEL | 31, 37, 13, {dev}};
  memmove(&sent.args[1], type, strlen(type) + 1);
  transfers = reads = 0;
  if(setjmp(done) == 0)
    service_main();
  assert(!transfers && reply.op == (root ? 13 : IPC_OP_ERROR));
  assert(reply.sender == sent.sender && reply.token == sent.token);
  if(root)
    assert(reply.args[0] == dev && reply.args[1] == root &&
           reply.args[2] == start && reply.args[3] == stride);
}

static void
probe_checks(void)
{
  fail_block = 64;
  uchar *sb = disk[1], *gd = disk[2], *di = disk[5] + 128;
  put32(sb, 16);
  put32(sb + 4, 64);
  put32(sb + 20, 1);
  put32(sb + 32, 64);
  put32(sb + 40, 16);
  put32(sb + 56, 0xef53);
  put32(gd, 3);
  put32(gd + 4, 4);
  put32(gd + 8, 5);
  put32(di, 0x41ed);
  disk[4][0] = 2;
  probe(2, "ext2", 2, 5, 128);
  probe(2, "ext2x", 0, 0, 0);
  probe(3, "ext2", 0, 0, 0);
  probe(0x100000002UL, "ext2", 0, 0, 0);
  fail_block = 5;
  probe(2, "ext2", 0, 0, 0);
  fail_block = 64;
  disk[4][0] = 0;
  probe(2, "ext2", 0, 0, 0);
  disk[4][0] = 2;
  put32(di, 0x81a4);
  probe(2, "ext2", 0, 0, 0);
  put32(di, 0x41ed);
  put32(gd + 4, 3);
  probe(2, "ext2", 0, 0, 0);
  put32(gd + 4, 4);
  probe(2, "ext2", 2, 5, 128);

  uchar *boot = disk[0];
  put32(boot + 11, 512 | (1 << 16));
  put32(boot + 14, 2 | (2 << 16));
  put32(boot + 32, 128);
  put32(boot + 36, 1);
  put32(boot + 44, 2);
  memmove(boot + 82, "FAT32", 5);
  put32(boot + 510, 0xaa55);
  put32(disk[1] + 8, 0x0fffffff);
  probe(3, "fat32", 2, 4, 1);
  probe(3, "fat", 0, 0, 0);
  probe(2, "fat32", 0, 0, 0);
  probe(1, "xv6", 0, 0, 0);
  put32(boot + 44, 126);
  probe(3, "fat32", 0, 0, 0);
  put32(boot + 44, 2);
  put32(disk[1] + 8, 2);
  probe(3, "fat32", 0, 0, 0);
  put32(disk[1] + 8, 0);
  probe(3, "fat32", 0, 0, 0);
  put32(disk[1] + 8, 3);
  probe(3, "fat32", 2, 4, 1);
  memset(disk, 0, sizeof(disk));
  fail_block = 0;
}

int
main(void)
{
  probe_checks();
  // Inode 10 is at block 6 + 128. Links remain zero (open after unlink).
  uchar *sb = disk[1], *di = disk[6] + 128;
  put32(sb, 16);
  put32(sb + 4, 64);
  put32(sb + 20, 1);
  put32(sb + 32, 64);
  put32(sb + 40, 16);
  put32(sb + 56, 0xef53);
  put32(disk[2] + 8, 5);
  put32(di, 0x81a4);
  put32(di + 4, 274433);
  put32(di + 40 + 11 * 4, 19);
  put32(di + 40 + 12 * 4, 31);
  put32(disk[31], 23);
  put32(disk[31] + 255 * 4, 47);
  memmove(disk[19] + 1021, "end", 3);
  memmove(disk[23], "start", 5);
  disk[47][1023] = 'Z';
  struct ipc_msg m = {IPC_TOKEN_KERNEL | 1, 37, 4, {10, 12285, 3, 2}};
  check(m, "end");
  m.args[1] = 12288;
  m.args[2] = 5;
  check(m, "start");
  for(int i = 0; i < 5; i++){
    fail_block = (uint[]){1, 2, 6, 31, 23}[i];
    check(m, 0);
  }
  fail_block = 0;
  put32(disk[31], 64);
  check(m, 0);
  put32(disk[31], 0);
  check(m, "\0\0\0\0\0");
  m.args[1] = 274431;
  m.args[2] = 1;
  check(m, "Z");
  put32(di + 88, 64);
  check(m, 0);
  put32(di + 88, 0);
  check(m, "\0");
  m.args[1] = 274432;
  check(m, "\0"); // missing outer table
  put32(di + 92, 64);
  check(m, 0);
  put32(di + 92, 32);
  check(m, "\0"); // missing inner table
  put32(disk[32], 64);
  check(m, 0);
  put32(disk[32], 33);
  check(m, "\0"); // sparse data
  put32(disk[33], 64);
  check(m, 0);
  put32(disk[33], 23);
  check(m, "s");
  for(int i = 0; i < 3; i++){
    fail_block = (uint[]){32, 33, 23}[i];
    check(m, 0);
  }
  fail_block = 0;
  m.args[1]++;
  check(m, 0); // EOF
  put32(di + 4, 0xffffffff);
  put32(disk[32] + 4, 34);
  put32(disk[34] + 4 * 17, 23);
  m.args[1] = (268 + 256 + 17) * 1024;
  check(m, "s");
  m.args[1] = (268 + 256 * 256) * 1024;
  check(m, 0); // triple indirection is outside the supported layout
  m.args[1] = 0;
  check(m, "\0");
  put32(di + 40, 23);
  check(m, "s");
  put32(di + 40, 64);
  check(m, 0);
  put32(di + 40, 23);

  for(int i = 0; i < 4; i++){
    struct ipc_msg wide = m;
    wide.args[i] += 1UL << 32;
    check(wide, 0);
  }
  struct ipc_msg invalid = m;
  invalid.token = 1;
  check(invalid, 0);
  assert(!reads);
  cached_slices(m);
  m.args[2] = 0;
  check(m, 0);
  m.args[2] = 2;
  m.args[1] = 1023;
  check(m, 0);
  m.args[1] = 0;
  put32(di + 4, 1);
  check(m, 0);
  put32(di + 4, 2);
  put32(di, 0x41ed);
  check(m, 0);
  put32(di, 0x81a4);
  put32(disk[2] + 8, 63);
  check(m, 0);
  put32(disk[2] + 8, 5);
  put32(sb + 88, 256);
  memmove(disk[7] + 256, di, 128);
  check(m, "st");
  allocation_checks(disk[7] + 256);
  directory_checks(disk[7] + 256);
  put32(disk[7] + 256, 0x81a4);
  put32(sb + 56, 0);
  check(m, 0);
  m = (struct ipc_msg){IPC_TOKEN_KERNEL | 2, 37, 2, {23, 1, 3, 0}};
  check(m, "tar");
  fat32_checks();
  fat_cursor_cost();
  root_directory_checks();
  receipt_checks();
  printf("svcfs: PASS (xv6 indirect directory, ext2 double indirection, allocation, directory entries, FAT32 chain and LFN, holes, errors, STATUS)\n");
  return 0;
}
