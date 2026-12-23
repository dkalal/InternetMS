const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const core = require('../static/inventory/js/scanner-core.js');
const api = require('../static/inventory/js/scanner-interpreter.js');
const read = (value, format, context) => api.interpret({value,format,context});
const gtin = '09506000134352';
const hri = '(01)' + gtin;
const raw = '01' + gtin;
const ean = '4752224007148';
const gs = '\x1d';

function session(interpreter = api) {
  const ctx = {operation:'purchase',lineKey:'tmp',productId:'127',serialized:true,revision:1,expectedQuantity:10};
  const entries = [];
  const readContext = () => ctx;
  const scanner = core.create({readContext,readEntries:()=>entries,
    onCandidate:c=>{entries.push(c.value);return true;}});
  const s = api.bind({scanner,readContext,interpreter});
  assert.ok(s.start().ok);
  return {ctx,entries,s,scan:value=>s.ingest({value,source:'keyboard'})};
}

test('single candidates preserve text until the core normalizes it',()=>{
  const f=session();
  for(const value of ['K86826532','HMS0BP5XH4C','0000123456','ABC-123456','SN000000123',
    'SN-ABC123','7D01EE9PCA23AF2','straße/a','a'.repeat(160),'DH-SYNTHETIC']) {
    assert.equal(read(value).candidate,value);
    assert.equal(f.scan(value).value,value.toUpperCase());
  }
  for(const value of [null,undefined,0,[],{},'', '  ','\x00','\u0085','\ud800','a'.repeat(161),'ß'.repeat(81)]) {
    assert.equal(read(value).decision,'REJECT');
  }
});

test('only anchored explicit labels extract once, with subsequent safety checks',()=>{
  for(const prefix of ['SN:','S/N: ','Serial No: ','SERIAL NUMBER: ']) {
    assert.equal(read(prefix+'K86826532').candidate,'K86826532');
    for(const value of ['', 'SN:X','X LOT:123','https://a','<svg>','A,B','A\nB','MAC:123','X|Y']) {
      assert.equal(read(prefix+value).decision,'REJECT',prefix+value);
    }
  }
  assert.equal(read('SN:'+ean).decision,'REVIEW_REQUIRED');
  assert.equal(read('SN:'+'X'.repeat(160)).candidate.length,160);
});

test('GTIN modulo 10, retail metadata and preservation of ambiguous numbers',()=>{
  for(const value of ['96385074','036000291452',ean,'6941264038580',gtin]) {
    assert.ok(api.validGTIN(value),value);
    assert.equal(read(value).classification,'POSSIBLE_GTIN');
    assert.equal(read(value).decision,'REVIEW_REQUIRED');
    assert.equal(api.validGTIN(value.slice(0,-1)+(Number(value.at(-1))+1)%10),false);
  }
  for(const bad of ['ABC',123,'1234','1234567A']) assert.equal(api.validGTIN(bad),false);
  assert.equal(read('4752224007149','UNKNOWN').decision,'ACCEPT_CANDIDATE');
  for(const format of ['EAN_13','EAN-8','UPC_A','EAN13','UPC_E']) {
    for(const value of [ean,'4752224007149']) assert.equal(read(value,format).decision,'REJECT');
  }
  assert.equal(read('00000000').decision,'REVIEW_REQUIRED');
});

test('MAC syntax, compact hex and known product evidence',()=>{
  for(const value of ['38:32:7A:04:87:74','38-32-7a-04-87-74','3832.7A04.8774',
    'MAC: 38:32:7A:04:87:74','ETH MAC: x','MAC ADDRESS: x']) {
    assert.equal(read(value).classification,'MAC_ADDRESS');
    assert.equal(read(value).candidate,null);
  }
  assert.equal(read('38:32:7G:04:87:74').decision,'REJECT');
  assert.equal(read('38327A048774').decision,'REVIEW_REQUIRED');
  assert.equal(read('AABBCCDDEEFF1').decision,'ACCEPT_CANDIDATE');
  for(const [label,classification] of Object.entries({'MODEL':'MODEL_NUMBER','MODEL NO':'MODEL_NUMBER',
    'P/N':'PART_NUMBER','PART NUMBER':'PART_NUMBER','LOT':'LOT_NUMBER','LOT NUMBER':'LOT_NUMBER',
    'BATCH':'BATCH_NUMBER','MATERIAL CODE':'MATERIAL_CODE','SKU':'PRODUCT_BARCODE'})) {
    assert.equal(read(label+': 15753125').classification,classification);
  }
  for(const [key,value] of Object.entries({model:'RB5009UG+S+IN',sku:'DS-2CE16D0T-EXIPF',partNumber:'DH-NVR1104HS-S3/H'})) {
    assert.equal(read(value,null,{[key]:value.toLowerCase()}).reason,'KNOWN_PRODUCT_ID');
  }
  assert.equal(read('300512640').classification,'PLAIN_SERIAL');
  assert.equal(read('15753125').classification,'PLAIN_SERIAL');
});

