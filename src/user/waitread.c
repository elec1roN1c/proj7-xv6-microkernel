// Console acceptance: a reader blocked in read(0) when the console
// service dies must stay blocked, survive the replacement, and return
// the next typed line with its bytes intact.
#include "kernel/types.h"
#include "kernel/svc.h"
#include "user/user.h"

static int
findconsole(int old)
{
  for(int i = 0; i < 300; i++){
    int pid = svc_lookup(SVC_CONSOLE);
    if(pid > 0 && pid != old)
      return pid;
    pause(1);
  }
  return -1;
}

int
main(void)
{
  int old = svc_lookup(SVC_CONSOLE);
  if(old <= 0)
    exit(1);

  int child = fork();
  if(child == 0){
    char buf[64];
    int n = read(0, buf, sizeof(buf));
    if(n <= 0)
      exit(1);
    write(1, "waitread: got ", 14);
    write(1, buf, n);
    exit(0);
  }

  if(kill(old) < 0){
    printf("waitread: kill failed\n");
    exit(1);
  }
  int now = findconsole(old);
  if(now < 0){
    printf("waitread: no replacement\n");
    exit(1);
  }
  printf("waitread: killed=%d now=%d\n", old, now);

  int status;
  if(wait(&status) != child || status != 0){
    printf("waitread: child failed\n");
    exit(1);
  }
  printf("waitread: PASS\n");
  exit(0);
}
