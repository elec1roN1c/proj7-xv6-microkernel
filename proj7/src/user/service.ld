ENTRY(main)
PHDRS
{
  code PT_LOAD FLAGS(5);
  data PT_LOAD FLAGS(6);
}
SECTIONS
{
  . = 0;
  .text : { *(.text .text.*) *(.rodata .rodata.* .srodata .srodata.*) } :code
  . = ALIGN(4096);
  .data : { *(.data .data.* .sdata .sdata.*) } :data
  .bss : { *(.bss .bss.* .sbss .sbss.* COMMON) } :data
  /DISCARD/ : { *(.eh_frame .eh_frame.* .note.*) }
}
