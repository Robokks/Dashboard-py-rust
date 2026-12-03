import {createFaultPanel,bindFaultAck} from './fault-panel.js';
import {$,api,node,table,send,applyTheme,toggleTheme,subscribe} from './common.js';
import {createDisplayConfig} from './display-config.js';
import {createPressMimic} from './press-mimic.js';
const user=await api('/api/me').catch(()=>{location.replace('/login');throw Error('Login required')});
const profile=await api('/api/profile');
const renderFaultPanel=createFaultPanel($('faults'));
const tags=new Map(profile.tags.map(t=>[t.id,[t.id,t.label,t.unit]]));
$('clientName').textContent=profile.client;$('companyName').textContent=profile.company;$('rigTitle').textContent=profile.title;
const sealPress=profile.mimic_type==='seal_press';
$('legacyMimic').toggleAttribute('hidden',sealPress);
$('pressMimic').toggleAttribute('hidden',!sealPress);
if(!sealPress)profile.mimic.forEach((v,i)=>{$('mimic'+i).textContent=v;});
const press=sealPress?createPressMimic(document,profile.press_motion):null;
if(press)$('mimicCaption').textContent='Position feedback · simulation schematic';
let page='main',history=[],lastFault=[],lastRequest=0,popupKey=null,lastSequenceOn=false;
function card(parent,k,n,u){let a=node('div');a.className='card';a.dataset.key=k;let v=node('div','—');v.className='number';a.append(node('small',n),v,node('small',u));parent.append(a)}profile.overview.forEach(k=>card($('metrics'),...tags.get(k)));profile.details.forEach(t=>card($('details'),...t));
function duration(ms){const sec=Math.max(0,Math.floor(ms/1000));return [Math.floor(sec/3600),Math.floor(sec/60)%60,sec%60].map(v=>String(v).padStart(2,'0')).join(':')}
document.querySelectorAll('[data-key$="_ms"]').forEach(n=>n.lastElementChild.textContent='hh:mm:ss');
const children=new Map();
for(const button of document.querySelectorAll('[data-tool]')){
    if(!user.permissions.includes(button.dataset.permission)){button.hidden=true;continue}
    button.addEventListener('click',()=>{const tool=button.dataset.tool;const existing=children.get(tool);if(existing&&!existing.closed){existing.focus();return}const w=window.open('/tools/'+tool,'tool-'+tool,'popup,width=1180,height=780');if(w)children.set(tool,w);else $('error').textContent='Tool window could not open'});
}
for(const b of document.querySelectorAll('[role=tab]'))b.addEventListener('click',()=>{page=b.dataset.page;document.querySelectorAll('main>section').forEach(s=>s.classList.toggle('hidden',s.id!==page));document.querySelectorAll('[role=tab]').forEach(t=>t.setAttribute('aria-selected',String(t===b)));if(page==='trend')draw()});
bindFaultAck();$('exit').onclick=()=>$('fault').close();
$('faultConfig').hidden=!user.permissions.includes('configure');
$('faultConfig').onclick=()=>document.querySelector('[data-tool="fault"]').click();
$('fault').addEventListener('cancel',e=>{e.preventDefault();$('fault').close()});
$('submit').onclick=async()=>{if(await send('barcode',{serial:$('serial').value,part:$('part').value,model:$('model').value}))$('barcode').close();else $('barcodeError').textContent=$('error').textContent};
$('part').onkeydown=e=>{if(e.key==='Enter')$('serial').focus()};$('serial').onkeydown=e=>{if(e.key==='Enter')$('submit').click()};
$('barcode').addEventListener('cancel',e=>e.preventDefault());
$('theme').onclick=toggleTheme;applyTheme();
$('logout').onclick=async()=>{await api('/api/logout','POST',{});for(const w of children.values())w.close();location.replace('/login')};
$('closeApp').onclick=()=>{if(lastSequenceOn){$('error').textContent='Finish the running test before exiting.';return}for(const w of children.values())w.close();location.assign('/desktop/exit')};
window.addEventListener('pagehide',()=>{for(const w of children.values())w.close()});
function draw(){
    const c=$('chart'),r=c.getBoundingClientRect(),d=devicePixelRatio||1;if(!r.width||!r.height)return;
    c.width=r.width*d;c.height=r.height*d;const ctx=c.getContext('2d');ctx.scale(d,d);
    const left=45,right=r.width-16,top=16,bottom=r.height-35,w=right-left,h=bottom-top;
    const styles=getComputedStyle(document.body);ctx.font='12px system-ui';ctx.strokeStyle=styles.getPropertyValue('--line');ctx.fillStyle=styles.getPropertyValue('--muted');
    for(let i=0;i<=5;i++){const y=bottom-i*h/5;ctx.beginPath();ctx.moveTo(left,y);ctx.lineTo(right,y);ctx.stroke();ctx.fillText(String(i*20)+'%',4,y+4)}
    for(let i=0;i<=6;i++){const x=left+i*w/6;ctx.beginPath();ctx.moveTo(x,top);ctx.lineTo(x,bottom);ctx.stroke();ctx.fillText(String(-60+i*10)+'s',x-12,bottom+20)}
    const now=Date.now();for(const plot of trendPlots.filter(p=>p.enabled)){ctx.strokeStyle=plot.color;ctx.lineWidth=1.8;
    ctx.save();ctx.beginPath();ctx.rect(left,top,w,h);ctx.clip();ctx.beginPath();let started=false;for(const s of history){if(!Number.isFinite(s[plot.tag]))continue;const x=left+(s.displayTime-now+60000)*w/60000,y=bottom-(s[plot.tag]-plot.minimum)*h/(plot.maximum-plot.minimum);started?ctx.lineTo(x,y):ctx.moveTo(x,y);started=true}ctx.stroke();ctx.restore()}
}
let trendPlots=[];
const display=await createDisplayConfig(profile,user,plots=>{trendPlots=plots;$('trendLegend').replaceChildren();for(const p of plots.filter(p=>p.enabled)){const label=node('span',(p.alias||tags.get(p.tag)[1])+' · '+p.minimum+'–'+p.maximum+' '+tags.get(p.tag)[2]);label.style.borderLeft='4px solid '+p.color;$('trendLegend').append(label)}if(page==='trend')draw()});
function render(d){let s=d.telegram;if(!s.revision)return;lastSequenceOn=!!s.sequence_on;$('operatorName').textContent=user.name;let test=d.test||{},good=s.connected&&!d.error;press?.update(s,!!good);display.update(s,!!good);$('shiftName').textContent='Shift '+(test.shift||'—');$('machineMode').textContent='Mode · '+({0:'AUTO',2:'MANUAL',3:'MAINTENANCE'}[s.machine_mode]||'—');$('health').classList.toggle('online',!!good);$('health').textContent=good?'● Simulator online · '+d.database_backend.toUpperCase():'● Disconnected';document.querySelectorAll('[data-key]').forEach(n=>{let v=test[n.dataset.key]??s[n.dataset.key];n.querySelector('.number').textContent=!good?'STALE':typeof v==='number'?(n.dataset.key.endsWith('_ms')?duration(v):Number.isInteger(v)?String(v):v.toFixed(2)):v??'—'});let st=$('status');st.textContent=!good?'COMMUNICATION LOST':s.bench_status===2?'MACHINE FAULT':s.bench_status===0?'MACHINE IDLE':'STEP '+s.step+' — '+(profile.steps[s.step]||'RUNNING');st.style.background=!good?'#94a3b8':s.bench_status===2?'#fb7185':s.bench_status===0?'#f5c75c':'#42d9a0';$('interlock').textContent='INTERLOCK · '+(good?s.interlock_id?(profile.interlocks[s.interlock_id]||String(s.interlock_id)):'--':'UNKNOWN');table('result',profile.results.map(k=>[tags.get(k)[1],good?((typeof s[k]==='number'?Number(s[k].toFixed(2)):s[k])+' '+tags.get(k)[2]):'STALE']));if(!good&&$('fault').open)renderFaultPanel([],false);if(good){let f=s.faults.filter(v=>v!==-1);if(f.some(v=>!lastFault.includes(v))){$('faultActionStatus').textContent='';if($('barcode').open)$('barcode').close();if(!$('fault').open)$('fault').showModal()}renderFaultPanel(d.active_fault_details||[],true);if(!f.length&&lastFault.length&&$('fault').open)$('fault').close();lastFault=f;if(f.length||!s.sequence_on||s.pc_command!==1){if($('barcode').open)$('barcode').close()}else if(s.request_id!==lastRequest){lastRequest=s.request_id;['serial','part','model'].forEach(k=>$(k).value='');$('barcode').showModal();$('part').focus()}history.push({...s,displayTime:Date.now()});while(history.length&&history[0].displayTime<Date.now()-60000)history.shift()}if($('barcode').open){$('scanStatus').textContent=d.barcode_scanner?.connected?'Scanner connected':'Manual entry / scanner unavailable';for(let k of ['part','serial'])if(d.scanned?.[k]&&!$(k).value)$(k).value=d.scanned[k]}renderPopup(d);if(page==='trend')draw();}
$('instruction').addEventListener('cancel',e=>e.preventDefault());
function renderPopup(d){let p=d.popup,dlg=$('instruction');if(!p){if(dlg.open)dlg.close();$('popupMedia').replaceChildren();popupKey=null;return}if($('barcode').open||$('fault').open){if(dlg.open)dlg.close();popupKey=null;return}
let key=p.trigger+':'+p.value;if(popupKey!==key){if(dlg.open)dlg.close();popupKey=key;$('popupTitle').textContent=p.title;$('popupMessage').textContent=p.message;$('popupMessage').classList.toggle('blink',!!p.blink);$('popupMedia').replaceChildren();if(p.media){let el=node(/\.mp4$/i.test(p.media)?'video':'img');el.src=p.media;el.style.maxWidth='100%';if(el.tagName==='VIDEO'){el.controls=true;el.autoplay=true;el.loop=true}$('popupMedia').append(el)}$('popupStatus').textContent='';$('popupButtons').replaceChildren(...p.buttons.map(v=>{let b=node('button',v.label);b.onclick=async()=>{if(await send('popup_response',{id:p.id,button:v.label}))$('popupStatus').textContent='Response written to simulator; waiting for trigger change'};return b}));dlg.showModal()}table('popupValues',p.parameters.map(k=>[k,d.telegram[k]??'—']))}
subscribe(render,()=>{renderFaultPanel([],false);press?.stale();display.stale();$('health').textContent='Backend offline';$('health').classList.remove('online');$('status').textContent='COMMUNICATION LOST';$('status').style.background='#94a3b8';document.querySelectorAll('[data-key] .number').forEach(n=>n.textContent='STALE')});
if(press)setInterval(()=>press.watchdog(),250);
function clock(){$('clock').textContent=new Date().toLocaleString()}clock();setInterval(clock,1000);
