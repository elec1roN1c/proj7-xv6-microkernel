exec_dir := $(dir $(lastword $(MAKEFILE_LIST)))

$K/exectrace.o: $(exec_dir)trace.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

$K/kernel-exec: $(OBJS) $K/exectrace.o $(KERNEL_LD)
	$(LD) $(LDFLAGS) -T $(KERNEL_LD) --wrap=kexec --wrap=sys_ipc_recv --wrap=kipc_guarded --wrap=ext2_file_read_block -o $@ $(OBJS) $K/exectrace.o
