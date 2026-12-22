const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const {create} = require('../static/inventory/js/scanner-core.js');
const {parse} = require('../static/inventory/js/serial-validation.js');
function fixture(extra = {}) {
  const f = {context:{operation:'purchase',lineKey:'temporary',productId:'127',revision:1,serialized:true,expectedQuantity:10},entries:[]};
  f.scanner = create({readContext:()=>f.context,readEntries:()=>f.entries,onCandidate:c=>{f.entries.push(c.value);return true;},...extra});
  f.scan = value=>f.scanner.ingest({value,source:'manual'});
  return f;
}
test('browser export imports with forbidden platform capabilities and no side effects',()=>{
  const sandbox={};
  for(const key of ['document','fetch','localStorage','sessionStorage','XMLHttpRequest','addEventListener','setTimeout'])
    Object.defineProperty(sandbox,key,{get(){throw Error('Forbidden '+key);}});
  vm.runInNewContext(fs.readFileSync(require.resolve('../static/inventory/js/scanner-core.js'),'utf8'),sandbox);
  assert.equal(typeof sandbox.JimsScanner.create,'function');
  assert.equal(sandbox.JimsScanner.create().getState(),'IDLE');
});
test('lifecycle preserves consumer entries and destruction is permanent',()=>{
  const f=fixture(); assert.equal(f.scan('X').code,'SCANNER_INACTIVE');
  f.scanner.start(); f.scanner.start(); assert.equal(f.scan('X').ok,true);
  f.scanner.pause();f.scanner.pause();assert.equal(f.scan('Y').code,'SCANNER_PAUSED');
  f.scanner.start();f.scanner.reset();assert.deepEqual(f.entries,['X']);
  f.scanner.destroy();f.scanner.destroy();f.scanner.reset();assert.equal(f.scanner.start().code,'SCANNER_DESTROYED');
  assert.equal(f.scan('Y').code,'SCANNER_DESTROYED');
});
test('normalization matches existing parser on single serials and preserves labels',()=>{
  for(const raw of ['K86826532','hms0bp5xh4c','0000123456','  a-b_1/2 x  ','straße','DH-SYNTHETIC','6941264038580','15753125','300512640','4752224007148','DS-2CE16D0T-EXIPF']){
    const f=fixture();f.scanner.start();assert.equal(f.scan(raw).value,parse(raw)[0]);
  }
});
test('invalid candidates, lengths, controls and URL review are bounded',()=>{
  const f=fixture();f.scanner.start();
  for(const candidate of [null,undefined,1,[],{}]) assert.equal(f.scanner.ingest(candidate).code,'INVALID_TYPE');
  for(const value of [null,undefined,3,[],{}]) assert.equal(f.scan(value).code,'INVALID_TYPE');
  for(const value of ['a,b','a\nb','a\0b','a\tb','a\u0085b','a\u2028b']) assert.equal(f.scan(value).code,'INVALID_INPUT');
  for(const value of ['', '   ']) assert.equal(f.scan(value).code,'EMPTY_INPUT');
  assert.equal(f.scan('a'.repeat(160)).ok,true);
  for(const value of ['a'.repeat(161),'ß'.repeat(81)]) assert.equal(f.scan(value).code,'TOO_LONG');
  assert.equal(f.scan('https://example.test').code,'REVIEW_REQUIRED');
  assert.equal(f.scanner.ingest({value:'x',source:42}).code,'INVALID_INPUT');
});
test('malformed snapshots fail closed and optional metadata stays bounded',()=>{
  for(const entries of [null,{},[1],['x'.repeat(161)],Array(1001).fill('x')]){
    const f=fixture({readEntries:()=>entries});f.scanner.start();assert.equal(f.scan('safe').code,'INVALID_INPUT');
  }
  const f=fixture();f.scanner.start();
  assert.equal(f.scanner.ingest({value:'safe',source:'manual',format:22}).code,'INVALID_INPUT');
  assert.equal(f.scanner.ingest({value:'safe',source:'manual',format:'x'.repeat(81)}).code,'INVALID_INPUT');
  assert.equal(f.scanner.ingest({value:'safe',source:'manual',ignored:{malicious:true}}).ok,true);
  const bad=fixture();bad.context.unbounded=true;delete bad.context.expectedQuantity;
  assert.equal(bad.scanner.start().code,'INVALID_QUANTITY');
});
test('authoritative entries control duplicates, removal and quantity updates',()=>{
  const f=fixture();f.entries=['  abc  '];f.scanner.start();assert.equal(f.scan('ABC').code,'DUPLICATE');
  f.entries=[];assert.equal(f.scan('abc').ok,true);assert.equal(f.scan('ABC').code,'DUPLICATE');
  assert.equal(f.scan('0001').ok,true);assert.equal(f.scan('1').ok,true);
  f.context.expectedQuantity=3;assert.equal(f.scan('next').code,'LIMIT_REACHED');
  f.context.expectedQuantity=4;assert.equal(f.scan('next').ok,true);
});
test('quantity and context guards require explicit restart',()=>{
  for(const q of [undefined,-1,1.5,'10',NaN,Infinity]){const f=fixture();f.context.expectedQuantity=q;assert.equal(f.scanner.start().code,'INVALID_QUANTITY');}
  const z=fixture();z.context.expectedQuantity=0;z.scanner.start();assert.equal(z.scan('x').code,'LIMIT_REACHED');
  for(const [key,value] of [['productId','2'],['lineKey','new'],['operation','adjustment'],['revision',2]]){
    const f=fixture();f.scanner.start();f.context[key]=value;assert.equal(f.scan('x').code,'STALE_CONTEXT');assert.equal(f.scan('x').code,'SCANNER_PAUSED');f.scanner.start();assert.equal(f.scan('x').ok,true);
  }
  for(const change of [f=>f.context=null,f=>f.context.deleted=true,f=>f.context.serialized=false]){const f=fixture();f.scanner.start();change(f);assert.equal(f.scan('x').ok,false);assert.equal(f.scanner.getState(),'PAUSED');}
  const f=fixture();f.context.operation='lookup';f.context.unbounded=true;delete f.context.expectedQuantity;assert.equal(f.scanner.start().code,'SCANNER_ACTIVE');assert.equal(f.scan('x').ok,true);
});
test('callbacks reject safely, feedback cannot retry delivery, and readers cannot redirect',()=>{
  let f=fixture({onCandidate:()=>false});f.scanner.start();assert.equal(f.scan('x').code,'CALLBACK_REJECTED');
  f=fixture({onCandidate:()=>{throw Error('secret');}});f.scanner.start();assert.deepEqual(f.scan('x'),{ok:false,code:'CALLBACK_ERROR'});
  f=fixture({readEntries:()=>{throw Error();}});f.scanner.start();assert.equal(f.scan('x').code,'CALLBACK_ERROR');
  f=fixture({readContext:()=>{throw Error();}});assert.equal(f.scanner.start().code,'INVALID_CONTEXT');
  let calls=0; f=fixture({onCandidate:c=>{calls++;assert.equal(f.scan(c.value).code,'CALLBACK_REJECTED');f.entries.push(c.value);return true;},announce:r=>{if(r.ok){assert.equal(f.scan(r.value).ok,false);throw Error();}}});
  f.scanner.start();assert.equal(f.scan('x').ok,true);assert.equal(calls,1);assert.equal(f.scan('x').code,'DUPLICATE');
  f=fixture({readEntries:()=>{f.context.productId='other';return [];}});f.scanner.start();assert.equal(f.scan('x').code,'STALE_CONTEXT');
});
test('instances, rapid workloads and external frozen snapshots stay independent',()=>{
  for(const n of [1,10,50,100,200,500,1000]){
    const f=fixture();f.context.expectedQuantity=1001;f.entries=Object.freeze(Array.from({length:n},(_,i)=>String(i)));
    f.scanner.start();assert.equal(f.scan(String(n-1)).code,'DUPLICATE');assert.equal(f.entries.length,n);
  }
  const a=fixture(),b=fixture();a.scanner.start();b.scanner.start();
  assert.equal(a.scan('x').ok,true);assert.equal(b.scan('x').ok,true);
  for(let i=0;i<1000;i++) assert.equal(a.scan('x').code,'DUPLICATE');
});
test('callback rejection recovery, async rejection and announcement reentry are bounded',async()=>{
  let accept=false;
  const f=fixture({onCandidate:c=>{if(!accept)return false;f.entries.push(c.value);return true;},
    announce:()=>f.scanner.pause()});
  // Announcements may pause lifecycle. Start again without feedback for recovery.
  const g=fixture({onCandidate:c=>{if(!accept)return false;g.entries.push(c.value);return true;}});
  g.scanner.start();assert.equal(g.scan('x').code,'CALLBACK_REJECTED');accept=true;assert.equal(g.scan('x').ok,true);
  const a=fixture({onCandidate:()=>Promise.reject(Error('async unsupported'))});a.scanner.start();assert.equal(a.scan('x').code,'CALLBACK_REJECTED');await new Promise(resolve=>setImmediate(resolve));
  f.scanner.start();assert.equal(f.scanner.getState(),'PAUSED');
  let h;h=fixture({announce:()=>h.scanner.start()});assert.equal(h.scanner.start().code,'SCANNER_ACTIVE');
});

