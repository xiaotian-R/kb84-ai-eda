ENTRY(Reset_Handler)
MEMORY
{
  ROM (rx) : ORIGIN = IMAGE_BASE, LENGTH = 32K
  RAM (rwx) : ORIGIN = 0x20008000, LENGTH = 32K
  DBG (rw) : ORIGIN = 0x20010000, LENGTH = 4K
}
__stack_top = ORIGIN(RAM)+LENGTH(RAM);
SECTIONS
{
 .vectors : { KEEP(*(.vectors)) } > ROM
 .text : { *(.text*) *(.rodata*) . = ALIGN(8); } > ROM
 .data : { *(.data*) } > RAM
 ASSERT(SIZEOF(.data)==0, "Do not use initialized RAM")
 .bss (NOLOAD) : { __bss_start = .; *(.bss*) *(COMMON) . = ALIGN(4); __bss_end = .; } > RAM
 ASSERT(__bss_end < __stack_top-4096, "stack reservation")
 .diag (NOLOAD) : { KEEP(*(.diag)) } > DBG
 /DISCARD/ : { *(.comment) *(.ARM.exidx*) *(.ARM.extab*) }
}
