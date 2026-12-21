import {$,api,node,warn,fill,applyTheme,subscribe} from '../common.js?v=2';
import {selectedDownloadSources} from './download-source-mode.js';
applyTheme();window.addEventListener('storage',applyTheme);$('closeTool').onclick=()=>window.close();
const pairs=[['dlCalibration',['calibration']],['dlSetup',['setup']],['dlTrip',['trip_limits']],['dlModel',['model']]];
const sourceKeys=['calibration','setup_trip','setup','trip_limits','profile'];
let modelCatalog=null;
let config=null,ready=false,busy=false,sources={},sourceName=null,refreshPending=false,activeFileSet='';
const fileSetKey='dashboard-download-file-set';
function savedFileSet(){try{return localStorage.getItem(fileSetKey)||''}catch(e){return ''}}
function rememberFileSet(){try{localStorage.setItem(fileSetKey,activeFileSet)}catch(e){}}
function fileSets(){return Object.keys(config?.recipes||{}).sort((a,b)=>a.localeCompare(b))}
function mark(id,text,state='neutral'){const s=$(id+'Status');s.textContent=text;s.dataset.state=state}
function reset(){for(const [id] of pairs)mark(id,'Not sent');$('downloadLog').textContent='Select groups and download.'}
function selectedModel(){return modelCatalog?.models?.find(m=>m.name===$('downloadModelName').value)}
function updateModel(){const model=selectedModel();$('dlModelPath').textContent=model?.preferred?'Saved drive program: '+model.preferred:'Select a model with a saved program';mark('dlModel','Not sent');enable()}
function enable(){const model=selectedModel(),modelReady=!!model?.preferred&&(!modelCatalog?.adapter_names?.length||Array.isArray(model.adapter_selection));if(!modelReady)$('dlModel').checked=false;for(const [id] of pairs){const available=id==='dlModel'?modelReady:!!activeFileSet;if(!available)$(id).checked=false;$(id).disabled=busy||!available}$('downloadRecipe').disabled=busy||!ready||!config||!pairs.some(([id])=>$(id).checked);$('configureSources').disabled=busy||!config||!fileSets().length;$('downloadModelName').disabled=busy||!modelCatalog?.models?.length}

