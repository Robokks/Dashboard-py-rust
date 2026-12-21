import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFileSync} from 'node:fs';
const js=readFileSync(new URL('../frontend/tools/io.js',import.meta.url),'utf8');
const code=js.slice(js.indexOf('const format='),js.indexOf('function render(){'));
const {ioReading,groupLabel}=vm.runInNewContext(code+';({ioReading,groupLabel})');
for(const g of ['DI','DO','AI','AO']){
    const sample={value:g.startsWith('D')?true:123,raw:[123],unit:'N',quality:'good'};
    const offline=ioReading(sample,g,false);
    assert.equal(offline.text,'--');assert.equal(offline.raw,'--');assert.equal(offline.valid,false);
    assert.equal(offline.state,'stale');
    assert.equal(ioReading({...sample,quality:'stale'},g,true).text,'--');
    assert.equal(ioReading(sample,g,true).valid,true);
}
assert.equal(ioReading({quality:'good',value:false},'DI',true).text,'OFF');
assert.equal(ioReading({quality:'good',value:0,raw:[0],unit:'N'},'AI',true).text,'0 N');
assert.equal(ioReading({quality:'good',value:null},'AI',true).text,'--');
assert.equal(groupLabel('good',false),'FEEDBACK UNAVAILABLE');
assert.equal(groupLabel('stale',true),'FEEDBACK UNAVAILABLE');
assert.equal(groupLabel('not_configured',false),'NOT CONFIGURED');
console.log('PASS: offline and bad-quality I/O output, valid zero, OFF and reconnection');
