import {$,api,node,warn,download,applyTheme} from '../common.js';
applyTheme();window.addEventListener('storage',applyTheme);
const groups=[['Calibration','Calibration'],['SystemSetup','System setup'],['TripLimits','Trip limits'],['Recipe','Profile / recipe'],['PCWrite','PLC write'],['Telegram','Telegram'],['DI','Digital inputs (DI)'],['DO','Digital outputs (DO)'],['AI','Analog inputs (AI)'],['AO','Analog outputs (AO)'],['Report','Report'],['Fault','Fault array']];
const simTypes=['real','integer','boolean','string'], slmpTypes=['real32','int16','uint16','int32','uint32','int64','uint64','boolean','string'];
let state=null,mode='simulator',group='Calibration',dirty=false,busy=false;
const currentMap=()=>mode==='hardware'?state.hardware:state.slmp;
const rows=()=>mode==='simulator'?state.simulator:currentMap().rows;
const digital=()=>mode!=='simulator'&&['DI','DO'].includes(group);
const analog=()=>mode!=='simulator'&&['AI','AO'].includes(group);
const block=()=>mode!=='simulator'&&['Telegram','Fault','DI','DO','AI','AO'].includes(group)?currentMap().blocks[group.toLowerCase()]:null;
const legacyDigital=()=>digital()&&!block()&&rows().some(r=>r.sheet===group&&'address' in r);
const arrayMode=()=>Boolean(block())||(mode==='hardware'&&['Telegram','Fault'].includes(group))||(digital()&&!legacyDigital())||(analog()&&!rows().some(r=>r.sheet===group&&'address' in r));
const pointNumber=(dev,value)=>parseInt(value,['X','Y'].includes(dev)?16:10);
const pointText=(dev,value)=>value.toString(['X','Y'].includes(dev)?16:10).toUpperCase();
const validPoint=(dev,value)=>((dev==='D'||dev==='M')?/^[0-9]{1,7}$/:/^[0-9A-F]{1,6}$/).test(value);
function digitalArrayInfo(value){
  const m=/^([DMXY])([0-9A-F]{1,7})\[([1-9][0-9]{0,2})\]$/.exec(value);
  if(!m||!validPoint(m[1],m[2])||Number(m[3])>960||pointNumber(m[1],m[2])+Number(m[3])>0x1000000||(m[1]==='X'&&group!=='DI')||(m[1]==='Y'&&group!=='DO'))return null;
  return {device:m[1],start:pointNumber(m[1],m[2]),count:Number(m[3]),capacity:Number(m[3])*(m[1]==='D'?16:1)};
}
function changed(){dirty=true;$('applySimulator').disabled=true;$('saveTags').disabled=busy;$('tagSummary').textContent=rows().length+' tags • Unsaved changes'}
function field(row,key,kind='text'){
  const el=node(kind==='select'?'select':'input');
  el.setAttribute('aria-label',key==='count'?'Array count':key==='type'?'Data type':key==='index'?(digital()?'Local bit index':'Local word index'):key);
  if(kind==='select'){for(const t of (mode==='simulator'?simTypes:digital()?['boolean']:(block()||analog()||group==='Report')?slmpTypes.filter(t=>!['boolean','string'].includes(t)):slmpTypes))el.append(new Option(t,t));}
  else {el.type=kind;if(kind==='number'){el.min=key==='index'?0:1;el.max=key==='index'&&digital()?15359:10000;}}
  el.disabled=busy;el.value=row[key]??'';el.oninput=()=>{row[key]=kind==='number'?(el.value===''?null:Number(el.value)):el.value;changed()};return el;
}
function render(){
  $('demoTags').hidden=mode!=='slmp';$('demoTags').disabled=busy;
  $('demoIO').hidden=mode!=='slmp'||state.real;$('applySimulator').hidden=mode!=='slmp'||state.real;$('applySimulator').disabled=busy||dirty;
  $('tagGroups').replaceChildren();
  for(const [id,label] of groups.filter(([id])=>mode!=='simulator'||!['TripLimits','DI','DO','AI','AO'].includes(id))){
    const b=node('button',label);b.dataset.group=id;b.setAttribute('aria-current',id===group?'true':'false');
    b.disabled=busy;b.onclick=()=>{if(busy)return;group=id;$('groupFile').value='';render()};$('tagGroups').append(b);
  }
  $('groupTitle').textContent=groups.find(([id])=>id===group)[1];
  $('mappingNote').textContent=mode==='simulator'?'Virtual simulator address namespace: SIM.*. Count = 1 for a scalar; greater than 1 for an array.':mode==='hardware'?'Actual PLC map. Save applies the validated mapping immediately when the sequence and logging are idle. No application restart.':'Virtual SLMP draft. Demo addresses are synthetic and never used automatically for real PLC.';
  if(mode==='hardware'&&group==='Telegram')$('mappingNote').textContent='PLC resets command after matching PC ACK: use source pc_command_no_id and map PCWrite pc_ack (no incoming heartbeat, request ID or ACK feedback required). For a PLC with no ACK use pc_command_no_ack and remove PCWrite pc_ack. Legacy request-ID mode: pc_command.';
  if(mode!=='simulator'&&group==='PCWrite')$('mappingNote').textContent='PC heartbeat: source pc_heartbeat, count 1, D INT16/UINT16/INT32/UINT32/REAL32. REAL32 uses two consecutive words. Counts 0–1000 on healthy authorized acquisition cycles. Match the verified PLC data type. Serial: source serial = normal; serial_swapped = adjacent-byte swap (1234 → 2143). Use D STRING, count = byte capacity. Map either or both at different addresses. Adapters: source adapter_selection, M Boolean, Count = number of Excel adapter rows (row 2 is bit 0). Enter the verified starting M address.';
  if(group==='Report'&&mode!=='simulator')$('mappingNote').textContent='Read-only report mapping. Set result tags to the actual PLC integer type (INT16/UINT16 or INT32/UINT32); select the actual measurement type for position/load. Addresses, types and counts are read from this configuration. INT16 uses one word; INT32/REAL32 use two. Source identifies the report field.';
  if(analog()) $('mappingNote').textContent='Read-only numeric feedback. Map AI/AO to a D-word array or existing D address; Source can identify the Telegram tag for units. No output writes.';
  if(digital()) $('mappingNote').textContent=legacyDigital()?'Legacy individual addresses. Use Convert to array to consolidate compatible addresses. No output writes.':'Read the complete DI/DO array once per cycle; map each named signal to a zero-based bit index. Save and Apply to simulator.';
  const b=block(), useArray=arrayMode();$('blockConfig').hidden=!useArray;
  $('convertDigital').hidden=!legacyDigital();
  $('tagAddressHeading').textContent=useArray?(digital()?'Local bit index':'Local word index'):'PLC address';
  $('localMappingNote').hidden=!useArray;
  $('localMappingNote').textContent=digital()?'X0[32] / Y0[32] = 32 physical bits, X/Y hexadecimal (index 16 = X10/Y10). M100[64] = 64 bits. D1700[4] = 64 packed bits. X/Y read-only.':'Local array index mapping — no individual PLC reads. Index 0 is the first word; REAL32 uses two consecutive words.';
  if(useArray){
    const arr=$('arrayAddress'),order=$('wordOrder');
    order.closest('label').hidden=digital();
    $('arrayLengthLabel').textContent=digital()?'Array capacity (Boolean values)':'Array length (16-bit words)';
    arr.placeholder=digital()?(group==='DI'?'X0[32] or M100[64]':'Y0[32] or M100[64]'):'D1600[200]';
    const showLength=()=>{const info=digital()?digitalArrayInfo(arr.value):null;const match=/^D[0-9]{1,7}\[([1-9][0-9]{0,2})\]$/.exec(arr.value);$('arrayLength').value=digital()?(info?.capacity??'Invalid array'):(match&&Number(match[1])<=960?match[1]:'Invalid array')};
    arr.value=b?.array_address??'';order.value=b?.word_order??'low_first';arr.disabled=busy;order.disabled=busy;showLength();
    arr.oninput=()=>{if(digital()){if(!arr.value&&!rows().some(r=>r.sheet===group))delete currentMap().blocks[group.toLowerCase()];else currentMap().blocks[group.toLowerCase()]={array_address:arr.value}}else if(analog()){if(!arr.value&&!rows().some(r=>r.sheet===group))delete currentMap().blocks[group.toLowerCase()];else currentMap().blocks[group.toLowerCase()]={array_address:arr.value,word_order:order.value}}else if(!arr.value&&!rows().some(r=>r.sheet===group)&&mode==='hardware')delete currentMap().blocks[group.toLowerCase()];else currentMap().blocks[group.toLowerCase()]={array_address:arr.value,word_order:order.value};showLength();changed()};
    order.oninput=()=>{if(!digital()&&block()){block().word_order=order.value;changed()}};
  }
  const list=rows().filter(r=>r.sheet===group);
  $('tagRows').replaceChildren();
  list.forEach((r,i)=>{const tr=node('tr');tr.append(node('td',i+1));
    for(const [key,type] of [['name','text'],[useArray?'index':'address',useArray?'number':'text'],['type','select'],['count','number'],['source','text']]){const td=node('td');td.append(field(r,key,type));tr.append(td)}
    const td=node('td'),del=node('button','Remove');del.setAttribute('aria-label','Remove row '+(i+1));del.disabled=busy;del.onclick=()=>{rows().splice(rows().indexOf(r),1);changed();render()};td.append(del);tr.append(td);$('tagRows').append(tr);
  });
  $('tagEmpty').hidden=list.length>0;$('tagSummary').textContent=rows().length+' tags'+(dirty?' • Unsaved changes':mode==='slmp'&&state.slmp_saved===false?' • Demo preview — not saved':' • Saved');
  $('workbookActions').hidden=false;$('saveTags').disabled=busy||!dirty;$('addTag').disabled=busy;
  for(const id of ['exportGroup','groupFile','groupImportMode','importGroup','exportTags','tagFile','importTags'])$(id).disabled=busy;
  $('groupImportNote').textContent='Import/Export: '+$('groupTitle').textContent+' only. Review imported rows, then Save configuration.';
}
async function load(){const initial=state===null;state=await api('/api/tags/editor');if(initial){mode=state.real?'hardware':state.active_mode==='virtual_slmp'?'slmp':'simulator';$('mappingMode').value=mode}dirty=false;render()}
async function allowDiscard(){
  if(!dirty)return true;
  const dialog=$('discardDialog');
  if(dialog.open)return false;
  return new Promise(resolve=>{dialog.returnValue='cancel';dialog.addEventListener('close',()=>resolve(dialog.returnValue==='discard'),{once:true});dialog.showModal();});
}
$('closeTool').onclick=async()=>{if(!busy&&await allowDiscard()){dirty=false;window.close()}};
window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue=''}});
$('mappingMode').onchange=async()=>{if(!state||busy||!(await allowDiscard())){$('mappingMode').value=mode;return}const next=$('mappingMode').value;try{state=await api('/api/tags/editor');mode=next;dirty=false;group='Calibration';render()}catch(e){$('mappingMode').value=mode;warn(e)}};
$('addTag').onclick=()=>{const local=arrayMode();if(digital()&&local&&!block())currentMap().blocks[group.toLowerCase()]={array_address:''};if((analog()||['Telegram','Fault'].includes(group))&&local&&!block())currentMap().blocks[group.toLowerCase()]={array_address:'',word_order:'low_first'};const used=new Set(rows().filter(r=>r.sheet===group).map(r=>r.index));let index=0;while(digital()&&used.has(index))index++;rows().push({sheet:group,name:'',...(local?{index}:{address:mode==='simulator'?'SIM.':'D'}),type:mode==='simulator'?(group==='Report'?'integer':'real'):digital()?'boolean':group==='Report'?'int16':'real32',count:1,source:''});changed();render();$('tagRows').lastElementChild.querySelector('input').focus()};
$('convertDigital').onclick=()=>{
  if(!legacyDigital()||busy)return;
  const list=rows().filter(r=>r.sheet===group), parsed=list.map(r=>/^([DMXY])([0-9A-F]{1,7})(?:\.([0-9]+))?$/.exec(r.address));
  if(parsed.some(m=>!m)||!parsed.every(m=>m[1]===parsed[0][1]&&validPoint(m[1],m[2])&&(m[1]!=='D'?m[3]===undefined:m[3]!==undefined&&Number(m[3])<=15))){$('error').textContent='Cannot safely convert mixed devices or D 0/1 words. Recreate those mappings using an explicit packed array.';return;}
  const dev=parsed[0][1],start=Math.min(...parsed.map(m=>pointNumber(dev,m[2]))),count=Math.max(...parsed.map(m=>pointNumber(dev,m[2])))-start+1;
  if(count>960||start+count>0x1000000||(dev==='X'&&group!=='DI')||(dev==='Y'&&group!=='DO')){$('error').textContent='Existing channels span more than 960 points. Keep the legacy map or reassign in the PLC.';return;}
  currentMap().blocks[group.toLowerCase()]={array_address:dev+pointText(dev,start)+'['+count+']'};
  list.forEach((r,i)=>{const m=parsed[i];r.index=(pointNumber(dev,m[2])-start)*(dev==='D'?16:1)+(dev==='D'?Number(m[3]):0);delete r.address});changed();render();$('error').textContent='Array created; verify start, length and indexes before saving.';
};
function notifyMapApplied(result){if(result.applied){try{localStorage.setItem('plc-map-revision',String(result.map_revision)+'-'+Date.now())}catch(e){/* Focus refresh remains available. */}}}
$('saveTags').onclick=async()=>{busy=true;$('saveTags').disabled=true;$('addTag').disabled=true;$('mappingMode').disabled=true;try{const result=await api('/api/tags/editor','PUT',{mode,value:mode==='simulator'?state.simulator:currentMap()});await load();notifyMapApplied(result);$('error').textContent=result.applied?'Configuration saved and applied. No restart required.':'Configuration saved offline — active PLC map unchanged.'}catch(e){warn('Configuration not applied: '+e.message)}finally{busy=false;$('mappingMode').disabled=false;render()}};
$('applySimulator').onclick=async()=>{if(dirty||busy)return;busy=true;render();try{await api('/api/tags/apply-simulator','POST',{});await load();$('error').textContent='Array mapping applied to simulator'}catch(e){warn(e)}finally{busy=false;render()}};
$('exportGroup').onclick=()=>{if(busy)return;if(dirty){warn('Save configuration before exporting');return}download('/api/tags/workbook?mode='+encodeURIComponent(mode)+'&group='+encodeURIComponent(group))};
$('importGroup').onclick=async()=>{
  if(busy)return;
  const f=$('groupFile').files[0];if(!f){warn('Select an Excel file for this tab');return}
  if(f.size>4*1024*1024){warn('Workbook exceeds 4 MB');return}
  const selectedMode=mode,selectedGroup=group,strategy=$('groupImportMode').value;
  busy=true;$('mappingMode').disabled=true;render();
  try{
    const file=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onerror=()=>reject(Error('Cannot read Excel file'));reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.readAsDataURL(f)});
    const result=await api('/api/tags/workbook/group-preview?mode='+encodeURIComponent(selectedMode)+'&group='+encodeURIComponent(selectedGroup),'POST',{file,value:selectedMode==='simulator'?state.simulator:currentMap(),strategy});
    if(mode!==selectedMode||group!==selectedGroup)throw Error('Tab changed. Import cancelled.');
    if(mode==='simulator')state.simulator=result.value;else state[mode]=result.value;
    changed();$('groupFile').value='';$('error').textContent=result.imported+' imported tags; '+result.total+' total in '+group+'. Review the preview and save configuration. Other tabs unchanged.';
  }catch(e){warn(e)}
  finally{busy=false;$('mappingMode').disabled=false;render()}
};
$('exportTags').onclick=()=>{if(dirty){warn('Save configuration before exporting');return}download('/api/tags/workbook?mode='+mode)};
$('importTags').onclick=async()=>{try{if(busy||!(await allowDiscard()))return;const f=$('tagFile').files[0];if(!f)throw Error('Select workbook');if(!window.confirm('Replace the saved '+mode.toUpperCase()+' mapping with this workbook?'))return;const r=await fetch('/api/tags/workbook?mode='+mode,{method:'PUT',body:f});const result=await r.json();if(!r.ok)throw Error(result.detail);await load();notifyMapApplied(result);$('error').textContent=result.applied?'Workbook imported and applied. No restart required.':'Workbook imported offline — active PLC map unchanged.'}catch(e){warn(e)}};
try{await load()}catch(e){warn(e)}