test('GS1 consumes fixed widths, variable boundaries and AIM identifiers',()=>{
  for(const value of [hri+'(21)ABC21',hri+'(10)LOT21(17)260200(21)ABC21',
    ']C1'+raw+'21ABC21',']d2'+raw+'1728022921ABC21',raw+'10LOT21'+gs+'21ABC21']) {
    assert.deepEqual(read(value),{decision:'ACCEPT_CANDIDATE',classification:'GS1_SERIAL',reason:'GS1_AI_21',candidate:'ABC21'});
  }
  assert.equal(read(raw+'210001','GS1_128').candidate,'0001');
  assert.equal(read(hri+'(21)'+'Z'.repeat(20)).candidate.length,20);
  assert.equal(read(hri).classification,'GS1_WITHOUT_SERIAL');
  assert.equal(read(']C1'+raw+'10LOT21ABC').classification,'GS1_WITHOUT_SERIAL');
  assert.equal(read('01ABC').candidate,'01ABC');
  assert.equal(read('21ABC').classification,'AMBIGUOUS');
  assert.equal(read(raw+'21ABC').decision,'REJECT');
  assert.equal(read('unknown','DATA_MATRIX').decision,'REVIEW_REQUIRED');
});

test('partial or conflicting GS1 never falls back to a plain serial',()=>{
  for(const suffix of ['(21)','(10)(21)X','(21)A(21)B','(99)X(21)Y','(21)A(11)222222',
    '(21)'+'X'.repeat(21),'(21)BAD@','(17)260229(21)X','(17)261301(21)X',
    '(17)26010','(21)A,1','(21)X)','(21)A(10)L','(21)X(99)']) {
    assert.equal(read(hri+suffix).decision,'REJECT',suffix);
  }
  for(const value of ['(21)ABC','(01)123(21)X','(01)09506000134351(21)A','(01X','ABC'+gs+'21X',
    ']d2'+raw+'21X'+gs,']C1'+raw+'21A'+gs+'21B',']X1ABC',raw+'10LOT'+gs+gs+'21A']) {
    assert.equal(read(value).decision,'REJECT',value);
  }
});

test('untrusted content produces no executable output or confirmable candidate',()=>{
  for(const value of ['http://a','https://id.gs1.org/01/'+gtin,'javascript:alert(1)','file:///x',
    'data:text/html,x','mailto:a@b','<img>','<?xml/>','{"a":1}','[1]','WIFI:S:test;',
    'BEGIN:VCARD','A;B','SN:SN:X','A\x01','X'.repeat(513)]) {
    assert.equal(read(value).candidate,null,value);
  }
});

test('review is isolated, one-use, cannot be overwritten and cannot bypass duplicate or capacity',()=>{
  const a=session(), b=session();
  assert.equal(a.scan(ean).code,'REVIEW_REQUIRED');
  assert.equal(a.scan('OTHER').code,'REVIEW_PENDING');
  assert.deepEqual(a.entries,[]);
  assert.equal(b.s.confirm().code,'NO_REVIEW');
  assert.equal(a.s.confirm().value,ean);
  assert.equal(a.s.confirm().code,'NO_REVIEW');
  a.scan(ean);
  assert.equal(a.s.confirm().code,'DUPLICATE');
  a.scan(gtin);
  a.ctx.expectedQuantity=1;
  assert.equal(a.s.confirm().code,'LIMIT_REACHED');
  assert.deepEqual(a.entries,[ean]);
  assert.equal(b.scan(hri+'(21)abc').value,'ABC');
  assert.equal(b.scan('ABC').code,'DUPLICATE');
});

test('stale, discarded, reset, destroyed and rejected reviews cannot insert',()=>{
  for(const key of ['revision','productId','lineKey','operation']) {
    const f=session();
    f.scan(ean);
    f.ctx[key]='different';
    assert.equal(f.s.confirm().code,'STALE_CONTEXT');
    assert.deepEqual(f.entries,[]);
  }
  for(const method of ['reset','destroy','discard']) {
    const f=session();
    f.scan(ean);
    f.s[method]();
    assert.equal(f.s.confirm().ok,false);
    assert.deepEqual(f.entries,[]);
  }
  for(const interpreter of [null,{}, {interpret(){throw Error('secret');}}]) {
    const f=session(interpreter);
    assert.deepEqual(f.scan('ABC'),{ok:false,code:'INTERPRETER_ERROR'});
    assert.deepEqual(f.entries,[]);
  }
  const f=session();
  f.scan('https://example.test');
  assert.equal(f.s.confirm().code,'NO_REVIEW');
});

test('standalone interpreter has no browser dependencies or mutation and scales over mixed input',()=>{
  const sandbox={};
  vm.runInNewContext(fs.readFileSync(require.resolve('../static/inventory/js/scanner-interpreter.js'),'utf8'),sandbox);
  const values=['abc',ean,'38:32:7A:04:87:74',hri+'(21)ABC',hri+'(99)X','x'.repeat(513),'abcdef123456'];
  const inputs=values.map(value=>Object.freeze({value,context:Object.freeze({model:'xyz'})}));
  const expected=inputs.map(api.interpret);
  for(const n of [1,10,100,500,1000]) {
    const start=performance.now();
    for(let i=0;i<n;i++) {
      const index=i%inputs.length;
      const actual=sandbox.JimsBarcodeInterpreter.interpret(inputs[index]);
      assert.deepEqual({...actual},expected[index]);
    }
    console.log(n,'mixed classifications with assertions, ms',(performance.now()-start).toFixed(3));
  }
});

test('pending context cannot be restored by switching back, and missing configuration fails closed',()=>{
  const f=session();
  f.scan(ean);
  f.ctx.productId='128';
  assert.equal(f.scan('NEW').code,'REVIEW_PENDING');
  f.ctx.productId='127';
  assert.equal(f.s.confirm().code,'STALE_CONTEXT');
  const unavailable=api.bind({scanner:f.s,readContext:()=>f.ctx,interpreter:undefined});
  unavailable.start();
  assert.equal(unavailable.ingest({value:'TEST',source:'manual'}).code,'INTERPRETER_ERROR');
  assert.deepEqual(f.entries,[]);
});
