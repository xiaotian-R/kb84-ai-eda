// Host-side USB SETUP packet and packet-memory test. No host keystrokes.
// This models register storage only. USB wire timings and toggles require a host.
#include "../kb.h"
static uint32_t registers[512];
static volatile Diag *const diag_ref=&diag;
#undef REG32
#define REG32(a) registers[((a)-0x40004800u)/4]
#include "../usb.c"
#include "../keys.c"
#include "../config.c"
volatile Diag diag;
int store_load(Config *c){(void)c;return 0;}
int store_save(const Config *c){(void)c;return 0;}
void *memset(void *s,int v,size_t n){
    uint8_t *d=s;while(n--)*d++=v;return s;
}
void *memcpy(void *s,const void *src,size_t n){
    uint8_t *d=s;const uint8_t *p=src;while(n--)*d++=*p++;return s;
}
int memcmp(const void *a,const void *b,size_t n){
    const uint8_t *p=a,*q=b;
    for(unsigned i=0;i<n;i++)if(p[i]!=q[i])return 1;
    return 0;
}
static uint8_t result[64];
static unsigned request(unsigned bm,unsigned b,unsigned value,unsigned index,unsigned length){
    uint8_t s[8]={bm,b,value,value>>8,index,index>>8,length,length>>8};
    put(RX0,s,8);BT(0,6)=0x8408;EP(0)=0x1150;STS=2;
    usb_poll(1);
    get(TX0,result,64);
    return BT(0,2);
}
static void complete(void){
    EP(0)=0x1040;STS=2;usb_poll(2);
}
static void data_out(const uint8_t *r,unsigned n){
    put(RX0,r,n);BT(0,6)=0x8400|n;EP(0)=0x140;STS=2;
    usb_poll(3);
}
#define CHECK(e) do{if(!(e))return __LINE__;}while(0)
#ifdef _WIN32
__declspec(dllexport)
#endif
int kb84_test(void){
    config_init();reset_bus();
    CHECK(ADDR==128 && !configured);
    CHECK(request(128,6,0x100,0,8)==8 && result[7]==64);
    CHECK(request(128,6,0x100,0,64)==18 && result[8]==9 && result[9]==18 && result[10]==1);
    request(0,5,9,0,0);CHECK(ADDR==128);complete();CHECK(ADDR==137);
    CHECK(request(128,6,0x200,0,255)==59 && result[4]==2 && result[36]==1);
    CHECK(result[27]==7 && result[29]==129 && result[52]==7 && result[54]==130);
    CHECK(request(129,6,0x2100,0,9)==9 && result[7]==sizeof keyboard_desc);
    CHECK(request(129,6,0x2100,1,9)==9 && result[7]==sizeof vendor_desc);
    CHECK(request(129,6,0x2200,0,255)==sizeof keyboard_desc && !memcmp(result,keyboard_desc,sizeof keyboard_desc));
    CHECK(request(129,6,0x2200,1,255)==sizeof vendor_desc && !memcmp(result,vendor_desc,sizeof vendor_desc));
    CHECK(request(128,6,0x302,0x409,255)==36 && result[2]=='K');
    request(0,9,1,0,0);CHECK(configured && usb_online());
    request(33,11,0,0,0);CHECK(request(161,3,0,0,1)==1 && !result[0]);
    request(33,10,6<<8,0,0);CHECK(request(161,2,0,0,1)==1 && result[0]==6);
    request(33,9,0x200,0,1);uint8_t led=2;data_out(&led,1);CHECK(locks==2);
    request(33,9,0x300,1,64);
    const uint8_t msg[64]={0x84,1,1,17};
    data_out(msg,64);
    CHECK(request(161,1,0x300,1,64)==64 && !memcmp(result,msg,4) && result[8]==44 && result[9]==3 && result[11]==2);
    // Simulate EP0 OUT while the main loop is busy rendering an LED frame.
    request(33,9,0x300,1,64);
    const uint8_t read_config[64]={0x84,1,2,18,0,0,56};
    put(RX0,read_config,64);BT(0,6)=0x8440;EP(0)=0x140;STS=2;
    usb_irq();
    CHECK(feature_waiting && diag_ref->feature==1);
    EP(0)=0x8840;STS=2;usb_poll(4);
    CHECK(!feature_waiting && diag_ref->feature==2);
    CHECK(request(161,1,0x300,1,64)==64 && !memcmp(result,read_config,7));
    CHECK(!memcmp(result+8,config.key[0],56));
    CHECK(EP(0)&0x20); // STATUS_OUT on control reads
    // New SETUP supersedes an abandoned write before the foreground commits it.
    request(33,9,0x300,1,64);
    put(RX0,read_config,64);BT(0,6)=0x8440;EP(0)=0x140;STS=2;
    usb_irq();
    CHECK(feature_waiting);
    CHECK(request(128,8,0,0,1)==1 && result[0]==1);
    CHECK(!feature_waiting && diag_ref->feature==2);
    uint8_t key[8]={2,0,4};
    usb_report(key);EP(0)=0x40;EP(1)=0x80c1;STS=2;usb_poll(6);
    get(TX1,result,8);
    CHECK(!memcmp(result,key,8) && BT(1,2)==8);
    CHECK(request(161,1,0x100,0,8)==8 && !memcmp(result,key,8));
    // Isolation releases host modifiers but returns the physical SW bitmap.
    uint8_t start_test[64]={0x84,1,8,19};
    request(33,9,0x300,1,64);
    pressed[60]=1;pressed[83]=1;EP(1)=0x80c1;
    data_out(start_test,64);
    CHECK(test_mode==TEST_ACTIVE);
    static const uint8_t zero[8]={0};
    get(TX1,result,8);
    CHECK(!memcmp(result,zero,8));
    CHECK(request(161,1,0x300,1,64)==64 && result[2]==8 && result[6]==15 && !result[7]);
    CHECK((result[10]&128) && result[19]==16 && result[22]==8);
    usb_report(key);
    CHECK(request(161,1,0x100,0,8)==8 && !memcmp(result,zero,8));
    start_test[2]=9;
    request(33,9,0x300,1,64);data_out(start_test,64);
    CHECK(test_mode==WAIT_RELEASE);
    CHECK(request(161,1,0x300,1,64)==64 && result[2]==9 && !result[7] && !result[6]);
    usb_report(key);
    CHECK(!memcmp(hid,zero,8));
    CHECK(!diag_ref->stalls);
    request(33,9,0x300,1,65);CHECK(diag.stalls==1);
    EP(0)=0x40;STS=8;usb_poll(25);CHECK(!usb_online());
    STS=2;usb_poll(26);CHECK(usb_online());
    STS=4;usb_poll(27);CHECK(!usb_online() && ADDR==128);
    return 0;
}
