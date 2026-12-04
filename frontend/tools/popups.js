import {$, api, applyTheme, node} from '../common.js';
import {createInstructionPopup} from '../instruction-popup.js?v=12';

applyTheme();
window.addEventListener('storage', applyTheme);
$('closeTool').onclick = () => {if(dirty()) confirmAction('Unsaved changes','Discard unsaved changes and exit?',()=>window.close());else window.close()};

let definitions = [], saved = [], ready = false;
const dirty = () => JSON.stringify(definitions) !== JSON.stringify(saved);
const current = () => definitions.find(p => String(p.id) === $('popupList').value);
let applyEdit = null, pendingAction = null;
function confirmAction(title,message,action){$('actionTitle').textContent=title;$('actionText').textContent=message;pendingAction=action;$('popupActionDialog').showModal()}
$('cancelAction').onclick=()=>$('popupActionDialog').close();
$('confirmAction').onclick=()=>{const action=pendingAction;pendingAction=null;$('popupActionDialog').close();action?.()};
let busy = true;
let view = 'all';
let selectedId = '';
const views = [...document.querySelectorAll('[data-definition-view]')];
function updateView() {
    for (const button of views) button.setAttribute('aria-pressed', String(button.dataset.definitionView === view));
    for (const group of $('definitionSections').children) group.hidden = view !== 'all' && group.dataset.group !== view;
    $('definitionSections').scrollTop = 0;
}
for (const button of views) button.onclick = () => { view = button.dataset.definitionView; updateView(); };
$('formatHelp').onclick = () => $('formatDialog').showModal();
$('closeFormat').onclick = () => $('formatDialog').close();

function setStatus(message, state = '') {
    $('importStatus').textContent = message;
    $('importStatus').dataset.state = state;
}

function addTable(group, title, headings, rows) {
    const section = node('section');
    section.className = 'definition-group';
    section.dataset.group = group;
    const heading = node('div'); heading.className='definition-group-head';
    const add = node('button','+ Add'); add.type='button'; add.disabled=busy||!ready;
    add.onclick=()=>openItem(group,-1);heading.append(node('h3',title),add);
    if (!rows.length) {
        const empty = node('p', 'None configured.'); empty.className = 'muted';
        section.append(heading, empty); $('definitionSections').append(section); return;
    }
    const scroll = node('div');
    scroll.className = 'table-wrap';
    const table = node('table');
    table.className = 'engineering-table';
    table.setAttribute('aria-label', title);
    const head = table.createTHead().insertRow();
    for (const heading of headings) {
        const cell = node('th', heading);
        cell.scope = 'col';
        head.append(cell);
    }
    head.append(node('th','Actions'));
    const body = table.createTBody();
    for (const [index,values] of rows.entries()) {
        const row = body.insertRow();
        for (const value of values) row.insertCell().textContent = value === '' || value == null ? '—' : value;
        const cell=row.insertCell();cell.className='definition-row-actions';
        const edit=node('button','Edit'),remove=node('button','Delete');
        for(const b of [edit,remove]){b.type='button';b.disabled=busy||!ready}
        edit.onclick=()=>openItem(group,index);remove.onclick=()=>removeItem(group,index);cell.append(edit,remove);
    }
    scroll.append(table);
    section.append(heading, scroll);
    $('definitionSections').append(section);
}

function contentRows(popup) {
    const content = popup.content ?? [];
    const rows = content.map(item => {
        const properties = [];
        if (item.type === 'text') {
            if (item.blink) properties.push(item.blink_ms ? `Background blink every ${item.blink_ms} ms` : 'Background blink');
            if (item.font_size) properties.push(`${item.font_size} px`);
            properties.push((item.vertical_align || 'top') + ' / ' + (item.text_align || 'left'));
            if (item.color) properties.push('Text ' + item.color);
            if (item.background) properties.push('Background ' + item.background);
            if (item.blink && item.blink_background) properties.push('Blink background ' + item.blink_background);
        } else if (item.type === 'video') {
            properties.push(item.autoplay ? 'Autoplay' : 'Play manually');
            if (item.loop) properties.push('Loop');
            properties.push(item.audio ? 'Sound on' : 'Muted');
        }
        return [item.type, item.type === 'text' ? item.text : item.path, properties.join(' · ')];
    });
    return rows;
}

