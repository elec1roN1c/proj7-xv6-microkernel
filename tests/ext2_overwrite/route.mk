overwrite_dir := $(dir $(lastword $(MAKEFILE_LIST)))
include $(overwrite_dir)../backend_route/route.mk

UPROGS += user/_ext2overwrite
fs.img: user/_ext2overwrite
user/_ext2overwrite: private LDFLAGS += --strip-debug

$K/overwritetrace.o: $(overwrite_dir)probe.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

$K/kernel-overwrite: $(OBJS) $K/routetrace.o $K/denyfat.o $K/overwritetrace.o $(KERNEL_LD)
	$(LD) $(LDFLAGS) -T $(KERNEL_LD) --wrap=ext2_file_read_block --wrap=fat32_file_read_span --wrap=sys_ipc_recv --wrap=kipc_guarded --wrap=sys_write --wrap=vfs_create --wrap=sys_fs_write_request -o $@ $(OBJS) $K/routetrace.o $K/denyfat.o $K/overwritetrace.o