test('readers cannot resurrect a destroyed instance or override reset', () => {
  const idle = fixture({readContext() {
    idle.scanner.reset();
    return idle.context;
  }});
  assert.equal(idle.scanner.start().code, 'STALE_CONTEXT');
  assert.equal(idle.scanner.getState(), 'IDLE');
  for (const method of ['reset', 'destroy']) {
    const f = fixture({readEntries() {
      f.scanner[method]();
      return [];
    }});
    f.scanner.start();
    assert.equal(f.scan('X').ok, false);
    assert.equal(f.scanner.getState(), method === 'reset' ? 'IDLE' : 'DESTROYED');
    assert.deepEqual(f.entries, []);
  }
  const f = fixture({readContext() {
    f.scanner.destroy();
    return f.context;
  }});
  assert.equal(f.scanner.start().code, 'SCANNER_DESTROYED');
  assert.equal(f.scanner.getState(), 'DESTROYED');
});

test('browser fallback matches public parsing with no platform access during capture', () => {
  const sandbox = {};
  const forbidden = [];
  for (const name of ['document','fetch','localStorage','sessionStorage','indexedDB','addEventListener','setTimeout']) {
    Object.defineProperty(sandbox, name, {get() { forbidden.push(name); throw Error(name); }});
  }
  vm.runInNewContext(fs.readFileSync(require.resolve('../static/inventory/js/scanner-core.js'),'utf8'), sandbox);
  const f = fixture();
  const browser = sandbox.JimsScanner.create({
    readContext: () => f.context, readEntries: () => f.entries,
    onCandidate: c => { f.entries.push(c.value); return true; }
  });
  browser.start();
  for (const value of [' 000123 ', 'HMS0BP5XH4C',' k86826532 ', 'stra?e', 'DH-NVR1104HS-S3/H',
    'RB5009UG+S+IN', '38:32:7A:04:87:74', 'A|B']) {
    assert.equal(browser.ingest({source:'keyboard', value}).value, parse(value)[0]);
  }
  browser.destroy();
  assert.deepEqual(forbidden, []);
});

