route_dir := $(dir $(lastword $(MAKEFILE_LIST)))
UPROGS += user/_vfsroute
fs.img: user/_vfsroute
user/_vfsroute: private LDFLAGS += --strip-debug

$K/routetrace.o: $(route_dir)trace.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

$K/kernel-route: $(OBJS) $K/routetrace.o $(KERNEL_LD)
	$(LD) $(LDFLAGS) -T $(KERNEL_LD) --wrap=sys_ipc_recv --wrap=kipc_guarded --wrap=ext2_file_read_block -o $@ $(OBJS) $K/routetrace.o

$K/createexit.o: $(route_dir)create_exit.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

$K/kernel-create-exit: $(OBJS) $K/routetrace.o $K/createexit.o $(KERNEL_LD)
	$(LD) $(LDFLAGS) -T $(KERNEL_LD) --wrap=sys_ipc_recv --wrap=kipc_guarded --wrap=ext2_file_read_block --wrap=sys_fs_write_request -o $@ $(OBJS) $K/routetrace.o $K/createexit.o
