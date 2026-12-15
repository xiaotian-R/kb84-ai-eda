// One tick per millisecond. All positions are in physical SW1..SW84 order.
#include "kb.h"
#include "layout.h"

enum {
    TRANSPARENT = 1, FN = 2, MACRO_1 = 192, MACRO_8 = 199,
    LIGHT_FIRST = 208, LIGHT_LAST = 213, DEBOUNCE = 5, MACRO_DOWN_MS = 16
};
uint8_t pressed[84];
uint8_t test_mode;
static uint32_t test_seen;
static uint8_t released;
static uint8_t count[84], held[84];
static struct {
    uint8_t active, slot, step, gap;
    uint16_t remaining;
} sequence;

// Volatile session only. Never save isolation in a profile or a Flash page.
void keys_isolate(unsigned enable) {
    if (enable) {
        test_mode = TEST_ACTIVE;
        test_seen = diag.ms;
        sequence.active = 0;
    } else if (test_mode == TEST_ACTIVE) {
        test_mode = WAIT_RELEASE;
        released = 0;
    }
}

void keys_defaults(Config *c) {
    for (unsigned i = 0; i < 84; ++i) {
        c->key[0][i] = key_default[i];
        c->key[1][i] = fn_default[i];
    }
}

void keys_reset(void) {
    for (unsigned i = 0; i < 84; ++i) pressed[i] = count[i] = held[i] = 0;
    sequence.active = 0;
}

static void add_usage(uint8_t report[8], uint8_t code) {
    if (code >= 224 && code <= 231) {
        report[0] |= 1u << (code - 224);
        return;
    }
    if (code < 4 || code > 115 || report[2] == 1) return;
    for (unsigned i = 2; i < 8; ++i) {
        if (report[i] == code) return;        // Duplicate bindings are one usage.
        if (!report[i]) {
            report[i] = code;
            return;
        }
    }
    // Boot keyboard ErrorRollOver. The next tick reconstructs the entire report.
    for (unsigned i = 2; i < 8; ++i) report[i] = 1;
}

static void on_press(uint8_t code) {
    if (code >= LIGHT_FIRST && code <= LIGHT_LAST) {
        light_action(code);
    } else if (code >= MACRO_1 && code <= MACRO_8 && !sequence.active) {
        sequence.active = 1;
        sequence.slot = code - MACRO_1;
        sequence.step = sequence.gap = 0;
        sequence.remaining = MACRO_DOWN_MS;
    }
}

// A macro adds chords to physical holds. Only one sequence runs at a time.
static void macro_tick(uint8_t report[8]) {
    if (!sequence.active) return;
    const uint8_t *s = config.macro[sequence.slot][sequence.step];
    if (!s[0] && !s[1]) {
        sequence.active = 0;
        return;
    }
    if (!sequence.gap) {
        report[0] |= s[0];
        add_usage(report, s[1]);
        if (!--sequence.remaining) {
            sequence.gap = 1;
            sequence.remaining = (s[2] ? s[2] : 1u) * 10u;
        }
    } else if (!--sequence.remaining) {
        sequence.gap = 0;
        sequence.remaining = MACRO_DOWN_MS;
        if (++sequence.step == 16) sequence.active = 0;
    }
}

void keys_tick(const uint8_t raw[84], uint8_t report[8]) {
    unsigned fn = 0, down = 0;
    uint8_t edge[84];
    for (unsigned i = 0; i < 84; ++i) {
        edge[i] = 0;
        if (!!raw[i] == pressed[i]) {
            count[i] = 0;
        } else if (++count[i] >= DEBOUNCE) {
            count[i] = 0;
            pressed[i] = !!raw[i];
            edge[i] = pressed[i];
        }
        down |= raw[i] | pressed[i];
        if (pressed[i] && (edge[i] ? config.key[0][i] : held[i]) == FN) fn = 1;
    }
    for (unsigned j = 0; j < 8; ++j) report[j] = 0;
    // Keep the switch bitmap live. Do not dispatch macros, Fn actions or usages.
    if (test_mode) {
        if (test_mode == TEST_ACTIVE && diag.ms - test_seen >= 8000u) keys_isolate(0);
        if (test_mode == WAIT_RELEASE) {
            if (down) released = 0;
            else if (++released >= 12) test_mode = TYPING;
        }
        return;
    }
    for (unsigned i = 0; i < 84; ++i) {
        if (!pressed[i]) continue;
        if (edge[i]) {
            // Latch each new key after resolving simultaneous Fn presses.
            // Releasing Fn first must not turn a light command into a keystroke.
            uint8_t code = config.key[0][i];
            if (fn && code != FN && config.key[1][i] != TRANSPARENT)
                code = config.key[1][i];
            held[i] = code;
            on_press(code);
        }
        add_usage(report, held[i]);
    }
    macro_tick(report);
}
