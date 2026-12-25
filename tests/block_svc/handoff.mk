irqdir := $(dir $(lastword $(MAKEFILE_LIST)))
$K/handoff.o: $(irqdir)handoff.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

$K/kernel-handoff: $(OBJS) $K/handoff.o $(KERNEL_LD)
	$(LD) $(LDFLAGS) --wrap=scheduler -T $(KERNEL_LD) -o $@ $(OBJS) $K/handoff.o
