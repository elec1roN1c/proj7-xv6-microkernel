contract_dir := $(dir $(lastword $(MAKEFILE_LIST)))
UPROGS += user/_aread
fs.img: user/_aread
user/_aread: private LDFLAGS += --strip-debug

$K/areadprobe.o: $(contract_dir)probe.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

$K/kernel-aread: $(OBJS) $K/areadprobe.o $(KERNEL_LD)
	$(LD) $(LDFLAGS) -T $(KERNEL_LD) --wrap=sys_ipc_recv --wrap=sys_ipc_data --wrap=sys_ipc_reply -o $@ $(OBJS) $K/areadprobe.o
