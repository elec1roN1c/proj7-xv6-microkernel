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

static void
seed(char *path, char byte)
{
  int fd = open(path, O_CREATE | O_WRONLY);
  check(fd >= 0 && write(fd, &byte, 1) == 1 && close(fd) == 0, path);
}

static void
root(int fault)
{
  if(!fault){
    check(mkdir("/lookdir") == 0, "root mkdir");
    seed("/lookdir/a", 'R');
    char alias[] = "/lookdir/aa";
    for(int i = 0; i < 62; i++){
      alias[9] = 'a' + i / 26;
      alias[10] = 'a' + i % 26;
      check(link("/lookdir/a", alias) == 0, "span root directory blocks");
    }
    seed("/lookdir/abcdefghijklmn", 'T');
    check(unlink("/lookdir/aa") == 0, "root unlink");
  }
  int old = svc_lookup(SVC_FS);
  payload("/README", 'x');
  if(fault){
    check(svc_lookup(SVC_FS) != old, "root restart");
    for(int i = 0; i < 4; i++)
      check(open("/README", O_RDONLY) == -1, "root reply validation");
  }
  payload("/lookdir/abcdefghijklmnop", 'T');
  check(chdir("/lookdir") == 0, "root cwd");
  payload("./a", 'R');
  check(open("aa", O_RDONLY) == -1, "root missing");
  payload("../README", 'x');
  printf("rootlookup PASS\n");
}

static void
fat(int fault)
{
  char *path = "/fat/longfilename.txt";
  if(!fault){
    check(mkdir("/fat/sub") == 0, "sub");
    char item[] = "/fat/sub/a";
    for(int i = 0; i < 15; i++){
      item[9] = 'a' + i;
      seed(item, 'a' + i);
    }
    payload("/fat/sub/O", 'o');
    check(unlink(item) == 0 && open(item, O_RDONLY) == -1, "deleted");
    seed(item, 'Z');
  }
  int old = svc_lookup(SVC_FS);
  payload(path, 'f');
  if(fault){
    check(svc_lookup(SVC_FS) != old, "fat restart");
    for(int i = 0; i < 5; i++)
      check(open(path, O_RDONLY) == -1, "fat reply validation");
  }
  payload("/fat/LoNgFi~1.TxT", 'f');
  payload("/fat/sHoRtLoNg.TxT", 'f');
  check(open("/fat/absent", O_RDONLY) == -1, "fat missing");
  payload("/fat/SUB/O", 'Z');
  payload("/fat/sub/a", 'a');
  printf("fatlookup PASS\n");
}

static void
walk(void)
{
  char *files[] = {"/lookdir/w", "/mnt/sub/w", "/fat/sub/w"};
  int modes[] = {O_RDWR, O_WRONLY, O_WRONLY | O_TRUNC};
  for(int i = 0; i < 3; i++){
    seed(files[i], 'w');
    for(int j = 0; j < 3; j++){
      int fd = open(files[i], modes[j]);
      struct stat st;
      check(fd >= 0 && fstat(fd, &st) == 0 && st.size == (j < 2), files[i]);
      check(close(fd) == 0, "close");
    }
    check(unlink(files[i]) == 0, "unlink");
  }
  check(mkdir("/lookdir/sub") == 0, "mkdir");
  check(chdir("/lookdir/sub") == 0, "chdir");
  check(link("/lookdir/a", "/lookdir/sub/b") == 0, "link");
  check(mknod("/lookdir/sub/tty", 1, 0) == 0, "mknod");
  char *args[] = {"echo", "walk", "PASS", 0};
  exec("/echo", args);
  check(0, "exec");
}

int
main(int argc, char **argv)
{
  if(argc == 2 && strcmp(argv[1], "walk") == 0)
    walk();
  if(argc == 2 && strcmp(argv[1], "invalidate") == 0){
    char *keys[] = {"/key", "/mnt/key", "/fat/key"};
    char *other[] = {"/other", "/mnt/other", "/fat/other"};
    for(int i = 0; i < 3; i++){
      seed(keys[i], 'X');
      payload(keys[i], 'X');
      check(unlink(keys[i]) == 0, "remove cached name");
      seed(other[i], 'O'); // consume the freed slot
      check(open(keys[i], O_RDONLY) == -1, "deleted name");
      seed(keys[i], 'Y');
      payload(keys[i], 'Y');
      payload(other[i], 'O');
      check(unlink(keys[i]) == 0 && unlink(other[i]) == 0, "cleanup");
    }
    payload("/mnt/abcdefghijklmn", 'E');
    payload("/fat/longfilename.txt", 'f');
    check(umount("/mnt") == 0 && umount("/fat") == 0, "unmount");
    check(mount("ext2", "/mnt", 4) < 0 && mount("fat32", "/fat", 2) < 0, "invalid volume");
    check(mount("ext2", "/mnt", 2) == 0 && mount("fat32", "/fat", 3) == 0, "remount");
    payload("/mnt/abcdefghijklmn", 'E');
    payload("/fat/longfilename.txt", 'f');
    printf("invalidate PASS\n");
    exit(0);
  }
  if(argc >= 2 && strcmp(argv[1], "root") == 0){
    root(argc == 3);
    exit(0);
  }
  if(argc >= 2 && strcmp(argv[1], "fat") == 0){
    fat(argc == 3);
    exit(0);
  }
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
