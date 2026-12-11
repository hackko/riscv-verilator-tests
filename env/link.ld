/* link.ld - every test is placed at 0x80000000 (where Spike starts and where the
 * test SoC's RAM begins). `tohost` goes at a fixed address so the testbench can watch it. */
OUTPUT_ARCH("riscv")
ENTRY(_start)

SECTIONS
{
    . = 0x80000000;
    .text.init : { *(.text.init) }
    . = ALIGN(0x1000);
    .text      : { *(.text) }
    . = ALIGN(0x1000);
    .data      : { *(.data) }
    .bss       : { *(.bss) }
    . = 0x80010000;
    .tohost    : { *(.tohost) }
    _end = .;
}
