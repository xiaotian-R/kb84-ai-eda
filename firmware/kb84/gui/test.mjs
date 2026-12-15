// Headless tests. Run with Node 20+, clang and wasm-ld on PATH.
// Uses the actual C feature handler and key engine. No USB access or Flash writing.
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';

const html=fs.readFileSync(new URL('./KB84.html',import.meta.url),'utf8');
const code=html.match(/<script>([\s\S]*?)<\/script>/)[1];
const context={Uint8Array,DataView,clearTimeout,setTimeout};
const api=vm.runInNewContext(code+'\n;({KB84,parseProfile,profile,valid,defaults,keys,rows,ledRef,filter})',context);
const {KB84,parseProfile,profile,valid,defaults,keys,rows,ledRef,filter}=api;
assert.equal(keys.length,84);
assert.deepEqual(parseProfile(JSON.parse(fs.readFileSync(new URL('../../profiles/default.json',import.meta.url),'utf8'))),defaults());
assert.equal(rows.length,6);
for(const row of rows)assert.equal(row.reduce((s,k)=>s+k[2],0),64);
const layout=fs.readFileSync(new URL('../layout.h',import.meta.url),'utf8');
function table(name){return layout.split(name+'[84] = {')[1].split('}')[0].match(/\d+/g).map(Number)}
assert.deepEqual(Array.from(keys,k=>k[3]),table('matrix_pos'));
assert.deepEqual(Array.from(ledRef,k=>k-1),table('led_index'));
assert.deepEqual(Array.from(defaults().slice(0,168)),[...table('key_default'),...table('fn_default')]);
assert.deepEqual(parseProfile(JSON.parse(JSON.stringify(profile(defaults())))),defaults());
for(const [pos,val] of [[0,1],[120,189],[169,2],[552,6],[554,0],[811,1]]){
  const bad=defaults();bad[pos]=val;assert.throws(()=>valid(bad));
}
for(const n of [-1,256,3.5,'a',null]){
  const u=profile(defaults());u.light.perKey[2][1]=n;assert.throws(()=>parseProfile(u));
}
console.log('Geometry, default assignments, JSON validation and LED references passed.');

const input=[
  '#include "kb.h"','#include "config.c"','#include "keys.c"',
  'volatile Diag diag; uint8_t locks, req[64], resp[64], raw[84], report[8];',
  'Config nv; int has, writes;',
  'void *memset(void *p,int c,size_t n){for(size_t i=0;i<n;i++)((uint8_t*)p)[i]=c;return p;}',
  'void *memcpy(void *p,const void *q,size_t n){for(size_t i=0;i<n;i++)((uint8_t*)p)[i]=((const uint8_t*)q)[i];return p;}',
  'int store_load(Config *c){if(has)*c=nv;return has;}',
  'int store_save(const Config *c){nv=*c;diag.storage=1;writes++;return has=1;}',
  'void transfer(void){feature(req,resp);}',
  'void swipe(uint8_t key,int down,int ticks){raw[key]=down;while(ticks--)keys_tick(raw,report);}'
].join('\n');
const compile=spawnSync('clang',['--target=wasm32-unknown-unknown','-x','c','-','-Oz','-ffreestanding','-nostdlib','-Wl,--no-entry','-Wl,--export-all','-o','-'],{input,cwd:fileURLToPath(new URL('../',import.meta.url))});
if(compile.error)throw compile.error;
assert.equal(compile.status,0,compile.stderr.toString());
const {instance}=await WebAssembly.instantiate(compile.stdout);
const fw=instance.exports;
const mem=(sym,n)=>new Uint8Array(fw.memory.buffer,fw[sym].value,n);
fw.config_init();
assert.deepEqual(mem('config',812),defaults());
class Port {
  constructor(){Object.assign(this,filter,{opened:false,productName:'KB84 N32 Keyboard',collections:[filter],sent:0})}
  async open(){this.opened=true}
  async close(){this.opened=false}
  async sendFeatureReport(id,req){
    assert.equal(id,0);assert.equal(req.length,64);
    mem('req',64).set(req);fw.transfer();this.sent++;
  }
  async receiveFeatureReport(id){
    assert.equal(id,0);
    const n=this.sent%2,buf=new Uint8Array(80);
    buf.set(mem('resp',64),4+n);
    this.mutate?.(buf.subarray(4+n));
    return new DataView(buf.buffer,4,n+64);
  }
}
const emu=new Port(),kb=new KB84(emu);
await assert.rejects(kb.write(defaults(),false));
assert.deepEqual(await kb.read(),defaults());
const edit=profile(defaults());
edit.base[0]=192;
edit.fn[26]=199;
edit.macros[0]=[[1,6,3],[1,25,6]];
edit.macros[7]=Array.from({length:16},(_,i)=>[i,30,255]);
edit.light.mode=5;
edit.light.perKey[83]=[233,96,12];
const model=parseProfile(edit);
await kb.write(model,false);
assert.deepEqual(await kb.read(),model);
assert.equal(mem('writes',1)[0],0);
fw.swipe(0,1,5);
assert.deepEqual(Array.from(mem('report',8)),[1,0,6,0,0,0,0,0]);
assert.equal((await kb.info()).bits[0]&1,1);
fw.swipe(0,0,85);
await kb.write(model,true);
assert.equal(mem('writes',1)[0],1);
assert.deepEqual(mem('nv',812),model);
mem('config',812).fill(0);
fw.config_init();
assert.deepEqual(await kb.read(),model);
for(let i=0;i<84;i++){
  fw.swipe(i,1,5);
  const {bits}=await kb.info();
  assert.equal(bits[i>>3]&(1<<(i&7)),1<<(i&7));
  fw.swipe(i,0,5);
}
emu.mutate=b=>b[3]^=1;
await assert.rejects(kb.info());
emu.mutate=b=>b[8]^=1;
await assert.rejects(kb.write(defaults(),true));
assert.equal(mem('writes',1)[0],1);
emu.mutate=null;
console.log('WebHID mock ↔ C feature handler passed, including 64/65-byte reports, all switches, macro chords, readback, failure handling and simulated persistence.');

