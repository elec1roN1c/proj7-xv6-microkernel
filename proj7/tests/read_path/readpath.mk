readpath_dir := $(dir $(lastword $(MAKEFILE_LIST)))
UPROGS += chainproof
fs.img: chainproof

$K/readpath.o: $(readpath_dir)trace.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

$K/kernel-readpath: $(OBJS) $K/readpath.o $(KERNEL_LD)
	$(LD) $(LDFLAGS) -T $(KERNEL_LD) --wrap=kipc_call_buf --wrap=kipc_guarded -o $@ $(OBJS) $K/readpath.o