function showDefinition() {
    const popup = definitions.find(p => String(p.id) === $('popupList').value);
    $('popupPreview').hidden = !popup;
    $('emptyPreview').hidden = Boolean(popup);
    $('definitionSections').replaceChildren();
    if (!popup) {setControls();return;}
    selectedId = String(popup.id);
    $('definitionTitle').textContent = popup.title;
    const trigger = popup.trigger === 'step' ? 'Step' : 'Telegram popup ID';
    const state = popup.enabled === false ? 'Disabled' : 'Enabled';
    $('definitionTrigger').textContent = [`Popup ${popup.id}`, `${trigger} ${popup.value}`,
        popup.popup_type, 'Size: '+(popup.width_px ? popup.width_px+' px' : 'Auto')+' × '+(popup.height_px ? popup.height_px+' px' : 'Auto')].filter(Boolean).join(' · ');
    $('definitionState').textContent = state;
    $('definitionState').dataset.state = popup.enabled === false ? 'disabled' : 'enabled';
    const contents = contentRows(popup);
    $('contentCount').textContent = '(' + contents.length + ')';
    $('parameterCount').textContent = '(' + popup.parameters.length + ')';
    $('buttonCount').textContent = '(' + popup.buttons.length + ')';
    addTable('content', 'Instruction content', ['Type', 'Text or file location', 'Display options'], contents);
    addTable('parameters', 'Live parameters', ['Telegram tag', 'Alias', 'Unit', 'Decimals', 'Min', 'Max'],
        popup.parameters.map(tag => {
            const options = popup.parameter_options?.[tag] ?? {};
            return [tag, options.alias, options.unit, options.precision, options.min, options.max];
        }));
    addTable('buttons', 'Response buttons', ['Button', 'PLC write', 'Destination', 'Type', 'Value'],
        popup.buttons.map(button => {
            const write = button.write_enabled ?? Boolean(button.address);
            return [button.display_label || button.label, write ? 'Yes' : 'No', write ? button.address : '',
                write ? button.type : '', write ? button.value : ''];
        }));
    updateView();setControls();
}

function filterDefinitions() {
    const q = $('popupSearch').value.trim().toLowerCase();
    const matches = definitions.filter(popup => (String(popup.id)+' '+popup.title+' '+popup.trigger+' '+popup.value).toLowerCase().includes(q));
    $('popupList').replaceChildren(...matches.map(popup =>
        new Option(`${popup.id}  ·  ${popup.title}${popup.enabled === false ? ' (disabled)' : ''}`, String(popup.id))));
    $('popupList').selectedIndex = matches.findIndex(p => String(p.id) === selectedId);
    if ($('popupList').selectedIndex < 0 && matches.length) $('popupList').selectedIndex = 0;
    $('popupList').disabled = !matches.length;
    $('popupListEmpty').hidden = !!matches.length;
    $('popupListEmpty').textContent = definitions.length ? 'No matching definitions.' : 'No popup definitions.';
    $('definitionCount').textContent = matches.length === definitions.length ? `${definitions.length} definition${definitions.length === 1 ? '' : 's'}` : `${matches.length} of ${definitions.length} definitions`;
    $('emptyPreview').textContent = definitions.length ? 'Select a matching popup to inspect its configuration.' : 'Import a popup master file to view its definitions.';
    showDefinition();
}
function loadDefinitions(result) {
    definitions = structuredClone(result.popups);saved=structuredClone(definitions);ready=true;
    $('popupSearch').disabled = !definitions.length;
    filterDefinitions();
}
$('popupList').onchange = showDefinition;
$('popupSearch').oninput = filterDefinitions;

function fileError(file) {
    if (!/\.(?:xlsx?|csv)$/i.test(file.name)) return 'Select an .xls, .xlsx or .csv file.';
    if (file.size === 0) return 'The selected file is empty. Choose a file containing popup definitions.';
    if (file.size > 4 * 1024 * 1024) return 'The popup master file exceeds the 4 MB import limit.';
    return '';
}

