// Same bytes, same user binary on all three kernels for one architecture.
#include "kernel/types.h"
#include "user/user.h"

static char data[4096];

int
main(int argc, char **argv)
{
  int chunk = argc == 2 ? atoi(argv[1]) : 0;
  if(chunk != 1 && chunk != 32 && chunk != 256)
    exit(1);
  for(int i = 0; i < sizeof(data); i++)
    data[i] = 'a' + i % 26;
  data[sizeof(data)-1] = '!';

  char token;
  if(write(1, "READY\n", 6) != 6 || read(0, &token, 1) != 1 || token != '\n')
    exit(1);
  uint start = uptime();
  for(int i = 0; i < sizeof(data); i += chunk)
    if(write(1, data+i, chunk) != chunk)
      exit(1);
  uint elapsed = uptime() - start;
  printf("\nticks %d\n", elapsed);
  exit(0);
}
