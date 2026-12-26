import {$,node,api,applyTheme,subscribe} from '../common.js';
import {setupRawTCP} from './raw-tcp.js?v=2';
applyTheme();$('closeTool').onclick=()=>window.close();
let latest=null,paused=false,online=false,view='overview',last=0,rendered=0;
const history=[];
const raw=setupRawTCP();
let telegramMap=null,telegramMapError='',mapRevision=null,mapRequest=0;
async function loadTelegramMap(){
    const request=++mapRequest;
    try{const map=await api('/api/diagnostics/telegram-map');if(request!==mapRequest)return;telegramMap=map;telegramMapError=''}
    catch(e){if(request!==mapRequest)return;telegramMapError=e.message}
    if(view==='telegramData')renderTelegram();
}
function renderTelegram(){
    const d=latest||{},group=$('telegramGroup').value,format=$('telegramFormat').value;
    const map=telegramMap?.[group],sample=d.telegram||{};
    const words=group==='Fault'?sample.fault_words:sample.telegram_words;
    const q=d.group_quality?.[group];
    const quality=!online?'stale':q?.quality??(d.read_healthy?'good':'stale');
    const complete=Array.isArray(words)&&map&&words.length===map.count;
    const good=online&&quality==='good'&&complete;
    const status=$('telegramQuality');
    status.textContent=telegramMap&&!map?'NOT CONFIGURED':!online?'DISPLAY STREAM DISCONNECTED':!complete&&quality==='good'?'INCOMPLETE ARRAY':quality.replaceAll('_',' ').toUpperCase();
    status.dataset.state=good?'ok':quality==='invalid'?'error':'neutral';
    $('telegramSummary').textContent=telegramMapError?'Active map unavailable: '+telegramMapError:!telegramMap?'Loading active PLC mapping…':!map?'No configured '+group+' array':('D'+map.start+'['+map.count+'] · '+(good?words.length+' words received':'No current complete array')+(q?.last_success?' · Last successful read: '+new Date(q.last_success).toLocaleTimeString():'')+(q?.error?' · '+q.error:'')+(paused?' · Paused snapshot':''));
    const labels=format==='raw'?['Index','Address','UINT16','INT16','HEX']:['Parameter','Address','Index','Type','Raw words','Value'];
    if(group==='Fault')labels.push('Fault state');
    const header=node('tr');for(const label of labels)header.append(node('th',label));$('telegramHeader').replaceChildren(header);
    const filter=$('filter').value.trim().toLowerCase();
    let data=[];
    if(map&&format==='raw'){
        for(let i=0;i<map.count;i++){
            const v=good?words[i]:null;
            const row=[String(i),'D'+(map.start+i),v==null?'—':String(v),v==null?'—':String(v>=32768?v-65536:v),v==null?'—':'0x'+v.toString(16).toUpperCase().padStart(4,'0')];
            if(group==='Fault')row.push(v==null?'Unavailable':v===65535||(d.mode==='REAL SLMP'&&v===0)?'Healthy':'Active fault');
            data.push(row);
        }
    }else if(map){
        for(const field of map.fields){
            const value=group==='Fault'?(sample.plc_fault_values??sample.faults):sample.mapped_tags?.[field.name];
            for(let i=0;i<field.count;i++){
                const offset=field.offset+i*field.width;
                const v=good?(Array.isArray(value)?value[i]:value):null;
                const name=field.name+(field.count>1?'['+i+']':'');
                const row=[name,'D'+(map.start+offset),String(offset),field.type.toUpperCase(),good?words.slice(offset,offset+field.width).join(' / '):'—',v==null?'—':typeof v==='number'?String(v):typeof v==='boolean'?(v?'TRUE':'FALSE'):String(v)];
                if(group==='Fault')row.push(v==null?'Unavailable':v===-1||(d.mode==='REAL SLMP'&&v===0)?'Healthy':'Active fault');
                data.push(row);
            }
        }
    }
    rows('telegram',data.filter(row=>row.slice(0,format==='raw'?2:4).some(v=>String(v).toLowerCase().includes(filter))));
}