let connection,connectionBusy=false,connectionCompatible=false;
const restartMessage='Backend version does not support offline PLC settings. Close Dashboard completely, update source and restart with python -m desktop.launch. No settings have been saved.';
function connectionFields(){
  const isS7=$('plcProtocol').value==='s7',real=$('plcEngine').value==='real_slmp';
  $('slmpFields').hidden=isS7;$('s7Fields').hidden=!isS7;
   $('mapRequirement').hidden=!real;
  $('mapRequirement').textContent='Connection is independent of the tag map. Configured real PLC tags are read; no tags means TCP connection only.';
  $('openSlmpMap').hidden=!real;
  $('applyConnection').disabled=connectionBusy||!connectionCompatible;
  $('saveConnectionDraft').disabled=connectionBusy||!connectionCompatible;
}
$('plcEngine').onchange=()=>{if($('plcEngine').value==='virtual_slmp'){$('plcProtocol').value='slmp';$('slmp_ip').value='127.0.0.1'}if($('plcEngine').value==='real_slmp'){$('plcProtocol').value='slmp';if($('slmp_ip').value==='127.0.0.1')$('slmp_ip').value=''}connectionFields()};
$('plcProtocol').onchange=connectionFields;
$('plcCommunication').onclick=async()=>{try{const response=await api('/api/plc/connection');connection=response.draft||response.configuration; connectionCompatible=response.connection_api_revision===3;$('realWritePanel').hidden=response.active_mode!=='real_slmp';$('realWriteStatus').textContent=response.writes_enabled?'PC writes enabled':response.remember_write_approval?'Enabled by default · waiting for healthy PLC feedback':'PC writes disabled for this session';$('realWriteIssues').textContent=(response.commissioning_errors||[]).join('; ');$('realWriteWarnings').textContent=(response.commissioning_warnings||[]).join('; ');$('plcProtocol').value=connection.protocol;$('plcEngine').value=connection.engine||'internal';for(const protocol of ['slmp','s7'])for(const key of Object.keys(connection[protocol]))$(protocol+'_'+key).value=connection[protocol][key];$('plcPoll').value=connection.poll_ms;$('plcTimeout').value=connection.timeout_ms;connectionFields();$('connectionError').textContent=!connectionCompatible?restartMessage:response.draft?'Offline settings saved; not applied.':'';$('connectionDialog').showModal()}catch(e){warn(e)}};
$('cancelConnection').onclick=()=>$('connectionDialog').close();
function connectionValues(){return {engine:$('plcEngine').value,protocol:$('plcProtocol').value,slmp:{ip:$('slmp_ip').value.trim(),port:Number($('slmp_port').value)},s7:{ip:$('s7_ip').value.trim(),port:Number($('s7_port').value),rack:Number($('s7_rack').value),slot:Number($('s7_slot').value)},poll_ms:Number($('plcPoll').value),timeout_ms:Number($('plcTimeout').value)}}
async function saveCommunication(apply){
  if(connectionBusy||!$('connectionForm').reportValidity())return;
  if(!connectionCompatible){$('connectionError').textContent=restartMessage;return}
  // Unsaved tag edits do not prevent saving network settings.
  connectionBusy=true;connectionFields();
  try{
    const next=connectionValues();
    if(apply){
      await api('/api/plc/connection','PUT',next);
      $('connectionDialog').close();$('error').textContent='Communication settings applied. Restart Dashboard when safely idle.';
    }else{
      await api('/api/plc/connection/draft','PUT',next);
      $('connectionError').textContent='Settings saved offline. Active PLC connection unchanged.';
    }
  }catch(e){
    if(e.message==='Not Found'){connectionCompatible=false;$('connectionError').textContent=restartMessage}
    else $('connectionError').textContent=e.message
  }
  finally{connectionBusy=false;connectionFields()}
}
$('connectionForm').onsubmit=e=>{e.preventDefault();saveCommunication(true)};
$('saveConnectionDraft').onclick=()=>saveCommunication(false);
$('openSlmpMap').onclick=()=>{
  if(connectionBusy)return;
  $('connectionDialog').close();
  if(mode!=='hardware'){$('mappingMode').value='hardware';$('mappingMode').dispatchEvent(new Event('change'))}
};

