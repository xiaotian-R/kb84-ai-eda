// KB84 V1.5, N32H473CEU7. Reset clock HSI = 8 MHz. No external oscillator needed.
#include <stdint.h>

#define REG(address) (*(volatile uint32_t *)(uintptr_t)(address))
#define RCC   0x40021000u
#define GPIOA 0x4002C000u
#define GPIOB 0x4002C400u
#define GPIOC 0x4002C800u
#define SPI1  0x40011800u
#define SPI2  0x40002400u
#define DMA1  0x40020000u

enum {
    PMODE = 0, PUPD = 4, POTYPE = 8, AFSEL0 = 12, SLEW = 32, PBSC = 36,
    SPI_CTRL1 = 0, SPI_CTRL2 = 4, SPI_STS = 8, SPI_DAT = 12,
    CHCFG = 0, MADDR = 4, PADDR = 8, CHSEL = 12, TXNUM = 16,
    INTCLR = 0xA0, INTSTS = 0xA4,
    LEDS_PER_CHAIN = 42, LEADING_BYTES = 2, TRAILING_BYTES = 4,
    FRAME_BYTES = LEADING_BYTES + LEDS_PER_CHAIN * 15 + TRAILING_BYTES
};

// Inspect at 0x20004000 over SWD while the CPU runs.
struct diagnostics {
    uint32_t signature, stage, green_frames, dma_flags, spi_flags;
    uint32_t remaining, transfer_cycles, error, encoded_grb;
};
static volatile struct diagnostics status __attribute__((section(".status")));
static uint8_t frame[FRAME_BYTES] __attribute__((aligned(4)));
extern uint32_t __stack_top, __bss_start, __bss_end;
void Reset_Handler(void);
static void fault(void);

__attribute__((section(".vectors"), used))
const uintptr_t vectors[134] = {
    [0] = (uintptr_t)&__stack_top, [1] = (uintptr_t)Reset_Handler,
    [2 ... 133] = (uintptr_t)fault
};

static inline void update(uint32_t address, uint32_t mask, uint32_t value) {
    REG(address) = (REG(address) & ~mask) | value;
}

static inline void pin(uint32_t port, unsigned n, unsigned high) {
    REG(port + PBSC) = 1u << (high ? n : n + 16);
}

static void output(uint32_t port, unsigned n, unsigned high) {
    pin(port, n, high);
    update(port + POTYPE, 1u << n, 0);
    update(port + PUPD, 3u << (2*n), 0);
    update(port + SLEW, 1u << n, 0);
    update(port + PMODE, 3u << (2*n), 1u << (2*n));
}

static void stop(uint32_t reason) __attribute__((noreturn));
static void stop(uint32_t reason) {
    status.error = reason;
    pin(GPIOC, 6, 1);
    pin(GPIOB, 9, 0);
    for (;;) __asm volatile("nop");
}

static void fault(void) {
    stop(0xF001);
}

// SysTick counts down at the core clock, with no interrupt.
static inline uint32_t ticks(void) {
    return REG(0xE000E018);
}

static inline uint32_t elapsed(uint32_t start) {
    return (start - ticks()) & 0xFFFFFFu;
}

static void delay_us(uint32_t us) {
    uint32_t start = ticks();
    while (elapsed(start) < us * 8u) {}
}

static void spi_init(uint32_t spi, uint32_t port, unsigned n) {
    // Single-wire transmit, software NSS high, master, 8 bits MSB first, PCLK/2.
    REG(spi + SPI_CTRL1) = 0xD840;
    REG(spi + SPI_CTRL2) = 1;
    unsigned shift = (n % 4) * 8;
    update(port + AFSEL0 + (n/4)*4, 31u << shift, 1u << shift);
    update(port + PMODE, 3u << (2*n), 2u << (2*n));
}

