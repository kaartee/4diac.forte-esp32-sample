# SPDX-License-Identifier: Apache-2.0

# Relocate Picolibc malloc_arena to ESP32's 93 KB dram1_0_seg (safe only when Wi-Fi & BT are disabled).
# Must be appended after Zephyr's -T linker.cmd so INSERT BEFORE .dram0.noinit resolves properly.
target_link_options(zephyr_pre0 PRIVATE "-Wl,-T,${CMAKE_CURRENT_LIST_DIR}/esp32_dram1_heap.ld")
if(TARGET zephyr_pre1)
    target_link_options(zephyr_pre1 PRIVATE "-Wl,-T,${CMAKE_CURRENT_LIST_DIR}/esp32_dram1_heap.ld")
endif()
target_link_options(zephyr_final PRIVATE "-Wl,-T,${CMAKE_CURRENT_LIST_DIR}/esp32_dram1_heap.ld")

dt_nodelabel(STORAGE_PART_NODE NODELABEL "lfs_partition")
if(NOT STORAGE_PART_NODE)
    dt_nodelabel(STORAGE_PART_NODE NODELABEL "storage_partition")
endif()
if(STORAGE_PART_NODE AND EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/lfs_root")
    dt_reg_addr(STORAGE_PART_ADDR PATH "${STORAGE_PART_NODE}")
    board_finalize_runner_args(esp32
        "--esp-flash-address=${STORAGE_PART_ADDR}"
        "--esp-flash-file=${CMAKE_CURRENT_BINARY_DIR}/littlefs.bin"
    )
endif()
