import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
const read=p=>readFileSync(new URL('../'+p,import.meta.url),'utf8');
const html=read('frontend/tools/shifts.html'), js=read('frontend/tools/shifts.js'), css=read('frontend/production-config.css');
const ids=[...html.matchAll(/\bid="([^"]+)"/g)].map(m=>m[1]);
assert.equal(new Set(ids).size, ids.length);
for(const m of js.matchAll(/\$\('([^']+)'\)/g))assert.ok(ids.includes(m[1]),m[1]);
class El{
 constructor(tag='div',value=''){this.tagName=tag.toUpperCase();this.children=[];this.dataset={};this.textContent=value;this.hidden=false;this.disabled=false;this.listeners={}}
 append(...children){for(const child of children){child.parent=this;this.children.push(child)}}
 replaceChildren(){this.children=[]}
 get rows(){return this.children.filter(c=>c.tagName==='TR')}
 querySelectorAll(sel){const tags=sel.toUpperCase().split(',');return this.children.flatMap(c=>[...(tags.includes(c.tagName)?[c]:[]),...c.querySelectorAll(sel)])}
 querySelector(sel){return this.querySelectorAll(sel)[0]}
 setAttribute(k,v){this[k]=v}
 addEventListener(k,f){this.listeners[k]=f}
 remove(){this.parent.children=this.parent.children.filter(c=>c!==this)}
 focus(){this.focused=true}
}
const elements=Object.fromEntries(ids.map(id=>[id,new El()]));
const requests=[];
const fixture={
 '/api/shifts':{shifts:[{name:'A',start:'06:00',end:'14:00'},{name:'B',start:'14:00',end:'22:00'}],current:'A'},
 '/api/operators':{operators:[{id:'101',name:'Operator 1'}]}
};
const $=id=>elements[id];
const sandbox={$,
 node:(tag,v)=>new El(tag,v),applyTheme(){},
 window:{addEventListener(){},close(){}},
 api:async(path,method,payload)=>{requests.push({path,method,payload});return method==='PUT'?{...payload,current:'A'}:fixture[path]}
};
vm.createContext(sandbox);
await vm.runInContext('(async()=>{'+js.replace(/^import .*\n/,'')+'})()',sandbox);
assert.equal($('shiftRows').rows.length,2);
assert.equal($('currentShift').textContent,'Current shift: A');
assert.equal($('operatorRows').rows.length,1);
assert.ok($('operatorRows').querySelector('input').disabled);
$('shiftRows').rows[1].querySelector('button').onclick();
assert.equal($('shiftRows').rows.length,1);
assert.ok($('shiftRows').querySelector('button').disabled);
$('addShift').onclick();
assert.ok($('shiftRows').rows[1].querySelector('input').focused);
$('operatorTab').onclick();
assert.ok($('shiftPanel').hidden);
assert.equal($('operatorPanel').hidden,false);
assert.ok($('shiftRows').querySelector('input').disabled);
$('addOperator').onclick();
const inputs=$('operatorRows').rows[1].querySelectorAll('input');
inputs[0].value='102';inputs[1].value='Operator 2';
await $('shiftForm').onsubmit({preventDefault(){}});
assert.deepEqual(JSON.parse(JSON.stringify(requests.at(-1).payload)),{operators:[{id:'101',name:'Operator 1'},{id:'102',name:'Operator 2'}]});
$('shiftTab').onclick();
assert.equal($('shiftRows').rows.length,2);
assert.equal($('error').textContent,'Unsaved changes');
assert.ok(!$('shiftRows').querySelector('input').disabled);
assert.match(css,/\.production-table input\s*\{[^}]*height:38px/);
assert.match(css,/\.production-table \.production-remove\s*\{[^}]*height:38px/);
console.log('PASS: tab isolation, retained edits, add/remove, save payload and action alignment');
