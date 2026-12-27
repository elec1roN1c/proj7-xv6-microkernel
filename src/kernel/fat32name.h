// SPDX-License-Identifier: BSD-2-Clause
// Name handling adapted from BUAA HandsoMeOS 41290d3, kernel/fat32.c. See src/NOTICE.md.
// Pure FAT name decoding shared by the service and kernel namespace operations.
#ifndef XV6_FAT32NAME_H
#define XV6_FAT32NAME_H

#define FAT32_ATTR_VOL   0x08
#define FAT32_ATTR_DIR   0x10
#define FAT32_ATTR_ARCH  0x20
#define FAT32_ATTR_LFN   0x0f

struct fat32_dirent {
  uchar name[11];
  uchar attr;
  uchar ntres;
  uchar crt_time_tenth;
  ushort crt_time;
  ushort crt_date;
  ushort access_date;
  ushort clus_hi;
  ushort write_time;
  ushort write_date;
  ushort clus_lo;
  uint size;
} __attribute__((packed));

static uint
fat32_first_cluster(struct fat32_dirent *de)
{
  return ((uint)de->clus_hi << 16) | de->clus_lo;
}

static int
fat32_is_valid_entry(struct fat32_dirent *de)
{
  if(de->name[0] == 0x00 || de->name[0] == 0xe5)
    return 0;
  if((de->attr & FAT32_ATTR_LFN) == FAT32_ATTR_LFN)
    return 0;
  if(de->attr & FAT32_ATTR_VOL)
    return 0;
  return 1;
}

static char
fat32_toupper(char c)
{
  if(c >= 'a' && c <= 'z')
    return c - 'a' + 'A';
  return c;
}

static int
fat32_name83(char *name, uchar out[11])
{
  int i, j;

  for(i = 0; i < 11; i++)
    out[i] = ' ';
  if(name[0] == 0)
    return -1;

  for(i = 0; name[i] && name[i] != '.'; i++){
    if(i >= 8 || name[i] == '/' || name[i] == ' ')
      return -1;
    out[i] = fat32_toupper(name[i]);
  }
  if(i == 0)
    return -1;

  if(name[i] == '.'){
    i++;
    for(j = 0; name[i]; i++, j++){
      if(j >= 3 || name[i] == '/' || name[i] == '.' || name[i] == ' ')
        return -1;
      out[8+j] = fat32_toupper(name[i]);
    }
    if(j == 0)
      return -1;
  }
  return 0;
}

#endif
