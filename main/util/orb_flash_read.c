/* orb_flash_read.c — every esp_partition_read into PSRAM goes in small pieces.
 *
 * esp_flash cannot read straight into PSRAM: it bounces through a buffer in internal RAM, and
 * ESP-IDF sizes that buffer as the smaller of the read and the LARGEST free internal block
 * (spi_flash_os_func_app.c get_buffer_malloc). A theme pool or art bank read of tens of KB
 * therefore took the whole largest block for its length, and the radio's buffers had nothing
 * left: internal free at 196 B in a soak, a 13.8 KB bounce from pool_read on the LVGL task at
 * the low (debug/heap int.at_low, Gold 2026-11-21). In ORB_FLASH_PIECE pieces the bounce is
 * that big at most. An internal destination reads as before (no bounce, or a small one).
 *
 * Linked with -Wl,--wrap=esp_partition_read (main/CMakeLists.txt), so every caller, IDF's own
 * included, comes through here. */
#include <stdint.h>

#include "esp_memory_utils.h"
#include "esp_partition.h"

#define ORB_FLASH_PIECE 2048

esp_err_t __real_esp_partition_read(const esp_partition_t *partition, size_t src_offset, void *dst, size_t size);

esp_err_t __wrap_esp_partition_read(const esp_partition_t *partition, size_t src_offset, void *dst, size_t size)
{
    if (size <= ORB_FLASH_PIECE || dst == NULL || esp_ptr_internal(dst))
        return __real_esp_partition_read(partition, src_offset, dst, size);
    for (size_t done = 0; done < size;) {
        const size_t k = size - done < ORB_FLASH_PIECE ? size - done : ORB_FLASH_PIECE;
        const esp_err_t e = __real_esp_partition_read(partition, src_offset + done, (uint8_t *)dst + done, k);
        if (e != ESP_OK) return e;
        done += k;
    }
    return ESP_OK;
}
