# Used only by run_fs_write.py in its private build tree, after src/Makefile.
fswrite_dir := $(dir $(lastword $(MAKEFILE_LIST)))
UPROGS += $U/_fswcheck
fs.img: $U/_fswcheck

$U/fswcheck.o: $(fswrite_dir)fswcheck.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

$U/_fswcheck: private LDFLAGS += --strip-debug

$K/fswtrace.o: $(fswrite_dir)fswtrace.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

fswrite_wrap := --wrap=sys_fs_read_block --wrap=sys_write --wrap=sys_ipc_recv --wrap=sys_ipc_reply --wrap=sys_svc_restart
$K/kernel-fswtrace: $(OBJS) $K/fswtrace.o $(KERNEL_LD)
	$(LD) $(LDFLAGS) $(fswrite_wrap) -T $(KERNEL_LD) -o $@ $(OBJS) $K/fswtrace.o

$K/fswbefore.o: $(fswrite_dir)fswtrace.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -DFSW_BEFORE -c $< -o $@

$K/kernel-fswbefore: $(OBJS) $K/fswbefore.o $(KERNEL_LD)
	$(LD) $(LDFLAGS) $(fswrite_wrap) -T $(KERNEL_LD) -o $@ $(OBJS) $K/fswbefore.o

$K/fswack.o: $(fswrite_dir)fswtrace.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -DFSW_ACK -c $< -o $@

$K/kernel-fswack: $(OBJS) $K/fswack.o $(KERNEL_LD)
	$(LD) $(LDFLAGS) $(fswrite_wrap) -T $(KERNEL_LD) -o $@ $(OBJS) $K/fswack.o

$K/fswreadtrace.o: $(fswrite_dir)fswtrace.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -DFSW_READ_CONTROL -c $< -o $@

$K/kernel-fswreadtrace: $(OBJS) $K/fswreadtrace.o $(KERNEL_LD)
	$(LD) $(LDFLAGS) $(fswrite_wrap) --wrap=sys_read -T $(KERNEL_LD) -o $@ $(OBJS) $K/fswreadtrace.o
