// N32H473CEU7: two dedicated 8 KiB internal Flash pages. Only a user save
// writes Flash. A power loss cannot invalidate the other committed record.
#include "kb.h"

#define SLOT_A     0x0807C000u
#define SLOT_B     0x0807E000u
#define PAGE_SIZE  8192u
#define OWNER      0x3438424Bu  // "KB84" in Flash, little endian
#define FORMAT     (0x00010000u | (uint32_t)sizeof(Config))

typedef struct {
    uint32_t tag, format, generation;
    Config config;
    uint32_t crc, inverse;
} Record;
typedef union { Record row; uint32_t words[sizeof(Record)/4]; } Image;
_Static_assert(offsetof(Record, crc) == 824 && sizeof(Record) == 832, "Flash format");
_Static_assert((SLOT_A % PAGE_SIZE) == 0 && SLOT_A + PAGE_SIZE == SLOT_B &&
               SLOT_B + PAGE_SIZE == 0x08080000u, "Flash page bounds");

static uint32_t crc32(const Record *r) {
    const uint8_t *p = (const uint8_t *)r;
    uint32_t v = UINT32_MAX;
    for (unsigned i = 0; i < offsetof(Record, crc); ++i) {
        v ^= p[i];
        for (unsigned j = 0; j < 8; ++j)
            v = (v >> 1) ^ ((0u - (v & 1u)) & 0xEDB88320u);
    }
    return ~v;
}

static int tagged(const Record *r) {
    return r->tag == OWNER && r->format == FORMAT;
}

static int valid(const Record *r) {
    return tagged(r) && r->inverse == ~r->crc && r->crc == crc32(r);
}

static int blank(uint32_t base, uint32_t start) {
    for (uint32_t offset = start; offset < PAGE_SIZE; offset += 4)
        if (REG32(base + offset) != UINT32_MAX) return 0;
    return 1;
}

static const Record *latest(void) {
    const Record *a = (const Record *)(uintptr_t)SLOT_A;
    const Record *b = (const Record *)(uintptr_t)SLOT_B;
    const Record *r = valid(a) ? a : NULL;
    if (valid(b) && (!r || (uint32_t)(b->generation - r->generation) < 0x80000000u)) r = b;
    diag.storage = (uint32_t)(uintptr_t)r;
    diag.generation = r ? r->generation : 0;
    return r;
}

int store_load(Config *dest) {
    const Record *r = latest();
    diag.cfg_error = 0;
    if (!r) {
        if (!blank(SLOT_A, 0) || !blank(SLOT_B, 0)) diag.cfg_error = 1;
        return 0;
    }
    memcpy(dest, &r->config, sizeof(*dest));
    return 1;
}

#define CTRL REG32(0x40022004u)
#define STS  REG32(0x40022008u)
#define ADDR REG32(0x4002200Cu)
#define KEY  REG32(0x40022010u)
enum { LOCK = 1, PG = 2, PER = 4, START = 16, EOP = 1, BUSY = 2, ERRORS = 0x1003C };

static int finish(void) {
    // Fetches from on-chip Flash stall during erase/program. No interrupts or
    // DMA reads from Flash are needed to progress the transaction (UM 2.2.1.4).
    __asm volatile("dsb" ::: "memory");
    while (STS & BUSY) {}
    CTRL = 0;
    uint32_t status = STS;
    STS = EOP | ERRORS;
    return (status & (EOP | ERRORS)) == EOP;
}

static int write_pair(uint32_t addr, uint32_t lo, uint32_t hi) {
    if (lo == UINT32_MAX && hi == UINT32_MAX) return 1;
    CTRL = PG;
    REG32(addr) = lo;
    REG32(addr + 4) = hi;
    // UM 2.2.1.4.2 requires nine NOPs before accessing Flash again.
    __asm volatile(".rept 9\nnop\n.endr" ::: "memory");
    return finish() && REG32(addr) == lo && REG32(addr + 4) == hi;
}

static int writable(uint32_t base) {
    const Record *r = (const Record *)(uintptr_t)base;
    // Do not erase foreign data or a record from another firmware format.
    return blank(base, tagged(r) ? sizeof(Record) : 0);
}

static unsigned commit(uint32_t base, const Image *img) {
    if ((REG32(0x40021000u) & 12u) != 12u || (STS & BUSY) || (CTRL & ~LOCK)) return 3;
    if (CTRL & LOCK) {
        KEY = 0x45670123u;
        KEY = 0xCDEF89ABu;
        if (CTRL & LOCK) return 4;
    }
    STS = EOP | ERRORS;
    unsigned err = 0;
    if (!blank(base, 0)) {
        CTRL = PER;
        ADDR = base;
        CTRL = PER | START;
        if (!finish() || !blank(base, 0)) err = 5;
    }
    // Write and read back the owner, generation and configuration first.
    const unsigned end = offsetof(Record, crc) / 4;
    for (unsigned i = 0; !err && i < end; i += 2)
        if (!write_pair(base + 4*i, img->words[i], img->words[i+1])) err = 6;
    // A record becomes visible only with this last double word.
    if (!err && !write_pair(base + 4*end, img->row.crc, img->row.inverse)) err = 7;
    CTRL = LOCK;
    return err;
}

int store_save(const Config *src) {
    const Record *old = latest();
    diag.cfg_error = 0;
    if (old && !memcmp(src, &old->config, sizeof(*src))) return 1;
    uint32_t base = (uintptr_t)old == SLOT_A ? SLOT_B : SLOT_A;
    if (!old && !writable(base)) base = SLOT_B;
    if (!writable(base)) {
        diag.cfg_error = 2;
        return 0;
    }
    Image img;
    img.row.tag = OWNER;
    img.row.format = FORMAT;
    img.row.generation = old ? old->generation + 1u : 1u;
    memcpy(&img.row.config, src, sizeof(*src));
    img.row.crc = crc32(&img.row);
    img.row.inverse = ~img.row.crc;
    uint32_t mask;
    __asm volatile("mrs %0, primask\ncpsid i" : "=r"(mask) :: "memory");
    unsigned err = commit(base, &img);
    __asm volatile("msr primask, %0" :: "r"(mask) : "memory");
    const Record *now = latest();
    if (!err && ((uintptr_t)now != base || memcmp(now, &img.row, sizeof(Record)))) err = 8;
    diag.cfg_error = err;
    return err == 0;
}