function log(text){const p=node('p',text);$('downloadLog').append(p);$('downloadLog').scrollTop=$('downloadLog').scrollHeight}
const labels={calibration:'Calibration',setup:'System Setup',trip_limits:'Trip Limits',model:'Model selection'};
const statuses={verified:'MATCH',mismatch:'MISMATCH',write_unconfirmed:'WRITE NOT CONFIRMED',readback_failed:'READBACK FAILED',not_sent:'NOT SENT',not_committed:'NOT COMMITTED',skipped:'SKIPPED — NO FILE VALUE'};
function showResults(selected,receipts){
    for(const [id,groups] of selected){
        let all=true,attempted=false,skippedCount=0,verifiedCount=0,hasFailure=false;
        for(const g of groups){
            const blocks=receipts.filter(r=>g==='model'?['model_no','drive_program_no','adapter_selection'].includes(r.group):r.group===g);
            const skipped=blocks.filter(r=>r.status==='skipped').length,checked=blocks.filter(r=>r.status!=='skipped');
            const ok=checked.length>0&&checked.every(r=>r.verified===true);
            skippedCount+=skipped;verifiedCount+=checked.filter(r=>r.verified===true).length;
            hasFailure=hasFailure||!blocks.length||checked.some(r=>r.verified!==true);
            all=all&&ok&&!skipped;
            attempted=attempted||blocks.some(r=>r.status!=='not_sent');
            log((labels[g]||g)+': '+(ok?(skipped?'AVAILABLE VALUES VERIFIED — '+skipped+' skipped':'MATCH — PLC readback verified'):skipped&&!checked.length?'NO FILE VALUES — '+skipped+' skipped':blocks.length?'NOT VERIFIED':'No readback receipt'));
            const initialized=blocks.reduce((n,r)=>n+(r.initialized_count||0),0);
            if(initialized)log(initialized+' missing array elements initialized to zero / FALSE; included in full readback.');
            for(const r of blocks){
                if(r.status==='skipped'){log(r.address+' · SKIPPED — '+r.error);continue}
                log(r.address+' · '+r.count+' raw '+(r.address.startsWith('M')?'bits':'words')+' · '+(statuses[r.status]||(r.verified?'MATCH':'NOT VERIFIED')));
                if(r.mismatch_count)log(r.mismatch_count+' mismatching values (showing up to 20)');
                for(const m of r.mismatches||[])log(m.address+' · Written: '+m.expected+' · Read back: '+m.actual);
                if(r.error)log(r.error);
            }
        }
        mark(id,all?'Verified — match':hasFailure?(attempted?'Failed / incomplete':'Not sent'):skippedCount?(verifiedCount?'Verified available · '+skippedCount+' skipped':'No file values · '+skippedCount+' skipped'):'Not sent',all?'ok':hasFailure&&attempted?'error':'neutral');
    }
}
function showSources(){if(!activeFileSet){for(const id of ['dlCalibrationPath','dlSetupPath','dlTripPath'])$(id).textContent='Choose saved files in File configuration';return}const chosen=sources[activeFileSet]||{};$('dlCalibrationPath').textContent=chosen.calibration||'Internal calibration data, if configured';$('dlSetupPath').textContent=chosen.setup_trip||chosen.setup||'Internal setup data, if configured';$('dlTripPath').textContent=chosen.setup_trip||chosen.trip_limits||'Internal trip data, if configured';}
function update(){reset();showSources();enable()}
async function refresh(){if(busy||$('sourceDialog').open){refreshPending=true;return}refreshPending=false;try{const next=await api('/api/settings'),paths=await api('/api/download-sources');config=next;sources=paths;try{const previous=$('downloadModelName').value;modelCatalog=await api('/api/model-catalog');fill('downloadModelName',modelCatalog.models.map(m=>m.name));if(modelCatalog.models.some(m=>m.name===previous))$('downloadModelName').value=previous;else if(modelCatalog.selected)$('downloadModelName').value=modelCatalog.selected.model;updateModel()}catch(e){modelCatalog=null;fill('downloadModelName',[]);updateModel()}const available=fileSets(),previous=activeFileSet||savedFileSet();activeFileSet=available.length===1?available[0]:available.includes(previous)?previous:'';update()}catch(e){config=null;enable();warn(e)}}
$('downloadModelName').onchange=updateModel;for(const [id] of pairs)$(id).onchange=()=>{mark(id,'Not sent');enable()};
window.addEventListener('storage',e=>{if(e.key==='profile-catalog-changed')refresh()});
subscribe(d=>{const reason=d.configuration_download_block_reason;ready=d.read_healthy===true&&d.writes_enabled===true&&reason==='';$('downloadHealth').textContent=ready?'PLC connected · download ready':(reason||'PLC download unavailable');$('downloadHealth').dataset.state=ready?'ok':'neutral';enable()},()=>{ready=false;$('downloadHealth').textContent='PLC connection lost';enable()});
$('downloadRecipe').onclick=async()=>{if(!ready||busy||!config)return;const selected=pairs.filter(([id])=>$(id).checked);if(!selected.length)return;busy=true;enable();reset();$('downloadLog').textContent='';for(const [id,groups] of selected){mark(id,'Transferring');log('Requested '+groups.join(' + '))}try{const d=await api('/api/sim','POST',{action:'download',recipe:activeFileSet,groups:selected.flatMap(x=>x[1]),model:$('downloadModelName').value,model_revision:modelCatalog?.revision});showResults(selected,d.transfer_receipts??[])}catch(e){if(Array.isArray(e.detail?.transfer_receipts))showResults(selected,e.detail.transfer_receipts);else for(const [id] of selected)mark(id,'Not confirmed','error');log(e.message);warn(e)}finally{busy=false;enable();if(refreshPending)await refresh()}};
function updateSetupSourceMode(openLegacy=false){
    const combined=!!$('source_setup_trip').value.trim(),details=$('separateSetupSources');
    details.hidden=combined;
    if(combined)details.open=false;
    else if(openLegacy)details.open=!!($('source_setup').value.trim()||$('source_trip_limits').value.trim());
    $('combinedSetupHint').textContent=combined?'Combined file selected — both System Setup and Trip Limits will use this file. Separate files are not required.':'Select a combined LabVIEW datalog containing both groups, or use optional legacy separate files.';
    $('previewDtlg').disabled=!combined;
}
$('source_setup_trip').oninput=()=>{updateSetupSourceMode();$('dtlgPreview').replaceChildren();$('dtlgStatus').textContent=''};
function showFileSet(name){sourceName=name;$('calibrationPreview').replaceChildren();$('calibrationPreviewStatus').textContent='';$('setupPreview').replaceChildren();$('setupPreviewStatus').textContent='';$('dtlgPreview').replaceChildren();$('dtlgStatus').textContent='';const chosen=sources[name]||{};$('sourceProfile').textContent=name;for(const key of sourceKeys)$('source_'+key).value=chosen[key]||'';$('legacySources').hidden=true;$('sourceError').textContent='';updateSetupSourceMode(true)}
$('configureSources').onclick=()=>{const names=fileSets();if(!names.length)return;const selected=names.includes(activeFileSet)?activeFileSet:names[0];$('fileSetChoices').hidden=names.length<2;const list=$('fileSetOptions');list.replaceChildren();for(const name of names){const label=node('label');const radio=node('input');radio.type='radio';radio.name='savedFileSet';radio.value=name;radio.checked=name===selected;radio.onchange=()=>{if(radio.checked)showFileSet(name)};label.append(radio,document.createTextNode(' '+name));list.append(label)}showFileSet(selected);$('sourceDialog').showModal()};
$('cancelSources').onclick=()=>$('sourceDialog').close();
$('sourceDialog').addEventListener('close',()=>{sourceName=null;if(refreshPending)refresh()});
for(const b of document.querySelectorAll('[data-browse]'))b.onclick=()=>{const kind=b.dataset.browse;location.assign('/desktop/download-source-browse?kind='+encodeURIComponent(kind)+'&path='+encodeURIComponent($('source_'+kind).value))};
window.addEventListener('dashboard-download-source-selected',e=>{if(e.detail?.path&&['calibration','setup_trip','setup','trip_limits'].includes(e.detail.kind)&&$('sourceDialog').open){$('source_'+e.detail.kind).value=e.detail.path;if(e.detail.kind==='setup_trip')$('source_setup_trip').dispatchEvent(new Event('input'))}});
$('sourceForm').onsubmit=async e=>{e.preventDefault();if(busy||!sourceName)return;busy=true;$('saveSources').disabled=true;enable();try{const next={...sources,[sourceName]:selectedDownloadSources(Object.fromEntries(sourceKeys.map(g=>[g,$('source_'+g).value.trim()])))};sources=await api('/api/download-sources','PUT',next);activeFileSet=sourceName;rememberFileSet();$('sourceDialog').close();update()}catch(e){$('sourceError').textContent=e.message}finally{busy=false;$('saveSources').disabled=false;enable();if(refreshPending)await refresh()}};
await refresh();
$('previewCalibration').onclick=async()=>{
 const button=$('previewCalibration'),out=$('calibrationPreview'),status=$('calibrationPreviewStatus');
 button.disabled=true;out.replaceChildren();status.textContent='Reading calibration file…';
 try{
  const data=await api('/api/calibration/legacy-preview','POST',{path:$('source_calibration').value.trim()});
  const keys=['index','parameter','polynomial_a','polynomial_b','polynomial_c','linear_m','linear_offset','absolute','invert'];
  const table=node('table');table.className='engineering-table';
  const head=node('thead'),hr=node('tr');
  for(const k of ['Index','Parameter','A (poly)','B (poly)','C (poly)','M (linear)','C (linear)','ABS','Invert'])hr.append(node('th',k));
  head.append(hr);table.append(head);
  const body=node('tbody');for(const row of data.rows){const tr=node('tr');for(const k of keys)tr.append(node('td',String(row[k])));body.append(tr)}table.append(body);out.append(table);
  if(!data.mapping_error&&data.bindings.length){
   out.append(node('h4','Effective PLC download values'));
   const mapped=node('table');mapped.className='engineering-table';
   const mh=node('thead'),mr=node('tr');
   for(const label of ['PLC binding','Address','XLS source','Values (channel order)'])mr.append(node('th',label));mh.append(mr);mapped.append(mh);
   const mb=node('tbody');for(const b of data.bindings){const tr=node('tr');for(const v of [b.source,b.address,b.xls_source||b.source,(b.values||[]).join(', ')])tr.append(node('td',String(v)));mb.append(tr)}mapped.append(mb);out.append(mapped);
  }
  status.textContent=data.rows.length+' channels parsed. '+(data.mapping_error?'PLC mapping not ready: '+data.mapping_error:'PLC mapping validated; '+data.bindings.length+' configured tags. No PLC writes performed.');
 }catch(e){status.textContent=e.message}finally{button.disabled=false}
};

