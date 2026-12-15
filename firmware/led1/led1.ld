ENTRY(Reset_Handler)
MEMORY
{
  ROM (rx)  : ORIGIN = IMAGE_BASE, LENGTH = 8K
  RAM (rwx) : ORIGIN = 0x20004000, LENGTH = 48K
}
__stack_top = ORIGIN(RAM) + LENGTH(RAM);
SECTIONS
{
  .vectors : { KEEP(*(.vectors)) } > ROM
  .text : { *(.text*) *(.rodata*) . = ALIGN(8); } > ROM
  .data : { *(.data*) } > RAM
  ASSERT(SIZEOF(.data) == 0, "This test uses only zero-initialized RAM")
  .bss (NOLOAD) : {
    __bss_start = .;
    KEEP(*(.status))
    *(.bss*) *(COMMON)
    . = ALIGN(4);
    __bss_end = .;
  } > RAM
  /DISCARD/ : { *(.comment) *(.ARM.exidx*) *(.ARM.extab*) }
}
