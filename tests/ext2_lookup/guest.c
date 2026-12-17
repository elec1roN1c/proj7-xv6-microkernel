#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "kernel/stat.h"
#include "kernel/svc.h"
#include "user/user.h"

static void
check(int ok, char *where)
{
  if(!ok){
    printf("lookup FAIL %s\n", where);
    exit(1);
  }
}

static void
payload(char *path, char want)
{
  int fd = open(path, O_RDONLY);
  char b;
  check(fd >= 0 && read(fd, &b, 1) == 1 && b == want && close(fd) == 0, path);
}

int
main(int argc, char **argv)
{
  char *path = "/mnt/abcdefghijklmn";
  int old = svc_lookup(SVC_FS);
  payload(path, 'E');
  if(argc == 2){
    check(svc_lookup(SVC_FS) != old, "restart");
    for(int i = 0; i < 4; i++)
      check(open(path, O_RDONLY) == -1, "reply validation");
  }
  payload(path, 'E');
  payload("/mnt/abcdefghijklmnop", 'E');
  payload("/mnt/longalias12345", 'A');
  check(open("/mnt/not-here", O_RDONLY) == -1, "missing");
  payload("/mnt/sub/target", 'A');
  check(chdir("/mnt/sub") == 0, "cwd");
  payload("./target", 'A');
  payload("../abcdefghijklmn", 'E');
  check(chdir("/") == 0, "leave");
  payload("/mnt/../README", 'x');
  printf("lookup PASS\n");
  exit(0);
}
