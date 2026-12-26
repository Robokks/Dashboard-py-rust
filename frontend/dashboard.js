import {createFaultPanel,bindFaultAck,faultFeedbackGood} from './fault-panel.js?v=4';
import {$,api,node,table,send,applyTheme,toggleTheme,subscribe} from './common.js';
import {createDisplayConfig} from './display-config.js?v=10';
import {drawEngineeringTrend,engineeringReading} from './engineering-trend.js?v=3';
import {createPressMimic} from './press-mimic.js?v=6';
import {startAdapterPresence} from './adapter-presence.js?v=3';
import {SERVO_TORQUE_TAGS,servoTorqueFeedback,setOverviewFeedback} from './overview-feedback.js?v=2';
import {startOverviewIO} from './overview-io.js?v=6';
import {renderPressResults} from './press-result-panel.js?v=3';
import {createInstructionPopup} from './instruction-popup.js?v=12';
const user=await api('/api/me').catch(()=>{location.replace('/login');throw Error('Login required')});
const profile=await api('/api/profile');
const initialState=await api('/api/state');
const renderFaultPanel=createFaultPanel($('faults'));
const tags=new Map(profile.tags.map(t=>[t.id,[t.id,t.label,t.unit]]));
const instruction=createInstructionPopup(profile.tags,user.permissions.includes('view'));
$('clientName').textContent=profile.client;$('companyName').textContent=profile.company;$('rigTitle').textContent=profile.title;
if(profile.client_logo){
    const logo=$('clientLogo');
    logo.alt=profile.client_logo.alt;
    logo.onload=()=>{
        logo.hidden=false;
        $('clientBrandText').hidden=true;
    };
    logo.src='/assets/'+profile.client_logo.asset;
}
const sealPress=profile.mimic_type==='seal_press';
$('legacyMimic').toggleAttribute('hidden',sealPress);
$('pressMimic').toggleAttribute('hidden',!sealPress);
$('pressTower').hidden=!sealPress;
$('pressMimic').parentElement.classList.toggle('seal-press-panel',sealPress);
if(!sealPress)profile.mimic.forEach((v,i)=>{$('mimic'+i).textContent=v;});
const press=sealPress?createPressMimic(document,profile.press_motion):null;
const resultParameters=$('resultParameters');
resultParameters.hidden=Boolean(press && profile.overview_io);
const pressResults=$('pressResults');
let lastPressResultMonitor=initialState.result_monitor;
pressResults.hidden=!resultParameters.hidden;
if(!pressResults.hidden)renderPressResults(pressResults,lastPressResultMonitor);
const updateAdapters=sealPress?startAdapterPresence():null;
if(profile.overview_io)startOverviewIO(profile.overview_io,press?.updatePresence,press?.updateFixture,updateAdapters);
else {press?.updatePresence('unmapped');press?.updateFixture('unmapped','unmapped');}
let page='main',history=[],lastFault=[],barcodeOccurrence=null,lastSequenceOn=false;
function card(parent,k,n,u){let a=node('div');a.className='card';a.dataset.key=k;let v=node('div','—');v.className='number';setOverviewFeedback(v,false);a.append(node('small',n),v,node('small',u));parent.append(a)}profile.overview.filter(k=>k!=='cycle_time_ms'||!profile.details.some(t=>t[0]===k)).forEach(k=>card($('metrics'),...tags.get(k)));const details=$('details');
profile.details.forEach(t=>{
 if(t[0]==="part"){card(details,"drive_program_no","Test program no.","");return}
 card(details,t[0],t[0]==='rig_runtime_ms'?'Rig operating time':t[1],t[2]);
 if(t[0]==="model")card(details,"variant","Model variant","");
});
details.insertBefore($('operatorDetail'),details.querySelector('[data-key="rig_runtime_ms"]'));
details.append($('shiftDetail'));
$('operatorName').textContent=user.operator?user.operator.id+' — '+user.operator.name:user.name;
function duration(ms){const sec=Math.max(0,Math.floor(ms/1000));return [Math.floor(sec/3600),Math.floor(sec/60)%60,sec%60].map(v=>String(v).padStart(2,'0')).join(':')}
document.querySelectorAll('[data-key$="_ms"]').forEach(n=>n.lastElementChild.textContent='hh:mm:ss');
const children=new Map();
for(const button of document.querySelectorAll('[data-tool]')){
    if(!user.tools?.includes(button.dataset.tool)||!user.permissions.includes(button.dataset.permission)||button.dataset.tool==='sim'&&(!user.permissions.includes('configure')||['VIRTUAL SLMP','REAL SLMP'].includes(initialState.mode))){button.hidden=true;continue}
    button.hidden=false;
    button.addEventListener('click',()=>{
        const tool=button.dataset.tool;
        const external={reports:'report_viewer',logs:'data_viewer',users:'user_manager'};
        if(window.dashboardNative===true&&tool==='backup'){
            location.assign('/desktop/deployment-manager');return;
        }
        if(window.dashboardNative===true&&external[tool]){
            location.assign('/desktop/open-application/'+external[tool]);return;
        }
        const existing=children.get(tool);
        if(existing&&!existing.closed){existing.focus();return}
        const sizes={models:'width=1200,height=800',backup:'width=860,height=580',sequence_ids:'width=1100,height=700',download:'width=920,height=560',settings:'width=960,height=480',barcode:'width=960,height=640',profiles:'width=960,height=640',profile:'width=1100,height=720',popups:'width=960,height=640'};
        const size=sizes[tool]||'width=1180,height=780';
        const windowRef=window.open('/tools/'+tool,'tool-'+tool,'popup,'+size);
        if(windowRef)children.set(tool,windowRef);
        else $('error').textContent='Tool window could not open';
    });
}
$('operatorScreen').addEventListener('change', event => {
    page=event.target.value;
    for(const section of document.querySelectorAll('.operator-main > section')) {
        section.classList.toggle('hidden',section.id!==page);
    }
    if(page==='trend')draw();
});
bindFaultAck();$('exit').onclick=()=>$('fault').close();
$('faultConfig').hidden=!user.permissions.includes('configure')||!user.tools?.includes('fault');
$('faultConfig').onclick=()=>document.querySelector('[data-tool="fault"]').click();
$('fault').addEventListener('cancel',e=>{e.preventDefault();$('fault').close()});
let barcodeAttempt=0, barcodeSubmitting=false, barcodeBlocked=false;
function closeBarcode() {
    barcodeOccurrence = null;barcodeAttempt=0;barcodeSubmitting=false;barcodeBlocked=false;
    if ($('barcode').open) $('barcode').close();
}
function renderBarcode(data, good) {
    const occurrence = good ? data.barcode_occurrence : null;
    if (!occurrence || $('fault').open) {
        closeBarcode();
        return;
    }
    const workflow=data.barcode_workflow||{scanner_enabled:true,scan_order:'part_serial',profile_download:true,combined_timestamp:false};
    const plcSource=workflow.scanner_enabled&&workflow.scanner_source==='plc';
    const serialOnly=workflow.scan_order==='serial';
    $('part').closest('label').hidden=serialOnly;
    $('model').closest('label').hidden=serialOnly;
    $('serial').readOnly=!workflow.scanner_enabled||plcSource;
    $('barcode').querySelector('.barcode-footer span').textContent=plcSource?'Barcode read from PLC automatically':'Scan barcode or enter manually';
    $('barcode').querySelector('h2').textContent=serialOnly?'Test serial number':'Component identification';
    $('submit').textContent=workflow.combined_timestamp?'Register test':'Submit';
    const attempt=data.scan_attempt??0;
    if (barcodeOccurrence !== occurrence || barcodeAttempt!==attempt) {
        instruction.close();
        barcodeOccurrence = occurrence;barcodeAttempt=attempt;barcodeSubmitting=false;
        for (const field of ['part', 'serial', 'model']) $(field).value = '';
        $('submit').disabled = false;
        $('barcodeError').textContent = '';
        if (!$('barcode').open) $('barcode').showModal();
        if(!workflow.scanner_enabled)$('serial').value=workflow.default_serial;
        (serialOnly?$('serial'):$('part')).focus();
    }
    barcodeBlocked=['failed','executing','completed'].includes(data.command_latch_status);
    $('submit').disabled=barcodeSubmitting||barcodeBlocked||(plcSource&&!data.scanned?.serial);
    const rejected=data.barcode_rejection;
    $('barcodeRejected').hidden=!rejected;
    $('barcodeRejected').textContent=rejected?'Rejected serial: '+rejected.serial+' · Model −1 verified · ACK withheld':'';
    if (data.command_latch_status === 'failed') {
        $('barcodeError').textContent = (data.command_error || 'Barcode transfer failed') + '. Inspect PLC diagnostics; wait for the PLC to clear the request before retrying.';
        $('submit').disabled = true;
    } else if (data.command_error) {
        $('barcodeError').textContent = data.command_error;
    } else if (rejected) {$('barcodeError').textContent=rejected.message+' — scan again or enter the correct serial.';}
    if(plcSource){
        const capture=data.plc_barcode_status||{};
        $('serial').value=data.scanned?.serial||'';
        $('scanStatus').textContent=data.scanned?.serial?'Barcode received from PLC · '+(data.scan_auto_ready?'Registering test':'Ready to register test'):capture.error||'Reading barcode from PLC…';
        $('scanStatus').dataset.state=data.scanned?.serial?'ready':'waiting';
        if(rejected&&!data.scanned?.serial)$('scanStatus').textContent='Rejected barcode · waiting for corrected PLC scan';
        return;
    }
    const scanner=data.barcode_scanner||{};
    const ready=scanner.connected && scanner.armed_generation===occurrence;
    const scanned=!!data.scanned?.serial && (serialOnly||!!data.scanned?.part);
    $('scanStatus').textContent=!workflow.scanner_enabled?'Scanner disabled · configured default serial number':scanned?'Barcode received · '+(data.scan_auto_ready?'processing / verify PLC transfer':'press Submit'):!scanner.connected?'Scanner unavailable · enter manually':ready?(serialOnly?'Ready · scan serial number':data.scanned?.part?'Ready · scan serial number':'Ready · scan part number'):'Scanner preparing · wait for Ready or enter manually';
    if(rejected&&!scanned)$('scanStatus').textContent=workflow.scanner_enabled?'Retry · scan the correct barcode or enter manually':'Retry · correct the model selection, then submit';
    $('scanStatus').dataset.state=ready||scanned?'ready':'waiting';
    for (const field of ['part', 'serial']) {
        if (workflow.scanner_enabled&&data.scanned?.[field] && !$(field).value) $(field).value = data.scanned[field];
    }
}
$('submit').onclick = async () => {
    const occurrence = barcodeOccurrence, attempt=barcodeAttempt;
    if (!occurrence || barcodeSubmitting || barcodeBlocked || $('submit').disabled) return;
    barcodeSubmitting=true;$('submit').disabled = true;
    let accepted=false;
    try {
        await api('/api/sim', 'POST', {
            action: 'barcode', occurrence, scan_attempt:attempt, serial: $('serial').value, part: $('part').value, model: $('model').value
        });
        accepted=true;
    } catch (error) {
        if (barcodeOccurrence === occurrence && barcodeAttempt===attempt) {
            $('barcodeError').textContent = error.message;
        }
    } finally {
        if(!accepted&&barcodeOccurrence===occurrence&&barcodeAttempt===attempt){barcodeSubmitting=false;$('submit').disabled=barcodeBlocked||($('serial').readOnly&&!$('serial').value);}
    }
};
$('part').onkeydown=e=>{if(e.key==='Enter')$('serial').focus()};$('serial').onkeydown=e=>{if(e.key==='Enter')$('submit').click()};
$('barcode').addEventListener('cancel',e=>e.preventDefault());
$('theme').onclick=()=>{toggleTheme();if(page==='trend')draw()};applyTheme();
$('logout').onclick=async()=>{await api('/api/logout','POST',{});for(const w of children.values())w.close();location.replace('/login')};
$('closeApp').onclick=()=>{if(lastSequenceOn){$('error').textContent='Finish the running test before exiting.';return}for(const w of children.values())w.close();location.assign('/desktop/exit')};
window.addEventListener('pagehide',()=>{for(const w of children.values())w.close()});
const axisPicker=$('trendVisibleYAxis');
axisPicker.onchange=draw;
window.addEventListener('resize',()=>{if(page==='trend')draw()});
let trendPlots=[],trendXAxis='time',trendYAxes={},trendReadouts=[];
function draw(){
    const canvas=$('chart'), styles=getComputedStyle(document.body);
    const variable=name=>styles.getPropertyValue(name).trim();
    const latest=history.at(-1);
    for(const {plot,label,reading} of trendReadouts){
        const {state,text}=engineeringReading(latest?.[plot.tag],plot.limit_minimum,plot.limit_maximum,!latest?.trendStale);
        label.dataset.state=reading.dataset.state=state;
        reading.textContent=text+(state==='stale'||state==='missing'||!plot.unit?'':' '+plot.unit)+
            (state==='below'?' · LOW LIMIT':state==='above'?' · HIGH LIMIT':'');
        const bounds=trendYAxes[plot.unit];
        label.title='Actual PLC value'+(plot.unit?' ('+plot.unit+')':'')+
            ' · Signal min: '+(plot.limit_minimum??'Off')+' · Signal max: '+(plot.limit_maximum??'Off')+
            ' · Y scale: '+(bounds?bounds.minimum+' to '+bounds.maximum:'Auto');
    }
    drawEngineeringTrend(canvas,trendPlots,history,trendXAxis,{
        grid:variable('--line'),muted:variable('--muted'),text:styles.color,
        limit:variable('--display-above')
    },Date.now(),devicePixelRatio||1,trendYAxes,axisPicker.value);
}
const display=await createDisplayConfig(profile,user,(plots,xAxis,catalog,yAxes)=>{
    trendPlots=plots.filter(p=>p.enabled).map(p=>({...p,
        label:p.alias||catalog.get(p.tag)?.label||p.tag,unit:catalog.get(p.tag)?.unit||''}));
    trendXAxis=xAxis;trendYAxes=yAxes;
    const units=[...new Set(trendPlots.map(p=>p.unit))], previous=axisPicker.value;
    axisPicker.replaceChildren(...units.map(unit=>new Option(unit||'No unit',unit)));
    if(units.includes(previous))axisPicker.value=previous;
    axisPicker.disabled=units.length<2;
    const legend=$('trendLegend');
    legend.replaceChildren();
    trendReadouts=[];
    $('chart').hidden=!trendPlots.length;
    if(!trendPlots.length)legend.textContent='No trend parameters selected.';
    for(const plot of trendPlots){
        const label=node('span',plot.label+' · ');
        const reading=node('strong','—');
        label.style.setProperty('--plot-colour',plot.color);
        label.append(reading);
        legend.append(label);
        trendReadouts.push({plot,label,reading});
    }
    if(page==='trend')draw();
});
const faultReset=$('faultReset');
const faultResetStatus=$('faultResetStatus');
const canReset=user.permissions.includes('view');
faultReset.hidden=!canReset;
let resetReady=false;
let resetInProgress=false;

