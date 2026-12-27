probe_dir := $(dir $(lastword $(MAKEFILE_LIST)))
$K/probe_reply.o: $(probe_dir)probe_reply.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

$K/kernel-probe: $(OBJS) $K/probe_reply.o $(KERNEL_LD)
	$(LD) $(LDFLAGS) --wrap=sys_ipc_reply -T $(KERNEL_LD) -o $@ $(OBJS) $K/probe_reply.o
