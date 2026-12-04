import {$,api,node,applyTheme} from '../common.js';

applyTheme();
window.addEventListener('storage',applyTheme);
let entries=new Map(), saved=new Map(), profiles=[], selected=null, editing=null, busy=false, ready=false, confirmAction=null;
const dirty=()=>entries.size!==saved.size||[...entries].some(([k,v])=>saved.get(k)!==v);
function status(message,state=''){$('error').textContent=message;$('error').dataset.state=state}
function setButtons(){
    const usable=ready&&!busy, chosen=usable&&selected!==null&&entries.has(selected);
    for(const id of ['mappingSearch','mappingFilter','clearMappingFilters','reloadMapping','saveSettings'])$(id).disabled=!usable;
    $('addMapping').disabled=!usable||!profiles.length;
    $('editMapping').disabled=!chosen;
    $('deleteMapping').disabled=!chosen;
    $('saveSettings').disabled=!usable||!dirty();
    $('closeTool').disabled=busy;
    $('mappingDirty').textContent=!ready?'Not loaded':dirty()?'Unsaved changes':'All changes saved';
    $('mappingDirty').dataset.state=dirty()?'dirty':'saved';
    $('mappingSelection').textContent=chosen?'Selected: '+selected:'Select a mapping to edit or delete.';
}
function render(){
    const q=$('mappingSearch').value.trim().toLowerCase(),f=$('mappingFilter').value;
    const visible=[...entries].map(([key,profile],i)=>({key,profile,index:i+1})).filter(r=>(!f||r.profile===f)&&(!q||r.key.toLowerCase().includes(q)||r.profile.toLowerCase().includes(q)));
    if(!visible.some(r=>r.key===selected))selected=null;
    const rows=visible.map(r=>{
        const tr=node('tr');tr.dataset.selected=String(r.key===selected);
        const cell=node('td'),radio=node('input');radio.type='radio';radio.name='selectedMapping';radio.checked=r.key===selected;radio.setAttribute('aria-label','Select '+r.key);
        radio.onchange=()=>select(r.key);cell.append(radio);
        const barcode=node('td');barcode.className='mapping-key';barcode.textContent=r.key;
        const profile=node('td'),chip=node('span',r.profile);chip.className='mapping-profile';profile.append(chip);
        tr.append(cell,node('td',r.index),barcode,profile);
        tr.onclick=e=>{if(e.target!==radio)select(r.key)};
        tr.ondblclick=()=>{select(r.key);openEditor(true)};
        return tr;
    });
    $('mappingFields').replaceChildren(...rows);
    $('emptyMappings').hidden=visible.length>0;
    $('emptyMappings').textContent=entries.size?'No mappings match the current filters.':'No mappings configured. Use Add mapping to create the first assignment.';
    $('mappingTotal').textContent=entries.size;$('profileTotal').textContent=profiles.length;
    $('mappingCount').textContent=visible.length+' of '+entries.size+' mappings';
    setButtons();
}
function select(key){
    selected=key;
    for(const row of $('mappingFields').rows){
        const active=row.querySelector('.mapping-key').textContent===key;
        row.dataset.selected=String(active);row.querySelector('input').checked=active;
    }
    setButtons();
}
function loadConfig(value){
    profiles=Object.keys(value.recipes).sort((a,b)=>a.localeCompare(b));
    entries=new Map(Object.entries(value.barcode.mapping));saved=new Map(entries);
    const filter=$('mappingFilter'),prev=filter.value;
    filter.replaceChildren(new Option('All profiles',''),...profiles.map(p=>new Option(p,p)));
    if(profiles.includes(prev))filter.value=prev;
    ready=true;render();
}
function clearFilters(){ $('mappingSearch').value='';$('mappingFilter').value=''; }
$('mappingSearch').oninput=render;$('mappingFilter').onchange=render;
$('clearMappingFilters').onclick=()=>{clearFilters();render()};
function openEditor(edit){
    if(busy||!ready||(edit&&(selected===null||!entries.has(selected))))return;
    editing=edit?selected:null;
    $('mappingEditorTitle').textContent=edit?'Edit mapping':'Add mapping';
    $('applyMapping').textContent=edit?'Apply changes':'Add mapping';
    $('mappingMatch').value=edit?editing:'';
    $('mappingProfile').replaceChildren(new Option('Select profile',''),...profiles.map(p=>new Option(p,p)));
    $('mappingProfile').value=edit?entries.get(editing):'';
    $('mappingEditorError').textContent='';
    $('mappingEditor').showModal();$('mappingMatch').focus();$('mappingMatch').select();
}
$('addMapping').onclick=()=>openEditor(false);$('editMapping').onclick=()=>openEditor(true);
$('cancelMapping').onclick=$('cancelMappingEditor').onclick=()=>$('mappingEditor').close();
$('mappingForm').onsubmit=e=>{
    e.preventDefault();
    const key=$('mappingMatch').value.trim(),profile=$('mappingProfile').value;
    if(!key||!profiles.includes(profile)){$('mappingEditorError').textContent='Enter a barcode and select a valid profile.';return}
    if(entries.has(key)&&key!==editing){$('mappingEditorError').textContent='This barcode already has a mapping.';return}
    if(editing!==null){
        entries=new Map([...entries].map(([k,v])=>k===editing?[key,profile]:[k,v]));
    }else entries.set(key,profile);
    selected=key;clearFilters();$('mappingEditor').close();render();
    status('Mapping updated locally. Save configuration to apply it.');
};
function confirm(title,message,button,action){
    if($('mappingConfirm').open)return;
    $('mappingConfirmTitle').textContent=title;$('mappingConfirmText').textContent=message;
    $('confirmMappingAction').textContent=button;confirmAction=action;$('mappingConfirm').showModal();
}
$('cancelMappingConfirm').onclick=()=>$('mappingConfirm').close();
$('mappingConfirm').addEventListener('close',()=>{confirmAction=null});
$('confirmMappingAction').onclick=()=>{const action=confirmAction;$('mappingConfirm').close();action?.()};
$('deleteMapping').onclick=()=>{
    if(selected===null||!entries.has(selected)||busy)return;
    const key=selected;
    confirm('Delete mapping?','Remove the mapping for '+key+'? This takes effect only after saving.','Delete mapping',()=>{
        entries.delete(key);selected=null;render();status('Mapping removed locally. Save configuration to apply it.');
    });
};
async function reload(){
    if(busy)return;busy=true;setButtons();status('Loading configuration…');
    try{loadConfig(await api('/api/settings'));status('')}catch(e){status(e.message,'error')}finally{busy=false;setButtons()}
}
$('reloadMapping').onclick=()=>{if(dirty())confirm('Discard unsaved changes?','Reloading will discard unsaved mapping changes.','Discard and reload',reload);else reload()};
$('closeTool').onclick=()=>{if(dirty())confirm('Unsaved changes','Discard unsaved mapping changes and close this window?','Discard and close',()=>window.close());else window.close()};
$('saveSettings').onclick=async()=>{
    if(!ready||busy||!dirty())return;
    busy=true;setButtons();status('Saving configuration…');
    try{loadConfig(await api('/api/settings/recipes','PUT',{mapping:Object.fromEntries(entries)}));status('Configuration saved.','ok')}
    catch(e){status(e.message,'error')}finally{busy=false;setButtons()}
};
window.addEventListener('storage',async e=>{if(e.key==='profile-catalog-changed'&&ready&&!busy){if(!dirty()&&!$('mappingEditor').open)await reload();else{try{const config=await api('/api/settings');profiles=Object.keys(config.recipes).sort((a,b)=>a.localeCompare(b));const prev=$('mappingFilter').value;$('mappingFilter').replaceChildren(new Option('All profiles',''),...profiles.map(p=>new Option(p,p)));if(profiles.includes(prev))$('mappingFilter').value=prev;if($('mappingEditor').open){const selected=$('mappingProfile').value;$('mappingProfile').replaceChildren(new Option('Select profile',''),...profiles.map(p=>new Option(p,p)));$('mappingProfile').value=profiles.includes(selected)?selected:''}render();status('Profiles updated; review unsaved mappings before saving.')}catch(err){status(err.message,'error')}}}});
await reload();
