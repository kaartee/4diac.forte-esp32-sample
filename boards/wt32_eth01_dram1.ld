.dram1.heap (NOLOAD) : ALIGN(8)
{
  _dram1_heap_start = .;
  . = ORIGIN(dram1_0_seg) + LENGTH(dram1_0_seg);
  _dram1_heap_end = .;
} > dram1_0_seg
