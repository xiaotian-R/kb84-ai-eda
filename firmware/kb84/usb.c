// N32H473 USB_FS_Device. Control EP0, keyboard EP1, vendor feature reports on EP0.
// 1209:0001 is a non-unique in-house test PID only. Obtain a VID/PID for distribution.
#include "kb.h"

#define EP(n) REG32(0x40004800u + 4u*(n))
#define CTRL EP(16)
#define STS  EP(17)
#define TABLE EP(18)
#define ADDR EP(20)
#define PMA(byte) REG32(0x40004c00u + (byte)*2u)
#define BT(n,off) PMA((n)*8u + (off))
enum { TX0=64, RX0=128, TX1=192, TX2=200, TCTR=0x1000, RCTR=0x100,
       TXSTAT=0xc000, RXSTAT=0xc00, VALID=3, NAK=2, STALL=1 };
static const uint8_t keyboard_desc[]={
    5,1,9,6,0xa1,1,5,7,0x19,224,0x29,231,0x15,0,0x25,1,0x75,1,0x95,8,0x81,2,
    0x95,1,0x75,8,0x81,1,0x95,5,0x75,1,5,8,0x19,1,0x29,5,0x91,2,
    0x95,1,0x75,3,0x91,1,0x95,6,0x75,8,0x15,0,0x25,115,5,7,0x19,0,0x29,115,0x81,0,0xc0
};
static const uint8_t vendor_desc[]={
    0x06,0x60,0xff,9,0x61,0xa1,1,0x15,0,0x26,255,0,0x75,8,
    0x95,64,9,0x62,0xb1,2,0x95,1,9,0x63,0x81,2,0xc0
};
static const uint8_t device[]={
    18,1,0,2,0,0,0,64,0x09,0x12,1,0,0,1,1,2,3,1
};
static const uint8_t configuration[]={
    9,2,59,0,2,1,0,0x80,250,
    9,4,0,0,1,3,1,1,0, 9,0x21,0x11,1,0,1,0x22,sizeof keyboard_desc,0,
    7,5,0x81,3,8,0,1,
    9,4,1,0,1,3,0,0,0, 9,0x21,0x11,1,0,1,0x22,sizeof vendor_desc,0,
    7,5,0x82,3,1,0,16
};
_Static_assert(sizeof configuration==59,"configuration length");
static const char *const labels[]={"","KB84","KB84 N32 Keyboard","KB84-CE-01"};
static uint8_t buf[64], reply[64], hid[8], last[8], configured, protocol, pending, idle[2], submit;
static uint32_t last_ms;
static uint8_t need_out;
static volatile uint8_t feature_waiting;
uint8_t locks;

