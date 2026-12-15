// Host-only test. No system headers, HID writes, J-Link or physical GPIO access.
#include "../kb.h"
static uint32_t io[3][16], clocks;
static uint32_t *mock_register(unsigned address) {
    if (address == 0x4002103cu) return &clocks;
    return &io[(address-0x4002c000u)>>10][(address & 63u)>>2];
}
#undef REG32
#define REG32(address) (*mock_register(address))
#include "../scan.c"
#include "../keys.c"

Config config;
volatile Diag diag;
static unsigned actions, last_action;
static uint8_t raw[84], rep[8];
static uint16_t ports[6][3];

void light_action(uint8_t code) {
    ++actions;
    last_action = code;
}

static void advance(unsigned n) {
    while (n--) keys_tick(raw, rep);
}

static void clear_keys(void) {
    for (unsigned i = 0; i < 84; ++i) raw[i] = 0;
    advance(5);
}

static int one(uint8_t mod, uint8_t code) {
    return rep[0] == mod && !rep[1] && rep[2] == code &&
           !rep[3] && !rep[4] && !rep[5] && !rep[6] && !rep[7];
}

#define CHECK(x) do { if (!(x)) return __LINE__; } while (0)
#ifdef _WIN32
__declspec(dllexport)
#endif
int kb84_test(void) {
    keys_reset();
    keys_defaults(&config);
    static const uint8_t expected[84] = {
        41,58,59,60,61,62,63,64,65,66,67,68,69,70,71,76,
        53,30,31,32,33,34,35,36,37,38,39,45,46,42,74,
        43,20,26,8,21,23,28,24,12,18,19,47,48,49,75,
        57,4,22,7,9,10,11,13,14,15,51,52,40,78,
        225,29,27,6,25,5,17,16,54,55,56,229,82,77,
        224,227,226,44,230,2,228,80,81,79
    };
    static const uint8_t pins[16] = {6,8,16,17,18,21,22,23,26,27,28,29,30,36,42,43};
    for (unsigned p = 0; p < 3; ++p) io[p][0] = 0xffffffffu;
    scan_init();
    CHECK(clocks == 7 && (io[0][0] & 0xfff) == 0x555 && (io[0][2]&63)==63);
    for (unsigned c = 0; c < 16; ++c) {
        unsigned p = pins[c]/16, shift = 2*(pins[c]%16);
        CHECK(((io[p][0]>>shift)&3u) == 0 && ((io[p][1]>>shift)&3u) == 1);
    }
    CHECK((io[0][0] & 0xfffcC000u) == 0xfffcC000u); // PA7, PA9..15 untouched
    CHECK((io[1][0] & 0xc00f0000u) == 0xc00f0000u); // PB8,9,15
    CHECK((io[2][0] & 0x3000u) == 0x3000u);         // PC6
    for (unsigned r = 0; r < 6; ++r)
        for (unsigned p = 0; p < 3; ++p) ports[r][p] = 0xffff;
    unsigned connected = 0;
    for (unsigned pos = 0; pos < 96; ++pos) {
        unsigned pin = pins[pos%16];
        ports[pos/16][pin/16] &= ~(1u << (pin%16));
        decode_matrix(ports, raw);
        ports[pos/16][pin/16] = 0xffff;
        unsigned hit = 0;
        for (unsigned i = 0; i < 84; ++i) {
            CHECK(raw[i] == (matrix_pos[i] == pos));
            hit += raw[i];
        }
        CHECK(hit <= 1);
        connected += hit;
    }
    CHECK(connected == 84);
    clear_keys();
    for (unsigned i = 0; i < 84; ++i) {
        unsigned code = expected[i];
        CHECK(config.key[0][i] == code);
        raw[i] = 1;
        advance(4);
        CHECK(!pressed[i] && one(0, 0));
        raw[i] = 0;
        advance(1);
        raw[i] = 1;
        advance(4);
        CHECK(!pressed[i] && one(0, 0));
        advance(1);
        CHECK(pressed[i]);
        CHECK(one(code >= 224 ? 1u << (code-224) : 0,
                  code >= 4 && code < 224 ? code : 0));
        raw[i] = 0;
        advance(4);
        CHECK(pressed[i]);
        advance(1);
        CHECK(!pressed[i] && one(0, 0));
    }

    static const uint8_t fn_keys[6] = {0,77,72,82,83,81};
    for (unsigned i = 0; i < 6; ++i) {
        raw[79] = raw[fn_keys[i]] = 1;
        advance(100);
        CHECK(actions == i+1 && last_action == 208+i && one(0,0));
        raw[79] = 0;
        advance(10);
        CHECK(actions == i+1 && one(0,0));
        clear_keys();
    }
    raw[79] = raw[47] = 1; // Fn + A, transparent
    advance(5);
    CHECK(one(0,4));
    clear_keys();
    config.key[1][47] = 115;
    raw[47] = raw[79] = 1;
    advance(5);
    CHECK(one(0,115));
    raw[79] = 0;
    advance(5);
    CHECK(one(0,115));
    clear_keys();
    // A second key assigned to Fn on layer 1 keeps the layer held.
    config.key[1][48] = 2;
    raw[79] = raw[48] = 1;
    advance(5);
    raw[79] = 0;
    advance(5);
    raw[47] = 1;
    advance(5);
    CHECK(one(0,115));
    clear_keys();
    config.key[0][48] = 4;
    raw[47] = raw[48] = raw[74] = 1;
    advance(5);
    CHECK(one(1,4));
    raw[47] = 0;
    advance(5);
    CHECK(one(1,4));
    clear_keys();
    raw[60] = raw[74] = 1;
    for (unsigned i = 1; i <= 7; ++i) raw[i] = 1;
    advance(5);
    CHECK(rep[0] == 3 && rep[1] == 0);
    for (unsigned i = 2; i < 8; ++i) CHECK(rep[i] == 1);
    raw[1] = 0;
    advance(5);
    for (unsigned i = 2; i < 8; ++i) CHECK(rep[i] == 57+i);
    clear_keys();
    CHECK(one(0,0));

    config.key[0][30] = 199;
    config.macro[7][0][0] = 1;
    config.macro[7][0][1] = 6;
    config.macro[7][0][2] = 3;
    config.macro[7][1][0] = 0x40;
    config.macro[7][1][1] = 25;
    raw[30] = 1;
    advance(5);
    CHECK(one(1,6));
    advance(15);
    CHECK(one(1,6));
    advance(1);
    CHECK(one(0,0));
    advance(29);
    CHECK(one(0,0));
    advance(1);
    CHECK(one(0x40,25));
    advance(200);
    CHECK(one(0,0)); // held trigger must not auto-repeat
    clear_keys();

    config.key[0][30] = 192;
    for (unsigned i = 0; i < 16; ++i) config.macro[0][i][1] = 4+i;
    raw[30] = 1;
    advance(4);
    for (unsigned i = 0; i < 16; ++i) {
        advance(16);
        CHECK(one(0,4+i));
        advance(10);
        CHECK(one(0,0));
    }
    clear_keys();
    raw[30] = 1;
    advance(5);
    CHECK(one(0,4));
    // Isolation cancels a running macro without suppressing its physical key.
    keys_isolate(1);
    advance(5);
    CHECK(pressed[30] && one(0,0) && !sequence.active);
    clear_keys();
    unsigned old_actions=actions;
    for (unsigned i=0;i<84;i++) {
        raw[i]=1;
        advance(5);
        CHECK(pressed[i] && one(0,0));
        clear_keys();
        CHECK(!pressed[i] && one(0,0));
    }
    raw[79]=1;raw[0]=1;raw[60]=1;raw[75]=1;raw[30]=1;
    advance(10);
    CHECK(actions==old_actions && one(0,0) && !sequence.active);
    keys_isolate(0);
    advance(20);
    CHECK(test_mode==WAIT_RELEASE && one(0,0));
    clear_keys();advance(11);
    CHECK(test_mode==TYPING && one(0,0));
    // Renew near 32-bit tick rollover. No leaked held key after a timeout.
    diag.ms=0xfffffff0u;keys_isolate(1);
    diag.ms+=7200u;keys_isolate(1);
    diag.ms+=7999u;raw[60]=1;advance(8);
    CHECK(test_mode==TEST_ACTIVE && pressed[60] && one(0,0));
    diag.ms++;advance(15);
    CHECK(test_mode==WAIT_RELEASE && one(0,0));
    clear_keys();advance(11);
    CHECK(test_mode==TYPING && one(0,0));
    raw[60]=1;advance(5);
    CHECK(one(2,0));
    keys_reset();
    clear_keys();
    CHECK(one(0,0));
    return 0;
}