function setResetAvailability(ready){
    resetReady=ready;
    faultReset.disabled=!ready||resetInProgress;
}

faultReset.addEventListener('click',async()=>{
    if(faultReset.disabled)return;
    resetInProgress=true;
    setResetAvailability(resetReady);
    faultResetStatus.textContent='Sending PLC reset pulse…';
    try{
        await api('/api/sim','POST',{action:'fault_ack'});
        faultResetStatus.textContent='Reset pulse sent. Check the active fault status.';
    }catch(error){
        faultResetStatus.textContent='Reset pulse failed. '+error.message;
    }finally{
        resetInProgress=false;
        setResetAvailability(resetReady);
    }
});

function updateInterlock(sample,good){
    const indicator=$('interlock');
    const id=sample?.interlock_id;
    const state=!good||!Number.isInteger(id)?'unknown':id===0?'clear':'active';
    const name=profile.interlocks?.[id];
    const label=state==='unknown'?'FEEDBACK UNAVAILABLE':state==='clear'?'NO ACTIVE INTERLOCK':
        name?'ID '+id+' · '+name:'ID '+id;
    indicator.dataset.state=state;
    if(indicator.textContent!==label)indicator.textContent=label;
}

let activeMapRevision=0,refreshingMap=false,nextMapRefresh=0;
function syncDisplayMap(revision){
    if(revision==null||refreshingMap||revision===activeMapRevision||Date.now()<nextMapRefresh)return;
    refreshingMap=true;nextMapRefresh=Date.now()+2000;history.length=0;
    display.reload().then(ok=>{if(ok)activeMapRevision=revision}).finally(()=>refreshingMap=false);
}
function recordTrendSample(sample,good){
    const displayTime=Date.now();
    history.push(good?{...sample,displayTime}:{displayTime,elapsed_ms:history.at(-1)?.elapsed_ms,trendStale:true});
    while(history.length&&history[0].displayTime<displayTime-60000)history.shift();
}
function render(d){syncDisplayMap(d.map_revision);if(!pressResults.hidden){lastPressResultMonitor=d.result_monitor;renderPressResults(pressResults,lastPressResultMonitor);}for(const key of ['profile','profiles']){const b=document.querySelector('[data-tool="'+key+'"]');if(b)b.hidden=!user.tools?.includes(key)||!user.permissions.includes('configure')||d.barcode_workflow?.profile_download===false;}let s=d.telegram||{};lastSequenceOn=!!s.sequence_on;let test=d.test||{},identity=d.component_identity,good=d.group_quality?d.group_quality.Telegram.quality==='good':d.read_healthy===true,faultGood=faultFeedbackGood(d);let estop=good&&s.bench_status===3;let benchFault=good&&s.bench_status===2;let activeFault=faultGood&&(s.faults||[]).some(id=>id!==-1);press?.update(s,!!good);display.update(s,!!good,faultGood,activeFault);const faultStatus=$('faultArrayStatus');const faultCount=new Set((s.faults||[]).filter(id=>id!==-1)).size;faultStatus.hidden=faultGood&&!activeFault;faultStatus.textContent=!faultGood?'FAULT ARRAY FEEDBACK UNAVAILABLE':faultCount+' ACTIVE FAULT'+(faultCount===1?'':'S')+' · See Fault Viewer';faultStatus.dataset.state=faultGood?'active':'stale';$('shiftName').textContent=test.shift||d.current_shift||'—';$('machineMode').textContent='Mode · '+(good?({0:'AUTO',2:'MANUAL',3:'MAINTENANCE'}[s.machine_mode]||'—'):'—');const plcOnline=(d.plc_online??d.read_healthy)===true;$('health').classList.toggle('online',plcOnline);$('health').textContent=plcOnline?'● PLC Online':'● PLC Offline';document.querySelectorAll('[data-key]').forEach(n=>{let k=n.dataset.key,v=test[k]??s[k];if(k==='cycle_time_ms'||k==='rig_runtime_ms'){const timer=d.production_timing??{},el=n.querySelector('.number'),value=timer[k],available=good&&plcOnline&&timer[k==='cycle_time_ms'?'cycle_available':'rig_available']===true;const partial=k==='cycle_time_ms'&&timer.cycle_partial===true&&Number.isFinite(value);setOverviewFeedback(el,available,Number.isFinite(value)?duration(value)+(partial?'*':''):'—');if(available&&partial)el.title='Partial cycle: sequence start or feedback interval was not observed';return;}if(SERVO_TORQUE_TAGS.has(k))v=servoTorqueFeedback(s,k);if(identity!==undefined&&['serial','part','model','variant','model_no','drive_program_no','repeat','repeat_no'].includes(k)){v=identity?.[k];}setOverviewFeedback(n.querySelector('.number'),good&&plcOnline,typeof v==='number'?(n.dataset.key.endsWith('_ms')?duration(v):Number.isInteger(v)?String(v):v.toFixed(2)):v??'—')});let st=$('status');st.textContent=estop?'EMERGENCY STOP':benchFault?'FAULT STATUS':!good?(d.tcp_connected?(d.data_available?'CONNECTED — DATA INVALID':'CONNECTED — NO MAPPED DATA'):'COMMUNICATION DISCONNECTED'):s.bench_status===0?'MACHINE IDLE':s.bench_status===1?'MACHINE RUNNING · STEP '+s.step+' — '+(profile.steps[s.step]||'RUNNING'):'STATUS UNAVAILABLE';st.style.background=estop?'#dc2626':benchFault?'#fb7185':!good?'#94a3b8':s.bench_status===0?'#f5c75c':s.bench_status===1?'#42d9a0':'#94a3b8';st.style.color=estop?'#ffffff':'';updateInterlock(s,good);setResetAvailability(canReset&&d.read_healthy&&d.writes_enabled&&!d.fault_reset_block_reason);faultReset.title=d.fault_reset_block_reason||"Send configured PLC reset pulse";if(!resultParameters.hidden){$('result').dataset.feedback=good?'good':'unavailable';table('result',profile.results.map(k=>[tags.get(k)[1],!good?'--':s[k]==null?'—':((typeof s[k]==='number'?Number(s[k].toFixed(2)):s[k])+' '+tags.get(k)[2])]));}if(!faultGood)renderFaultPanel([],false,canReset&&d.read_healthy&&d.writes_enabled&&!d.fault_reset_block_reason,false,d.acknowledged_faults||[],d.fault_reset_block_reason||'');if(faultGood){let f=(s.faults||[]).filter(v=>v!==-1);if(f.some(v=>!lastFault.includes(v))){$('faultActionStatus').textContent='';instruction.close();closeBarcode();if(!$('fault').open)$('fault').showModal()}renderFaultPanel(d.active_fault_details||[],true,canReset&&d.read_healthy===true&&d.writes_enabled===true&&!d.fault_reset_block_reason,canReset,d.acknowledged_faults||[],d.fault_reset_block_reason||'');if(!f.length&&lastFault.length&&$('fault').open)$('fault').close();lastFault=f}recordTrendSample(s,good);renderBarcode(d,d.control_ready??good);instruction.render(d,d.control_ready??good);if(page==='trend')draw();}
subscribe(render,()=>{if(!pressResults.hidden)renderPressResults(pressResults,lastPressResultMonitor,true);instruction.close();closeBarcode();updateInterlock(null,false);setResetAvailability(false);renderFaultPanel([],false,false);press?.stale();updateAdapters?.(null);display.stale();if(!resultParameters.hidden){$('result').dataset.feedback='unavailable';table('result',profile.results.map(k=>[tags.get(k)[1],'--']))}recordTrendSample(null,false);if(page==='trend')draw();$('health').textContent='● PLC Offline';$('health').classList.remove('online');$('status').textContent='COMMUNICATION DISCONNECTED';$('status').style.background='#94a3b8';$('status').style.color='';$('faultArrayStatus').hidden=false;$('faultArrayStatus').dataset.state='stale';$('faultArrayStatus').textContent='FAULT ARRAY FEEDBACK UNAVAILABLE';document.querySelectorAll('[data-key] .number').forEach(n=>setOverviewFeedback(n,false))});
if(press)setInterval(()=>press.watchdog(),250);
function clock(){const now=new Date();$('clock').dateTime=now.toISOString();$('clock').textContent=now.toLocaleString()}clock();setInterval(clock,1000);
