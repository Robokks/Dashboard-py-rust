import {$,api,node,warn,download,applyTheme} from '../common.js';
applyTheme();window.addEventListener('storage',applyTheme);
const groups=[['Calibration','Calibration'],['SystemSetup','System setup'],['TripLimits','Trip limits'],['Recipe','Profile / recipe'],['PCWrite','PLC write'],['Telegram','Telegram'],['DI','Digital inputs (DI)'],['DO','Digital outputs (DO)'],['Report','Report'],['Fault','Fault array']];
const simTypes=['real','integer','boolean','string'], slmpTypes=['real32','int16','uint16','int32','uint32','int64','uint64','boolean','string'];
let state=null,mode='simulator',group='Calibration',dirty=false,busy=false;
const rows=()=>mode==='simulator'?state.simulator:state.slmp.rows;
const digital=()=>mode==='slmp'&&['DI','DO'].includes(group);
const block=()=>mode==='slmp'&&['Telegram','Fault'].includes(group)?state.slmp.blocks[group.toLowerCase()]:null;
function changed(){dirty=true;$('applySimulator').disabled=true;$('saveTags').disabled=busy;$('tagSummary').textContent=rows().length+' tags • Unsaved changes'}
function field(row,key,kind='text'){
  const el=node(kind==='select'?'select':'input');
  el.setAttribute('aria-label',key==='count'?'Array count':key==='type'?'Data type':key==='index'?'Local word index':key);
  if(kind==='select'){for(const t of (mode==='simulator'?simTypes:digital()?['boolean']:block()?slmpTypes.filter(t=>!['boolean','string'].includes(t)):slmpTypes))el.append(new Option(t,t));}
  else {el.type=kind;if(kind==='number'){el.min=key==='index'?0:1;el.max=10000;}}
  el.value=row[key]??'';el.oninput=()=>{row[key]=kind==='number'?(el.value===''?null:Number(el.value)):el.value;changed()};return el;
}
function render(){
  $('applySimulator').hidden=mode!=='slmp';$('applySimulator').disabled=busy||dirty;
  $('tagGroups').replaceChildren();
  for(const [id,label] of groups.filter(([id])=>mode==='slmp'||!['TripLimits','DI','DO'].includes(id))){
    const b=node('button',label);b.dataset.group=id;b.setAttribute('aria-current',id===group?'true':'false');
    b.onclick=()=>{group=id;render()};$('tagGroups').append(b);
  }
  $('groupTitle').textContent=groups.find(([id])=>id===group)[1];
  $('mappingNote').textContent=mode==='simulator'?'Virtual simulator address namespace: SIM.*. Count = 1 for a scalar; greater than 1 for an array.':'SLMP engineering map. Save the draft, then Apply to simulator while idle. No physical PLC connection. All demo addresses are synthetic.';
  if(digital()) $('mappingNote').textContent='Read-only digital feedback. Enter exact dashboard channel name and M bit, D flag, or D word.bit (decimal 0–15). Count 1. Save and Apply to simulator. No output writes.';
  const b=block();$('blockConfig').hidden=!b;
  $('tagAddressHeading').textContent=b?'Local word index':'PLC address';
  $('localMappingNote').hidden=!b;
  if(b){
    const arr=$('arrayAddress'),order=$('wordOrder');
    const showLength=()=>{const match=/^D[0-9]{1,7}\[([1-9][0-9]{0,2})\]$/.exec(arr.value);$('arrayLength').value=match&&Number(match[1])<=960?match[1]:'Invalid array'};
    arr.value=b.array_address;order.value=b.word_order;showLength();
    arr.oninput=()=>{b.array_address=arr.value;showLength();changed()};
    order.oninput=()=>{b.word_order=order.value;changed()};
  }
  const list=rows().filter(r=>r.sheet===group);
  $('tagRows').replaceChildren();
  list.forEach((r,i)=>{const tr=node('tr');tr.append(node('td',i+1));
    for(const [key,type] of [['name','text'],[b?'index':'address',b?'number':'text'],['type','select'],['count','number'],['source','text']]){const td=node('td');td.append(field(r,key,type));tr.append(td)}
    const td=node('td'),del=node('button','Remove');del.setAttribute('aria-label','Remove row '+(i+1));del.onclick=()=>{rows().splice(rows().indexOf(r),1);changed();render()};td.append(del);tr.append(td);$('tagRows').append(tr);
  });
  $('tagEmpty').hidden=list.length>0;$('tagSummary').textContent=rows().length+' tags'+(dirty?' • Unsaved changes':' • Saved');
  $('workbookActions').hidden=mode!=='simulator';$('saveTags').disabled=busy||!dirty;$('addTag').disabled=busy;
}
async function load(){state=await api('/api/tags/editor');dirty=false;render()}
async function allowDiscard(){
  if(!dirty)return true;
  const dialog=$('discardDialog');
  if(dialog.open)return false;
  return new Promise(resolve=>{dialog.returnValue='cancel';dialog.addEventListener('close',()=>resolve(dialog.returnValue==='discard'),{once:true});dialog.showModal();});
}
$('closeTool').onclick=async()=>{if(!busy&&await allowDiscard()){dirty=false;window.close()}};
window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue=''}});
$('mappingMode').onchange=async()=>{if(!state||busy||!(await allowDiscard())){$('mappingMode').value=mode;return}const next=$('mappingMode').value;try{state=await api('/api/tags/editor');mode=next;dirty=false;group='Calibration';render()}catch(e){$('mappingMode').value=mode;warn(e)}};
$('addTag').onclick=()=>{rows().push({sheet:group,name:'',...(block()?{index:0}:{address:mode==='simulator'?'SIM.':'D'}),type:mode==='simulator'?'real':digital()?'boolean':'real32',count:1,source:''});changed();render();$('tagRows').lastElementChild.querySelector('input').focus()};
$('saveTags').onclick=async()=>{busy=true;$('saveTags').disabled=true;$('addTag').disabled=true;$('mappingMode').disabled=true;try{await api('/api/tags/editor','PUT',{mode,value:mode==='simulator'?state.simulator:state.slmp});await load();$('error').textContent='Configuration saved'}catch(e){warn(e)}finally{busy=false;$('mappingMode').disabled=false;render()}};
$('applySimulator').onclick=async()=>{if(dirty||busy)return;busy=true;render();try{await api('/api/tags/apply-simulator','POST',{});await load();$('error').textContent='Array mapping applied to simulator'}catch(e){warn(e)}finally{busy=false;render()}};
$('exportTags').onclick=()=>download('/api/tags/workbook');
$('importTags').onclick=async()=>{try{if(busy||!(await allowDiscard()))return;const f=$('tagFile').files[0];if(!f)throw Error('Select workbook');const r=await fetch('/api/tags/workbook',{method:'PUT',body:f});if(!r.ok)throw Error((await r.json()).detail);await load();$('error').textContent='Workbook imported'}catch(e){warn(e)}};
try{await load()}catch(e){warn(e)}
