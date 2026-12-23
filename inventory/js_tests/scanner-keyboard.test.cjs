const {test} = require('node:test');
const assert = require('node:assert/strict');
const core = require('../static/inventory/js/scanner-core.js');
const keyboard = require('../static/inventory/js/scanner-keyboard.js');

class Target {
  handlers = new Map();
  addEventListener(name, fn) {
    if (!this.handlers.has(name)) this.handlers.set(name, new Set());
    this.handlers.get(name).add(fn);
  }
  removeEventListener(name, fn) { this.handlers.get(name).delete(fn); }
  count() { return [...this.handlers.values()].reduce((sum, set) => sum + set.size, 0); }
  fire(type, props = {}) {
    const e = {type, target:this, cancelable:true, defaultPrevented:false,
      preventDefault(){ this.defaultPrevented = true; },
      stopImmediatePropagation(){ this.stopped = true; }, ...props};
    for (const fn of this.handlers.get(type) || []) fn(e);
    return e;
  }
}

function fixture(extra = {}, doc = new Target()) {
  if (!doc.defaultView) {
    doc.defaultView = new Target();
    doc.defaultView.MutationObserver = class {
      constructor(fn) { this.change = fn; }
      observe(node) { node.observer = this; }
      disconnect() { this.disconnected = true; }
    };
  }
  const input = Object.assign(new Target(), {
    ownerDocument:doc, tagName:'INPUT', type:'text', value:'', isConnected:true,
    hasAttribute: name => name === 'data-scanner-input',
    matches() { return !!this.disabled; },
    focus() { if (doc.activeElement !== this) doc.activeElement?.blur(); doc.activeElement = this; },
    blur() { doc.activeElement = null; this.fire('blur'); },
    setRangeText(t) { this.value += t; }
  });
  const ctx = {operation:'purchase', lineKey:'tmp', productId:'1', revision:1, serialized:true, expectedQuantity:1000};
  const entries = [], events = [], calls = [];
  const scanner = core.create({readContext:()=>ctx, readEntries:()=>entries,
    onCandidate:extra.insert || (c=>{entries.push(c.value); return true;})});
  const wrapped = {...scanner, ingest(c){ calls.push(c); return scanner.ingest(c); }};
  const adapter = keyboard.create({input,scanner:wrapped,terminators:extra.keys,
    announce:r=>{events.push(r); extra.feedback?.(r);}});
  const key = (key, props)=>input.fire('keydown',{key,...props});
  function type(value) { input.value += value; input.fire('input'); }
  return {doc,input,entries,events,calls,ctx,scanner,wrapped,adapter,key,type};
}

test('binding requires a dedicated target, valid core and supported suffix', () => {
  const f = fixture();
  assert.equal(f.scanner.getState(),'IDLE');
  assert.equal(f.doc.activeElement,undefined);
  assert.throws(()=>keyboard.create());
  assert.throws(()=>keyboard.create({input:f.input,scanner:core.create()}));
  f.adapter.destroy();
  for (const field of [{type:'password'},{type:'number'},{name:'price'},{value:'existing'},{hasAttribute:()=>true}]) {
    assert.throws(()=>keyboard.create({input:{...f.input,...field},scanner:f.scanner}));
  }
  for (const scanner of [null,{}]) assert.throws(()=>keyboard.create({input:f.input,scanner}));
  for (const terminators of [[],['Escape'],'Tab']) {
    assert.throws(()=>keyboard.create({input:f.input,scanner:f.scanner,terminators}));
  }
});

test('original keyboard data reaches the real core once and Enter never bubbles', () => {
  const f=fixture();
  f.input.focus();
  assert.ok(f.key('Enter').defaultPrevented);
  f.adapter.start();
  for (const raw of ['K86826532','HMS0BP5XH4C','0000123456','TEST-00001','TEST-00002',
    'ABC/12345','4752224007148','6941264038580','38:32:7A:04:87:74',' lower ']) {
    f.type(raw);
    const event = f.key('Enter',{code:'NumpadEnter'});
    assert.ok(event.stopped && event.defaultPrevented);
    f.input.fire('keyup',{key:'Enter'});
    assert.deepEqual(f.calls.at(-1),{value:raw,source:'keyboard',format:null});
    assert.equal(f.input.value,'');
  }
  assert.equal(f.entries.length,10);
  assert.equal(f.entries.at(-1),'LOWER');
  f.key('Enter');
  assert.equal(f.calls.length,10);
  f.adapter.pause();
  assert.ok(f.key('Enter').defaultPrevented);
});

