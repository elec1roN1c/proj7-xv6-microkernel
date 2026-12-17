#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "user/user.h"

static char data[4097];

static void
check(int fd)
{
  char buf[80];
  int n = read(fd, buf, sizeof(buf));
  if(n != 67 || memcmp(buf, data, 65) || buf[65] != 0 || buf[66] != '!' ||
     read(fd, buf, sizeof(buf)) != 0)
    exit(1);
}

static void
redirect(void)
{
  char input[4];
  fprintf(2, "input> ");
  if(read(0, input, sizeof(input)) != 3 || memcmp(input, "ok\n", 3))
    exit(1);

  data[65] = 0;
  int p[2];
  if(pipe(p) < 0)
    exit(1);
  fprintf(p[1], "%s%c!", data, 0);
  close(p[1]);
  check(p[0]);
  close(p[0]);

  int fd = open("fmt.tmp", O_CREATE | O_TRUNC | O_WRONLY);
  if(fd < 0)
    exit(1);
  fprintf(fd, "%s%c!", data, 0);
  close(fd);
  fd = open("fmt.tmp", O_RDONLY);
  check(fd);
  close(fd);
  unlink("fmt.tmp");
  printf("redirect PASS\n");
  exit(0);
}

int
main(int argc, char **argv)
{
  if(argc != 2)
    exit(1);
  for(int i = 0; i < 4095; i++)
    data[i] = 'a' + i % 26;
  data[4095] = '!';
  if(strcmp(argv[1], "test") == 0)
    redirect();
  int n = atoi(argv[1]);
  if(n != 1 && n != 64 && n != 4096)
    exit(1);
  char token;
  printf("READY\n");
  if(read(0, &token, 1) != 1 || token != '\n')
    exit(1);
  uint start = uptime();
  for(int i = 0; i < 4096; i += n){
    char saved = data[i+n];
    data[i+n] = 0;
    printf("%s", data+i);
    data[i+n] = saved;
  }
  printf("\nticks %d\n", uptime() - start);
  exit(0);
}