// A 4 MHz SPI bit takes 250 ns. 10000 = 0, 11100 = 1, each symbol takes 1.25 us.
static void encode_pixel(unsigned index, uint32_t grb) {
    uint8_t *dest = &frame[LEADING_BYTES + 15*index];
    unsigned bits = 0;
    uint32_t packed = 0;
    for (uint32_t mask = 1u << 23; mask; mask >>= 1) {
        packed = (packed << 5) | ((grb & mask) ? 0x1C : 0x10);
        bits += 5;
        if (bits >= 8) {
            bits -= 8;
            *dest++ = (uint8_t)(packed >> bits);
        }
    }
}

static void send_frame(uint32_t spi, uint32_t request) {
    // DMA1 channel 1, memory to peripheral, byte transfers, memory auto-increment.
    REG(DMA1 + CHCFG) = 0;
    REG(DMA1 + INTCLR) = 15;
    REG(DMA1 + MADDR) = (uintptr_t)frame;
    REG(DMA1 + PADDR) = spi + SPI_DAT;
    REG(DMA1 + CHSEL) = request;
    REG(DMA1 + TXNUM) = sizeof(frame);
    __asm volatile("dmb" ::: "memory");
    REG(DMA1 + CHCFG) = 0x3091;
    uint32_t start = ticks();
    REG(spi + SPI_CTRL2) = 5;
    while (!(REG(DMA1 + INTSTS) & 2)) {
        if ((REG(DMA1 + INTSTS) & 8) || elapsed(start) > 32000) stop(2);
    }
    while ((REG(spi + SPI_STS) & 5) != 1) {
        if (elapsed(start) > 32000) stop(3);
    }
    status.transfer_cycles = elapsed(start);
    status.remaining = REG(DMA1 + TXNUM);
    status.dma_flags = REG(DMA1 + INTSTS);
    status.spi_flags = REG(spi + SPI_STS);
    REG(spi + SPI_CTRL2) = 1;
    REG(DMA1 + CHCFG) = 0;
    if (status.remaining || (status.dma_flags & 8) || (status.spi_flags & 0x78)) stop(4);
    delay_us(300);
}

void Reset_Handler(void) {
    // Polling only. Leave the reset vector mapping at the boot alias (0x00000000).
    __asm volatile("cpsid i");
    for (uint32_t *p = &__bss_start; p < &__bss_end; ++p) *p = 0;
    status.signature = 0x4B423834;
    status.stage = 1;
    REG(RCC + 0x3C) |= 7;        // AHB1 GPIOA, GPIOB, GPIOC
    (void)REG(RCC + 0x3C);
    output(GPIOC, 6, 1);         // Disable the level shifter first.
    output(GPIOB, 9, 0);
    output(GPIOA, 7, 0);
    output(GPIOB, 15, 0);
    if ((REG(RCC) & 12) != 12 || (REG(RCC + 4) & 0x030F7E00u)) stop(1);
    REG(0xE000E014) = 0xFFFFFF;
    REG(0xE000E018) = 0;
    REG(0xE000E010) = 5;
    REG(RCC + 0x18) |= 0x80;     // DMA1
    REG(RCC + 0x1C) |= 0x100;    // SPI2
    REG(RCC + 0x20) |= 0x11;     // SPI1, AFIO
    spi_init(SPI1, GPIOA, 7);
    spi_init(SPI2, GPIOB, 15);
    for (unsigned i = 0; i < LEDS_PER_CHAIN; ++i) encode_pixel(i, 0);
    pin(GPIOB, 9, 1);
    delay_us(50000);
    pin(GPIOC, 6, 0);
    delay_us(300);
    status.stage = 2;
    send_frame(SPI1, 20);
    send_frame(SPI2, 22);
    status.stage = 3;
    status.encoded_grb = 0x200000; // Esc, green 32/255. All other pixels stay black.
    encode_pixel(0, status.encoded_grb);
    for (;;) {
        send_frame(SPI1, 20);
        ++status.green_frames;
        status.stage = 4;
        delay_us(125000);
    }
}
