PHDRS { all PT_LOAD FLAGS(7); }
SECTIONS {
  . = 0x400000;
  .text : { *(.text*) *(.rodata*) *(.data*) *(.bss*) } :all
}
