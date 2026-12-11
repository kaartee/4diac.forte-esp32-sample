#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include <zephyr/drivers/uart.h>
#include <zephyr/sys/iterable_sections.h>
#include <zephyr/usb/usbd.h>

static struct k_work_delayable halfkay_work;

static void halfkay_work_handler(struct k_work *work) {
    ARG_UNUSED(work);
    __asm__ volatile("bkpt #251");
}

static void teensy41_usbd_msg_cb(struct usbd_context *const ctx, const struct usbd_msg *const msg) {
    ARG_UNUSED(ctx);
    if (msg->type == USBD_MSG_CDC_ACM_LINE_CODING && msg->dev != NULL) {
        uint32_t baud = 0;
        if (uart_line_ctrl_get(msg->dev, UART_LINE_CTRL_BAUD_RATE, &baud) == 0 && baud == 1200U) {
            k_work_schedule(&halfkay_work, K_MSEC(15));
        }
    }
}

static int teensy41_reboot_init(void) {
    k_work_init_delayable(&halfkay_work, halfkay_work_handler);
    STRUCT_SECTION_FOREACH(usbd_context, ctx) {
        usbd_msg_register_cb(ctx, teensy41_usbd_msg_cb);
    }
    return 0;
}

SYS_INIT(teensy41_reboot_init, APPLICATION, 99);
