# SPDX-License-Identifier: Apache-2.0

# Relocate Picolibc malloc_arena to ESP32's 93 KB dram1_0_seg (safe only when Wi-Fi & BT are disabled).
# Must be appended after Zephyr's -T linker.cmd so INSERT BEFORE .dram0.noinit resolves properly.
target_link_options(zephyr_pre0 PRIVATE "-Wl,-T,${CMAKE_CURRENT_LIST_DIR}/esp32_dram1_heap.ld")
if(TARGET zephyr_pre1)
    target_link_options(zephyr_pre1 PRIVATE "-Wl,-T,${CMAKE_CURRENT_LIST_DIR}/esp32_dram1_heap.ld")
endif()
target_link_options(zephyr_final PRIVATE "-Wl,-T,${CMAKE_CURRENT_LIST_DIR}/esp32_dram1_heap.ld")
