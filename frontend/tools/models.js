import {$,api,node,applyTheme} from '../common.js';
applyTheme();window.addEventListener('storage',applyTheme);
let active=null,rows=[],busy=false,dirty=false;
const text=(id,value,error=false)=>{const n=$(id);n.textContent=value;n.dataset.state=error?'error':'ok'};
const option=(label,value)=>{const n=node('option',label);n.value=value;return n};
function buttons(){
 const loaded=!!active,selected=$('modelSelect').value&&$('programSelect').value!=='';
 $('applySelection').disabled=busy||!loaded||dirty||!selected;
 $('saveCatalog').disabled=busy||!dirty||!loaded;$('discardCatalog').disabled=busy||!dirty;
 $('reload').disabled=busy;$('addModel').disabled=busy;
 $('modelSelect').disabled=busy||!loaded||!active?.models.length;
 $('programSelect').disabled=busy||!active?.models.length;
 $('writeToPlc').disabled=busy;
 for(const el of $('models').querySelectorAll('input,textarea,select,button'))el.disabled=busy;
}
function programs(){
 const model=active?.models.find(m=>m.name===$('modelSelect').value);
 const items=model?.programs??[];
 $('programSelect').replaceChildren(option('Select drive program',''),...items.map(p=>option(p.label+'  →  '+p.value,p.label)));
 $('programSelect').value=model?.preferred??'';
 buttons();
}
function renderSelection(){
 const saved=active.selected;
 $('modelSelect').replaceChildren(...active.models.map(m=>option(m.name,m.name)));
 if(saved)$('modelSelect').value=saved.model;
 programs();
 $('savedSelection').textContent=saved?saved.model+' · '+saved.program+' → '+saved.program_value:'Not selected';
 const bindings=active.plc_bindings??{},m=bindings.model_no,p=bindings.drive_program_no;
 $('plcDestination').textContent=active.write_to_plc?(m&&p?m.address+' / '+p.address:'PLC tags not mapped'):'Disabled';
 $('applySelection').textContent='Save program selection';
 const master=active.serial_master??{};
 $('serialMasterHint').textContent=master.length?'Matching uses the existing serial extraction: start '+master.start+', length '+master.length+'.':'Matching uses the full serial number (serial extraction length is zero).';
 $('mapHint').textContent='PLC source '+(m?.source??'model_no')+': '+(m?m.address+' '+m.type:'not mapped')+' · '+(p?.source??'prg_no / drive_program_no')+': '+(p?p.address+' REAL32':'not mapped')+'. Configure under Tag config → Profile / recipe or PLC write.';
 buttons();
}
function changed(){dirty=true;text('catalogStatus','Unsaved changes');buttons()}
function renderEditor(){
 $('modelEditor').hidden=!active.can_edit;$('writeToPlc').checked=active.write_to_plc;
 $('models').replaceChildren(...rows.map((r,i)=>{
   const tr=node('tr'),name=node('input'),num=node('input'),keys=active.serial_master?.keys??[],pattern=node(keys.length?'select':'input'),opts=node('textarea'),del=node('button');
   num.type='number';num.min='0';num.max='65535';num.step='1';
   if(keys.length)pattern.replaceChildren(option('Select master key',''),...Array.from(new Set([...keys,...(r.pattern?[r.pattern]:[])])).map(k=>option(k,k)));
   const inputs=[[name,'name','Model name'],[num,'model_no','Model number'],[pattern,'pattern','Serial master key'],[opts,'programText','Drive programs']];
   opts.rows=3;opts.placeholder='Test 1 = 1\nTest 2 = 2';
   for(const [field,key,label] of inputs){field.value=r[key];field.setAttribute('aria-label',label+' '+(i+1));field.oninput=()=>{r[key]=field.value;changed()};if(field.tagName==='INPUT')field.maxLength=100}
   del.textContent='Delete';del.onclick=()=>{if(confirm('Delete this model from the catalog?')){rows.splice(i,1);renderEditorRows();changed()}};
   for(const field of [name,num,pattern,opts,del]){const td=node('td');td.append(field);tr.append(td)}return tr;
 }));
 buttons();
}
function renderEditorRows(){const checked=$('writeToPlc').checked;renderEditor();$('writeToPlc').checked=checked}
function loadData(data){active=data;rows=data.models.map(m=>({...m,programText:m.programs.map(p=>p.label+' = '+p.value).join('\n')}));dirty=false;renderEditor();renderSelection()}
async function reload(){
 busy=true;buttons();try{loadData(await api('/api/model-catalog'));text('selectionStatus',active.models.length?'Select a program for the model before scanning.':'No models available. Engineering users can add models.');text('catalogStatus','All changes saved.')}
 catch(e){text('selectionStatus',e.message,true)}finally{busy=false;buttons()}
}
$('modelSelect').onchange=programs;$('programSelect').onchange=buttons;
$('addModel').onclick=()=>{rows.push({name:'',model_no:'',pattern:'',match_mode:'master',programText:'',preferred:null});renderEditorRows();changed();$('models').lastElementChild.querySelector('input').focus()};
$('writeToPlc').onchange=changed;$('discardCatalog').onclick=()=>{if(confirm('Discard unsaved catalog changes?'))reload()};
$('reload').onclick=()=>{if(!dirty||confirm('Discard unsaved catalog changes?'))reload()};
$('closeTool').onclick=()=>{if(!dirty||confirm('Discard unsaved catalog changes?'))window.close()};
window.addEventListener('beforeunload',e=>{if(dirty&&!busy){e.preventDefault();e.returnValue=''}});
$('saveCatalog').onclick=async()=>{
 if(!active||busy||!dirty)return;
 try{
   const models=rows.map(r=>{
     if(String(r.model_no).trim()==='')throw Error('Enter the numeric model number.');
     const programs=r.programText.split(/\r?\n/).filter(l=>l.trim()).map(line=>{const idx=line.lastIndexOf('=');if(idx<1||!/^\d+$/.test(line.slice(idx+1).trim()))throw Error('Enter each drive program as label = number.');return {label:line.slice(0,idx).trim(),value:Number(line.slice(idx+1).trim())}});
     return {name:r.name.trim(),model_no:Number(r.model_no),pattern:r.pattern.trim(),match_mode:'master',programs,preferred:programs.some(p=>p.label===r.preferred)?r.preferred:null};
   });
   busy=true;buttons();loadData(await api('/api/model-catalog','PUT',{revision:active.revision,models,write_to_plc:$('writeToPlc').checked}));text('catalogStatus','Catalog saved.');
 }catch(e){text('catalogStatus',e.message,true)}finally{busy=false;buttons()}
};
$('applySelection').onclick=async()=>{
 if(!active||busy||dirty)return;
 const model=$('modelSelect').value,program=$('programSelect').value;
 busy=true;buttons();text('selectionStatus','Saving model program…');
 try{loadData(await api('/api/model-selection','POST',{revision:active.revision,model,program}));text('selectionStatus','Program saved for this model. It will be used by matching barcodes when PLC download is enabled.')}
 catch(e){text('selectionStatus',e.message,true)}finally{busy=false;buttons()}
};
await reload();