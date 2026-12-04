# Overlay for a private build tree at cf1935d; the ordinary kernel retains ipc.o.
pairread_dir := $(dir $(lastword $(MAKEFILE_LIST)))
UPROGS += $U/_pairread
fs.img: $U/_pairread

$U/pairread.o: $(pairread_dir)pairread.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

$U/_pairread: private LDFLAGS += --strip-debug

$K/pairread_kernel.o: $(pairread_dir)pairread_kernel.c $K/ipc.c $(ARCH_STAMP)
	$(CC) $(CFLAGS) -c $< -o $@

pairread_objs := $(filter-out $K/ipc.o,$(OBJS)) $K/pairread_kernel.o
$K/kernel-pairread: $(pairread_objs) $(KERNEL_LD)
	$(LD) $(LDFLAGS) --wrap=sys_svc_restart \
	  -T $(KERNEL_LD) -o $@ $(pairread_objs)