test('capacity counts every entry and cannot grow beyond the snapshot bound', () => {
  const f = fixture();
  f.scanner.start();
  for (let i = 0; i < 10; i++) assert.equal(f.scan(String(i)).ok, true);
  assert.equal(f.scan('extra').code, 'LIMIT_REACHED');
  f.context.expectedQuantity = 1;
  assert.equal(f.scan('extra').code, 'LIMIT_REACHED');
  f.entries = [];
  assert.equal(f.scan('last').ok, true);
  assert.equal(f.scan('extra').code, 'LIMIT_REACHED');
  f.context.expectedQuantity = 1001;
  f.entries = Array(1000).fill('same');
  assert.equal(f.scan('Same').code, 'DUPLICATE');
  assert.equal(f.scan('extra').code, 'LIMIT_REACHED');
  f.entries = ['a,b'];
  assert.equal(f.scan('a').code, 'INVALID_INPUT');
});

test('reader errors at the final check pause capture and nested activation cannot deliver', () => {
  let reads = 0;
  const nested = [];
  const f = fixture({
    readContext() {
      if (++reads === 3) throw Error('private');
      return f.context;
    },
    announce(r) {
      if (r.code === 'SCANNER_ACTIVE') nested.push(f.scan('uninvited').code);
    }
  });
  f.scanner.start();
  assert.deepEqual(nested, ['CALLBACK_REJECTED']);
  assert.equal(f.scan('a').code, 'INVALID_CONTEXT');
  assert.equal(f.scanner.getState(), 'PAUSED');
  assert.deepEqual(f.entries, []);
  f.scanner.start();
  assert.equal(f.scan('a').ok, true);
});
