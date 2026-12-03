import {$,api,node,warn,download,applyTheme} from '../common.js';
applyTheme();window.addEventListener('storage',applyTheme);
const groups=[['Calibration','Calibration'],['SystemSetup','System setup'],['TripLimits','Trip limits'],['Recipe','Profile / recipe'],['PCWrite','PLC write'],['Telegram','Telegram'],['Report','Report'],['Fault','Fault array']];
const simTypes=['real','integer','boolean','string'], slmpTypes=['real32','int16','uint16','int32','uint32','boolean','string'];
let state=null,mode='simulator',group='Calibration',dirty=false,busy=false;
const rows=()=>mode==='simulator'?state.simulator:state.slmp.rows;
const block=()=>mode==='slmp'&&['Telegram','Fault'].includes(group)?state.slmp.blocks[group.toLowerCase()]:null;
function changed(){dirty=true;$('saveTags').disabled=busy;$('tagSummary').textContent=rows().length+' tags • Unsaved changes'}
function field(row,key,kind='text'){
  const el=node(kind==='select'?'select':'input');
  el.setAttribute('aria-label',key==='count'?'Array count':key==='type'?'Data type':key);
  if(kind==='select'){for(const t of (mode==='simulator'?simTypes:slmpTypes))el.append(new Option(t,t));}
  else {el.type=kind;if(kind==='number'){el.min=1;el.max=10000;}}
  el.value=row[key]??'';el.oninput=()=>{row[key]=kind==='number'?Number(el.value):el.value;changed()};return el;
}
function render(){
  $('tagGroups').replaceChildren();
  for(const [id,label] of groups.filter(([id])=>mode==='slmp'||id!=='TripLimits')){
    const b=node('button',label);b.dataset.group=id;b.setAttribute('aria-current',id===group?'true':'false');
    b.onclick=()=>{group=id;render()};$('tagGroups').append(b);
  }
  $('groupTitle').textContent=groups.find(([id])=>id===group)[1];
  $('mappingNote').textContent=mode==='simulator'?'Virtual simulator address namespace: SIM.*. Count = 1 for a scalar; greater than 1 for an array.':'Offline SLMP engineering draft only. Saving does not activate PLC communication. Telegram and faults use contiguous block reads; addresses are decoded locally.';
  const b=block();$('blockConfig').hidden=!b;
  if(b){for(const [id,key] of [['blockStart','start'],['blockCount','count'],['wordOrder','word_order']]){const el=$(id);el.value=b[key];el.oninput=()=>{b[key]=key==='count'?Number(el.value):el.value;changed()}}}
  const list=rows().filter(r=>r.sheet===group);
  $('tagRows').replaceChildren();
  list.forEach((r,i)=>{const tr=node('tr');tr.append(node('td',i+1));
    for(const [key,type] of [['name','text'],['address','text'],['type','select'],['count','number'],['source','text']]){const td=node('td');td.append(field(r,key,type));tr.append(td)}
    const td=node('td'),del=node('button','Remove');del.setAttribute('aria-label','Remove row '+(i+1));del.onclick=()=>{rows().splice(rows().indexOf(r),1);changed();render()};td.append(del);tr.append(td);$('tagRows').append(tr);
  });
  $('tagEmpty').hidden=list.length>0;$('tagSummary').textContent=rows().length+' tags'+(dirty?' • Unsaved changes':' • Saved');
  $('workbookActions').hidden=mode!=='simulator';$('saveTags').disabled=busy||!dirty;$('addTag').disabled=busy;
}
async function load(){state=await api('/api/tags/editor');dirty=false;render()}
function allowDiscard(){return !dirty||window.confirm('Discard unsaved tag changes?')}
$('closeTool').onclick=()=>{if(allowDiscard()){dirty=false;window.close()}};
window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue=''}});
$('mappingMode').onchange=async()=>{if(!state||busy||!allowDiscard()){$('mappingMode').value=mode;return}const next=$('mappingMode').value;try{state=await api('/api/tags/editor');mode=next;dirty=false;group='Calibration';render()}catch(e){$('mappingMode').value=mode;warn(e)}};
$('addTag').onclick=()=>{rows().push({sheet:group,name:'',address:mode==='simulator'?'SIM.':'D',type:mode==='simulator'?'real':'real32',count:1,source:''});changed();render();$('tagRows').lastElementChild.querySelector('input').focus()};
$('saveTags').onclick=async()=>{busy=true;$('saveTags').disabled=true;$('addTag').disabled=true;$('mappingMode').disabled=true;try{await api('/api/tags/editor','PUT',{mode,value:mode==='simulator'?state.simulator:state.slmp});await load();$('error').textContent='Configuration saved'}catch(e){warn(e)}finally{busy=false;$('mappingMode').disabled=false;render()}};
$('exportTags').onclick=()=>download('/api/tags/workbook');
$('importTags').onclick=async()=>{try{if(busy||!allowDiscard())return;const f=$('tagFile').files[0];if(!f)throw Error('Select workbook');const r=await fetch('/api/tags/workbook',{method:'PUT',body:f});if(!r.ok)throw Error((await r.json()).detail);await load();$('error').textContent='Workbook imported'}catch(e){warn(e)}};
try{await load()}catch(e){warn(e)}
