#include "kb.h"

volatile Diag diag __attribute__((section(".diag")));
extern uint32_t __bss_start, __bss_end, __stack_top;
void *memcpy(void *dest,const void *src,size_t n){
    uint8_t *d=dest;const uint8_t *s=src;
    while(n--)*d++=*s++;
    return dest;
}
void *memset(void *dest,int c,size_t n){
    uint8_t *d=dest;
    while(n--)*d++=c;
    return dest;
}
int memcmp(const void *a,const void *b,size_t n){
    const uint8_t *p=a,*q=b;
    for(size_t i=0;i<n;i++)if(p[i]!=q[i])return (int)p[i]-q[i];
    return 0;
}
static void fault(void){
    diag.stage=0xff;
    if((REG32(0x4002103c)&6)==6){
        REG32(0x4002c824)=1u<<6;
        REG32(0x4002c424)=1u<<25;
    }
    for(;;)__asm volatile("nop");
}
void Reset_Handler(void){
    __asm volatile("cpsid i");
    // Default boot alias at 0x0. SysTick free-runs with no interrupt.
    memset(&__bss_start,0,(uintptr_t)&__bss_end-(uintptr_t)&__bss_start);
    memset((void*)&diag,0,sizeof diag);
    diag.magic=0x4b423834;diag.stage=1;
    REG32(0x4002103c)|=7;
    (void)REG32(0x4002103c);
    REG32(0x4002c824)=1u<<6;
    REG32(0x4002c800)=(REG32(0x4002c800)&~0x3000u)|0x1000;
    REG32(0x4002c424)=1u<<25;
    REG32(0x4002c400)=(REG32(0x4002c400)&~0xc0000u)|0x40000;
    diag.clock_error=clock_init();
    if(diag.clock_error)fault();
    diag.stage=2;
    scan_init();config_init();keys_reset();light_init();
    diag.stage=3;
    usb_init();
    REG32(0xe000e100u)=1u<<20; // USB_FS_LP_IRQn
    __asm volatile("dsb\nisb\ncpsie i" ::: "memory");
    REG32(0xe000e014)=0xffffff;
    REG32(0xe000e018)=0;
    REG32(0xe000e010)=5;
    while(!REG32(0xe000e018)){}
    uint32_t previous=REG32(0xe000e018), ms=0;
    uint8_t raw[84], report[8];
    unsigned ready=0;
    diag.stage=4;
    for(;;){
        __asm volatile("cpsid i" ::: "memory");
        usb_poll(ms);
        __asm volatile("cpsie i" ::: "memory");
        uint32_t cycles=(previous-REG32(0xe000e018))&0xffffff;
        if(cycles>=48000){
            unsigned steps=cycles/48000;
            previous=(previous-steps*48000)&0xffffff;
            ms+=steps;
            diag.ms=ms;++diag.ticks;
            scan_raw(raw);
            unsigned down=0;
            for(unsigned i=0;i<84;i++){diag.raw[i]=raw[i];down+=raw[i];}
            // A stuck switch at startup must not type into the host.
            if(!ready && !test_mode){
                if(!down){if(++diag.active>=12)ready=1;}else diag.active=0;
                if(!ready)memset(raw,0,84);
            }
            keys_tick(raw,report);
            down=0;
            for(unsigned i=0;i<84;i++){
                if(pressed[i]&&!diag.stable[i]){
                    ++diag.key_events;light_event(i,ms);
                }
                diag.stable[i]=pressed[i];down+=pressed[i];
            }
            diag.key_count=down;
            for(unsigned i=0;i<8;i++)diag.hid[i]=report[i];
            __asm volatile("cpsid i" ::: "memory");
            usb_report(report);
            __asm volatile("cpsie i" ::: "memory");
        }
        light_poll(ms,usb_online());
    }
}
__attribute__((section(".vectors"),used))
const uintptr_t vectors[160]={
    [0]=(uintptr_t)&__stack_top,[1]=(uintptr_t)Reset_Handler,
    [2 ... 35]=(uintptr_t)fault,[36]=(uintptr_t)usb_irq,[37 ... 159]=(uintptr_t)fault
};
