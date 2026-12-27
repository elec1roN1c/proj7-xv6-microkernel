route_dir := $(dir $(lastword $(MAKEFILE_LIST)))
UPROGS += user/_vfsroute
fs.img: user/_vfsroute
user/_vfsroute: private LDFLAGS += --strip-debug

$K/routetrace.o: $(route_dir)trace.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

$K/target.o: $(route_dir)target.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

$K/kernel-route: $(OBJS) $K/target.o $K/denyfat.o $K/routetrace.o $(KERNEL_LD)
	$(LD) $(LDFLAGS) -T $(KERNEL_LD) --wrap=sys_ipc_recv --wrap=kipc_guarded --wrap=ext2_file_read_block --wrap=fat32_file_read_span --wrap=sys_fs_write_request -o $@ $(OBJS) $K/target.o $K/denyfat.o $K/routetrace.o

$K/createexit.o: $(route_dir)create_exit.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

$K/kernel-create-exit: $(OBJS) $K/denyfat.o $K/routetrace.o $K/createexit.o $(KERNEL_LD)
	$(LD) $(LDFLAGS) -T $(KERNEL_LD) --wrap=sys_ipc_recv --wrap=kipc_guarded --wrap=ext2_file_read_block --wrap=fat32_file_read_span --wrap=sys_fs_write_request -o $@ $(OBJS) $K/denyfat.o $K/routetrace.o $K/createexit.o

$K/denyfat.o: $(route_dir)../backend_route/deny_fat_map.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@