static void put(unsigned addr,const uint8_t *p,unsigned n) {
    for(unsigned i=0;i<n;i+=2) PMA(addr+i)=p[i] | (i+1<n ? p[i+1]<<8 : 0);
}
static void get(unsigned addr,uint8_t *p,unsigned n) {
    for(unsigned i=0;i<n;i+=2){
        unsigned v=PMA(addr+i);
        p[i]=v; if(i+1<n) p[i+1]=v>>8;
    }
}
// Write 1 to toggle endpoint state bits. CTR flags use write-zero-to-clear.
static void control_kind(unsigned tx,unsigned rx,unsigned kind) {
    uint32_t old=EP(0);
    EP(0)=0x40 | kind | TCTR | RCTR | ((old ^ ((tx<<14)|(rx<<10))) & (TXSTAT|RXSTAT));
}
static void control(unsigned tx,unsigned rx){control_kind(tx,rx,0);}
static void tx_state(unsigned ep,unsigned state,int reset_toggle) {
    uint32_t old=EP(ep);
    EP(ep)=0xc0 | ep | TCTR | RCTR | ((old ^ (state<<14))&TXSTAT)
           | (reset_toggle ? (old&0x2000) : 0u);
}
static void send(const uint8_t *data,unsigned n,unsigned limit){
    if(n>limit)n=limit;
    put(TX0,data,n);
    BT(0,2)=n;
    control_kind(VALID,VALID,limit?0x20u:0u);
}
static void stall(void){++diag.stalls; control(STALL,STALL);}
static void ack(void){send(buf,0,0);}
static void describe(unsigned type,unsigned i,unsigned intf,unsigned n){
    if(type==1 && !i) send(device,sizeof device,n);
    else if(type==2 && !i) send(configuration,sizeof configuration,n);
    else if(type==0x21 && intf<2) send(configuration+(intf?43:18),9,n);
    else if(type==0x22 && !intf) send(keyboard_desc,sizeof keyboard_desc,n);
    else if(type==0x22 && intf==1) send(vendor_desc,sizeof vendor_desc,n);
    else if(type==3 && i<4){
        unsigned l=2;
        buf[1]=3;
        if(!i) {buf[2]=9;buf[3]=4;l=4;}
        else for(const char *s=labels[i];*s && l<64;s++){buf[l++]=*s;buf[l++]=0;}
        buf[0]=l;
        send(buf,l,n);
    }else stall();
}
static void set_config(unsigned c){
    diag.config=configured=c;
    for(unsigned ep=1;ep<=2;ep++){
        BT(ep,0)=ep==1?TX1:TX2; BT(ep,2)=0;
        tx_state(ep,c?NAK:0,1);
    }
    submit=1;
}
static void reset_bus(void){
    ADDR=0x80;
    TABLE=0;
    BT(0,0)=TX0; BT(0,2)=0; BT(0,4)=RX0; BT(0,6)=0x8400;
    EP(0)=0x40;
    control(NAK,VALID);
    pending=0; need_out=0; feature_waiting=0; protocol=1; idle[0]=idle[1]=0; locks=0;
    diag.suspend=0;
    set_config(0);
}
static void setup(void){
    unsigned op=buf[0]*256u+buf[1],val=buf[2]+256u*buf[3],i=buf[4]+256u*buf[5],n=buf[6]+256u*buf[7];
    diag.setup0=op|(val<<16);diag.setup1=i|(n<<16);
    diag.last_setup[diag.setup&15][0]=diag.setup0;
    diag.last_setup[diag.setup&15][1]=diag.setup1;
    ++diag.setup;
    pending=need_out=feature_waiting=0;
    switch(op){
    case 0x8006:case 0x8106:describe(val>>8,val&255,i,n);return;
    case 0x0005:if(val>127)break;pending=val|128;ack();return;
    case 0x0009:if(val>1)break;set_config(val);ack();return;
    case 0x8008:send(&configured,1,n);return;
    case 0x8000:case 0x8100:case 0x8200:
        buf[0]=buf[1]=0;
        if(op==0x8200 && (i==0x81 || i==0x82)) buf[0]=(EP(i&15)&TXSTAT)==0x4000;
        send(buf,2,n);return;
    case 0x0201:case 0x0203:
        if(val || (i!=0x81 && i!=0x82))break;
        tx_state(i&15,op==0x0201?NAK:STALL,1);submit=1;ack();return;
    case 0x810a:if(i>1)break;buf[0]=0;send(buf,1,n);return;
    case 0x010b:if(val || i>1)break;ack();return;
    case 0x210a:if(i>1)break;idle[i]=val>>8;ack();return;
    case 0xa102:if(i>1)break;send(idle+i,1,n);return;
    case 0x210b:if(i!=0 || val>1)break;protocol=val;ack();return;
    case 0xa103:if(i)break;send(&protocol,1,n);return;
    case 0xa101:
        if(i==0 && val==0x100)send(hid,8,n);
        else if(i==0 && val==0x200)send(&locks,1,n);
        else if(i==1 && val==0x300)send(reply,64,n);
        else if(i==1 && val==0x100){buf[0]=0;send(buf,1,n);}
        else stall();
        return;
    case 0x2109:
        if(i==0 && val==0x200 && n==1)need_out=1;
        else if(i==1 && val==0x300 && n==64)need_out=64;
        else break;
        control(NAK,VALID);return;
    }
    stall();
}
void usb_init(void){
    CTRL=0x100;
    for(volatile unsigned i=0;i<1000000;i++){} // force a visible disconnect on warm reset
    CTRL=0;
    STS=0;
    reset_bus();
    CTRL=0x2000|0x7e;
}
int usb_online(void){return configured && !diag.suspend;}
void usb_report(const uint8_t r[8]){
    if(test_mode)memset(hid,0,8);
    else memcpy(hid,r,8);
}
static void service(uint32_t now){
    uint32_t s=STS;
    if(s&0x04){STS=0;reset_bus();diag.sof_ms=now;++diag.resets;return;}
    if(s&0xbb){
        STS=(~(s&0xbb))&0xff;
        if(s&0x08)diag.suspend=1;
        if(s&0x12){diag.suspend=0;diag.sof_ms=now;}
        if(s&0xa0)++diag.err_usb;
    }
    if(now-diag.sof_ms>8)diag.suspend=1;
    unsigned ep=EP(0);
    // Complete a preceding status IN before a simultaneous new SETUP.
    if((ep&TCTR) && pending){ADDR=pending;pending=0;}
    if(ep&RCTR){
        unsigned n=(ep&0x10)?8u:BT(0,6)&1023;
        if(n<=64)get(RX0,buf,n);
        EP(0)=0x40; // consume RX and any preceding IN completion
        ++diag.rx;
        if((ep&0x10) && n==8)setup();
        else if(n==0){need_out=0;control(NAK,VALID);}
        else if(n==need_out && n<=64){
            need_out=0;
            if(n==1){locks=buf[0]&31;ack();}
            else {
                // Acknowledge only after the foreground applies the feature.
                control(NAK,NAK);
                feature_waiting=1;
            }
        }else stall();
    }else if(ep&TCTR){
        // Hardware already changed TX to NAK. Preserve RX and STATUS_OUT.
        EP(0)=0x40|RCTR|(ep&0x20);
    }
    if(EP(1)&TCTR){EP(1)=0xc1|RCTR;++diag.tx;}
    if(EP(2)&TCTR)EP(2)=0xc2|RCTR;
}
void usb_irq(void){service(diag.ms);}
// Foreground only, with USB interrupt masked. No config or Flash writes in ISR.
void usb_poll(uint32_t now){
    service(now);
    if(feature_waiting){
        feature_waiting=0;
        unsigned was_testing=test_mode;
        feature(buf,reply);++diag.feature;
        if(test_mode==TEST_ACTIVE && was_testing!=TEST_ACTIVE){
            // Release any modifier already held on the host. Discard an unsent
            // normal report before allowing the tester to receive confirmation.
            if((EP(1)&TXSTAT)==TXSTAT)tx_state(1,NAK,0);
            memset(hid,0,8);
            submit=1;
        }
        ack();
    }
    if(usb_online() && (EP(1)&TXSTAT)==0x8000 &&
       (submit || memcmp(last,hid,8) || (idle[0] && now-last_ms>=4u*idle[0]))){
        put(TX1,hid,8);BT(1,2)=8;tx_state(1,VALID,0);
        memcpy(last,hid,8);last_ms=now;submit=0;++diag.report_count;
    }
}
