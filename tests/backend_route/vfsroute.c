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

int
main(int argc, char **argv)
{
  check(argc == 4);
  char *path = argv[2];
  int dev = atoi(argv[3]);
  printf("route actors %d %d %d\n", getpid(), svc_lookup(SVC_FS), svc_lookup(SVC_BLOCK));
  if(strcmp(argv[1], "new") == 0){
    check(open(path, O_RDONLY) == -1);
    int fd = open_checked("create", path, O_CREATE | O_WRONLY, dev);
    write_checked("first-write", fd, "seedDATA", 8);
    close_checked("close-first", fd);
    read_checked(path, dev, "seedDATA");
    fd = open_checked("open-overwrite", path, O_WRONLY, dev);
    write_checked("overwrite", fd, "NEXT", 4);
    close_checked("close-overwrite", fd);
  } else {
    check(strcmp(argv[1], "cold") == 0);
    read_checked(path, dev, "NEXTDATA");
  }
  printf("route PASS\n");
  exit(0);
}
