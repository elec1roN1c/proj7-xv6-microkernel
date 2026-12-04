#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "kernel/stat.h"
#include "user/user.h"

static struct fixture {
  const char *path;
  const char *head;
  const char *tail;
  int fd;
  uint ino;
  int pid;
} files[] = {
  { .path = "/pair-a", .head = "A123", .tail = "a456" },
  { .path = "/pair-b", .head = "B123", .tail = "b456" },
};

static void
check(int ok, const char *what)
{
  if(!ok){
    printf("pairread: FAIL pid=%d %s\n", getpid(), what);
    exit(1);
  }
}

static void
prepare(struct fixture *f)
{
  int fd = open(f->path, O_CREATE | O_TRUNC | O_WRONLY);
  check(fd >= 0, "create fixture");
  check(write(fd, f->head, 4) == 4 && write(fd, f->tail, 4) == 4, "write fixture");
  close(fd);
  f->fd = open(f->path, O_RDONLY);
  struct stat st;
  check(f->fd >= 0 && fstat(f->fd, &st) == 0 && st.type == T_FILE && st.size == 8,
        "open eight-byte fixture");
  f->ino = st.ino;
}

static void
reader(struct fixture *f, int start)
{
  int alias = dup(f->fd);
  check(alias >= 0, "duplicate descriptor");
  char bytes[4];
  check(read(start, bytes, 1) == 1, "start gate");
  close(start);
  check(read(f->fd, bytes, 4) == 4 && memcmp(bytes, f->head, 4) == 0, "first four bytes");
  check(read(alias, bytes, 4) == 4 && memcmp(bytes, f->tail, 4) == 0, "alias next four bytes");
  check(read(f->fd, bytes, 1) == 0, "shared EOF");
  close(alias);
  close(f->fd);
  exit(0);
}

int
main(int argc, char **argv)
{
  int reverse = argc == 2 && strcmp(argv[1], "reverse") == 0;
  check(argc == 1 || reverse, "usage: pairread [reverse]");
  prepare(&files[0]);
  prepare(&files[1]);
  check(files[0].ino != files[1].ino, "distinct inodes");
  int gate[2];
  check(pipe(gate) == 0, "start pipe");
  for(int n = 0; n < 2; n++){
    int i = reverse ? 1 - n : n;
    files[i].pid = fork();
    check(files[i].pid >= 0, "fork reader");
    if(files[i].pid == 0){
      close(gate[1]);
      close(files[1 - i].fd);
      reader(&files[i], gate[0]);
    }
  }
  close(gate[0]);
  close(files[0].fd);
  close(files[1].fd);
  check(write(gate[1], "go", 2) == 2, "release readers");
  close(gate[1]);

  int status, previous = -1;
  for(int i = 0; i < 2; i++){
    int pid = wait(&status);
    check((pid == files[0].pid || pid == files[1].pid) && pid != previous && status == 0,
          "reader exit");
    previous = pid;
  }
  for(int i = 0; i < 2; i++)
    printf("pairread: verified pid=%d ino=%d head=%s tail=%s eof=0\n",
           files[i].pid, files[i].ino, files[i].head, files[i].tail);
  printf("pairread: PASS\n");
  exit(0);
}
