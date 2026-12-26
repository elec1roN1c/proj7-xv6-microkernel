UPROGS += user/_capacity
fs.img: user/_capacity
user/_capacity: private LDFLAGS += --strip-debug

capacity_dir := $(dir $(lastword $(MAKEFILE_LIST)))
$K/plans.o: $(capacity_dir)plans.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

$K/kernel-plans: $(OBJS) $K/plans.o $(KERNEL_LD)
	$(LD) $(LDFLAGS) -T $(KERNEL_LD) --wrap=sys_ipc_reply --wrap=sys_fs_write_request -o $@ $(OBJS) $K/plans.o
