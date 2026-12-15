// Run in plain Node. Minimal DOM for the offline explorer. No browser or hardware required.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';

const html = readFileSync(new URL('./index.html', import.meta.url), 'utf8');
const payload = html.match(/<script type="application\/json" id="dataset">([\s\S]*?)<\/script>/)[1];
const app = html.match(/<script id="app">([\s\S]*?)<\/script>/)[1];
assert.doesNotMatch(app, /navigator|fetch\(|XMLHttpRequest|localStorage|sessionStorage|key(?:down|up|press)/);
assert.match(html, /connect-src 'none'/);

class Element {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.attrs = {};
    this.dataset = {};
    this.textContent = '';
    this.style = {setProperty(k, v) {this[k] = v;}};
  }
  setAttribute(name, value) { this.attrs[name] = value; }
  appendChild(child) { this.children.push(child); }
  replaceChildren() { this.children = []; }
  scrollTo({left}) {this.scrollLeft=left;}
  scrollLeft=0;
  getBoundingClientRect() {return {left: 60, right: 80};}
}
const elements = new Map();
for (const m of html.matchAll(/<([\w-]+)[^>]*\sid="([^"]+)"/g)) {
  assert(!elements.has(m[2]), 'Duplicate id '+m[2]);
  elements.set(m[2], new Element(m[1]));
}
const get = id => {
  assert(elements.has(id), 'Missing element '+id);
  return elements.get(id);
};
const text = id => get(id).textContent;
get('dataset').textContent = payload;
const {keys, gpio, sources} = JSON.parse(payload);
assert.equal(Object.keys(sources).length, 5);
assert.equal(keys.length, 84);
assert.equal(new Set(keys.map(k=>k.led)).size, 84);
assert.equal(keys.reduce((n,k)=>n+k.cycles, 0), 85);
const modes = Array.from(html.matchAll(/data-mode="(\w+)"/g), m => {
  const el = new Element('button'); el.dataset.mode = m[1]; return el;
});
assert.equal(modes.length, 3);
let timer=null, onVisibility=null;
const document = {
  getElementById:get,
  createElement:name=>new Element(name),
  createElementNS:(_,name)=>new Element(name),
  querySelectorAll:sel=>sel==='[data-mode]' ? modes : [],
  addEventListener(name, fn){assert.equal(name,'visibilitychange'); onVisibility = fn;}
};
runInNewContext(app,{
  document, matchMedia:()=>({matches:true}),
  setInterval(fn){assert.equal(timer,null); timer=fn; return 3;},
  clearInterval(id){assert.equal(id,3); timer=null;}
});
const buttons=get('bed').children;
assert.equal(buttons.length,84);
assert.equal(get('choose').children.length,84);
assert.equal(text('identity'),'SW61  /  左 Shift');
assert.equal(text('pc'),'PB0 · 17');
assert.equal(text('pr'),'PA4 · 12');
assert.match(text('net'),/\$1N82/);
assert.equal(text('position'),'第 19 / 42 颗');
for (const mode of modes) {
  mode.onclick();
  assert.equal(mode.attrs['aria-pressed'],'true');
  for (const k of keys) {
    buttons[k.i-1].onclick();
    assert.equal(buttons.filter(e=>e.attrs['aria-pressed']==='true').length,1);
    assert.equal(buttons[k.i-1].attrs['aria-pressed'],'true');
    assert.equal(text('sw'),'SW'+k.i);
    assert.equal(text('d'),'D'+k.i);
    assert.equal(text('led'),'LED'+k.led);
    assert.equal(text('cycles'),k.cycles);
    assert.equal(text('status'),'✓ 通过');
    assert.equal(text('col'),'COL'+k.col);
    assert.equal(text('row'),'ROW'+k.row);
    assert.equal(text('pr'),gpio['ROW'+k.row].join(' · '));
    assert.equal(text('pc'),gpio['COL'+k.col].join(' · '));
    assert.equal(get('dots').children.filter(e=>e.className==='now').length,1);
    assert.equal(get('dots').children[k.ordinal-1].className,'now');
    const path = get('path').children;
    if (mode.dataset.mode==='rgb') {
      assert.equal(path.filter(s=>s.tag==='circle').length,84);
      assert.equal(path.filter(s=>s.tag==='polyline'&&s.attrs.class==='stream').length,2);
    } else assert.equal(path.length,0);
  }
}
assert.equal(text('cycles'),2);
assert.equal(text('led'),'LED75');
get('next').onclick(); assert.equal(text('sw'),'SW1');
get('prev').onclick(); assert.equal(text('sw'),'SW84');
get('choose').value='79'; get('choose').onchange();
assert.equal(text('identity'),'SW80  /  Fn');
assert.equal(text('led'),'LED79');
get('walk').onclick();
for (let i=0;i<84;i++)timer();
assert.equal(text('sw'),'SW80');
assert.equal(timer,null);
get('walk').onclick(); buttons[0].onclick(); assert.equal(timer,null);
get('walk').onclick(); document.hidden=true; onVisibility(); assert.equal(timer,null);
console.log('PASS: offline explorer, 84 keys x 3 views, RGB paths, archived results, navigation and pause.');