$('previewSetup').onclick=async()=>{
 const btn=$('previewSetup'),out=$('setupPreview'),status=$('setupPreviewStatus');btn.disabled=true;out.replaceChildren();
 try{
   const data=await api('/api/setup/legacy-preview','POST',{path:$('source_setup').value.trim()});
   for(const [key,entries] of Object.entries(data.arrays)){
     out.append(node('h4',key.toUpperCase()+' ('+entries.length+')'));
     const table=node('table');table.className='engineering-table';const head=node('thead'),hr=node('tr');
     for(const label of ['Index','Parameter','Value'])hr.append(node('th',label));head.append(hr);table.append(head);
     const body=node('tbody');for(const item of entries){const tr=node('tr');for(const value of [item.index,item.name,item.value])tr.append(node('td',String(value)));body.append(tr)}table.append(body);out.append(table);
   }
   status.textContent=data.mapping_error?'PLC mapping not ready: '+data.mapping_error:'PLC mapping validated. No PLC writes performed.';
 }catch(e){status.textContent=e.message}finally{btn.disabled=false}
};

$('previewDtlg').onclick=async()=>{
 const btn=$('previewDtlg'),out=$('dtlgPreview'),status=$('dtlgStatus');btn.disabled=true;out.replaceChildren();
 try{
  const d=await api('/api/setup/dtlg-preview','POST',{path:$('source_setup_trip').value.trim()});
  for(const [key,entries] of Object.entries(d.arrays)){
   out.append(node('h4',key.toUpperCase()+' ('+entries.length+')'));
   const table=node('table');table.className='engineering-table';const head=node('thead'),hr=node('tr');
   for(const label of ['Index','Parameter','Value'])hr.append(node('th',label));head.append(hr);table.append(head);
   const body=node('tbody');for(const item of entries){const tr=node('tr');for(const v of [item.index,item.name,item.value])tr.append(node('td',String(v)));body.append(tr)}table.append(body);out.append(table);
  }
  status.textContent=d.mapping_error?'Download blocked: '+d.mapping_error:'Both System Setup and Trip Limits validated. No PLC writes performed.';
 }catch(e){status.textContent=e.message}finally{btn.disabled=false}
};
