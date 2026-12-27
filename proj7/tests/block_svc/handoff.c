// Test-only link wrapper. Before scheduling any service, model an interrupt
// on hart 0 followed by a driver acknowledgement on each possible hart.
#include "types.h"
#include "param.h"
#include "memlayout.h"
#include "riscv.h"
#include "defs.h"

void __real_scheduler(void) __attribute__((noreturn));
static int handoff, line;

static void
probe(int irq)
{
  uint64 bit = 1UL << irq;
  volatile uint64 *mask = (volatile uint64*)LS7A_INT_MASK_REG;
  line = irq;
  for(int cpu = 0; cpu < 8; cpu++){
    hal_irq_mask(irq, 1);
    int stopped = (*mask & bit) != 0;
    if(cpu == 0)
      hal_irq_mask(irq, 0);
    else {
      __atomic_store_n(&handoff, cpu, __ATOMIC_RELEASE);
      while(__atomic_load_n(&handoff, __ATOMIC_ACQUIRE) != 0)
        ;
    }
    int open = (*mask & bit) == 0;
    int enabled = (iocsr_readq(LOONGARCH_IOCSR_EXTIOI_EN_BASE) & bit) != 0;
    printf("irqhandoff line=%d hart=%d stopped=%d open=%d enabled=%d\n",
           irq, cpu, stopped, open, enabled);
    // Repair the control image from hart 0 before the next independent trial.
    hal_irq_mask(irq, 0);
  }
}

void
__wrap_scheduler(void)
{
  intr_off();
  int cpu = cpuid();
  if(cpu == 0){
    probe(VIRTIO0_IRQ);
    probe(UART0_IRQ);
    __atomic_store_n(&handoff, -1, __ATOMIC_RELEASE);
  } else {
    for(;;){
      int target = __atomic_load_n(&handoff, __ATOMIC_ACQUIRE);
      if(target == -1)
        break;
      if(cpu == target){
        hal_irq_mask(line, 0);
        __atomic_store_n(&handoff, 0, __ATOMIC_RELEASE);
      }
    }
  }
  __real_scheduler();
}