function plcHealth(d){if(d.group_quality&&d.tcp_connected){const q=Object.values(d.group_quality);if(q.some(x=>x.quality==='good')&&q.some(x=>!['good','not_configured'].includes(x.quality)))return 'Partial group feedback'}return d.read_healthy?'Valid data':d.tcp_connected?(d.data_available?'TCP connected · data invalid':'TCP connected · no mapped data'):'Disconnected / stale'}
const num=(v,d=2)=>typeof v==='number'&&Number.isFinite(v)?v.toLocaleString('en-US',{maximumFractionDigits:d}):'—';
const mb=v=>typeof v==='number'&&Number.isFinite(v)?num(v/1048576,1)+' MiB':'—';
const val=v=>v==null?'—':typeof v==='number'?num(v,3):typeof v==='object'?'Structured value':String(v);
function rows(id,data){const body=document.createDocumentFragment();if(!data.length){const tr=node('tr'),td=node('td','No records');td.colSpan=$(id).closest('table').tHead.rows[0].cells.length;tr.append(td);body.append(tr)}for(const row of data){const tr=node('tr');for(const x of row)tr.append(node('td',val(x)));body.append(tr)}$(id).replaceChildren(body)}
function values(id,data){const body=document.createDocumentFragment();for(const [k,v] of data)body.append(node('dt',k),node('dd',val(v)));$(id).replaceChildren(body)}
function card(name,state,number,detail,kind){const box=node('article');box.className='card engine-card';const label=node('span',state);label.className='diag-status';label.dataset.state=kind;const n=node('strong',number);n.className='engine-number';box.append(node('span',name),label,n,node('small',detail));return box}
function meter(name,pct){const b=node('div');b.className='resource-meter';const title=node('div');title.append(node('span',name),node('strong',Number.isFinite(pct)?num(pct,1)+'%':'—'));const track=node('div');track.className='meter-track';const fill=node('div');fill.style.width=(Number.isFinite(pct)?Math.min(100,Math.max(0,pct)):0)+'%';track.append(fill);b.append(title,track);return b}
function chart(){if(view!=='overview')return;const c=$('timingChart'),w=c.clientWidth,h=c.clientHeight;if(!w||!h)return;const dpi=window.devicePixelRatio||1;c.width=Math.round(w*dpi);c.height=Math.round(h*dpi);const ctx=c.getContext('2d');ctx.scale(dpi,dpi);const css=getComputedStyle(document.body),left=48,right=w-12,top=12,bottom=h-25;const max=Math.ceil(Math.max(10,...history.flat().filter(Number.isFinite))/10)*10;ctx.font='11px Segoe UI';ctx.fillStyle=css.getPropertyValue('--muted');ctx.strokeStyle=css.getPropertyValue('--line');ctx.textAlign='right';for(let i=0;i<=4;i++){const y=bottom-(bottom-top)*i/4;ctx.beginPath();ctx.moveTo(left,y);ctx.lineTo(right,y);ctx.stroke();ctx.fillText(num(max*i/4,1),left-7,y+4)}ctx.textAlign='left';ctx.fillText('ms',3,10);ctx.fillText('−60 s',left,bottom+17);ctx.textAlign='right';ctx.fillText('Now',right,bottom+17);for(let s=0;s<3;s++){ctx.beginPath();ctx.strokeStyle=['#2589ce','#d97706','#8795a5'][s];ctx.lineWidth=s===2?1:2;ctx.setLineDash(s===2?[5,4]:[]);let active=false;history.forEach((a,i)=>{const v=a[s];if(!Number.isFinite(v)){active=false;return}const x=right-(history.length-1-i)*(right-left)/59,y=bottom-Math.max(0,v)/max*(bottom-top);if(active)ctx.lineTo(x,y);else ctx.moveTo(x,y);active=true});ctx.stroke()}ctx.setLineDash([])}
let scannerBaseline=null,lastModelScan=null,modelRequest=0;
const wordPreview=words=>Array.isArray(words)?words.map(v=>typeof v==='boolean'?(v?'TRUE':'FALSE'):'0x'+Number(v).toString(16).toUpperCase().padStart(4,'0')).join(' '):'—';
function clearModelPreview(){
    modelRequest++;
    $('modelVerifyStatus').textContent='WAITING FOR VERIFICATION';$('modelVerifyStatus').dataset.state='neutral';
    $('modelVerifyMessage').textContent='';values('modelVerifyDetails',[]);rows('modelVerifyFields',[]);
}
async function verifyModel(serial){
    const request=++modelRequest;
    $('modelVerifyStatus').textContent='CHECKING';$('modelVerifyStatus').dataset.state='neutral';
    $('modelVerifyMessage').textContent='';values('modelVerifyDetails',[]);rows('modelVerifyFields',[]);
    try{
        const p=await api('/api/diagnostics/barcode-model?serial='+encodeURIComponent(serial));
        if(request!==modelRequest)return;
        const status=$('modelVerifyStatus'),matched=p.status==='matched';
        status.textContent=matched?(p.enabled?'MATCHED — PREVIEW':'MATCHED — AUTO DOWNLOAD DISABLED'):p.status.replaceAll('_',' ').toUpperCase();
        status.dataset.state=matched?(p.enabled?'ok':'neutral'):'error';
        values('modelVerifyDetails',[
            ['Test serial',p.serial],['Extracted master key',p.master_key],['Serial extraction',p.serial_length?'Start '+p.serial_start+' / length '+p.serial_length:'Full serial'],
            ['Matched model',p.model],['Model variant',p.variant],['Configured model number',p.model_no],['Test program no.',p.program_value],
            ['Model PLC address',p.mapping?.model_no?.address],['Drive program PLC address',p.mapping?.drive_program_no?.address],['Automatic model download',p.enabled?'Enabled':'Disabled']]);
        $('modelVerifyMessage').textContent=p.message+(p.enabled?'':' · Automatic transfer is disabled; this is only a hypothetical preview.');
        rows('modelVerifyFields',(p.fields??[]).map(f=>[f.source,f.address,f.value,wordPreview(f.words)]));
    }catch(e){
        if(request!==modelRequest)return;
        $('modelVerifyStatus').textContent='VERIFICATION UNAVAILABLE';$('modelVerifyStatus').dataset.state='error';$('modelVerifyMessage').textContent=e.message;
    }
}
function renderModelHistory(d){
    const entries=(d.write_verification_history??[]).filter(r=>['serial','serial_swapped','model_no','drive_program_no','adapter_selection'].includes(r.group)||(r.group==='pc_ack'&&r.requested===1)).slice(-16).reverse();
    rows('modelVerifyHistory',entries.map(r=>[r.time?new Date(r.time).toLocaleString():'—',r.group,r.address,r.requested,wordPreview(r.expected)+(r.preview_truncated?' …':''),wordPreview(r.actual)+(r.preview_truncated?' …':''),(r.verified?'VERIFIED':(r.status??'not verified').replaceAll('_',' ').toUpperCase())+(r.error?' · '+r.error:'')]));
}
$('modelVerifyRun').onclick=()=>verifyModel($('modelVerifySerial').value.trim());
$('modelVerifySerial').oninput=clearModelPreview;
$('modelVerifySerial').onkeydown=e=>{if(e.key==='Enter'&&!$('modelVerifyRun').disabled){e.preventDefault();$('modelVerifyRun').click()}};

