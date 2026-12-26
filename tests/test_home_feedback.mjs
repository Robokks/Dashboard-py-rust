import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

// Exercise the production renderer with a small DOM/API harness, no PLC connection.
const source=readFileSync(new URL('../frontend/overview-io.js',import.meta.url),'utf8');
class Element {
    constructor(tag,text='') {
        this.tag=tag; this.textContent=text; this.dataset={}; this.children=[];
        this.classes=new Set(); this.attributes={};
        this.classList={
            add:name=>this.classes.add(name),
            contains:name=>this.classes.has(name),
            toggle:(name,value)=>value?this.classes.add(name):this.classes.delete(name)
        };
    }
    set className(value){this.classes=new Set(value.split(' '))}
    get childElementCount(){return this.children.length}
    append(...children){for(const child of children){child.parent=this;this.children.push(child)}}
    setAttribute(key,value){this.attributes[key]=value}
    closest(selector){return this.classes.has(selector.slice(1))?this:this.parent?.closest(selector)??null}
    child(tag){const el=new Element(tag);this.append(el);return el}
    createCaption(){return this.child('caption')}
    createTHead(){return this.child('thead')}
    createTBody(){return this.child('tbody')}
    insertRow(){return this.child('tr')}
    insertCell(){return this.child('td')}
}
const ids=Object.fromEntries(['main','pressIO','overviewIO','overviewIOTitle','overviewIOGroups'].map(id=>[id,new Element('div')]));
ids.pressIO.className='press-io';
const result=new Element('div');result.className='result-panel';result.append(ids.overviewIO);
ids.overviewIO.append(ids.overviewIOTitle,ids.overviewIOGroups);
let next, data, reads=0;
const sandbox={
    $:id=>ids[id],node:(tag,text)=>new Element(tag,text),
    api:async(path,method)=>{assert.equal(path,'/api/io');assert.equal(method,'GET');reads++;return data},
    window:{addEventListener(){}},AbortSignal,
    setTimeout:callback=>(next=callback,1),clearTimeout(){}
};
vm.createContext(sandbox);
vm.runInContext(source.replace(/^import .*;\n/,'').replaceAll('export function','function')+
    '\n globalThis.start=startOverviewIO;',sandbox);
const channel=(name,value,quality='good')=>({name,value,quality});
const names=['LH SERVO HOME','LH PROGRAM HOME','RH SERVO HOME','RH PROGRAM HOME'];
data={connected:true,groups:{DI:[channel(names[0],true),channel(names[2],false),channel('EXTRA DI',true)],DO:[]}};
const flush=()=>new Promise(resolve=>setImmediate(resolve));
sandbox.start({DI:[names[0],names[2],'EXTRA DI'],DO:[]},()=>{});
await flush();
const walk=(el)=>[el,...el.children.flatMap(walk)];
const homeTables=ids.pressIO.children.filter(t=>t.classes.has('home-feedback'));
assert.equal(homeTables.length,2);
assert.deepEqual(homeTables.map(t=>t.children[0].textContent),['LH Home','RH Home']);
for(const table of homeTables) {
    assert.deepEqual(table.children[2].children.map(tr=>tr.children[0].textContent),['Servo Home','Program Home']);
    assert.equal(table.children[1].children[0].children[1].textContent,'Feedback');
}
const lamps=walk(ids.pressIO).filter(e=>names.includes(e.dataset.channel));
assert.equal(lamps.length,4);
const states=()=>lamps.map(e=>e.dataset.state);
assert.deepEqual(states(),['on','unmapped','off','unmapped']);
assert.deepEqual(walk(ids.overviewIOGroups).filter(e=>e.dataset.channel).map(e=>e.dataset.channel),['EXTRA DI']);
// Newly saved Program Home tags appear without reconstructing the screen or changing the old profile.
data={connected:true,groups:{DI:[channel('  lh   servo HOME ',false),channel(names[1],true),
    channel(names[2],true),channel(names[3],false)],DO:[]}};
await next();
assert.deepEqual(states(),['off','on','on','off']);
assert.deepEqual(lamps.map(e=>e.textContent),['OFF','ON','ON','OFF']);
// Removing a tag or losing valid acquisition must never show a misleading OFF/ON.
data={connected:true,groups:{DI:[channel(names[0],null,'invalid'),channel(names[1],null,'stale'),channel(names[2],null,'unavailable')],DO:[]}};
await next();
assert.deepEqual(states(),['invalid','stale','unavailable','unmapped']);
data={...data,connected:false};
await next();
assert.deepEqual(states(),['stale','stale','stale','stale']);
assert.deepEqual(lamps.map(e=>e.textContent),['--','--','--','--']);
assert.equal(reads,4);
console.log('PASS: four independently mapped home indicators; legacy profile, live map change, missing/invalid/stale/offline feedback.');
