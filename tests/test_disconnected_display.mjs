import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const source=name=>readFileSync(new URL('../frontend/'+name,import.meta.url),'utf8');
const load=code=>import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'));
const {createPressMimic}=await load(source('press-mimic.js'));
const {updateIndicator}=await load(source('overview-io.js').replace("import {$, api, node} from './common.js';",''));
const elements=new Map();
function element(){
    return {dataset:{},attrs:{},textContent:'',querySelectorAll:()=>[],classList:{toggle(){}},
        setAttribute(k,v){this.attrs[k]=v},toggleAttribute(){},closest(){return null}};
}
const doc={getElementById(id){if(!elements.has(id))elements.set(id,element());return elements.get(id)}};
const get=id=>doc.getElementById(id);
const mimic=createPressMimic(doc,{lh:{tag:'lh',retracted:0,extended:100,unit:'mm'},rh:{tag:'rh',retracted:0,extended:100,unit:'mm'}});
mimic.update({revision:1,lh:50,rh:60,bench_status:0},true);
assert.equal(get('lhFeedback').textContent,'50.00 mm');
const geometry=get('lhHead').attrs.transform;
mimic.update({},false);
for(const id of ['lhFeedback','rhFeedback']){
    assert.equal(get(id).textContent,'--');
    assert.equal(get(id).dataset.feedback,'unavailable');
}
assert.equal(get('lhHead').attrs.transform,geometry);
assert.match(get('pressFeedbackStatus').textContent,/UNAVAILABLE/);
mimic.update({revision:2,lh:0,rh:25,bench_status:1},true);
assert.equal(get('lhFeedback').textContent,'0.00 mm');
assert.equal(get('lhFeedback').dataset.feedback,'good');
const indicator=element();indicator.dataset={channel:'Input',group:'DI'};
for(const state of ['stale','unavailable']){
    updateIndicator(indicator,state);
    assert.equal(indicator.textContent,'--');
    assert.equal(indicator.dataset.state,state);
}
updateIndicator(indicator,'on');
assert.equal(indicator.textContent,'ON');
updateIndicator(indicator,'off');
assert.equal(indicator.textContent,'OFF');
console.log('PASS: disconnected mimic and DI placeholders, held geometry and reconnection');
