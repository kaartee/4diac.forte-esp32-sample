#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include <zephyr/init.h>
#include <zephyr/kernel.h>
#include <zephyr/sys/sys_heap.h>
#include <zephyr/logging/log.h>

LOG_MODULE_REGISTER(dram1_heap, LOG_LEVEL_INF);

extern char _dram1_heap_start[];
extern char _dram1_heap_end[];

extern void *__real_malloc(size_t size);
extern void *__real_calloc(size_t nmemb, size_t size);
extern void *__real_realloc(void *ptr, size_t size);
extern void __real_free(void *ptr);

static struct sys_heap dram1_heap;
static K_MUTEX_DEFINE(dram1_mutex);
static bool dram1_ready;

static inline bool in_dram1(const void *ptr)
{
	return ((uintptr_t)ptr >= (uintptr_t)_dram1_heap_start) &&
	       ((uintptr_t)ptr < (uintptr_t)_dram1_heap_end);
}

static int init_dram1_heap(void)
{
	size_t size = (size_t)(_dram1_heap_end - _dram1_heap_start);

	if (size > 64) {
		sys_heap_init(&dram1_heap, _dram1_heap_start, size);
		dram1_ready = true;
		LOG_INF("Initialized %u KB secondary C++ heap in dram1_0_seg", (unsigned)(size / 1024));
	}
	return 0;
}

SYS_INIT(init_dram1_heap, POST_KERNEL, 10);

void *__wrap_malloc(size_t size)
{
	if (dram1_ready && !k_is_in_isr()) {
		k_mutex_lock(&dram1_mutex, K_FOREVER);
		void *ptr = sys_heap_aligned_alloc(&dram1_heap, __alignof__(max_align_t), size);
		k_mutex_unlock(&dram1_mutex);
		if (ptr != NULL) {
			return ptr;
		}
	}
	return __real_malloc(size);
}

void *__wrap_calloc(size_t nmemb, size_t size)
{
	size_t total;

	if (__builtin_mul_overflow(nmemb, size, &total)) {
		return NULL;
	}
	void *ptr = __wrap_malloc(total);
	if (ptr != NULL) {
		memset(ptr, 0, total);
	}
	return ptr;
}

void __wrap_free(void *ptr)
{
	if (ptr == NULL) {
		return;
	}
	if (in_dram1(ptr)) {
		k_mutex_lock(&dram1_mutex, K_FOREVER);
		sys_heap_free(&dram1_heap, ptr);
		k_mutex_unlock(&dram1_mutex);
		return;
	}
	__real_free(ptr);
}

void *__wrap_realloc(void *ptr, size_t size)
{
	if (ptr == NULL) {
		return __wrap_malloc(size);
	}
	if (size == 0) {
		__wrap_free(ptr);
		return NULL;
	}
	if (in_dram1(ptr)) {
		k_mutex_lock(&dram1_mutex, K_FOREVER);
		void *new_ptr = sys_heap_aligned_realloc(&dram1_heap, ptr, __alignof__(max_align_t), size);
		if (new_ptr != NULL) {
			k_mutex_unlock(&dram1_mutex);
			return new_ptr;
		}
		size_t old_size = sys_heap_usable_size(&dram1_heap, ptr);
		k_mutex_unlock(&dram1_mutex);

		new_ptr = __real_malloc(size);
		if (new_ptr != NULL) {
			memcpy(new_ptr, ptr, old_size < size ? old_size : size);
			k_mutex_lock(&dram1_mutex, K_FOREVER);
			sys_heap_free(&dram1_heap, ptr);
			k_mutex_unlock(&dram1_mutex);
		}
		return new_ptr;
	}
	return __real_realloc(ptr, size);
}
