// Offline logic checks only. Run with node tester.test.mjs.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
const file = path => fs.readFileSync(new URL(path,import.meta.url),'utf8');
const html=file('KB84-Tester.html'), header=file('../layout.h');
const code=id=>html.split('<script id="'+id+'">')[1].split('</script>')[0];
const {TestRun,keys,rows,passed,KB84Reader}=vm.runInNewContext(
  code('model')+'\n'+code('protocol')+'\n;({TestRun,keys,rows,passed,KB84Reader})',{Uint8Array,DataView});
const table=name=>header.split(name+'[84] = {')[1].split('}')[0].match(/\d+/g).map(Number);
assert.equal(keys.length,84);
for(const row of rows)assert.equal(row.reduce((sum,key)=>sum+key[2],0),64);
assert.deepEqual(Array.from(keys,k=>k.pos),table('matrix_pos'));
assert.deepEqual(Array.from(keys,k=>k.hid),table('key_default'));
assert.deepEqual(Array.from(keys,k=>k.led-1),table('led_index'));
const run=new TestRun();
function sample(ms,...indices){
  const bits=new Uint8Array(11);
  for(const i of indices)bits[i>>3]|=1<<(i&7);
  run.sample(bits,ms);
}
const total=()=>run.data.filter(passed).length;
sample(0,0);sample(100); // held at connection
sample(200,1);sample(300); // wrong key
sample(400,0);sample(500,0,1);sample(600,1);sample(700);
sample(800,0);run.interrupt();sample(900);
assert.equal(total(),0);
for(let i=0;i<84;i++){
  assert.equal(run.target,i);
  sample(1000+i*200,i);assert.equal(total(),i);
  sample(1100+i*200);assert.equal(total(),i+1);
}
assert.equal(run.target,-1);
run.select(60);sample(20000);sample(20100,60);sample(23300,60);
run.isolate();sample(23400,60);sample(23500);
assert.equal(total(),83);assert.equal(run.target,60);
sample(23600,60);sample(23700);
assert.equal(total(),84);
let q,op;const ops=[];
const mock={
  async sendFeatureReport(id,bytes){
    assert.equal(id,0);assert.equal(bytes.length,64);
    assert.equal(bytes[0],132);assert.equal(bytes[1],1);
    op=bytes[2];ops.push(op);
    assert.ok([8,9].includes(op));assert.ok(bytes.slice(4).every(v=>v===0));q=bytes[3];
  },
  async receiveFeatureReport(){
    const extra=q%2,b=new Uint8Array(70);
    b.set([132,1,op,q],3+extra);
    if(op===8){
      b.set([15,0,44,3,0x81],3+extra+6);
      b[3+extra+22]=8;
    }
    return new DataView(b.buffer,3,64+extra);
  }
};
const reader=new KB84Reader(mock);
for(let i=0;i<260;i++)assert.equal((await reader.read())[10],8);
assert.ok(ops.every(op=>op===8));
// A release arriving during a poll waits for that reply, and runs only once.
const pending=reader.read();
const ending=reader.release();
assert.equal(ending,reader.release());
assert.equal((await pending)[10],8);
await ending;
assert.deepEqual(ops.slice(-2),[8,9]);
assert.equal(ops.filter(x=>x===9).length,1);
await assert.rejects(reader.read());
// Fail closed if an old firmware rejects the test opcode, or if the
// isolation bit, request sequence, packet shape, or end ACK is invalid.
for(const patch of [{7:1},{10:1},{3:123},{6:14},{22:0xff}]){
  const bad=new KB84Reader({...mock,async receiveFeatureReport(){
    const b=await mock.receiveFeatureReport();
    for(const [k,v] of Object.entries(patch))b.setUint8(+k+1,v);
    return b;
  }});
  await assert.rejects(bad.read());
}
const broken=new KB84Reader({...mock,async receiveFeatureReport(){return new DataView(new ArrayBuffer(64));}});
await assert.rejects(broken.read());
await assert.rejects(broken.release());
assert.doesNotMatch(html,/\.preventDefault\(/);
console.log('PASS KB84 layout, RevC isolated reads, exit handshake, malformed reports, 84 press/release cycles and retest');
