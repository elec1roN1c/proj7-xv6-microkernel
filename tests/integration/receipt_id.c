// Same inode and range, intervening write through an older description.
#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "user/user.h"

int
main(int argc, char **argv)
{
  int a = open("left", O_RDWR), b = open("right", O_RDWR);
  if(argc != 2 || a < 0 || b < 0)
    exit(1);
  if(!strcmp(argv[1], "old")){
    char c;
    if(write(a, "a", 1) != 1 || write(b, "BBBB", 4) != 4)
      exit(1);
    printf("id saved\n");
    if(read(0, &c, 1) != 1 || write(a, "b", 1) != 1)
      exit(1);
  } else if(strcmp(argv[1], "new") || write(b, "CCCC", 4) != 4)
    exit(1);
  printf("id done\n");
  exit(0);
}