test('composition, modifiers, editing, Tab navigation and manual completion',()=>{
  const f=fixture({keys:['Tab']});
  f.adapter.start();
  f.type('abc');
  f.input.fire('compositionstart');
  f.key('Enter');
  f.key('Tab');
  f.input.fire('compositionend');
  for (const prop of ['repeat','ctrlKey','metaKey','shiftKey','altKey','isComposing']) f.key('Tab',{[prop]:true});
  for (const key of ['Delete','Backspace','c','v']) assert.equal(f.key(key).defaultPrevented,false);
  assert.ok(f.key('Enter').defaultPrevented);
  assert.deepEqual(f.calls,[]);
  assert.ok(f.key('Tab').defaultPrevented);
  assert.equal(f.key('Tab').defaultPrevented,false);
  f.type('manual');
  assert.equal(f.adapter.complete().code,'CANDIDATE_ACCEPTED');
  assert.deepEqual(f.entries,['ABC','MANUAL']);
});

test('CR, LF and CRLF in beforeinput never split a payload into valid parts',()=>{
  const f=fixture();
  f.adapter.start();
  for (const suffix of ['\r','\n','\r\n']) {
    f.type('ABC'+f.entries.length);
    assert.ok(f.input.fire('beforeinput',{data:suffix}).defaultPrevented);
    f.key('Enter');
  }
  assert.deepEqual(f.entries,['ABC0','ABC1','ABC2']);
  f.input.fire('beforeinput',{data:'a\nb'});
  assert.equal(f.events.at(-1).code,'REVIEW_REQUIRED');
  f.adapter.resume();
  const paste=text=>f.input.fire('paste',{clipboardData:{getData:()=>text}});
  assert.equal(paste('single').defaultPrevented,false);
  f.type('single');
  f.key('Enter');
  f.type('a,b');
  f.key('Enter');
  assert.equal(f.events.at(-1).code,'INVALID_INPUT');
  assert.ok(paste('x\r\ny').defaultPrevented);
  assert.equal(f.input.value,'');
  assert.equal(f.entries.length,4);
});

test('interruptions discard partials and require an explicit restart',()=>{
  for (const interrupt of [
    f=>f.input.blur(), f=>f.doc.defaultView.fire('blur'),
    f=>{f.doc.hidden=true; f.doc.fire('visibilitychange');},
    f=>f.key('Escape'), f=>f.adapter.pause(), f=>f.adapter.reset(),
    ...['disabled','readOnly','isConnected'].map(k=>f=>{
      f.input[k]=k!=='isConnected'; f.input.observer.change();
    })
  ]) {
    const f=fixture();
    f.adapter.start();
    f.type('PART');
    interrupt(f);
    assert.equal(f.input.value,'');
    assert.equal(f.events.at(-1).discarded,true);
    f.doc.hidden=false;
    Object.assign(f.input,{disabled:false,readOnly:false,isConnected:true});
    f.input.focus();
    f.type('stray');
    f.key('Enter');
    assert.deepEqual(f.calls,[]);
    f.adapter.resume();
    f.type('NEW');
    f.key('Enter');
    assert.deepEqual(f.entries,['NEW']);
  }
});

