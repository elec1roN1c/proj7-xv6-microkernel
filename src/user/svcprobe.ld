ENTRY(main)
SECTIONS
{
  . = 0;
  .text : { *(.text.service_entry) *(.text .text.*) *(.rodata .rodata.* .srodata .srodata.*) }
  .data : { *(.data .data.* .sdata .sdata.* .bss .bss.* .sbss .sbss.* COMMON) }
  ASSERT(main == 0, "probe entry must be at zero")
  ASSERT(SIZEOF(.text) <= 4096, "probe exceeds one text page")
  ASSERT(SIZEOF(.data) == 0, "probe stores writable state on its private stack")
}
