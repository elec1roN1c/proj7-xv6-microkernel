#include "kernel/types.h"
#include "kernel/stat.h"
#include "kernel/fcntl.h"
#include "kernel/svc.h"
#include "user/user.h"

static void
check(int ok)
{
  if(!ok){
    printf("route FAIL\n");
    exit(1);
  }
}

static void
begin(char *phase)
{
  printf("route begin %s\n", phase);
}

static void
end(int rc)
{
  printf("route end %d\n", rc);
}

static int
open_checked(char *phase, char *path, int flags, int dev)
{
  begin(phase);
  int fd = open(path, flags);
  check(fd >= 0);
  end(fd);
  struct stat st;
  check(fstat(fd, &st) == 0 && st.dev == dev && st.type == T_FILE);
  printf("route inode %d %d\n", st.dev, st.ino);
  return fd;
}

static void
close_checked(char *phase, int fd)
{
  begin(phase);
  int rc = close(fd);
  check(rc == 0);
  end(rc);
}

static void
write_checked(char *phase, int fd, char *text, int n)
{
  begin(phase);
  int rc = write(fd, text, n);
  check(rc == n);
  end(rc);
}

static void
read_checked(char *path, int dev, char *expected)
{
  int fd = open_checked("reopen", path, O_RDONLY, dev);
  char buf[16];
  begin("read");
  int rc = read(fd, buf, sizeof(buf));
  check(rc == 8 && memcmp(buf, expected, 8) == 0);
  end(rc);
  begin("eof");
  rc = read(fd, buf, 1);
  check(rc == 0);
  end(rc);
  close_checked("close-read", fd);
}

// The mkfat32 fixture uses 512-byte clusters. Interleave allocations so
// successive clusters of this file cannot be read as a contiguous range.
static char
fat_byte(int offset)
{
  return 'a' + (offset / 512 * 7 + offset % 512 % 17) % 26;
}

static void
fat_seed(void)
{
  char buf[512];
  int fd = open("/rtmnt/cross.bin", O_CREATE | O_WRONLY);
  int gap = open("/rtmnt/gap.bin", O_CREATE | O_WRONLY);
  check(fd >= 0 && gap >= 0);
  for(int i = 0; i < 3; i++){
    for(int j = 0; j < sizeof(buf); j++)
      buf[j] = fat_byte(i * 512 + j);
    int n = i == 2 ? 16 : sizeof(buf);
    check(write(fd, buf, n) == n);
    check(write(gap, buf, sizeof(buf)) == sizeof(buf));
  }
  check(close(gap) == 0 && close(fd) == 0);

  fd = open("/rtmnt/cross.bin", O_RDWR);
  check(fd >= 0 && read(fd, buf, 509) == 509);
  int alias = dup(fd);
  check(alias >= 0);
  write_checked("cross-write", alias, "BOUNDARY", 8);
  check(read(fd, buf, 1) == 1 && buf[0] == fat_byte(517));
  check(close(alias) == 0 && close(fd) == 0);
}

static void
fat_cross(void)
{
  char buf[530];
  int fd = open("/rtmnt/cross.bin", O_RDONLY);
  check(fd >= 0);
  int alias = dup(fd);
  check(alias >= 0 && read(fd, buf, 509) == 509);
  for(int i = 0; i < 509; i++)
    check(buf[i] == fat_byte(i));
  begin("cross");
  int n = read(alias, buf, 522);
  check(n == 522);
  for(int i = 0; i < n; i++)
    check(buf[i] == (i < 8 ? "BOUNDARY"[i] : fat_byte(509 + i)));
  end(n);
  begin("tail");
  n = read(fd, buf, sizeof(buf));
  check(n == 9);
  for(int i = 0; i < n; i++)
    check(buf[i] == fat_byte(1031 + i));
  end(n);
  begin("cross-eof");
  check(read(alias, buf, 1) == 0);
  end(0);
  check(close(alias) == 0 && close(fd) == 0);
  fd = open("/rtmnt/gap.bin", O_RDONLY);
  check(fd >= 0 && read(fd, buf, 512) == 512);
  for(int i = 0; i < 512; i++)
    check(buf[i] == fat_byte(i));
  check(close(fd) == 0);
}

static int
replacement(int old)
{
  for(int i = 0; i < 100; i++){
    int pid = svc_lookup(SVC_FS);
    if(pid > 0 && pid != old){
      printf("mutation replacement %d %d\n", old, pid);
      return pid;
    }
    pause(1);
  }
  check(0);
  return -1;
}

static void
create_exit(char *path, int dev)
{
  int fs = svc_lookup(SVC_FS);
  check(fs > 0 && open(path, O_CREATE | O_RDWR) == -1);
  fs = replacement(fs);
  check(open(path, O_RDONLY) == -1);
  int fd = open_checked("create", path, O_CREATE | O_RDWR, dev);
  fs = replacement(fs);
  int alias = dup(fd);
  check(alias >= 0 && write(fd, "seedDATA", 8) == -1);
  fs = replacement(fs);
  struct stat st;
  check(fstat(fd, &st) == 0 && st.size == 0);
  write_checked("first-write", alias, "seedDATA", 8);
  replacement(fs);
  char buf[1];
  check(read(fd, buf, 1) == 0 && close(alias) == 0 && close(fd) == 0);
  read_checked(path, dev, "seedDATA");
}

int
main(int argc, char **argv)
{
  check(argc == 4);
  char *path = argv[2];
  int dev = atoi(argv[3]);
  printf("route actors %d %d %d\n", getpid(), svc_lookup(SVC_FS), svc_lookup(SVC_BLOCK));
  if(strcmp(argv[1], "create-exit") == 0){
    create_exit(path, dev);
  } else if(strcmp(argv[1], "seed-only") == 0){
    // Use a relative path to catch accidental resolution in svcfs's cwd.
    if(dev != 1)
      check(chdir("/rtmnt") == 0);
    check(open("rt.bin", O_RDONLY) == -1);
    int fd = open_checked("create", "rt.bin", O_CREATE | O_RDWR, dev);
    int alias = dup(fd);
    char buf[8];
    check(alias >= 0 && write(fd, "x", 0) == 0);
    write_checked("first-write", fd, "seedDATA", 8);
    check(read(alias, buf, 1) == 0 && close(alias) == 0);
    close_checked("close-first", fd);
    read_checked(path, dev, "seedDATA");
  } else if(strcmp(argv[1], "seed-cold") == 0){
    read_checked(path, dev, "seedDATA");
  } else if(strcmp(argv[1], "new") == 0){
    check(open(path, O_RDONLY) == -1);
    int fd = open_checked("create", path, O_CREATE | O_WRONLY, dev);
    write_checked("first-write", fd, "seedDATA", 8);
    close_checked("close-first", fd);
    read_checked(path, dev, "seedDATA");
    fd = open_checked("open-overwrite", path, O_RDWR, dev);
    int alias = dup(fd);
    check(alias >= 0);
    write_checked("overwrite", fd, "NEXT", 4);
    char rest[8];
    check(read(alias, rest, sizeof(rest)) == 4 && memcmp(rest, "DATA", 4) == 0);
    check(read(alias, rest, 1) == 0 && close(alias) == 0);
    close_checked("close-overwrite", fd);
  } else if(strcmp(argv[1], "fat-seed") == 0){
    check(dev == 3);
    fat_seed();
  } else if(strcmp(argv[1], "fat-cross") == 0){
    check(dev == 3);
    fat_cross();
  } else {
    check(strcmp(argv[1], "cold") == 0);
    read_checked(path, dev, "NEXTDATA");
  }
  printf("route PASS\n");
  exit(0);
}
