orphan_dir := $(dir $(lastword $(MAKEFILE_LIST)))
$K/orphan_stop.o: $(orphan_dir)stop.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

$K/kernel-orphan: $(OBJS) $K/orphan_stop.o $(KERNEL_LD)
	$(LD) $(LDFLAGS) --wrap=sys_getpid --wrap=hal_disk_rw -T $(KERNEL_LD) -o $@ $(OBJS) $K/orphan_stop.o
