cache_dir := $(dir $(lastword $(MAKEFILE_LIST)))
$K/readcount.o: $(cache_dir)readcount.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

$K/kernel-readcount: $(OBJS) $K/readcount.o $(KERNEL_LD)
	$(LD) $(LDFLAGS) --wrap=sys_fs_read_block --wrap=sys_uptime --wrap=kipc_call_buf -T $(KERNEL_LD) -o $@ $(OBJS) $K/readcount.o