function setControls() {
    const file = $('masterFile').files[0];
    $('masterFile').disabled = busy;
    $('closeTool').disabled = busy;
    $('importFile').disabled = busy || !file || Boolean(fileError(file));
    $('openImport').disabled=busy||!ready;
    $('addPopup').disabled=busy||!ready;
    $('editPopup').disabled=$('deletePopup').disabled=$('duplicatePopup').disabled=$('previewPopup').disabled=busy||!ready||!current();
    $('savePopups').disabled=busy||!ready||!dirty();
    $('exportPopups').disabled=busy||!ready||dirty()||!saved.length;
    $('dirtyState').textContent=ready?(dirty()?'Unsaved changes':'All changes saved'):'Not loaded';
    $('dirtyState').dataset.dirty=String(dirty());
    for(const b of $('definitionSections').querySelectorAll('button'))b.disabled=busy||!ready;
}

$('masterFile').onchange = () => {
    const file = $('masterFile').files[0];
    const error = file && fileError(file);
    setControls();
    setStatus(error || (file ? 'Ready to import ' + file.name + '.' : ''), error ? 'error' : '');
};

$('popupImport').onsubmit = event => {
    event.preventDefault();
    const file = $('masterFile').files[0];
    if (busy || !file || fileError(file)) return;
    $('importConfirmText').textContent = 'Import '+file.name+' and replace the existing popup master ('+definitions.length+' definitions)?'+(dirty()?' Unsaved edits will be discarded if import succeeds.':'');
    $('importConfirm').showModal();
};
$('cancelImport').onclick = () => $('importConfirm').close();
$('confirmImport').onclick = async () => {
    const file = $('masterFile').files[0];
    $('importConfirm').close();
    if (busy || !file || fileError(file)) return;
    busy = true;
    setControls();
    setStatus('Validating and importing ' + file.name + '…');
    try {
        const query = new URLSearchParams({filename: file.name});
        const response = await fetch('/api/popup-config/import?' + query, {method: 'POST', body: file});
        const result = await response.json().catch(() => null);
        if (!response.ok) throw Error(result?.detail || `Import failed (HTTP ${response.status}).`);
        $('popupSearch').value = '';
        loadDefinitions(result);
        $('masterFile').value = '';
        $('importDialog').close();
        setStatus(`Imported ${file.name}. ${$('definitionCount').textContent} saved.`, 'ok');
    } catch (error) {
        setStatus(error.message, 'error');
        $('importStatus').focus();
    } finally {
        busy = false;
        setControls();
    }
};

