#ifndef KB_H
#define KB_H
#include <stdint.h>
#include <stddef.h>

typedef struct {
    uint8_t key[2][84];
    uint8_t macro[8][16][3];
    uint8_t mode, brightness, speed, rgb[3], colors[84][3], reserved[2];
} Config;
_Static_assert(sizeof(Config)==812, "configuration layout");

extern Config config;
extern uint8_t pressed[84];
enum { TYPING, TEST_ACTIVE, WAIT_RELEASE };
extern uint8_t test_mode;
void keys_isolate(unsigned enable);
void keys_defaults(Config *c);
void keys_reset(void);
void keys_tick(const uint8_t raw[84], uint8_t report[8]);
void scan_init(void);
void scan_raw(uint8_t raw[84]);
void light_action(uint8_t code);
void light_init(void);
void light_poll(uint32_t ms, int powered);
void light_event(unsigned index, uint32_t ms);
uint32_t clock_init(void);
void config_init(void);
int store_load(Config *c);
int store_save(const Config *c);
void feature(const uint8_t in[64], uint8_t reply[64]);
void usb_init(void);
void usb_irq(void);
void usb_poll(uint32_t now);
void usb_report(const uint8_t report[8]);
int usb_online(void);
extern uint8_t locks;

typedef struct {
    uint32_t magic, stage, ms, ticks, clock_error, resets, setup, setup0, setup1, config, suspend;
    uint32_t tx, rx, feature, frames, dma_error, storage, cfg_error, key_count, key_events;
    uint32_t sof_ms, stalls, active, state, report_count, err_usb, generation;
    uint8_t raw[84], stable[84], hid[8];
    uint32_t last_setup[16][2];
} Diag;
extern volatile Diag diag;
#define REG32(addr) (*(volatile uint32_t *)(uintptr_t)(addr))
void *memcpy(void *dst, const void *src, size_t len);
void *memset(void *dst, int val, size_t len);
int memcmp(const void *a,const void *b,size_t len);
#endif
