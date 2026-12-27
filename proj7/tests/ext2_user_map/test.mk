map_dir := $(dir $(lastword $(MAKEFILE_LIST)))
UPROGS += user/_mapread
fs.img: user/_mapread
user/_mapread: private LDFLAGS += --strip-debug

$K/mapprobe.o: $(map_dir)probe.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

$K/kernel-map: $(OBJS) $K/mapprobe.o $(KERNEL_LD)
	$(LD) $(LDFLAGS) -T $(KERNEL_LD) --wrap=sys_ipc_recv --wrap=sys_fs_read_block --wrap=sys_ipc_reply \
	  --wrap=ext2_file_read_block --wrap=kipc_guarded -o $@ $(OBJS) $K/mapprobe.o
