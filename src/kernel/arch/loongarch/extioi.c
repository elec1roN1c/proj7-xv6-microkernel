// Based on the BUAA HandsoMeOS 41290d3 port derived from xv6-loongarch-exp. See src/NOTICE.md.
#include "types.h"
#include "param.h"
#include "memlayout.h"
#include "loongarch.h"
#include "defs.h"

void extioi_init(void)
{
    iocsr_writeq((0x1UL << UART0_IRQ) | (0x1UL << VIRTIO0_IRQ),
                 LOONGARCH_IOCSR_EXTIOI_EN_BASE);

    iocsr_writeq(0x01UL,LOONGARCH_IOCSR_EXTIOI_MAP_BASE);

    iocsr_writeq(0x10000UL,LOONGARCH_IOCSR_EXTIOI_ROUTE_BASE);

    iocsr_writeq(0x1,LOONGARCH_IOCSR_EXRIOI_NODETYPE_BASE);
}

void
extioiinit(void)
{
    extioi_init();
}

uint64
extioi_claim(void)
{
    return iocsr_readq(LOONGARCH_IOCSR_EXTIOI_ISR_BASE);
}

void extioi_complete(uint64 irq)
{
    iocsr_writeq(irq, LOONGARCH_IOCSR_EXTIOI_ISR_BASE);
}

void extioi_mask(uint64 irq)
{
    uint64 en = iocsr_readq(LOONGARCH_IOCSR_EXTIOI_EN_BASE);
    iocsr_writeq(en & ~irq, LOONGARCH_IOCSR_EXTIOI_EN_BASE);
}

void extioi_unmask(uint64 irq)
{
    uint64 en = iocsr_readq(LOONGARCH_IOCSR_EXTIOI_EN_BASE);
    iocsr_writeq(en | irq, LOONGARCH_IOCSR_EXTIOI_EN_BASE);
}
