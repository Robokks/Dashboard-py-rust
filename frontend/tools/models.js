import {$,api,node,applyTheme} from '../common.js';
applyTheme();window.addEventListener('storage',applyTheme);
let exporting=false,view='selection',loadError='';
let active=null,rows=[],busy=false,dirty=false,editorIndex=0,adapterDirty=false,currentModel=null;
let programMaster=[];
let layoutOrder=[],layoutDirty=false,layoutNames=[];
function adapterAvailable(order,index,name){return name===''||!order.some((assigned,i)=>i!==index&&assigned===name);}
function layoutComplete(names,order){return order.length===names.length&&new Set(order).size===names.length&&order.every(n=>names.includes(n));}
const text=(id,value,error=false)=>{const n=$(id);n.textContent=value;n.dataset.state=error?'error':'ok'};
const option=(label,value)=>{const n=node('option',label);n.value=value;return n};
const views={selection:'selectionPanel',catalog:'modelEditor',programs:'programPanel',master:'masterPanel',layout:'layoutPanel'};
function showView(name){
 if(!Object.hasOwn(views,name)||name!=='selection'&&!active?.can_edit||busy)return;
 view=name;renderView();buttons();
}
function renderView(){
 if(!active?.can_edit)view='selection';
 for(const [name,id] of Object.entries(views))$(id).hidden=name!==view;
 for(const b of document.querySelectorAll('[data-model-view]')){
   b.hidden=b.dataset.modelView!=='selection'&&!active?.can_edit;
   b.setAttribute('aria-pressed',String(b.dataset.modelView===view));
 }
}
for(const b of document.querySelectorAll('[data-model-view]'))b.onclick=()=>showView(b.dataset.modelView);
function buttons(){
 const notice=$('modelNotice');
 const notices=[];
 if(loadError)notices.push(loadError);
 if(dirty&&view!=='catalog'&&view!=='programs')notices.push('Model configuration has unsaved changes. Save or discard them before continuing.');
 if(layoutDirty&&view!=='layout')notices.push('Mimic layout has unsaved changes.');
 if(adapterDirty&&view!=='selection')notices.push('Production selection has unsaved changes. Save it before importing adapters.');
 notice.hidden=!notices.length;notice.textContent=notices.join(' ');
 for(const b of document.querySelectorAll('[data-model-view]'))b.disabled=busy;
 const loaded=!!active,selected=$('modelSelect').value&&$('programSelect').value!=='';
 $('applySelection').disabled=busy||!loaded||dirty||!selected;
 $('saveCatalog').disabled=busy||!dirty||!loaded;$('discardCatalog').disabled=busy||!dirty;
 $('reload').disabled=busy;$('addModel').disabled=busy;
 $('familySelect').disabled=busy||!loaded;
 $('savePrograms').disabled=busy||!dirty||!loaded;$('discardPrograms').disabled=busy||!dirty;$('addProgram').disabled=busy||!loaded;
 $('modelSelect').disabled=busy||!loaded||!active?.models.length;
 $('programSelect').disabled=busy||!active?.models.length;
 $('writeToPlc').disabled=busy;
 $('importAdapters').disabled=busy||dirty||adapterDirty||!loaded||!$('adapterFile').files.length;
 $('adapterTemplate').disabled=busy||exporting||!loaded;
 $('adapterFile').disabled=busy||dirty||adapterDirty||layoutDirty;
 $('importAdapters').disabled||=layoutDirty;
 $('saveLayout').disabled=busy||!loaded||!layoutDirty||!layoutComplete(layoutNames,layoutOrder);
 $('resetLayout').disabled=busy||!loaded||!layoutNames.length;
 for(const el of document.querySelectorAll('#layoutPanel select'))el.disabled=busy;
 for(const el of $('adapterList').querySelectorAll('input'))el.disabled=busy||!selected;
 for(const el of document.querySelectorAll('#models input,#models select,#models button,#modelList button,#programRows input,#programRows button'))el.disabled=busy;
}
function titleFor(m){return (m?.variant??m?.name)||'New variant'}
function familyFor(m){return m.family||'Legacy'}
function fillVariants(preferred){
 const family=$('familySelect').value;const items=active.models.filter(m=>familyFor(m)===family);
 $('modelSelect').replaceChildren(...items.map(m=>option(titleFor(m),m.name)));
 if(items.some(m=>m.name===preferred))$('modelSelect').value=preferred;
}
function programs(){
 const model=active?.models.find(m=>m.name===$('modelSelect').value);
 const items=model?.programs??[];
 $('programSelect').replaceChildren(option('Select test program',''),...items.map(p=>option(String(p.value),p.label)));
 $('programSelect').value=model?.preferred??'';
 currentModel=model?.name??null;adapterDirty=false;renderAdapters(model);buttons();
}
function adapterBits(){return Array.from($('adapterList').querySelectorAll('input'),el=>el.checked)}
function updateAdapterCount(){const bits=adapterBits();$('adapterCount').textContent=bits.filter(Boolean).length+' / '+bits.length+' selected'}
function renderAdapters(model){
 const names=active?.adapter_names??[],bind=active?.adapter_binding,list=$('adapterList');
 list.replaceChildren();
 $('adapterModelName').textContent=model?'For '+familyFor(model)+' / '+titleFor(model):'Select a variant';
 if(!names.length){const empty=node('p','No adapters imported.');if(active?.can_edit){const link=node('button','Open adapter master');link.type='button';link.onclick=()=>showView('master');list.append(empty,link)}else list.append(empty);$('adapterMapping').hidden=true;$('adapterMapping').textContent='';$('adapterStatus').textContent='';updateAdapterCount();return}
 const valid=bind&&bind.count===names.length;
 $('adapterMapping').hidden=Boolean(valid);$('adapterMapping').textContent=valid?'':'Adapter PLC mapping not configured for '+names.length+' adapters. Set it in Tag config → PLC write.';
 $('adapterStatus').textContent=model?.adapter_selection?'Saved adapter selection restored.':'Select the required adapters and save.';
 names.forEach((name,i)=>{
   const label=node('label');label.className='adapter-choice';const input=node('input');input.type='checkbox';input.checked=model?.adapter_selection?.[i]===true;
   const info=node('span');info.append(node('strong',name));
   input.onchange=()=>{adapterDirty=true;updateAdapterCount();$('adapterStatus').textContent='Unsaved adapter selection for '+titleFor(model);text('selectionStatus','Unsaved selection');buttons()};
   label.append(input,info);list.append(label);
 });updateAdapterCount();
}
function renderSelection(){
 const saved=active.selected;
 const families=[...new Set(['Standard','SLD',...active.models.map(familyFor)])];
 $('familySelect').replaceChildren(...families.map(f=>option(f,f)));
 const savedModel=active.models.find(m=>m.name===saved?.model)||active.models[0];
 $('familySelect').value=savedModel?familyFor(savedModel):'Standard';
 fillVariants(saved?.model);programs();
 $('savedSelection').textContent=saved?(saved.family?saved.family+' / '+saved.variant:saved.model)+' · Test program '+saved.program_value:'Not selected';
 const bindings=active.plc_bindings??{},m=bindings.model_no,p=bindings.drive_program_no;
 const master=active.serial_master??{};
 $('serialMasterHint').textContent=master.length?'Serial master key: '+master.length+' characters, start '+master.start+'.':'Matching uses the full serial number.';
 $('mapHint').textContent=active.write_to_plc&&(!m||!p)?'Model and test program tags are not mapped.':'';
 buttons();
}
function changed(){dirty=true;text('catalogStatus','Unsaved changes');text('programStatus','Unsaved changes');buttons()}
function renderList(){
 $('modelCount').textContent=rows.length+' variant'+(rows.length===1?'':'s');
 $('modelList').replaceChildren(...rows.map((r,i)=>{
   const b=node('button');b.type='button';b.className='model-list-item';b.ariaPressed=String(i===editorIndex);
   b.append(node('strong',titleFor(r)),node('span',familyFor(r)+' · '+(r.pattern||'No master key')));
   b.onclick=()=>{editorIndex=i;renderEditorRows()};return b;
 }));
}
function renderEditor(){renderEditorRows()}
function renderMaster(){
 const names=active?.adapter_names??[],binding=active?.adapter_binding;
 const valid=binding&&binding.count===names.length;
 const base=valid?Number(binding.address.slice(1)):null;
 $('masterCount').textContent=names.length+' adapter'+(names.length===1?'':'s');
 $('masterMapping').textContent=valid?'Mapped: '+binding.address+' · Boolean['+binding.count+']':'PLC write binding: adapter_selection · M Boolean['+names.length+'].';
 const body=$('masterRows');
 body.replaceChildren(...names.map((name,i)=>{
   const tr=node('tr');tr.append(node('td',String(i)),node('td',name),node('td',base===null?'—':'M'+(base+i)));return tr;
 }));
 if(!names.length){const tr=node('tr'),td=node('td','No adapter names imported');td.colSpan=3;tr.append(td);body.append(tr)}
}
function renderEditorRows(){
 renderList();const detail=$('models');detail.replaceChildren();
 const r=rows[editorIndex];
 if(!r){detail.append(node('p','No variants configured. Select Add variant.'));buttons();return}
 const heading=node('div');heading.className='model-detail-heading';heading.append(node('h3',titleFor(r)));
 const del=node('button','Delete variant');del.className='model-delete';del.onclick=()=>{if(confirm('Delete this variant from the catalog?')){rows.splice(editorIndex,1);editorIndex=Math.max(0,Math.min(editorIndex,rows.length-1));renderEditorRows();changed()}};heading.append(del);detail.append(heading);
 const fields=node('div');fields.className='model-detail-fields';detail.append(fields);
 const family=node('select'),name=node('input'),pattern=node('input');
 family.replaceChildren(option('Select model',''),option('Standard','Standard'),option('SLD','SLD'));family.value=r.family||'';
 name.maxLength=100;pattern.maxLength=100;pattern.setAttribute('list','serialMasterKeys');
 const suggestions=node('datalist');suggestions.id='serialMasterKeys';suggestions.append(...Array.from(new Set([...(active.serial_master?.keys??[]),...rows.map(m=>m.pattern).filter(Boolean)])).map(k=>option(k,k)));detail.append(suggestions);
 for(const [input,key,label] of [[family,'family','Model'],[name,'variant','Variant name'],[pattern,'pattern','Serial master key']]){
   const wrapper=node('label',label);input.value=r[key]??'';input.setAttribute('aria-label',label);
   const update=()=>{r[key]=input.value;renderList();heading.firstElementChild.textContent=titleFor(r);changed()};
   input.oninput=update;wrapper.append(input);fields.append(wrapper);
 }
 const names=active.adapter_names??[];
 const info=node('div');info.className='variant-adapter-summary';
 info.append(node('h3','Required adapters'),node('p',names.length?(r.adapter_selection?names.filter((_,i)=>r.adapter_selection[i]).join(', ')||'None selected':'Not configured'):'No adapter master imported'));
 const hint=node('p','Select this variant in Selection to review and save its adapters.');hint.className='muted';info.append(hint);detail.append(info);buttons();
}
function renderPrograms(){
 const body=$('programRows');body.replaceChildren();
 programMaster.forEach((p,i)=>{
   const tr=node('tr'),num=node('input'),name=node('input'),remove=node('button','Remove');
   num.type='number';num.min='0';num.max='65535';num.step='1';num.value=p.value;num.setAttribute('aria-label','Test program number '+(i+1));
   num.oninput=()=>{p.value=num.value;changed()};
   name.value=p.label;name.maxLength=100;name.setAttribute('aria-label','Test program name '+(i+1));
   name.oninput=()=>{const before=p.label;p.label=name.value;for(const r of rows)if(r.preferred===before)r.preferred=p.label;changed()};
   remove.onclick=()=>{if(rows.some(r=>r.preferred===p.label)&&!confirm('Remove this program and clear saved selections using it?'))return;programMaster.splice(i,1);for(const r of rows)if(r.preferred===p.label)r.preferred=null;renderPrograms();changed()};
   for(const el of [num,name,remove]){const td=node('td');td.append(el);tr.append(td)}body.append(tr);
 });buttons();
}
$('addProgram').onclick=()=>{
 let n=Math.max(0,...programMaster.map(p=>Number(p.value)||0))+1;
 if(n>65535){text('programStatus','Maximum test program number reached. Edit an existing number.',true);return}
 let name='Test '+n;while(programMaster.some(p=>p.label.toLowerCase()===name.toLowerCase()))name+=' (new)';
 programMaster.push({label:name,value:n});renderPrograms();changed();$('programRows').lastElementChild.querySelector('input').focus();
};
function renderLayout(){
 const names=active?.adapter_names??[];
 if(JSON.stringify(names)!==JSON.stringify(layoutNames)||!layoutDirty){
   layoutNames=[...names];layoutOrder=[...(active?.adapter_display_order??names)];layoutDirty=false;
 }
 const left=$('layoutLeft'),right=$('layoutRight');
 left.replaceChildren();right.replaceChildren();
 layoutOrder.forEach((name,i)=>{
   const label=node('label',(i<4?'Left '+(i+1):'Right '+(i-3)));
   const ring=node('select');ring.setAttribute('aria-label',label.textContent);
   ring.replaceChildren(option('— Unassigned —',''),...layoutNames.map(n=>{const o=option(n,n);o.disabled=!adapterAvailable(layoutOrder,i,n);return o;}));ring.value=name;
   ring.onchange=()=>{
     if(!adapterAvailable(layoutOrder,i,ring.value)){ring.value=layoutOrder[i];return;}
     layoutOrder[i]=ring.value;layoutDirty=true;renderLayout();
     text('layoutStatus',layoutComplete(layoutNames,layoutOrder)?'Unsaved display order':'Assign every position before saving.');
   };
   label.append(ring);(i<4?left:right).append(label);
 });
 if(!layoutNames.length)left.append(node('p','Import the adapter master first.'));
 if(!layoutDirty)text('layoutStatus','Saved display order');
 buttons();
}
$('resetLayout').onclick=()=>{layoutOrder=[...layoutNames];layoutDirty=true;renderLayout();text('layoutStatus','Default display order — not saved');};
$('saveLayout').onclick=async()=>{
 if(!active||busy||!layoutDirty||!layoutComplete(layoutNames,layoutOrder))return;
 busy=true;buttons();
 try{
   const result=await api('/api/model-catalog/adapter-layout','PUT',{names:layoutNames,order:layoutOrder});
   active.adapter_display_order=result.order;layoutDirty=false;renderLayout();text('layoutStatus','Mimic layout saved. No PLC addresses or selection bits changed.');
 }catch(e){text('layoutStatus',e.message,true)}finally{busy=false;buttons()}
};
function loadData(data){
 active=data;
 const byNumber=new Map(),used=new Set();
 for(const m of data.models)for(const p of m.programs){if(byNumber.has(p.value))continue;let label=p.label;if(used.has(label.toLowerCase()))label='Test '+p.value;while(used.has(label.toLowerCase()))label+=' (program)';used.add(label.toLowerCase());byNumber.set(p.value,{label,value:p.value})}
 programMaster=(data.program_master??[...byNumber.values()]).map(p=>({...p}));
 rows=data.models.map(m=>({...m,variant:m.variant??m.name,family:m.family??({1:'Standard',2:'SLD'}[m.model_no]||''),preferred:data.program_master?m.preferred:byNumber.get(m.programs.find(p=>p.label===m.preferred)?.value)?.label??null,...(m.adapter_selection?{adapter_selection:[...m.adapter_selection]}:{})}));
 editorIndex=Math.max(0,Math.min(editorIndex,rows.length-1));dirty=false;$('writeToPlc').checked=active.write_to_plc;
 renderEditor();renderPrograms();renderMaster();renderSelection();renderLayout();renderView();buttons();
}
async function reload(){
 layoutDirty=false;
 busy=true;loadError='';buttons();try{loadData(await api('/api/model-catalog'));text('selectionStatus',active.models.length?'Select a program for the model before scanning.':'No models available. Engineering users can add models.');text('catalogStatus','All changes saved.');text('programStatus','All changes saved.')}
 catch(e){loadError=e.message;text('selectionStatus',e.message,true)}finally{busy=false;buttons()}
}
$('familySelect').onchange=()=>{if(adapterDirty&&!confirm('Discard unsaved choices?')){const m=active.models.find(m=>m.name===currentModel);$('familySelect').value=m?familyFor(m):'Standard';return}fillVariants();programs();text('selectionStatus','Review the program and adapters, then save.')};
$('modelSelect').onchange=()=>{if(adapterDirty&&!confirm('Discard unsaved program and adapter choices for this model?')){$('modelSelect').value=currentModel;return}programs();text('selectionStatus','Review the program and adapters, then save.')};$('programSelect').onchange=()=>{adapterDirty=true;text('selectionStatus','Unsaved selection');buttons()};
$('addModel').onclick=()=>{rows.push({name:'variant-'+(crypto.randomUUID?.()??(Date.now().toString(36)+Math.random().toString(36).slice(2))),family:$('familySelect').value==='SLD'?'SLD':'Standard',variant:'',pattern:'',match_mode:'master',programs:[],preferred:null});editorIndex=rows.length-1;renderEditorRows();changed();$('models').querySelector('input').focus()};
$('writeToPlc').onchange=changed;$('discardCatalog').onclick=()=>{if(confirm(adapterDirty||layoutDirty?'Discard all unsaved changes?':'Discard unsaved catalog changes?'))reload()};
$('reload').onclick=()=>{if(!(dirty||adapterDirty||layoutDirty)||confirm('Discard unsaved changes?'))reload()};
$('closeTool').onclick=()=>{if(!(dirty||adapterDirty||layoutDirty)||confirm('Discard unsaved changes?'))window.close()};
window.addEventListener('beforeunload',e=>{if((dirty||adapterDirty||layoutDirty)&&!busy){e.preventDefault();e.returnValue=''}});
async function saveMaster(){
 if(!active||busy||!dirty)return;
 if(adapterDirty&&!confirm('Save configuration and discard unsaved production selection?'))return;
 const status=view==='programs'?'programStatus':'catalogStatus';
 try{
   const seen=new Set(),length=active.serial_master?.length??0;
   const programs=programMaster.map(p=>{if(!p.label.trim()||!/^\d+$/.test(String(p.value)))throw Error('Enter a name and number for each test program.');return {label:p.label.trim(),value:Number(p.value)}});
   const models=rows.map(r=>{
     const key=r.pattern.trim(),variant=r.variant.trim();
     if(!variant||!['Standard','SLD'].includes(r.family))throw Error('Choose a model and enter every variant name.');
     if(!key||(length&&key.length!==length))throw Error('Enter a valid master key for '+variant+(length?' ('+length+' characters required).':'.'));
     if(seen.has(key.toLowerCase()))throw Error('Duplicate serial master key: '+key);seen.add(key.toLowerCase());
     return {name:r.name,family:r.family,variant,model_no:r.family==='Standard'?1:2,pattern:key,match_mode:'master',preferred:programs.some(p=>p.label===r.preferred?.trim())?r.preferred.trim():null,...(r.adapter_selection?{adapter_selection:r.adapter_selection}:{})};
   });
   busy=true;buttons();loadData(await api('/api/model-catalog','PUT',{revision:active.revision,models,program_master:programs,write_to_plc:$('writeToPlc').checked}));text(status,'Configuration saved.');
 }catch(e){text(status,e.message,true)}finally{busy=false;buttons()}
}
$('saveCatalog').onclick=saveMaster;$('savePrograms').onclick=saveMaster;
$('discardPrograms').onclick=$('discardCatalog').onclick;
$('applySelection').onclick=async()=>{
 if(!active||busy||dirty)return;
 const model=$('modelSelect').value,program=$('programSelect').value;
 const selectedAdapters=active.adapter_names?.length?{adapter_selection:adapterBits()}:{};
 busy=true;buttons();text('selectionStatus','Saving model and adapters…');
 try{loadData(await api('/api/model-selection','POST',{revision:active.revision,model,program,...selectedAdapters}));text('selectionStatus','Saved. Applied on the next matching barcode when automatic download is enabled.')}
 catch(e){text('selectionStatus',e.message,true)}finally{busy=false;buttons()}
};
$('adapterFile').onchange=buttons;
$('adapterTemplate').onclick=async()=>{
 if(!active||busy||exporting)return;
 exporting=true;buttons();text('adapterImportStatus','Generating Excel workbook…');
 $('adapterExportPath').hidden=true;
 const controller=new AbortController();
 const timer=setTimeout(()=>controller.abort(),15000);
 try{
    const data=await api('/api/model-catalog/adapters/export','POST',{},controller.signal);
    $('adapterExportFile').value=data.path;
    $('adapterExportPath').hidden=false;
    text('adapterImportStatus','Excel workbook saved. Open the file using the path below.');
 }catch(e){text('adapterImportStatus',e.name==='AbortError'?'Export timed out. Check the adapter-exports folder before retrying.':e.message,true)}
 finally{clearTimeout(timer);exporting=false;buttons()}
};
$('importAdapters').onclick=async()=>{
 const file=$('adapterFile').files[0];if(!file||!active||busy||dirty||adapterDirty||layoutDirty)return;
 if(file.size>4*1024*1024){text('adapterImportStatus','Workbook exceeds 4 MB',true);return}
 if(active.adapter_names?.length&&!confirm('If the adapter names or order change, all saved adapter selections will need to be confirmed again. Continue?'))return;
 busy=true;buttons();text('adapterImportStatus','Importing adapter names…');
 try{
    const res=await fetch('/api/model-catalog/adapters?revision='+encodeURIComponent(active.revision),{method:'POST',headers:{'Content-Type':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'},body:file});
    const data=await res.json();if(!res.ok)throw Error(data.detail||'Adapter import failed');
    loadData(data);$('adapterFile').value='';text('adapterImportStatus',data.adapter_names.length+' adapters imported in Excel row order. Confirm selections for each model.');
 }catch(e){text('adapterImportStatus',e.message,true)}finally{busy=false;buttons()}
};
await reload();