function renderScanner(){
    const d=latest||{},b=d.barcode_scanner||{},status=$('scannerHealth');
    const workflow=d.barcode_workflow||{},plc=workflow.scanner_enabled&&workflow.scanner_source==='plc';
    const sample=$('scannerNewTest').closest('article');
    sample.hidden=!!plc;
    $('scannerConnection').closest('article').querySelector('h3').textContent=plc?'PLC barcode source':'Serial connection';
    $('scannerStats').closest('article').querySelector('h3').textContent=plc?'PLC barcode read status':'Receive statistics (since startup)';
    $('scannerRawHex').closest('article').hidden=!!plc;
    if(plc){
        const capture=d.plc_barcode_status||{},running=!!d.barcode_occurrence||d.telegram?.sequence_on===true;
        status.textContent=!online?'DISPLAY OFFLINE':paused?'PAUSED SNAPSHOT':!d.read_healthy?'PLC OFFLINE':capture.error?'BARCODE READ ERROR':'PLC BARCODE';
        status.dataset.state=online&&!paused&&d.read_healthy&&!capture.error?'ok':capture.error?'error':'neutral';
        $('scannerHint').textContent='The PC reads the configured string only on barcode command 1. No diagnostic scan or write is issued.';
        $('scannerNewTest').disabled=true;
        $('modelVerifyRun').disabled=!online||paused||running;
        $('modelVerifySerial').disabled=!online||paused||running;
        renderModelHistory(d);
        values('scannerConnection',[['Source','PLC'],['Address',workflow.plc_barcode_address],['Capacity (bytes)',workflow.plc_barcode_bytes],['Byte order',workflow.plc_barcode_byte_order==='high_first'?'High byte first':'Low byte first']]);
        values('scannerStats',[['Request',d.barcode_occurrence?'Active':'Idle'],['Read status',capture.state||'Idle'],['Last read',capture.read_at?new Date(capture.read_at).toLocaleString():'—'],['Repeat number',d.component_identity?.repeat_no]]);
        $('scannerValue').textContent=capture.serial||'No barcode received';
        $('scannerTime').textContent=capture.read_at?'Received: '+new Date(capture.read_at).toLocaleString():'';
        $('scannerResult').textContent=capture.error?'CHECK PLC BARCODE':capture.serial?'BARCODE RECEIVED':'WAITING FOR BARCODE REQUEST';
        $('scannerResult').dataset.state=capture.error?'error':capture.serial?'ok':'neutral';
        $('scannerError').textContent=capture.error||'';
        return;
    }
    const connected=online&&b.connected===true;
    const label=!online?'DISPLAY OFFLINE':paused?'PAUSED SNAPSHOT':b.enabled===false?'SCANNER DISABLED':!b.port?'COM PORT NOT CONFIGURED':connected?'COM CONNECTED':b.error?'COM ERROR':'COM DISCONNECTED';
    status.textContent=label;status.dataset.state=online&&!paused&&connected?'ok':online&&b.error?'error':'neutral';
    const fmt=v=>v?new Date(v).toLocaleString():'—';
    // The COM check is independent of PLC communication. Never encourage
    // sample scans while a production request or known running sequence exists.
    const running=!!d.barcode_occurrence||d.telegram?.sequence_on===true;
    const usable=online&&!paused&&!running&&connected&&b.enabled!==false;
    $('scannerHint').textContent=!online?'Display stream disconnected.':paused?'Resume the display to check the scanner.':running?'Production sequence or barcode request active. Do not scan the test sample.':!d.read_healthy?'PLC offline. Scanner-only test is available; physically ensure the machine is stopped before scanning.':'Scan the sample barcode while the machine is idle. No diagnostic scan is sent to the PLC.';
    $('scannerNewTest').disabled=!usable;
    $('modelVerifyRun').disabled=!online||paused||running;
    $('modelVerifySerial').disabled=!online||paused||running;
    renderModelHistory(d);
    values('scannerConnection',[['COM port',b.port],['Baud rate',b.baud],['Parity',b.parity],['Stop bits',b.stopbits],['Data bits',b.bytesize],['DTR',connected?(b.dtr_applied===true?'Asserted':b.dtr_applied===false?'Deasserted':'Not applied'):(b.dtr?'Enabled · port closed':'Disabled · port closed')],['RTS',connected?(b.rts_applied===true?'Asserted':b.rts_applied===false?'Deasserted':'Not applied'):(b.rts?'Enabled · port closed':'Disabled · port closed')]]);
    values('scannerStats',[['Received bytes',b.rx_bytes],['Valid frames',b.scan_count],['Idle test scans',b.idle_scan_count],['Invalid frames',b.invalid_frames],['Queue drops',b.dropped],['Last byte',fmt(b.last_rx_at)]]);
    if(scannerBaseline===null||b.idle_scan_count<scannerBaseline)scannerBaseline=b.idle_scan_count??0;
    const fresh=(b.idle_scan_count??0)>scannerBaseline&&!!b.last_idle_scan;
    $('scannerValue').textContent=fresh?b.last_idle_scan:'No new test barcode received';
    if(usable&&fresh&&lastModelScan!==b.idle_scan_count){lastModelScan=b.idle_scan_count;$('modelVerifySerial').value=b.last_idle_scan;verifyModel(b.last_idle_scan)}
    $('scannerTime').textContent=fresh?'Received: '+fmt(b.last_idle_scan_at)+' · '+(b.last_idle_framing||'Unknown framing'):'Expected: 123456789012';
    $('scannerRawAscii').textContent=online&&!running?(b.raw_idle_ascii||'No bytes received'):'Unavailable during production or disconnected display';
    $('scannerRawHex').textContent=online&&!running?(b.raw_idle_hex||'—'):'—';
    const result=$('scannerResult');
    const pass=fresh&&b.last_idle_scan==='123456789012';
    result.textContent=!usable?'TEST NOT READY':!fresh?'WAITING FOR SCAN':pass?(b.last_idle_framing==='CR/LF'?'PASS — SAMPLE MATCH':'PASS — SAMPLE MATCH (NO CR/LF)'):'RECEIVED — CUSTOM BARCODE';
    result.dataset.state=usable&&fresh?'ok':'neutral';
    $('scannerError').textContent=b.error||(fresh&&b.last_idle_framing!=='CR/LF'?'Scanner data received using supported idle-gap framing.':'');
}
$('scannerNewTest').onclick=()=>{scannerBaseline=latest?.barcode_scanner?.idle_scan_count??0;lastModelScan=null;$('modelVerifySerial').value='';clearModelPreview();renderScanner()};
function renderResults(){
    const m=latest?.result_monitor??{},saved=m.last_saved??{},good=online&&m.quality==='Good';
    const q=$('resultQuality');q.textContent=!online?'Stale · disconnected':m.quality??'Waiting for data';q.dataset.state=good?'ok':'error';
    values('resultCycle',[['Serial no',m.serial],['Master log',m.record_id],['Repeat no',m.repeat_no],['Association',m.association],['PLC command',m.command],['PC ACK',m.ack],['Command status',m.command_status],['Command error',m.error]]);
    values('resultSaved',[['Serial no',saved.serial],['Master log',saved.record_id],['Repeat no',saved.repeat_no],['Association',saved.type],['Saved at',saved.saved_at],['Request',saved.request]]);
    const fields=[['overall_result','Overall result'],['lh_result','LH press result'],['rh_result','RH press result'],['lh_press_position','LH press position (mm)'],['rh_press_position','RH press position (mm)'],['lh_press_load','LH press load (N)'],['rh_press_load','RH press load (N)']];
    const decode=(k,v)=>k.endsWith('_result')&&typeof v==='number'?({0:'0 · Not tested',1:'1 · OK',2:'2 · NOT OK'}[v]??String(v)+' · Unknown'):v;
    rows('resultValues',fields.map(([k,label])=>[label,good?decode(k,m.values?.[k]):'—',decode(k,saved.values?.[k])]));
    const configured=m.tags??[],previous=saved.tags??[];
    const names=[...new Set([...configured.map(t=>t.name),...previous.map(t=>t.name),...Object.keys(m.raw??{}),...Object.keys(saved.raw??{})])];
    const show=v=>Array.isArray(v)?v.join(', '):v;
    rows('resultRaw',names.map(k=>{
        const live=configured.find(t=>t.name===k),old=previous.find(t=>t.name===k),tag=live??old??{};
        return [tag.source&&tag.source!==k?k+' / '+tag.source:k,tag.address,tag.type?.toUpperCase(),tag.count,
                good?show(m.raw?.[k]):null,show(saved.raw?.[k])];
    }));
}
function render(){if(view==='resultData'){renderResults();return}if(view==='barcodeScanner'){renderScanner();return}if(view==='telegramData'){renderTelegram();return}if(!latest)return;const d=latest,m=d.probes?.metrics??{},r=d.resources??{},l=d.logger??{},b=d.barcode_scanner??{},s=d.telegram??{};if(view==='overview'){
$('engineCards').replaceChildren(card('PLC engine',plcHealth(d),num(d.poll_interval_ms,1)+' ms','Actual polling interval',d.read_healthy?'ok':d.tcp_connected?'neutral':'error'),card('Database',d.database_error?'Error':m.Database?.count?'Observed':'Idle',num(m.Database?.mean_ms)+' ms','Mean execution',d.database_error?'error':'neutral'),card('Display','Streaming',num(m.Display?.mean_ms)+' ms','Mean stream execution','ok'),card('Datalogger',l.error?'Error':l.state??'Waiting',num(l.written,0),'Samples written',l.error?'error':l.state==='recording'?'ok':'neutral'));
$('meters').replaceChildren(meter('CPU usage',r.system_cpu),meter('RAM usage',r.system_ram),meter('Disk usage',r.disk_total>0&&Number.isFinite(r.disk_free)?100*(1-r.disk_free/r.disk_total):null));
values('resources',[['Application CPU',Number.isFinite(r.process_cpu)?num(r.process_cpu,1)+'%':'—'],['Application RAM',mb(r.process_rss)],['Free disk',mb(r.disk_free)],['Network sent (total)',mb(r.network_sent)],['Network received (total)',mb(r.network_received)]]);
rows('probe',Object.entries(m).map(([k,v])=>[k,v.point,num(v.count,0),num(v.last_ms),num(v.mean_ms),num(v.min_ms),num(v.max_ms),num(v.errors,0)]));$('timingSummary').textContent='Overruns: '+num(d.poll_overruns,0)+' · Last 60 samples at 1 s';chart()
}else if(view==='communication'){
const health=d.group_quality;
const body=$('groupQuality');body.replaceChildren();
if(health){for(const [group,q] of Object.entries(health)){const tr=node('tr'),td=node('td'),status=node('span',q.quality.replaceAll('_',' '));status.className='diag-status';status.dataset.state=q.quality==='good'?'ok':q.quality==='invalid'?'error':'neutral';td.append(status);tr.append(node('td',group),node('td',q.address||'—'),td,node('td',val(q.read_ms)),node('td',val(q.age_ms)),node('td',q.last_success?new Date(q.last_success).toLocaleTimeString():'—'),node('td',q.error||'—'));body.append(tr)}}else{const tr=node('tr'),td=node('td','Group-level transaction quality is available in Real PLC mode.');td.colSpan=7;tr.append(td);body.append(tr)}
values('comm',[['Mode',d.mode],['TCP socket',d.mode==='SIMULATION ONLY'?'Not applicable':d.tcp_connected?'Connected':'Disconnected'],['PLC read health',plcHealth(d)],['Mapped PLC ready flag',d.mode==='REAL SLMP'?(s.plc_ready_flag==null?'Not mapped':s.plc_ready_flag?'True':'False'):'Not applicable'],['Control interlock',d.control_ready?'Ready':'Inhibited'],['PC write enable',d.writes_enabled?'Enabled':'Disabled'],['PLC error',d.error??'None reported'],['PC heartbeat counter',d.pc_heartbeat?.value],['PC heartbeat status',d.pc_heartbeat?.status],['PC heartbeat target (ms)',d.pc_heartbeat?.interval_ms],['Transport',d.ipc],['Database backend',d.database_backend],['Target poll (ms)',d.poll_target_ms],['Actual poll (ms)',d.poll_interval_ms],['Poll overruns',d.poll_overruns],['Command retries',d.command_retries],['ACK retries',d.ack_retries],['Restarts',d.simulator_restarts],['Database error',d.database_error??'None reported'],['Command error',d.command_error??'None reported']]);
values('services',[['Logger state',l.state],['Written samples',l.written],['Dropped samples',l.dropped],['Regular file',l.regular],['Critical file',l.critical],['Logger error',l.error??'None reported'],['Critical retention warning',l.critical_warning??'None reported'],['Barcode',d.barcode_workflow?.scanner_enabled&&d.barcode_workflow?.scanner_source==='plc'?(d.read_healthy?'PLC source':'PLC offline'):b.connected?'Connected':'Disconnected'],['Barcode dropped',b.dropped],['Barcode error',(d.barcode_workflow?.scanner_enabled&&d.barcode_workflow?.scanner_source==='plc'?d.plc_barcode_status?.error:b.error)??'None reported']]);
const rawPreview=(values,truncated)=>Array.isArray(values)?values.map(x=>typeof x==='boolean'?(x?'TRUE':'FALSE'):'0x'+Number(x).toString(16).toUpperCase().padStart(4,'0')).join(' ')+(truncated?' …':''):'—';
const receipts=(d.write_verification_history??[]).slice().reverse();
rows('receipts',receipts.map(v=>[v.time?new Date(v.time).toLocaleTimeString():'—',v.group,v.address,v.count,v.requested??'—',rawPreview(v.expected,v.preview_truncated),rawPreview(v.actual,v.preview_truncated),(v.verified?'VERIFIED':(v.status??'not verified').replaceAll('_',' ').toUpperCase())+(v.error?' · '+v.error:'')+(v.mismatches?.length?' · '+v.mismatches.map(x=>x.address+': '+x.expected+' → '+x.actual).join(', '):'')]));
if(!receipts.length){const tr=node('tr'),td=node('td','No operational writes recorded.');td.colSpan=8;tr.append(td);$('receipts').append(tr)}
}else if(view==='telegramData'){renderTelegram()
}else if(view==='trace')rows('events',(d.probes?.events??[]).slice(-50).reverse().map(e=>[e.engine,e.point,num(e.ms),e.error??'Completed',e.tracking_id]))}

