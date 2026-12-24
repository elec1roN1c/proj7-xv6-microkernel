lookup_dir := $(dir $(lastword $(MAKEFILE_LIST)))
UPROGS += user/_lookup
fs.img: user/_lookup
user/_lookup: private LDFLAGS += --strip-debug

$K/lookup_probe.o: $(lookup_dir)probe.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

$K/kernel-lookup: $(OBJS) $K/lookup_probe.o $(KERNEL_LD)
	$(LD) $(LDFLAGS) -T $(KERNEL_LD) --wrap=kipc_call --wrap=vfs_lookup --wrap=sys_fs_read_block --wrap=sys_ipc_reply --wrap=sys_ipc_data -o $@ $(OBJS) $K/lookup_probe.o

$K/depth_clock.o: $(lookup_dir)clock.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

$K/kernel-depth: $(OBJS) $K/depth_clock.o $(KERNEL_LD)
	$(LD) $(LDFLAGS) -T $(KERNEL_LD) --wrap=sys_uptime -o $@ $(OBJS) $K/depth_clock.o
