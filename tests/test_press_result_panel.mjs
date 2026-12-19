import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
// Import the browser ES module without changing the repository package type.
const source=await readFile(new URL('../frontend/press-result-panel.js',import.meta.url),'utf8');
const {pressResultView,renderPressResults}=await import('data:text/javascript;base64,'+Buffer.from(source).toString('base64'));

test('live mapped values retain independent side and overall results',()=>{
    const view=pressResultView({quality:'Good',values:{lh_press_position:145.571,rh_press_position:0,lh_press_load:8177,rh_press_load:8027,lh_result:'OK',rh_result:'NOT OK',overall_result:'Not tested'}});
    assert.equal(view.values.lh_press_position.text,'145.571');
    assert.equal(view.values.rh_press_position.text,'0');
    assert.equal(view.values.lh_press_load.text,'8,177');
    assert.equal(view.values.lh_result.state,'ok');
    assert.equal(view.values.rh_result.state,'nok');
    assert.equal(view.values.overall_result.text,'Not tested');
    assert.equal(view.quality,'');
});
test('missing tags do not fabricate zero or infer result from overall',()=>{
    const view=pressResultView({quality:'Good',values:{overall_result:'OK',lh_press_position:null,rh_press_load:'0'}});
    assert.equal(view.values.lh_result.text,'—');
    assert.equal(view.values.lh_press_position.text,'—');
    assert.equal(view.values.rh_press_load.text,'—');
    assert.equal(view.values.overall_result.text,'OK');
});
test('unavailable and disconnected feedback cannot display cached values',()=>{
    const values={lh_press_load:10,lh_result:'OK'};
    for(const view of [pressResultView({quality:'Unavailable',values}),pressResultView({quality:'Good',values},true),pressResultView({quality:'Not mapped',values})]){
        assert.equal(view.good,false);
        assert.equal(view.values.lh_press_load.text,'—');
        assert.equal(view.values.lh_result.text,'—');
    }
    assert.equal(pressResultView({quality:'Not mapped'}).quality,'NOT MAPPED');
    assert.equal(pressResultView(null,true).quality,'STALE');
});
test('render updates all seven values and clears them on disconnect',()=>{
    const keys=['lh_press_position','rh_press_position','lh_press_load','rh_press_load','lh_result','rh_result','overall_result'];
    const cells=keys.map(reportKey=>({dataset:{reportKey},textContent:''}));
    const quality={dataset:{},textContent:''};
    const panel={querySelector:()=>quality,querySelectorAll:()=>cells};
    const monitor={quality:'Good',values:Object.fromEntries(keys.map(k=>[k,k.endsWith('_result')?'OK':1]))};
    renderPressResults(panel,monitor);
    assert.equal(cells.filter(el=>el.textContent!=='—').length,7);
    assert.equal(quality.hidden,true);
    renderPressResults(panel,monitor,true);
    assert.equal(quality.textContent,'STALE');
    assert.equal(quality.hidden,false);
    assert.ok(cells.every(el=>el.textContent==='—'));
});