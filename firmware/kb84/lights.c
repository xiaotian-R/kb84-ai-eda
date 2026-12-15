// Dual GRB strings, 6 MHz SPI, nonblocking DMA1 channel 1.
// Bit cells are 1.333 us (0: 333 ns high, 1: 667 ns high).
#include "kb.h"
#include "layout.h"

enum { RCC=0x40021000, A=0x4002c000, B=0x4002c400, C=0x4002c800,
       S1=0x40011800,S2=0x40002400, DMA=0x40020000,
       FRAME=2+42*24+4, LIMIT=11000 };
static uint8_t frame[2][FRAME] __attribute__((aligned(4)));
static uint8_t color[84][3], touched[84];
static uint32_t when[84], since, last_frame;
static unsigned phase, clearing;

static void update(uint32_t addr,uint32_t mask,uint32_t v){REG32(addr)=(REG32(addr)&~mask)|v;}
static void signal(unsigned port,unsigned pin,int on){REG32(port+0x24)=1u<<(on?pin:pin+16);}
static void spi(unsigned base,unsigned port,unsigned pin){
    REG32(base)=0xd842; // 48 MHz / 8, single wire, TX only
    REG32(base+4)=1;
    REG32(port+0x20)&=~(1u<<pin);
    update(port+0x0c+4*(pin/4),31u<<24,1u<<24);
    update(port,3u<<(2*pin),2u<<(2*pin));
}
void light_init(void){
    REG32(RCC+0x18)|=0x80;REG32(RCC+0x1c)|=0x100;REG32(RCC+0x20)|=0x11;
    spi(S1,A,7);spi(S2,B,15);
}
void light_event(unsigned key,uint32_t ms){when[key]=ms;touched[key]=1;}
static void wheel(uint8_t *rgb,unsigned hue){
    hue%=768;
    unsigned n=hue>>8;
    rgb[n]=255-(hue&255);rgb[(n+1)%3]=hue&255;rgb[(n+2)%3]=0;
}
static void render(uint32_t ms){
    unsigned sum=0;
    unsigned t=(ms*config.speed)/14;
    for(unsigned i=0;i<84;i++){
        uint8_t *p=color[i];
        unsigned v=255;
        if(config.mode==2)wheel(p,t+((matrix_pos[i]&15)*38)+(matrix_pos[i]>>4)*17);
        else if(config.mode==5)memcpy(p,config.colors[i],3);
        else memcpy(p,config.rgb,3);
        if(config.mode==3){
            unsigned x=t&511;
            v=x<256?x:511-x;v=(v*v)/255;
        }else if(config.mode==4){
            uint32_t age=ms-when[i];
            if(age>=1800u/config.speed)touched[i]=0;
            v=pressed[i]?255:touched[i]?255-age*config.speed*255/1800:0;
        }
        for(unsigned ch=0;ch<3;ch++)p[ch]=(p[ch]*v)/255;
        if((i==46 && (locks&2)) || (i==14 && (locks&4)))p[0]=p[1]=p[2]=255;
        sum+=p[0]+p[1]+p[2];
    }
    // At 5 mA per channel, 11000 aggregate 8-bit units give about 216 mA
    // for the emitters alone. Brightness remains adjustable even on all-white.
    unsigned numerator=config.brightness*LIMIT;
    unsigned denominator=100*(sum>LIMIT ? sum : LIMIT);
    for(unsigned i=0;i<84;i++){
        unsigned j=led_index[i];
        uint8_t *dest=frame[j/42]+2+24*(j%42);
        unsigned c[3]={1,0,2};
        for(unsigned k=0;k<3;k++){
            unsigned value=clearing?0:(color[i][c[k]]*numerator)/denominator;
            for(unsigned bit=128;bit;bit>>=1)*dest++=(value&bit)?0xf0:0xc0;
        }
    }
}
static void begin(unsigned chain,uint32_t ms){
    unsigned base=chain?S2:S1;
    REG32(DMA)=0;REG32(DMA+0xa0)=15;
    REG32(DMA+4)=(uintptr_t)frame[chain];REG32(DMA+8)=base+12;
    REG32(DMA+12)=chain?22:20;REG32(DMA+16)=FRAME;
    __asm volatile("dmb" ::: "memory");
    REG32(DMA)=0x3091;REG32(base+4)=5;
    since=ms;phase=chain?4:3;
}
static void off(void){
    signal(C,6,1);signal(B,9,0);
    REG32(S1+4)=REG32(S2+4)=1;REG32(DMA)=0;
    phase=0;
}
void light_poll(uint32_t ms,int powered){
    diag.state=phase;
    if(!powered || !config.mode || !config.brightness || diag.dma_error){
        if(phase)off();
        return;
    }
    switch(phase){
    case 0:signal(C,6,1);signal(B,9,1);phase=1;since=ms;break;
    case 1:
        if(ms-since>=50){signal(C,6,0);phase=2;since=ms;clearing=1;}
        break;
    case 2:
        if(ms-since>=1 && (clearing || ms-last_frame>=20)){
            render(ms);last_frame=ms;begin(0,ms);
        }
        break;
    default:{
        unsigned base=phase==3?S1:S2;
        uint32_t dma=REG32(DMA+0xa4),sts=REG32(base+8);
        if((dma&8) || (sts&0x78)){diag.dma_error=(sts<<16)|dma;off();return;}
        if((dma&2) && (sts&5)==1 && !REG32(DMA+16)){
            REG32(base+4)=1;REG32(DMA)=0;
            if(phase==3)begin(1,ms);
            else{++diag.frames;phase=2;since=ms;clearing=0;}
        }else if(ms-since>10){diag.dma_error=0xffff;off();}
        break;
    }}
}
