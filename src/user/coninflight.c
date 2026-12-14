// Console acceptance for an exit while output is in flight.  The test
// build of svcconsole exits after writing the first two bytes of
// "KILLNOW"; the replacement generation must drain the rest exactly
// once.  An independent child keeps counting through a pipe while the
// console service is down.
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
  int p[2];
  if(pipe(p) < 0)
    exit(1);

  int child = fork();
  if(child == 0){
    close(p[0]);
    char c = 'x';
    for(int i = 0; i < 64; i++){
      if(write(p[1], &c, 1) != 1)
        exit(1);
      pause(1);
    }
    close(p[1]);
    exit(0);
  }
  close(p[1]);

  int old = svc_lookup(SVC_CONSOLE);
  if(old <= 0)
    exit(1);

  // Injected builds exit after writing "KI"; the tail stays buffered.
  write(1, "KILLNOW\n", 8);

  int now = findconsole(old);
  if(now < 0){
    printf("coninflight: no replacement\n");
    exit(1);
  }
  write(1, "RECOVERED\n", 10);
  printf("coninflight: old=%d new=%d\n", old, now);

  int status;
  if(wait(&status) != child || status != 0){
    printf("coninflight: counter failed\n");
    exit(1);
  }
  printf("coninflight: counter=64\n");

  printf("coninflight: PASS\n");
  exit(0);
}