let configReadResult=null,configReadBusy=false,configProfilesLoaded=false;
const configGroupLabels={calibration:'Calibration',setup:'System setup',trip_limits:'Trip limits'};
function clearConfigRead(){
    configReadResult=null;$('configReadRows').replaceChildren();$('configReadSources').replaceChildren();
    $('configReadStatus').textContent='Not checked';$('configReadStatus').dataset.state='neutral';$('configReadMessage').textContent='';
}
async function loadConfigProfiles(){
    if(configReadBusy||configProfilesLoaded)return;
    try{
        const d=await api('/api/diagnostics/configuration-profiles');
        const select=$('configReadProfile');select.replaceChildren();
        for(const name of d.profiles){const o=node('option',name);o.value=name;select.append(o)}
        configProfilesLoaded=true;$('configReadRun').disabled=!select.value;
        if(!select.value)$('configReadMessage').textContent='No saved download profiles.';
    }catch(e){$('configReadMessage').textContent=e.message}
}
function renderConfigRead(){
    const body=$('configReadRows');body.replaceChildren();
    if(!configReadResult)return;
    const filtered=configReadResult.rows.filter(r=>!$('configReadMismatch').checked||(!r.skipped&&r.match===false));
    if(!filtered.length){const tr=node('tr'),td=node('td','No mismatches');td.colSpan=9;tr.append(td);body.append(tr);return}
    const fragment=document.createDocumentFragment();
    for(const r of filtered){
        const tr=node('tr');
        for(const value of [configGroupLabels[r.group]||r.group,r.name===r.source?r.name:r.name+' / '+r.source,r.index??'—',r.address,r.type.toUpperCase(),r.initialized?r.source_value+' (initialized)':r.source_value,r.expected,r.actual])tr.append(node('td',String(value)));
        const td=node('td'),badge=node('span',r.skipped?'SKIPPED — NO FILE VALUE':r.match?'MATCH':'MISMATCH');badge.className='diag-status';badge.dataset.state=r.skipped?'neutral':r.match?'ok':'error';td.append(badge);tr.append(td);fragment.append(tr);
    }
    body.append(fragment);
}
$('configReadMismatch').onchange=renderConfigRead;
$('configReadProfile').onchange=clearConfigRead;$('configReadGroup').onchange=clearConfigRead;
$('configReadRun').onclick=async()=>{
    if(configReadBusy)return;
    clearConfigRead();configReadBusy=true;
    const button=$('configReadRun'),profile=$('configReadProfile'),group=$('configReadGroup'),status=$('configReadStatus');
    button.disabled=profile.disabled=group.disabled=true;status.textContent='Reading PLC…';
    const groups=group.value==='all'?['calibration','setup','trip_limits']:group.value==='setup_trip'?['setup','trip_limits']:[group.value];
    try{
        const d=await api('/api/diagnostics/configuration-readback','POST',{profile:profile.value,groups});
        configReadResult=d;const skipped=d.skipped??0,checked=d.checked??(d.total-skipped);status.textContent=d.mismatched?'MISMATCH':!checked?'NO VALUES COMPARED':skipped?'MATCHED AVAILABLE — SKIPPED TAGS':'ALL MATCHED';status.dataset.state=d.mismatched?'error':skipped||!checked?'neutral':'ok';
        $('configReadMessage').textContent=d.matched+' matched / '+d.mismatched+' mismatched / '+checked+' checked / '+skipped+' skipped / '+(d.initialized??0)+' initialized · '+d.mode+' · '+new Date(d.completed).toLocaleString();
        values('configReadSources',Object.entries(d.sources).map(([k,v])=>[configGroupLabels[k]||k,v]));renderConfigRead();
    }catch(e){status.textContent='READBACK FAILED';status.dataset.state='error';$('configReadMessage').textContent=e.message}
    finally{configReadBusy=false;button.disabled=profile.disabled=group.disabled=false}
};

