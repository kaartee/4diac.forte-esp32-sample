/*
 * Place Picolibc's static malloc_arena in ESP32's 93 KB dram1_0_seg (0x3FFE0000).
 * CAVEAT: dram1_0_seg overlaps ESP32 ROM Bluetooth/Wi-Fi static data buffers; this is
 * only safe because Bluetooth and Wi-Fi are disabled (wired Ethernet only).
 */
SECTIONS
{
  .dram1.noinit (NOLOAD) :
  {
    . = ALIGN(8);
    *liblib__libc__common.a:malloc.c.obj(.noinit .noinit.*)
    *(.noinit.*stdlib/malloc.c.*)
    . = ALIGN(8);
  } > dram1_0_seg
}
INSERT BEFORE .dram0.noinit;
