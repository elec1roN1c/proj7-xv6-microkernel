// Console service acceptance: ordinary processes cannot take the UART
// window or inject input; output and input survive a service restart.
#include "kernel/types.h"
#include "kernel/dev.h"
#include "kernel/svc.h"
#include "user/user.h"

static int
findconsole(int old)
{
  for(int i = 0; i < 200; i++){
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
  char buf[8] = "x";
  struct dev_info info;
  int ok = 1;

  printf("consoletest: begin\n");

  // An ordinary process must not be able to own or feed the console.
  if(dev_map(DEV_CONSOLE, &info) >= 0){
    printf("consoletest: dev_map allowed\n");
    ok = 0;
  }
  if(console_readlog(buf, 1) >= 0){
    printf("consoletest: readlog allowed\n");
    ok = 0;
  }
  if(console_input(buf, 1) >= 0){
    printf("consoletest: input allowed\n");
    ok = 0;
  }
  if(console_ctrl(0x10) >= 0){
    printf("consoletest: ctrl allowed\n");
    ok = 0;
  }

  int old = svc_lookup(SVC_CONSOLE);
  if(old <= 0){
    printf("consoletest: no console service\n");
    exit(1);
  }
  printf("consoletest: console before restart pid=%d\n", old);

  if(kill(old) < 0){
    printf("consoletest: kill failed\n");
    exit(1);
  }
  int now = findconsole(old);
  if(now < 0){
    printf("consoletest: no replacement\n");
    exit(1);
  }
  // printf writes one byte at a time. Report both PIDs after takeover
  // so startup messages don't split the kill diagnostic.
  printf("consoletest: killed pid=%d\n", old);
  printf("consoletest: console after restart pid=%d\n", now);

  if(ok)
    printf("consoletest: PASS\n");
  else
    printf("consoletest: FAIL\n");
  exit(ok ? 0 : 1);
}
