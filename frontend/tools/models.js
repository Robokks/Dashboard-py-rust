import {$,api,node,applyTheme} from '../common.js';
applyTheme();window.addEventListener('storage',applyTheme);
let active=null,rows=[],busy=false,dirty=false,editorIndex=0;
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
 for(const el of document.querySelectorAll('#models input,#models select,#models button,#modelList button'))el.disabled=busy;
}
function programs(){
 const model=active?.models.find(m=>m.name===$('modelSelect').value);
 const items=model?.programs??[];
 $('programSelect').replaceChildren(option('Select drive program',''),...items.map(p=>option(p.label+'  →  '+p.value,p.label)));
 $('programSelect').value=model?.preferred??'';
 updateSelectedValues();buttons();
}
function updateSelectedValues(){const model=active?.models.find(m=>m.name===$('modelSelect').value);const program=model?.programs.find(p=>p.label===$('programSelect').value);$('selectedValues').textContent=model?model.model_no+' / '+(program?.value??'—'):'—'}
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
function renderList(){
 $('modelCount').textContent=rows.length+' model'+(rows.length===1?'':'s');
 $('modelList').replaceChildren(...rows.map((r,i)=>{
   const b=node('button');b.type='button';b.className='model-list-item';b.ariaPressed=String(i===editorIndex);
   b.append(node('strong',r.name||'New model'),node('span','Model '+(r.model_no===''?'—':r.model_no)+' · '+(r.pattern||'No master key')));
   b.onclick=()=>{editorIndex=i;renderEditorRows()};return b;
 }));
}
function renderEditor(){
 $('modelEditor').hidden=!active.can_edit;
 renderEditorRows();
}
function renderEditorRows(){
 renderList();const detail=$('models');detail.replaceChildren();
 const r=rows[editorIndex];
 if(!r){detail.append(node('p','No models configured. Select Add model to create one.'));buttons();return}
 const heading=node('div');heading.className='model-detail-heading';heading.append(node('h3',r.name||'New model'));
 const del=node('button','Delete model');del.className='model-delete';del.onclick=()=>{if(confirm('Delete this model from the catalog?')){rows.splice(editorIndex,1);editorIndex=Math.max(0,Math.min(editorIndex,rows.length-1));renderEditorRows();changed()}};heading.append(del);detail.append(heading);
 const fields=node('div');fields.className='model-detail-fields';detail.append(fields);
 const name=node('input'),num=node('input'),keys=active.serial_master?.keys??[],pattern=node('input');
 pattern.type='text';pattern.maxLength=100;pattern.placeholder='Enter or select master key';pattern.setAttribute('list','serialMasterKeys');
 const suggestions=node('datalist');suggestions.id='serialMasterKeys';suggestions.append(...Array.from(new Set([...keys,...rows.map(m=>m.pattern).filter(Boolean)])).map(k=>option(k,k)));detail.append(suggestions);
 num.type='number';num.min='0';num.max='65535';num.step='1';

 for(const [input,key,label] of [[name,'name','Model name'],[num,'model_no','Model number'],[pattern,'pattern','Serial master key']]){
   const wrapper=node('label',label);input.value=r[key];input.setAttribute('aria-label',label+' '+(editorIndex+1));input.oninput=()=>{r[key]=input.value;renderList();heading.firstElementChild.textContent=r.name||'New model';changed()};wrapper.append(input);fields.append(wrapper);
 }
 const programsHeader=node('div');programsHeader.className='model-detail-heading';programsHeader.append(node('h3','Drive program options'));
 const add=node('button','+ Add program');add.id='addProgram';add.onclick=()=>{r.programs.push({label:'',value:''});renderEditorRows();changed();detail.querySelectorAll('.program-label')[r.programs.length-1].focus()};programsHeader.append(add);detail.append(programsHeader);
 const table=node('table');table.className='engineering-table program-table';
 const head=node('thead'),hr=node('tr');for(const title of ['Display name','PLC REAL value','Action'])hr.append(node('th',title));head.append(hr);table.append(head);
 const body=node('tbody');table.append(body);detail.append(table);
 r.programs.forEach((p,i)=>{
   const tr=node('tr'),name=node('input'),number=node('input'),remove=node('button','Remove');
   name.className='program-label';name.value=p.label;name.placeholder='Test 1';name.maxLength=100;name.setAttribute('aria-label','Program label '+(i+1));name.oninput=()=>{p.label=name.value;changed()};
   number.className='program-value';number.type='number';number.min='0';number.max='65535';number.step='1';number.value=p.value;number.setAttribute('aria-label','Program value '+(i+1));number.oninput=()=>{p.value=number.value;changed()};
   remove.onclick=()=>{r.programs.splice(i,1);renderEditorRows();changed()};
   for(const el of [name,number,remove]){const td=node('td');td.append(el);tr.append(td)}body.append(tr);
 });buttons();
}
function loadData(data){active=data;rows=data.models.map(m=>({...m,programs:m.programs.map(p=>({...p}))}));editorIndex=Math.max(0,Math.min(editorIndex,rows.length-1));dirty=false;$('writeToPlc').checked=active.write_to_plc;renderEditor();renderSelection()}
async function reload(){
 busy=true;buttons();try{loadData(await api('/api/model-catalog'));text('selectionStatus',active.models.length?'Select a program for the model before scanning.':'No models available. Engineering users can add models.');text('catalogStatus','All changes saved.')}
 catch(e){text('selectionStatus',e.message,true)}finally{busy=false;buttons()}
}
$('modelSelect').onchange=programs;$('programSelect').onchange=()=>{updateSelectedValues();buttons()};
$('addModel').onclick=()=>{rows.push({name:'',model_no:'',pattern:'',match_mode:'master',programs:[{label:'',value:''}],preferred:null});editorIndex=rows.length-1;renderEditorRows();changed();$('models').querySelector('input').focus()};
$('writeToPlc').onchange=changed;$('discardCatalog').onclick=()=>{if(confirm('Discard unsaved catalog changes?'))reload()};
$('reload').onclick=()=>{if(!dirty||confirm('Discard unsaved catalog changes?'))reload()};
$('closeTool').onclick=()=>{if(!dirty||confirm('Discard unsaved catalog changes?'))window.close()};
window.addEventListener('beforeunload',e=>{if(dirty&&!busy){e.preventDefault();e.returnValue=''}});
$('saveCatalog').onclick=async()=>{
 if(!active||busy||!dirty)return;
 try{
   const seen=new Set(),length=active.serial_master?.length??0;
   const models=rows.map(r=>{
     const key=r.pattern.trim();if(!key||(length&&key.length!==length))throw Error('Enter a valid serial master key for '+(r.name||'new model')+(length?' ('+length+' characters required).':'.'));
     if(seen.has(key.toLowerCase()))throw Error('Duplicate serial master key: '+key);seen.add(key.toLowerCase());
     if(String(r.model_no).trim()==='')throw Error('Enter the numeric model number.');
     const programs=r.programs.map(p=>{if(!p.label.trim()||!/^\d+$/.test(String(p.value)))throw Error('Enter a name and numeric value for every drive program.');return {label:p.label.trim(),value:Number(p.value)}});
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