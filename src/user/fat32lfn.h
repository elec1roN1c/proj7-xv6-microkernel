// SPDX-License-Identifier: BSD-2-Clause
// Adapted from BUAA HandsoMeOS 41290d3, kernel/fat32.c. See src/NOTICE.md.
#ifndef XV6_USER_FAT32LFN_H
#define XV6_USER_FAT32LFN_H

static char
fat32_tolower(char c)
{
  if(c >= 'A' && c <= 'Z')
    return c - 'A' + 'a';
  return c;
}

// ---- FAT32 long file name (LFN) read support ----
// Only lookup and directory listing understand LFN chains; create and
// unlink stay on 8.3 short names.  The xv6 namespace truncates path
// components to DIRSIZ characters, so assembling the first DIRSIZ
// characters of a long name is sufficient: names that fit match
// exactly (case-insensitive, per the FAT rules), longer ones follow
// the same truncated-alias rule as the ext2 backend.

struct fat32_lfn {
  int expect;            // next fragment sequence expected, 0 = no chain
  int ready;             // a complete chain waits for its short entry
  uchar cksum;           // checksum shared by all fragments
  int endpos;            // name length; > DIRSIZ means "longer than DIRSIZ"
  char name[DIRSIZ];
};

static uchar
fat32_lfn_checksum(uchar *name83)
{
  uchar sum = 0;
  int i;

  for(i = 0; i < 11; i++)
    sum = ((sum & 1) << 7) + (sum >> 1) + name83[i];
  return sum;
}

static ushort
fat32_lfn_char(struct fat32_dirent *de, int i)
{
  // the 13 UTF-16LE characters of a fragment live at byte offsets
  // 1..10, 14..25 and 28..31
  static const uchar off[13] = { 1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30 };
  uchar *p = (uchar*)de;

  return p[off[i]] | (p[off[i] + 1] << 8);
}

static void
fat32_lfn_reset(struct fat32_lfn *st)
{
  st->expect = 0;
  st->ready = 0;
}

// Feed one LFN fragment (attr 0x0F directory entry) into the assembly
// state.  Fragments of one name are stored in reverse order on disk.
static void
fat32_lfn_feed(struct fat32_lfn *st, struct fat32_dirent *de)
{
  int seq, i, pos;
  ushort w;

  seq = de->name[0] & 0x3F;
  if(seq < 1 || seq > 20 || (de->name[0] & 0x80)){
    fat32_lfn_reset(st);
    return;
  }
  if(de->name[0] & 0x40){
    // logically last fragment, stored first: starts a new chain
    st->expect = seq;
    st->ready = 0;
    st->cksum = de->crt_time_tenth;
    st->endpos = seq * 13;
    for(i = 0; i < DIRSIZ; i++)
      st->name[i] = 0;
  } else if(st->expect == 0 || seq != st->expect || de->crt_time_tenth != st->cksum){
    fat32_lfn_reset(st);        // out of order or checksum mismatch
    return;
  }

  for(i = 0; i < 13; i++){
    pos = (seq - 1) * 13 + i;
    w = fat32_lfn_char(de, i);
    if(w == 0x0000 || w == 0xFFFF){
      if(pos < st->endpos)
        st->endpos = pos;       // terminator or padding
      continue;
    }
    if(pos < DIRSIZ && pos < st->endpos)
      st->name[pos] = w < 0x80 ? w : '?';
  }

  if(seq == 1)
    st->ready = 1;              // chain complete
  else
    st->expect = seq - 1;
}

// Consult the assembled chain when its short-name entry shows up.
// Returns 1 and copies the (truncated) long name when the chain is
// complete and its checksum matches this entry's 8.3 name.
static int
fat32_lfn_take(struct fat32_lfn *st, struct fat32_dirent *de,
               char *name, int *len)
{
  int ok;

  ok = st->ready && st->cksum == fat32_lfn_checksum(de->name);
  if(ok){
    for(int i = 0; i < DIRSIZ; i++)
      name[i] = st->name[i];
    *len = st->endpos;
  }
  fat32_lfn_reset(st);
  return ok;
}

static int
fat32_lfn_match(char *query, int qlen, char *lname, int llen)
{
  int i;

  if(llen <= DIRSIZ){
    if(qlen != llen)            // exact match for names that fit
      return 0;
  } else {
    if(qlen != DIRSIZ)          // longer name: truncated-alias only
      return 0;
    llen = DIRSIZ;
  }
  for(i = 0; i < llen; i++)
    if(fat32_tolower(query[i]) != fat32_tolower(lname[i]))
      return 0;
  return 1;
}

static int
fat32_namelen(char *name)
{
  int len;

  for(len = 0; len < DIRSIZ && name[len]; len++)
    ;
  return len;
}

#endif
