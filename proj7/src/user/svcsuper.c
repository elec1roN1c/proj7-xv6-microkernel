#include "kernel/types.h"
#include "kernel/svc.h"
#include "user/user.h"

// Only the restart decision lives here. Kernel state retains deaths when this
// process is restarted while an event or a delay is in progress.
int
main(void)
{
  uint last[SVC_ROLE_MAX + 1] = {0};
  int delay[SVC_ROLE_MAX + 1] = {0};
  if(svc_ready() < 0)
    exit(1);

  for(;;){
    int role = svc_event();
    if(role < 1 || role > SVC_ROLE_MAX)
      exit(1);
    uint now = uptime();
    if(delay[role] && now - last[role] < 50){
      pause(delay[role]);
      if(delay[role] < 8)
        delay[role] *= 2;
    } else {
      delay[role] = 1;
    }
    if(svc_restart(role) < 0)
      exit(1);
    last[role] = uptime();
  }
}