$('demoTags').onclick=async()=>{
  if(busy||mode!=='slmp')return;
  if(!window.confirm('Load the complete Virtual PLC demo tag map? This replaces the current virtual map in the editor. Your saved real PLC tags will not change.'))return;
  busy=true;render();
  try{
    const mapping=await api('/api/tags/demo');
    state.slmp=mapping;group='Telegram';changed();
    $('error').textContent=mapping.rows.length+' demo tags loaded. Save configuration. Virtual SLMP applies automatically when connected and idle; internal simulation uses Apply to simulator.';
  }catch(e){warn(e)}
  finally{busy=false;render()}
};
$('demoIO').onclick=async()=>{if(busy||mode!=='slmp')return;try{const demo=await api('/api/tags/demo-io');if(!window.confirm('Add missing I/O groups using synthetic simulator addresses? Existing groups will not change. Never use these example addresses for hardware.'))return;let added=0;for(const g of ['DI','DO','AI','AO']){const k=g.toLowerCase();if(currentMap().blocks[k]||rows().some(r=>r.sheet===g))continue;const list=demo.rows.filter(r=>r.sheet===g);if(demo.blocks[k])currentMap().blocks[k]=demo.blocks[k];rows().push(...list);added+=list.length}if(added){changed();render()}$('error').textContent=added+' demo I/O channels added. Verify, save and apply to simulator.'}catch(e){warn(e)}};

async function setRealWrite(enable){try{const result=await api('/api/plc/write-enable','PUT',{enable});$('realWriteStatus').textContent=result.writes_enabled?'PC writes enabled':result.remember_write_approval?'Enabled by default · waiting for healthy PLC feedback':'PC writes disabled for this session';$('realWriteIssues').textContent=(result.commissioning_errors||[]).join('; ');$('realWriteWarnings').textContent=(result.commissioning_warnings||[]).join('; ');$('connectionError').textContent=''}catch(e){$('connectionError').textContent=e.message}}
$('enableRealWrite').onclick=()=>setRealWrite(true);$('disableRealWrite').onclick=()=>setRealWrite(false);
