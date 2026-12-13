#include "kernel/types.h"
#include "kernel/stat.h"
#include "kernel/fs.h"
#include "kernel/fcntl.h"
#include "user/user.h"

static char buf[BSIZE];

static void
check(int ok, char *step)
{
  if(!ok){
    printf("inodecheck: FAIL %s\n", step);
    exit(1);
  }
}

static void
seed(void)
{
  check(mkdir("meta") == 0, "mkdir");
  int fd = open("meta/file", O_CREATE | O_WRONLY);
  check(fd >= 0, "create");
  for(int i = 0; i <= NDIRECT; i++){
    memset(buf, 'a' + i, sizeof(buf));
    check(write(fd, buf, sizeof(buf)) == sizeof(buf), "allocate");
  }
  check(close(fd) == 0, "close");
  check(link("meta/file", "meta/alias") == 0, "link");
  fd = open("meta/alias", O_WRONLY);
  check(fd >= 0 && write(fd, "NEXT", 4) == 4 && close(fd) == 0, "overwrite");

  // Like usertests badwrite, fail copyin after bmap allocates a block.
  fd = open("meta/empty", O_CREATE | O_WRONLY);
  struct stat st;
  check(fd >= 0 && write(fd, (char*)0xffffffffffL, 1) == -1, "failed write");
  check(fstat(fd, &st) == 0 && st.size == 0, "unchanged size");
  printf("inodecheck: empty %d\n", st.ino);
  check(close(fd) == 0, "close empty");
}

static void
truncate_file(void)
{
  struct stat st;
  int fd = open("meta/file", O_RDONLY);
  check(fd >= 0 && fstat(fd, &st) == 0 && st.nlink == 2 &&
        st.size == (NDIRECT + 1) * BSIZE, "persistent size and links");
  for(int i = 0; i <= NDIRECT; i++){
    check(read(fd, buf, sizeof(buf)) == sizeof(buf), "read full block");
    for(int j = 0; j < BSIZE; j++)
      check(buf[j] == (i == 0 && j < 4 ? "NEXT"[j] : 'a' + i), "payload");
  }
  check(read(fd, buf, 1) == 0 && close(fd) == 0, "EOF");
  check(unlink("meta/file") == 0, "unlink");
  fd = open("meta/alias", O_TRUNC | O_WRONLY);
  check(fd >= 0 && fstat(fd, &st) == 0 && st.size == 0 && st.nlink == 1, "truncate");
  printf("inodecheck: truncated %d\n", st.ino);
  check(close(fd) == 0, "close truncated");
}

int
main(int argc, char **argv)
{
  check(argc == 2, "arguments");
  if(strcmp(argv[1], "seed") == 0){
    seed();
  } else if(strcmp(argv[1], "truncate") == 0){
    truncate_file();
  } else if(strcmp(argv[1], "regrow") == 0){
    check(open("meta/file", O_RDONLY) < 0, "removed name");
    int fd = open("meta/alias", O_RDWR);
    check(fd >= 0 && read(fd, buf, 1) == 0 && write(fd, "again", 5) == 5 &&
          close(fd) == 0, "regrow");
    check(unlink("meta/empty") == 0, "free empty");
  } else {
    check(strcmp(argv[1], "verify") == 0, "phase");
    int fd = open("meta/alias", O_RDONLY);
    check(fd >= 0 && read(fd, buf, sizeof(buf)) == 5 && memcmp(buf, "again", 5) == 0 &&
          read(fd, buf, 1) == 0 && close(fd) == 0, "cold regrowth");
    check(unlink("meta/alias") == 0 && unlink("meta") == 0, "remove directory");
  }
  uptime();
  printf("inodecheck: PASS %s\n", argv[1]);
  exit(0);
}
