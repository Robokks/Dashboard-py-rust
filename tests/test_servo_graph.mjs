import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const file=new URL('../frontend/tools/servo_graph.js',import.meta.url);
const m=await import('data:text/javascript;base64,'+Buffer.from(readFileSync(file,'utf8')).toString('base64'));
const base=m.graphBounds([[115,-200],[125,12500]]);
assert(base.xmin<115 && base.xmax>125 && base.ymin< -200 && base.ymax>12500);
assert(m.validRange(base));
assert(m.validRange(m.graphBounds([[125,42]])));
assert(!m.validRange({xmin:5,xmax:1,ymin:0,ymax:1}));
assert(!m.validRange({xmin:0,xmax:1,ymin:NaN,ymax:1}));
const z=m.zoomRange(base,.5,.8,.3,base);
const near=(a,b)=>assert(Math.abs(a-b)<1e-8);
near(z.xmax-z.xmin,(base.xmax-base.xmin)/2);
near(z.ymax-z.ymin,(base.ymax-base.ymin)/2);
near(z.xmin+(z.xmax-z.xmin)*.8,base.xmin+(base.xmax-base.xmin)*.8);
near(z.ymin+(z.ymax-z.ymin)*.3,base.ymin+(base.ymax-base.ymin)*.3);
const p=m.panRange(z,.25,-.25);
near(p.xmax-p.xmin,z.xmax-z.xmin);
near(p.ymax-p.ymin,z.ymax-z.ymin);
assert(p.xmin>z.xmin && p.ymin<z.ymin);
assert(m.validRange(m.zoomRange(base,0,.5,.5,base)));
assert(m.validRange(m.zoomRange(base,1e9,.5,.5,base)));
assert.equal(m.sanitizeStyle('LH',{color:'#ff0000',width:40,style:'bad',xticks:99,yticks:0,grid:false}).width,8);
assert.equal(m.sanitizeStyle('RH',{color:'url(bad)'}).color,'#b56b16');
assert.equal(m.sanitizeStyle('LH',{style:'dash',grid:false}).grid,false);

// Exercise the actual controls using a minimal DOM double (no GUI/browser needed).
class Element{
    constructor(tag){this.tag=tag;this.children=[];this.attrs={};this.events={};this.value='';this.checked=false;this.hidden=false;this.classList={add(){},remove(){}}}
    append(...nodes){this.children.push(...nodes)}
    replaceChildren(...nodes){this.children=nodes}
    setAttribute(k,v){this.attrs[k]=String(v)}
    addEventListener(k,fn){this.events[k]=fn}
    get valueAsNumber(){return this.value===''?NaN:Number(this.value)}
    click(){this.events.click?.({})}
    getScreenCTM(){return {inverse(){return {}}}}
    createSVGPoint(){return {matrixTransform(){return this}}}
    setPointerCapture(){}
    showModal(){this.open=true}
    close(){this.open=false;this.events.close?.({})}
    focus(){this.focused=true}
}
globalThis.document={createElement:t=>new Element(t),createElementNS:(_,t)=>new Element(t)};
const saved=new Map();globalThis.localStorage={getItem:k=>saved.get(k)||null,setItem:(k,v)=>saved.set(k,v)};
const descendants=(n)=>[n,...n.children.flatMap(descendants)];
const find=(n,fn)=>descendants(n).find(fn);
const lh=m.curvePanel('LH',{status:'Synthetic demo data',points:[[115,-200],[125,12500]]});
const rh=m.curvePanel('RH',{points:[[110,0],[120,8000]]});
const label=(panel,name)=>find(panel,n=>n.attrs['aria-label']===name);
const curve=panel=>find(panel,n=>n.tag==='polyline');
const initial=curve(lh).attrs.points;
label(lh,'LH zoom in').click();assert.notEqual(curve(lh).attrs.points,initial);
label(lh,'LH fit all data').click();assert.equal(curve(lh).attrs.points,initial);
const plot=find(lh,n=>n.tag==='svg');
let prevented=false;plot.events.wheel({clientX:300,clientY:120,deltaY:-1,preventDefault(){prevented=true}});
assert(prevented);assert.notEqual(curve(lh).attrs.points,initial);
label(lh,'LH fit all data').click();
plot.events.pointerdown({button:0,pointerId:1,clientX:300,clientY:120,preventDefault(){}});
plot.events.pointermove({pointerId:1,clientX:320,clientY:130});
assert.notEqual(curve(lh).attrs.points,initial);plot.events.pointerup({pointerId:1});
plot.events.dblclick({clientX:300,clientY:120});assert.equal(curve(lh).attrs.points,initial);
label(lh,'LH graph properties').click();assert.equal(label(lh,'LH graph properties').attrs['aria-expanded'],'true');
const dialog=find(lh,n=>n.tag==='dialog');assert.equal(dialog.open,true);assert.equal(find(rh,n=>n.tag==='dialog').open,undefined);
assert(lh.children.indexOf(plot)<lh.children.indexOf(dialog));
const input=(panel,name)=>find(panel,n=>n.tag==='label'&&n.textContent===name).children[0];
input(lh,'Plot color').value='#ff0000';input(lh,'Plot color').events.change();assert.equal(curve(lh).attrs.stroke,'#ff0000');assert.equal(curve(rh).attrs.stroke,'#b56b16');
input(lh,'Line thickness (px)').value='4';input(lh,'Line thickness (px)').events.change();assert.equal(curve(lh).attrs['stroke-width'],'4');
input(lh,'X min (mm)').value='120';input(lh,'X max (mm)').value='125';label(lh,'LH apply axis ranges and properties').click();assert.notEqual(curve(lh).attrs.points,initial);
const zoomed=curve(lh).attrs.points;input(lh,'X min (mm)').value='130';label(lh,'LH apply axis ranges and properties').click();assert.equal(curve(lh).attrs.points,zoomed);
const next=m.curvePanel('LH',{points:[[0,0],[1,1]]});assert.equal(curve(next).attrs.stroke,'#ff0000');assert.equal(curve(next).attrs['stroke-width'],'4');
label(lh,'LH reset graph appearance').click();assert.equal(curve(lh).attrs.stroke,'#1769b0');
label(lh,'LH finish graph properties').click();assert.equal(dialog.open,false);assert.equal(label(lh,'LH graph properties').attrs['aria-expanded'],'false');assert.equal(label(lh,'LH graph properties').focused,true);
console.log('PASS: servo graph transforms, independent view controls, ranges, and persisted style');
