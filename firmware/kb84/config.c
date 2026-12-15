// Vendor Feature reports, fixed length 64, no Report ID. All offsets little endian.
#include "kb.h"

Config config;
static Config staged;
static uint8_t editing, previous_mode;

static void defaults(void) {
    memset(&config,0,sizeof config);
    keys_defaults(&config);
    config.mode=2;config.brightness=35;config.speed=5;
    config.rgb[0]=25;config.rgb[1]=180;config.rgb[2]=255;
    for(unsigned i=0;i<84;i++)memcpy(config.colors[i],config.rgb,3);
}
static int valid(const Config *c){
    if(c->mode>5 || c->brightness>100 || !c->speed || c->speed>10 ||
       c->reserved[0] || c->reserved[1])return 0;
    for(unsigned l=0;l<2;l++)for(unsigned i=0;i<84;i++){
        uint8_t v=c->key[l][i];
        if(v==0 || v==2 || (l && v==1) || (v>=4 && v<=115) || (v>=192 && v<=199)
            || (v>=208 && v<=213) || (v>=224 && v<=231))continue;
        return 0;
    }
    for(unsigned i=0;i<8;i++)for(unsigned j=0;j<16;j++){
        uint8_t v=c->macro[i][j][1];
        if(v && (v<4 || v>115))return 0;
    }
    return 1;
}
void config_init(void){
    if(!store_load(&config) || !valid(&config))defaults();
    previous_mode=config.mode?config.mode:2;
}
void light_action(uint8_t code){
    switch(code){
    case 208:
        if(config.mode){previous_mode=config.mode; config.mode=0;}
        else config.mode=previous_mode;
        break;
    case 209:config.mode=config.mode%5+1;break;
    case 210:config.brightness=config.brightness<95?config.brightness+5:100;break;
    case 211:config.brightness=config.brightness>5?config.brightness-5:0;break;
    case 212:if(config.speed<10)config.speed++;break;
    case 213:if(config.speed>1)config.speed--;break;
    }
}
void feature(const uint8_t in[64],uint8_t out[64]){
    uint32_t off=in[4]+256u*in[5],n=in[6];
    memset(out,0,64);memcpy(out,in,7);
    out[7]=1;
    if(in[0]!=0x84 || in[1]!=1 || in[7]!=0)return;
    if(in[2]==2 || in[2]==3){
        if(!n || n>56 || off+n>sizeof(Config))return;
    }else if(off || n)return;
    out[7]=0;
    switch(in[2]){
    case 9:keys_isolate(0);break;
    case 8: // Start or renew the tester and return the same scan as INFO.
        keys_isolate(1);
        /* fall through */
    case 1:
        out[6]=15;
        out[8]=sizeof(Config)&255;out[9]=sizeof(Config)>>8;
        out[10]=(diag.storage!=0) | (in[2]==8 ? 0x80 : 0);
        out[11]=locks;
        for(unsigned i=0;i<84;i++)if(pressed[i])out[12+i/8]|=1u<<(i%8);
        break;
    case 2:memcpy(out+8,(uint8_t*)&config+off,n);break;
    case 3:
        if(!editing)out[7]=2;
        else memcpy((uint8_t*)&staged+off,in+8,n);
        break;
    case 4:
        if(!editing || !valid(&staged)){out[7]=3;break;}
        config=staged;editing=0;
        if(config.mode)previous_mode=config.mode;
        keys_reset();break;
    case 5:if(!store_save(&config))out[7]=4;break;
    case 6:defaults();keys_reset();editing=0;previous_mode=2;break;
    case 7:staged=config;editing=1;break;
    default:out[7]=1;break;
    }
}
