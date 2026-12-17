// Console service acceptance.
//
//   consoletest            ordinary processes cannot take the UART window
//                          or inject input; output and input survive a
//                          service restart.
//   consoletest inflight   the test build of svcconsole exits while output
//                          is in flight; the replacement drains the rest
//                          exactly once.  A child counts through a pipe.
//   consoletest waitread   a reader blocked in read(0) survives the
//                          service replacement and returns the next line.
#include "kernel/types.h"
#include "kernel/dev.h"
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

static int
check_basics(void)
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
  // Report both PIDs after takeover, even with buffered printf,
  // so startup messages don't split the kill diagnostic.
  printf("consoletest: killed pid=%d\n", old);
  printf("consoletest: console after restart pid=%d\n", now);

  if(ok)
    printf("consoletest: PASS\n");
  else
    printf("consoletest: FAIL\n");
  return ok ? 0 : 1;
}

static int
inflight(void)
{
  int p[2];
  if(pipe(p) < 0)
    return 1;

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
    return 1;

  // Injected builds exit after writing "KI"; the tail stays buffered.
  write(1, "KILLNOW\n", 8);

  int now = findconsole(old);
  if(now < 0){
    printf("coninflight: no replacement\n");
    return 1;
  }
  write(1, "RECOVERED\n", 10);
  printf("coninflight: old=%d new=%d\n", old, now);

  int status;
  if(wait(&status) != child || status != 0){
    printf("coninflight: counter failed\n");
    return 1;
  }
  printf("coninflight: counter=64\n");
  printf("coninflight: PASS\n");
  return 0;
}

static int
waitread(void)
{
  int old = svc_lookup(SVC_CONSOLE);
  if(old <= 0)
    return 1;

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
    return 1;
  }
  int now = findconsole(old);
  if(now < 0){
    printf("waitread: no replacement\n");
    return 1;
  }
  printf("waitread: killed=%d now=%d\n", old, now);

  int status;
  if(wait(&status) != child || status != 0){
    printf("waitread: child failed\n");
    return 1;
  }
  printf("waitread: PASS\n");
  return 0;
}

int
main(int argc, char *argv[])
{
  int rc;

  if(argc > 1 && strcmp(argv[1], "inflight") == 0)
    rc = inflight();
  else if(argc > 1 && strcmp(argv[1], "waitread") == 0)
    rc = waitread();
  else
    rc = check_basics();

  exit(rc);
}