// Changes remain in a local draft until Save validates the entire catalog.
$('openImport').onclick=()=>$('importDialog').showModal();
$('closeImport').onclick=$('cancelImportFile').onclick=()=>{if(!busy)$('importDialog').close()};
$('importDialog').addEventListener('cancel',e=>{if(busy)e.preventDefault()});
$('exportPopups').onclick=async()=>{
    if(busy||dirty()||!saved.length)return;
    busy=true;setControls();
    try{
        const response=await fetch('/api/popup-config/export');
        if(!response.ok){const result=await response.json().catch(()=>null);throw Error(result?.detail||'Export failed')}
        const url=URL.createObjectURL(await response.blob()),link=node('a');
        link.href=url;link.download='Popup_Master.csv';document.body.append(link);link.click();link.remove();
        setTimeout(()=>URL.revokeObjectURL(url),60000);
        setStatus('Saved popup master ready for export.');
    }catch(e){setStatus(e.message,'error')}finally{busy=false;setControls()}
};
function field(key,label,value,opts={}){
    const wrap=node('label');wrap.className='popup-field';
    const el=opts.choices?node('select'):opts.multiline?node('textarea'):node('input');
    el.name=key;el.id='edit-'+key;
    if(opts.choices)el.append(...opts.choices.map(v=>new Option(v[1],v[0])));
    else if(!opts.multiline)el.type=opts.type||'text';
    if(opts.required)el.required=true;
    for(const k of ['min','max','step'])if(opts[k]!==undefined)el[k]=opts[k];
    if(opts.multiline)el.rows=3;
    if(el.type==='checkbox'){el.checked=!!value;wrap.classList.add('popup-check');wrap.append(el,node('span',label))}
    else{el.value=value??'';wrap.append(node('span',label),el)}
    if(opts.wide)wrap.classList.add('popup-field-wide');
    $('editorFields').append(wrap);return el;
}
const optionList=values=>values.map(v=>[v,v]);
function openEditor(title,build,apply){
    if(busy||!ready)return;
    $('editorTitle').textContent=title;$('editorFields').replaceChildren();$('editorError').textContent='';
    build();applyEdit=apply;$('definitionEditor').showModal();
}
$('cancelDefinition').onclick=$('cancelEdit').onclick=()=>$('definitionEditor').close();
$('definitionForm').onsubmit=e=>{
    e.preventDefault();
    const values={};
    for(const el of $('editorFields').querySelectorAll('input,select,textarea')){
        if(el.disabled)continue;
        values[el.name]=el.type==='checkbox'?el.checked:el.value;
    }
    try{applyEdit(values);$('definitionEditor').close();setStatus('Unsaved changes. Select Save to apply.');filterDefinitions()}
    catch(err){$('editorError').textContent=err.message}
};
function freeNumber(used,preferred,min=1){
    for(let n=Math.max(min,preferred);n<=65535;n++)if(!used.has(n))return n;
    for(let n=min;n<preferred&&n<=65535;n++)if(!used.has(n))return n;
    return null;
}
function openPopup(edit,duplicate=false){
    const original=edit?current():null, source=duplicate?current():null;
    if(duplicate&&!source)return;
    const ids=new Set(definitions.map(p=>Number(p.id)));
    const id=freeNumber(ids,Math.max(0,...ids)+1);
    if(!edit&&id===null){setStatus('No unused popup ID available.','error');return}
    const copy=source?structuredClone(source):null;
    if(copy){
        const used=new Set(definitions.filter(p=>p.trigger===copy.trigger).map(p=>Number(p.value)));
        const value=freeNumber(used,copy.trigger==='popup_id'?id:Number(copy.value)+1,copy.trigger==='step'?0:1);
        if(value===null){setStatus('No unused trigger value available.','error');return}
        Object.assign(copy,{id,value,title:(copy.title.slice(0,249)+' (copy)'),enabled:false});
    }
    const p=original||copy||{id,trigger:'popup_id',value:id,title:'',enabled:true,popup_type:'information',content:[],parameters:[],parameter_options:{},buttons:[]};
    openEditor(duplicate?'Duplicate popup':edit?'Edit popup':'Add popup',()=>{
        field('id','Popup ID',p.id,{type:'number',min:1,max:65535,required:true});
        field('title','Title',p.title,{required:true});
        field('trigger','Trigger source',p.trigger,{choices:[['popup_id','Telegram popup ID'],['step','Running step']]});
        field('value','Trigger value',p.value,{type:'number',min:0,max:65535,required:true});
        field('popup_type','Popup type',p.popup_type,{choices:optionList(['information','image instruction','confirmation','inspection','custom'])});
        field('width_px','Popup width (px, blank = Auto)',p.width_px,{type:'number',min:320,max:3840,step:1});
        field('height_px','Popup height (px, blank = Auto)',p.height_px,{type:'number',min:300,max:2160,step:1});
        field('enabled','Enable popup',p.enabled,{type:'checkbox'});
    },v=>{
        const next={...p,...v,id:Number(v.id),value:Number(v.value),title:v.title.trim(),
            width_px:v.width_px===''?null:Number(v.width_px),height_px:v.height_px===''?null:Number(v.height_px)};
        if(!next.title)throw Error('Enter a title.');
        if(next.trigger==='popup_id'&&next.value<1)throw Error('Popup trigger ID must be at least 1.');
        if(definitions.some(d=>d!==original&&(d.id===next.id||(d.trigger===next.trigger&&d.value===next.value))))throw Error('Popup ID or trigger is already assigned.');
        if(original)definitions[definitions.indexOf(original)]=next;else definitions.push(next);
        selectedId=String(next.id);$('popupSearch').value='';
    });
}
$('addPopup').onclick=()=>openPopup(false);$('editPopup').onclick=()=>openPopup(true);$('duplicatePopup').onclick=()=>openPopup(false,true);
$('deletePopup').onclick=()=>{const p=current();if(p)confirmAction('Delete popup?','Remove '+p.id+' — '+p.title+'? Save to apply.',()=>{definitions=definitions.filter(d=>d!==p);filterDefinitions();setStatus('Popup removed locally. Save to apply.')})};
function openItem(group,index){
    const p=current();if(!p)return;
    const edit=index>=0;
    if(group==='content'){
        const item=edit?p.content[index]:{type:'text',text:'',path:'',blink:false,blink_ms:500,font_size:18,text_align:'left',vertical_align:'top',color:'',background:'',blink_background:'',autoplay:false,loop:false,audio:false};
        openEditor(edit?'Edit instruction content':'Add instruction content',()=>{
            const kind=field('type','Content type',item.type,{choices:optionList(['text','image','video'])});
            field('text','Instruction text',item.text,{multiline:true,wide:true});
            const path=field('path','Local media file path',item.path,{wide:true});
            const row=node('span');row.className='media-path-row';path.before(row);row.append(path);
            const browse=node('button','Browse…');browse.id='browseMedia';browse.type='button';row.append(browse);
            const hint=node('small','Select an existing local media file.');row.after(hint);
            let pending=false;
            const selected=event=>{
                if(!pending||!path.isConnected)return;
                pending=false;browse.disabled=false;
                if(event.detail?.error){hint.textContent=event.detail.error;return}
                if(event.detail?.path){path.value=event.detail.path;hint.textContent='File selected.'}
                else hint.textContent='Selection cancelled.';
            };
            window.addEventListener('dashboard-media-selected',selected);
            $('definitionEditor').addEventListener('close',()=>window.removeEventListener('dashboard-media-selected',selected),{once:true});
            browse.onclick=()=>{
                if(pending)return;
                if(!navigator.userAgent.includes('QtWebEngine')){hint.textContent='Browse requires the Windows Dashboard host. Enter the local file path manually in a browser.';return}
                pending=true;hint.textContent='Select a '+kind.value+' file.';
                // Qt intercepts this local navigation before any HTTP request or page change.
                window.location.assign('/desktop/popup-browse?'+new URLSearchParams({kind:kind.value,path:path.value}));
            };
            field('blink','Blink background',item.blink,{type:'checkbox'});
            field('blink_ms','Blink ON / OFF interval (ms, minimum 500)',Math.max(500,Number(item.blink_ms)||500),{type:'number',min:500,max:60000});
            field('font_size','Font size (px)',item.font_size,{type:'number',min:8,max:192});
            field('text_align','Horizontal alignment',item.text_align||'left',{choices:[['left','Left'],['center','Centre'],['right','Right']]});
            field('vertical_align','Vertical alignment',item.vertical_align||'top',{choices:[['top','Top'],['center','Middle'],['bottom','Bottom']]});
            field('color','Text colour (name or hex)',item.color);
            field('background','Normal background colour (name or hex)',item.background);
            field('blink_background','Blink background colour (blank = automatic)',item.blink_background);
            for(const [key,label] of [['autoplay','Autoplay video'],['loop','Loop video'],['audio','Enable audio']])field(key,label,item[key],{type:'checkbox'});
            function change(){for(const k of ['text','path','blink','blink_ms','font_size','text_align','vertical_align','color','background','blink_background','autoplay','loop','audio']){
                const e=$('edit-'+k),visible=k==='path'?kind.value!=='text':['autoplay','loop','audio'].includes(k)?kind.value==='video':kind.value==='text';
                e.closest('label').hidden=!visible;e.disabled=!visible;
            }}
            kind.onchange=change;change();
        },v=>{
            if(!(v.type==='text'?v.text:v.path)?.trim())throw Error('Enter instruction text or a media file path.');
            const next={...item,...v,blink_ms:Number(v.blink_ms||item.blink_ms||500),font_size:Number(v.font_size||item.font_size||18)};
            if(edit)p.content[index]=next;else p.content.push(next);
        });
    }else if(group==='parameters'){
        const tag=edit?p.parameters[index]:'',o=p.parameter_options?.[tag]||{};
        openEditor(edit?'Edit live parameter':'Add live parameter',()=>{
            field('tag','Telegram tag',tag,{required:true,wide:true});field('alias','Display name',o.alias);field('unit','Unit',o.unit);
            field('precision','Decimals',o.precision,{type:'number',min:0,max:12});field('min','Minimum',o.min,{type:'number',step:'any'});field('max','Maximum',o.max,{type:'number',step:'any'});
        },v=>{
            const key=v.tag.trim();if(!key||p.parameters.some((t,i)=>t===key&&i!==index))throw Error('Enter a unique Telegram tag.');
            if(v.min!==''&&v.max!==''&&Number(v.min)>Number(v.max))throw Error('Minimum must not exceed maximum.');
            p.parameter_options ||= {};if(edit){delete p.parameter_options[tag];p.parameters[index]=key}else p.parameters.push(key);
            delete v.tag;p.parameter_options[key]=v;
        });
    }else{
        const item=edit?p.buttons[index]:{label:'',write_enabled:false,address:'',type:'boolean',value:true};
        openEditor(edit?'Edit response button':'Add response button',()=>{
            field('label','Button name',item.label,{required:true});field('display_label','Display label',item.display_label||'');
            const write=field('write_enabled','Enable configured PLC write',item.write_enabled,{type:'checkbox',wide:true});
            field('address','Approved PLC address',item.address);field('destination_tag','Approved destination tag (optional)',item.destination_tag||'');
            field('type','Write data type',item.type||'boolean',{choices:optionList(['boolean','integer','int16','uint16','int32','uint32','int64','uint64','real','real32','string'])});
            field('value','Write value',item.value??'');
            function change(){for(const k of ['address','destination_tag','type','value']){$('edit-'+k).disabled=!write.checked;$('edit-'+k).closest('label').hidden=!write.checked}}
            write.onchange=change;change();
        },v=>{
            if(!v.label.trim()||p.buttons.some((b,i)=>i!==index&&b.label.toLowerCase()===v.label.trim().toLowerCase()))throw Error('Enter a unique button name.');
            if(v.write_enabled&&(!(v.address||v.destination_tag)||v.value===''))throw Error('A permitted destination and write value are required.');
            const next={...v,label:v.label.trim()};if(edit)p.buttons[index]=next;else p.buttons.push(next);
        });
    }
}
function removeItem(group,index){
    const p=current();if(!p)return;
    confirmAction('Delete item?','Remove this '+group+' entry? Save to apply.',()=>{
        if(group==='parameters'){const tag=p.parameters.splice(index,1)[0];delete p.parameter_options[tag]}else p[group].splice(index,1);
        showDefinition();setStatus('Item removed locally. Save to apply.');
    });
}
$('savePopups').onclick=async()=>{
    if(busy||!dirty())return;busy=true;setControls();setStatus('Validating configuration…');
    try{
        // Check the running Python service, not just the static frontend revision.
        const capability = await fetch('/api/popup-config/capabilities',{cache:'no-store'});
        if(capability.status===404||capability.status===405)throw Error('The running Python backend is an older version. Keep this window open to review your edits. Restart Dashboard from the updated project folder before saving again.');
        if(!capability.ok)throw Error('Cannot verify the save service (HTTP '+capability.status+').');
        const info=await capability.json();
        if(info.revision!==2||info.save_method!=='POST'||info.save_path!=='/api/popup-config/save')throw Error('Dashboard frontend and backend versions do not match. Restart the updated Python application.');
        const response=await fetch(info.save_path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({popups:definitions,previous:saved})});
        const result=await response.json().catch(()=>null);
        if(!response.ok)throw Error(response.status===405?'Save endpoint rejected POST (HTTP 405). Verify that the updated desktop/app.py is running.':(result?.detail||'Save failed')+' (HTTP '+response.status+')');
        if(!Array.isArray(result?.popups))throw Error('Unexpected save response; configuration not confirmed.');
        loadDefinitions(result);setStatus('Configuration saved.','ok')
    }
    catch(e){
        const message=e.message||'Configuration could not be saved.';
        setStatus('Save failed: '+message,'error');
        $('saveErrorMessage').textContent=message;
        $('saveErrorDialog').showModal();
    }finally{busy=false;setControls()}
};
$('closeSaveError').onclick=()=>$('saveErrorDialog').close();
const preview=createInstructionPopup([],true,{preview:true});
$('closePreview').onclick=()=>preview.close();
$('previewPopup').onclick=()=>{
    const p=current();if(!p||busy)return;
    const draft=structuredClone(p);
    for(const item of draft.content||[]){
        if(item.type==='image'||item.type==='video'){
            item.url='/api/popup-config/preview-media?'+new URLSearchParams({kind:item.type,path:item.path});
            item.filename=String(item.path||'').split(/[/\\\\]/).pop();
        }
    }
    try{preview.showPreview(draft)}catch(e){preview.close();setStatus('Preview failed: '+e.message,'error')}
};
try {
    loadDefinitions(await api('/api/popup-config'));
    setStatus('');
} catch (error) {
    $('emptyPreview').textContent = 'Current definitions could not be loaded.';
    setStatus(error.message, 'error');
} finally {
    busy = false;
    setControls();
}
