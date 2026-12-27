stream_dir := $(dir $(lastword $(MAKEFILE_LIST)))
UPROGS += user/_stream
fs.img: user/_stream
user/_stream: private LDFLAGS += --strip-debug

$K/stream_probe.o: $(stream_dir)probe.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

$K/kernel-stream: $(OBJS) $K/stream_probe.o $(KERNEL_LD)
	$(LD) $(LDFLAGS) -T $(KERNEL_LD) --wrap=sys_ipc_recv --wrap=sys_ipc_reply --wrap=sys_fs_write_request -o $@ $(OBJS) $K/stream_probe.o
