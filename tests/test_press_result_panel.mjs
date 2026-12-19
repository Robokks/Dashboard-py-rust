import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
const source=await readFile(new URL('../frontend/press-result-panel.js',import.meta.url),'utf8');
const {pressResultView,renderPressResults}=await import('data:text/javascript;base64,'+Buffer.from(source).toString('base64'));
const saved={values:{lh_press_position:145.571,rh_press_position:0,lh_press_load:8177,rh_press_load:8027,lh_result:'OK',rh_result:'NOT OK',overall_result:'Not tested'}};
test('only committed report is displayed; changing live values has no effect',()=>{
    const view=pressResultView({quality:'Good',values:{lh_press_position:999,lh_result:'NOT OK'},dashboard_saved:saved});
    assert.equal(view.values.lh_press_position.text,'145.571');
    assert.equal(view.values.rh_press_position.text,'0');
    assert.equal(view.values.lh_press_load.text,'8,177');
    assert.equal(view.values.lh_result.state,'ok');
    assert.equal(view.values.rh_result.state,'nok');
    assert.equal(view.values.overall_result.text,'Not tested');
    assert.equal(view.quality,'');
});
test('timestamp clears display even when live and diagnostic history values exist',()=>{
    const view=pressResultView({quality:'Good',dashboard_saved:null,last_saved:saved,values:saved.values});
    assert.ok(Object.values(view.values).every(v=>v.text==='—'));
});
test('missing fields do not infer side result from overall',()=>{
    const view=pressResultView({quality:'Good',dashboard_saved:{values:{overall_result:'OK',lh_press_position:null,rh_press_load:'0'}}});
    assert.equal(view.values.lh_result.text,'—');
    assert.equal(view.values.lh_press_position.text,'—');
    assert.equal(view.values.rh_press_load.text,'—');
    assert.equal(view.values.overall_result.text,'OK');
});
test('offline state clearly identifies retained committed data',()=>{
    const view=pressResultView({quality:'Unavailable',dashboard_saved:saved},true);
    assert.equal(view.good,false);
    assert.equal(view.quality,'OFFLINE');
    assert.equal(view.values.lh_press_load.text,'8,177');
    assert.equal(view.values.lh_result.text,'OK');
});
test('render clears all seven values after timestamp and hides normal caption',()=>{
    const keys=['lh_press_position','rh_press_position','lh_press_load','rh_press_load','lh_result','rh_result','overall_result'];
    const cells=keys.map(reportKey=>({dataset:{reportKey},textContent:''}));
    const quality={dataset:{},textContent:''};
    const panel={querySelector:()=>quality,querySelectorAll:()=>cells};
    renderPressResults(panel,{quality:'Good',dashboard_saved:saved});
    assert.equal(cells.filter(el=>el.textContent!=='—').length,7);
    assert.equal(quality.hidden,true);
    renderPressResults(panel,{quality:'Good',dashboard_saved:null,last_saved:saved});
    assert.ok(cells.every(el=>el.textContent==='—'));
    assert.equal(quality.hidden,true);
});