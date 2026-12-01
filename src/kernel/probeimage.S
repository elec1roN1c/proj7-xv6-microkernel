.section .rodata
.globl svcprobe_start, svcprobe_end
svcprobe_start:
  .incbin "user/_svcprobe.bin"
svcprobe_end:
