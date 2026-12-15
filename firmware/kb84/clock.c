// N32H473CEU7, KB84 V1.5, X1 = 8 MHz. Called once from reset on the 8 MHz HSI.
#include <stdint.h>

#define REG32(a) (*(volatile uint32_t *)(uintptr_t)(a))
#define RCC_CTRL    REG32(0x40021000u)
#define RCC_CFG     REG32(0x40021004u)
#define RCC_CFG3    REG32(0x4002100Cu)
#define RCC_APB1EN  REG32(0x4002101Cu)
#define RCC_APB1RST REG32(0x40021028u)
#define RCC_PLLCTRL REG32(0x40021040u)
#define FLASH_AC    REG32(0x40022000u)
#define USB_FS_BIT (1u << 18)

static int ready(volatile uint32_t *reg, uint32_t mask, uint32_t expected) {
    for (uint32_t budget = 200000u; budget != 0u; --budget) {
        if ((*reg & mask) == expected) return 1;
    }
    return 0;
}

uint32_t clock_init(void) {
    // Do not reprogram a live PLL. The polling firmware leaves HSI on for Flash writes.
    if ((RCC_CFG & 0x0F000000u) || (RCC_CTRL & 1u)) return 1;
    RCC_CTRL |= 1u << 4;  // HSE crystal, no bypass
    if (!ready(&RCC_CTRL, 1u << 5, 1u << 5)) return 2;

    // One Flash wait state for 40 < HCLK <= 80 MHz. Keep prefetch off.
    FLASH_AC = (FLASH_AC & ~0x87u) | 1u;
    if ((FLASH_AC & 7u) != 1u) return 3;

    // HSE /1 x12 = 96 MHz, PLL input and output dividers both 1.
    // LPFC2, LPFR, LPFC1 for x8..x24 per N32H47x SystemInit.
    // AHB divides SYSCLK by 2. APB1 and APB2 both use HCLK directly.
    RCC_CFG = (RCC_CFG & ~0x000F7FFFu) | 0x00080021u;
    RCC_PLLCTRL = (RCC_PLLCTRL & ~0x003F7FF0u) | 0x6340u;
    RCC_CTRL |= 1u;
    if (!ready(&RCC_CTRL, 2u, 2u)) return 4;
    RCC_CFG |= 0x08000000u;
    if (!ready(&RCC_CFG, 0x03000000u, 0x02000000u)) return 5;
    __asm volatile("dsb\nisb" ::: "memory");

    // USB_FS_Device uses PLL / 2 = 48 MHz, USBFSTM=0 for PCLK1 < 120 MHz.
    RCC_CFG3 = (RCC_CFG3 & ~0x000F8E00u) | 0x00020400u;
    RCC_APB1EN |= USB_FS_BIT;
    if (!(RCC_APB1EN & USB_FS_BIT)) return 6;
    RCC_APB1RST |= USB_FS_BIT;
    (void)RCC_APB1RST;
    RCC_APB1RST &= ~USB_FS_BIT;
    (void)RCC_APB1RST;
    // AF10 routes USB_FS_DM and DP to the peripheral. Without these
    // settings the D+ pull-up worked but the receiver stayed at SE0.
    REG32(0x4002C014u) = (REG32(0x4002C014u) & ~(31u<<24)) | (10u<<24);
    REG32(0x4002C018u) = (REG32(0x4002C018u) & ~31u) | 10u;
    REG32(0x4002C004u) &= ~(15u<<22);
    REG32(0x4002C008u) &= ~(3u<<11);
    REG32(0x4002C020u) &= ~(3u<<11);
    REG32(0x4002C000u) = (REG32(0x4002C000u) & ~(15u<<22)) | (10u<<22);
    return 0;
}