test('core rejections cannot contaminate a later capture',()=>{
  const f=fixture();
  f.adapter.start();
  f.ctx.expectedQuantity=1;
  for(const [raw,code] of [['x','CANDIDATE_ACCEPTED'],['X','DUPLICATE'],['Y','LIMIT_REACHED'],
    ['https://example.test','REVIEW_REQUIRED'],['X'.repeat(161),'TOO_LONG']]) {
    f.type(raw);
    assert.ok(f.key('Enter').defaultPrevented);
    assert.equal(f.events.at(-1).code,code);
    assert.equal(f.input.value,'');
  }
  f.type('tail');
  f.key('Enter');
  assert.equal(f.calls.length,5);
  for(const prop of ['productId','lineKey']) {
    f.adapter.resume();
    f.type('PART');
    f.ctx[prop]='changed';
    f.key('Enter');
    assert.equal(f.events.at(-1).code,'STALE_CONTEXT');
  }
  f.adapter.resume();
  f.ctx.expectedQuantity=-1;
  f.type('x');
  f.key('Enter');
  assert.equal(f.events.at(-1).code,'INVALID_QUANTITY');
  assert.deepEqual(f.entries,['X']);
});

test('independent instances transfer focus and release all listeners and ownership',()=>{
  const a=fixture(), b=fixture({},a.doc);
  a.adapter.start();
  a.type('unfinished');
  b.adapter.start();
  assert.equal(a.scanner.getState(),'PAUSED');
  a.adapter.destroy();
  a.adapter.destroy();
  assert.equal(a.adapter.start().code,'ADAPTER_DESTROYED');
  assert.equal(a.input.count(),0);
  assert.ok(a.input.observer.disconnected);
  b.type('B');
  b.key('Enter');
  b.adapter.destroy();
  assert.equal(b.doc.count()+b.doc.defaultView.count()+b.input.count(),0);
  assert.deepEqual(b.entries,['B']);
  assert.equal(b.scanner.getState(),'PAUSED');
  keyboard.create({input:b.input,scanner:b.wrapped}).destroy();
});

test('feedback reentry and callback failures never retry an insertion',()=>{
  for(const [insert,code] of [[()=>false,'CALLBACK_REJECTED'],[()=>{throw Error();},'CALLBACK_ERROR']]) {
    const f=fixture({insert,feedback(){f.adapter.complete(); throw Error();}});
    f.adapter.start();
    f.type('TEST');
    f.key('Enter');
    assert.equal(f.events.at(-1).code,code);
    assert.equal(f.calls.length,1);
  }
});

test('continuous workloads retain fixed listener counts and deliver each candidate once',()=>{
  const f=fixture();
  const count=()=>f.doc.count()+f.doc.defaultView.count()+f.input.count();
  const initial=count();
  for (const size of [10,50,100,200,500,1000]) {
    f.adapter.start();
    for(let i=f.entries.length;i<size;i++) { f.type(String(i)); f.key('Enter'); }
    assert.equal(f.entries.length,size);
    assert.equal(f.calls.length,size);
    assert.equal(count(),initial);
  }
  for(let i=0;i<100;i++){ f.type('0'); f.key('Enter'); }
  assert.equal(f.entries.length,1000);
  assert.equal(f.events.at(-1).code,'DUPLICATE');
});

test('a long gap invalidates an uncertain append or suffix without accepting the partial',()=>{
  for(const suffix of [true,false]){
    const f=fixture();
    f.adapter.start();
    f.input.value='PART';
    f.input.fire('input',{timeStamp:1});
    const event=suffix ? f.key('Enter',{timeStamp:6000}) :
      f.input.fire('beforeinput',{timeStamp:6000,data:'X'});
    assert.ok(event.defaultPrevented);
    assert.equal(f.events.at(-1).code,'INTERRUPTED_INPUT');
    assert.deepEqual(f.calls,[]);
    assert.equal(f.input.value,'');
  }
});

test('repeat, IME and modifier Enter are guarded without completing and CRLF delivers once',()=>{
  const f=fixture();
  f.adapter.start();
  f.type('0001');
  for (const flag of ['ctrlKey','altKey','metaKey','repeat','isComposing','shiftKey']) {
    assert.ok(f.key('Enter',{[flag]:true}).defaultPrevented);
  }
  assert.equal(f.calls.length,0);
  f.key('\r');
  f.key('\n');
  assert.equal(f.calls.length,1);
  f.scanner.destroy();
  f.type('NO');
  assert.equal(f.adapter.complete().code,'SCANNER_DESTROYED');
});
