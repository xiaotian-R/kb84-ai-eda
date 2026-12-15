// KB84 V1.5: COL -> switch -> diode anode -> cathode -> ROW.
#include "kb.h"
#include "layout.h"

enum {
    AHB1PCLKEN = 0x4002103cu,
    PORT_A = 0x4002c000u, PORT_B = 0x4002c400u, PORT_C = 0x4002c800u,
    MODE = 0, PULL = 4, TYPE = 8, SET_CLEAR = 0x24, INPUT = 0x2c
};

void scan_init(void) {
    REG32(AHB1PCLKEN) |= 7;     // GPIOA, B, C
    (void)REG32(AHB1PCLKEN);
    // Preload the latch high before enabling open-drain outputs PA0..5.
    // Inactive rows are released. No USB, SWD or LED pins are reconfigured.
    REG32(PORT_A + SET_CLEAR) = 0x3f;
    REG32(PORT_A + TYPE) |= 0x3f;
    REG32(PORT_A + PULL) = (REG32(PORT_A + PULL) & ~0xfffu) | 0x555u;
    REG32(PORT_A + MODE) = (REG32(PORT_A + MODE) & ~0xfffu) | 0x555u;
    for (unsigned c = 0; c < 16; ++c) {
        unsigned pin = column_pin[c];
        unsigned base = PORT_A + (pin >> 4) * 0x400u;
        unsigned shift = (pin & 15u) * 2;
        REG32(base + MODE) &= ~(3u << shift);
        REG32(base + PULL) = (REG32(base + PULL) & ~(3u << shift)) | (1u << shift);
    }
}

// The 12 unused electrical intersections never enter the physical-key bitmap.
static void decode_matrix(const uint16_t ports[6][3], uint8_t raw[84]) {
    for (unsigned i = 0; i < 84; ++i) {
        unsigned pos = matrix_pos[i];
        unsigned pin = column_pin[pos & 15u];
        raw[i] = !(ports[pos >> 4][pin >> 4] & (1u << (pin & 15u)));
    }
}

void scan_raw(uint8_t raw[84]) {
    uint16_t ports[6][3];
    for (unsigned row = 0; row < 6; ++row) {
        REG32(PORT_A + SET_CLEAR) = 1u << (16 + row);
        // Let the previous column pull-ups settle on the long traces.
        // At 48–64 MHz this wait is small compared with one 1 ms scan.
        for (unsigned n = 0; n < 240; ++n) __asm volatile("nop");
        ports[row][0] = (uint16_t)REG32(PORT_A + INPUT);
        ports[row][1] = (uint16_t)REG32(PORT_B + INPUT);
        ports[row][2] = (uint16_t)REG32(PORT_C + INPUT);
        REG32(PORT_A + SET_CLEAR) = 1u << row;
    }
    decode_matrix(ports, raw);
}
