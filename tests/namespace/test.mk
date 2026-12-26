namespace_dir := $(dir $(lastword $(MAKEFILE_LIST)))
UPROGS += user/_nscase
fs.img: user/_nscase
user/_nscase: private LDFLAGS += --strip-debug
$K/nsprobe.o: $(namespace_dir)probe.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

$K/kernel-ns: $(OBJS) $K/nsprobe.o $(KERNEL_LD)
	$(LD) $(LDFLAGS) -T $(KERNEL_LD) --wrap=sys_unlink --wrap=sys_ipc_reply --wrap=block_write_bytes --wrap=log_write -o $@ $(OBJS) $K/nsprobe.o

UPROGS += user/_mixed
fs.img: user/_mixed
user/_mixed: private LDFLAGS += --strip-debug

$K/claim.o: $(namespace_dir)claim.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

$K/kernel-claim: $(OBJS) $K/claim.o $(KERNEL_LD)
	$(LD) $(LDFLAGS) -T $(KERNEL_LD) --wrap=sys_chdir --wrap=sys_link --wrap=sys_mkdir --wrap=sys_ipc_recv --wrap=sys_ipc_reply --wrap=sys_fs_write_request --wrap=sys_fs_read_block --wrap=hal_disk_rw -o $@ $(OBJS) $K/claim.o