// Tiny DOM mock to exercise handlers without a desktop browser or hardware.
class E {
  constructor(tag='div',txt=''){
    this.tagName=tag.toUpperCase();this.textContent=txt;this.dataset={};this.children=[];
    this.style={setProperty:(k,v)=>{this.style[k]=v}};
    this.classList={add:()=>{},remove:()=>{},toggle:()=>{}};
  }
  append(...nodes){this.children.push(...nodes)}
  replaceChildren(...nodes){this.children=nodes}
  setAttribute(k,v){this[k]=v}
  addEventListener(k,v){this['on'+k]=v}
  closest(){return this}
  get childElementCount(){return this.children.length}
  all(){return [this,...this.children.flatMap(n=>n.all())]}
  byText(s){const el=this.all().find(n=>n.textContent===s);assert(el,s);return el}
  click(){assert(!this.disabled);return this.onclick?.({target:this})}
}
const root={};
for(const [,tag,id] of html.matchAll(/<(\w+)[^>]*\sid="([^"]+)"/g))root[id]=new E(tag);
for(const [,name] of html.matchAll(/data-page="([^"]+)"/g)){const el=new E('button');el.dataset.page=name;root.tabs.append(el)}
const fakeDoc={getElementById:id=>root[id],createElement:t=>new E(t),createTextNode:s=>new E('text',s),addEventListener:()=>{},body:new E()};
const hid={requestDevice:async()=>[emu],addEventListener:()=>{}};
const window={isSecureContext:true,addEventListener:()=>{}};
const timers={};
const gui=vm.createContext({...context,document:fakeDoc,navigator:{hid},window,confirm:()=>true,performance,matchMedia:()=>({matches:false}),setInterval:(f,n)=>{timers[n]=f}});
vm.runInContext(code,gui);
const tab=n=>root.tabs.onclick({target:root.tabs.children[n]});
assert.equal(root.board.children.length,84);
assert(root.apply.disabled);
await root.connect.click();
assert(!root.apply.disabled,root.status.textContent);
root.board.children[4].click();
root.panel.byText('A').click();
assert.equal(root.board.children[4].textContent,'A');
root.fn.click();root.panel.byText('特殊').click();root.panel.byText('禁用').click();
root.base.click();tab(1);
root.panel.byText('M2').click();root.panel.byText('＋ 添加一步').click();
root.panel.byText('将 M2 绑定到 F4').click();
tab(2);root.board.children[16].click();
root.panel.all().find(x=>x.title==='#ff761a').click();
await root.apply.click();
while(root.apply.disabled)await new Promise(r=>setTimeout(r,2));
assert.equal(mem('config',812)[4],193,root.status.textContent);
assert.equal(mem('config',812)[88],0);
assert.deepEqual([...mem('config',812).slice(558+16*3,561+16*3)],[255,118,26]);
tab(3);await new Promise(r=>setImmediate(r));
assert.equal(mem('test_mode',1)[0],1);
assert.equal(root.device.textContent,'KB84 已隔离');
fw.swipe(83,1,5);await timers[32]();
assert.deepEqual([...mem('report',8)],Array(8).fill(0));
assert(root.board.children[83].className.includes('down'));
fw.swipe(83,0,5);await timers[32]();
assert(root.board.children[83].className.includes('seen'));
tab(0);await new Promise(r=>setImmediate(r));
assert.equal(mem('test_mode',1)[0],2);
fw.swipe(83,0,12);assert.equal(mem('test_mode',1)[0],0);
await root.connect.click();assert(root.apply.disabled);
console.log('DOM mock passed offline start, connection, two-layer assignment, macro editor, individual color, apply, live detection and disconnect.');
