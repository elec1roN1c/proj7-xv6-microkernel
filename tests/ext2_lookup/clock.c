// Test image only. uptime() normally has insufficient resolution for one open.
#include "kernel/types.h"
#include "kernel/riscv.h"

uint64
__wrap_sys_uptime(void)
{
#ifdef ARCH_LOONGARCH
  return __rdtime_d().dvalue;
#else
  return r_time();
#endif
}