function connection(){const el=$('connectionState');el.textContent=!online?'Connection lost · stale data':paused?'Paused · snapshot':'Live stream';el.dataset.state=!online?'error':paused?'neutral':'ok'}
for(const b of document.querySelectorAll('[data-view]'))b.onclick=()=>{view=b.dataset.view;for(const x of document.querySelectorAll('[data-view]'))x.setAttribute('aria-current',String(x===b));for(const id of ['overview','communication','telegramData','resultData','barcodeScanner','configurationReadback','trace','rawTCP'])$(id).hidden=id!==view;raw.visible(view==='rawTCP');if(view==='telegramData')loadTelegramMap();if(view==='configurationReadback')loadConfigProfiles();if(view==='barcodeScanner'){scannerBaseline=latest?.barcode_scanner?.idle_scan_count??0;lastModelScan=null;$('modelVerifySerial').value='';clearModelPreview()}render()};
$('filter').oninput=render;$('telegramGroup').onchange=render;$('telegramFormat').onchange=render;
$('pauseDiag').onclick=()=>{paused=!paused;$('pauseDiag').textContent=paused?'Resume display':'Pause display';$('pauseDiag').setAttribute('aria-pressed',String(paused));if(!paused){history.length=0;last=0}connection();render()};
window.addEventListener('storage',()=>{applyTheme();chart()});window.addEventListener('resize',chart);
subscribe(d=>{if(!online){online=true;connection()}if(paused)return;latest=d;if(d.map_revision!=null&&d.map_revision!==mapRevision){mapRevision=d.map_revision;mapRequest++;telegramMap=null;telegramMapError='';if(view==='telegramData')loadTelegramMap();if(view==='barcodeScanner'){lastModelScan=null;clearModelPreview()}}const now=performance.now();if(now-last>=1000||!history.length){history.push([d.poll_interval_ms,d.probes?.metrics?.PLC?.last_ms,d.poll_target_ms]);if(history.length>60)history.shift();last=now}if(now-rendered>=500||!rendered){render();rendered=now}},()=>{online=false;connection();history.length=0;last=0;if(latest){latest={...latest,read_healthy:false,tcp_connected:false,group_quality:latest.group_quality?Object.fromEntries(Object.entries(latest.group_quality).map(([g,q])=>[g,{...q,quality:q.quality==='not_configured'?'not_configured':'stale',error:'Display stream disconnected'}])):null};render()}});

try { const me=await api('/api/me');$('backup').hidden=!me.permissions.includes('backup');$('rawTCPButton').hidden=!me.permissions.includes('configure');$('configurationReadbackButton').hidden=!me.permissions.includes('configure'); } catch(e) { $('error').textContent=e.message; }
$('backup').onclick=async()=>{const b=$('backup');b.disabled=true;$('error').textContent='Creating backup…';try{const result=await api('/api/backup','POST',{});$('error').textContent='Backup created: '+result.file}catch(e){$('error').textContent=e.message}finally{b.disabled=false}};
