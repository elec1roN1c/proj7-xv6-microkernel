slotdir := $(dir $(lastword $(MAKEFILE_LIST)))
$K/slotcount.o: $(slotdir)slotcount.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

$K/kernel-slotcount: $(OBJS) $K/slotcount.o $(KERNEL_LD)
	$(LD) $(LDFLAGS) --wrap=acquire --wrap=sys_uptime --wrap=kipc_call_buf -T $(KERNEL_LD) -o $@ $(OBJS) $K/slotcount.o
