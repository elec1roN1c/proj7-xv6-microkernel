.section .rodata
.macro service name
  .balign 8
  .globl \name\()_start, \name\()_end
\name\()_start:
  .incbin "user/_\name\().elf"
\name\()_end:
.endm
service svcprobe
service svcsuper
service svcconsole
service svcblock
service svcfs
