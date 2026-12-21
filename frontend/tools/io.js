import {$,api,node,applyTheme,warn} from '../common.js';
applyTheme();window.addEventListener('storage',applyTheme);$('closeTool').onclick=()=>window.close();
const groups=['DI','DO','AI','AO'],types=['boolean','int16','uint16','int32','uint32','real32'];
let latest=null,draft=[],closed=false,timer=null,saving=false;
const format=v=>typeof v==='number'&&Number.isFinite(v)?v.toLocaleString('en-US',{maximumFractionDigits:4}):'--';
function qualityLabel(quality){
    return quality==='stale'||quality==='unavailable'?'FEEDBACK UNAVAILABLE':String(quality||'unavailable').replaceAll('_',' ').toUpperCase();
}
function groupLabel(quality,connected){
    return quality==='not_configured'?'NOT CONFIGURED':!connected?'FEEDBACK UNAVAILABLE':qualityLabel(quality);
}
function ioReading(row,group,connected){
    const digital=group==='DI'||group==='DO';
    const quality=!connected?'stale':row.quality||'unavailable';
    const valid=quality==='good'&&(digital?typeof row.value==='boolean':typeof row.value==='number'&&Number.isFinite(row.value));
    const state=valid?(digital?(row.value?'on':'off'):'good'):(quality==='good'?'invalid':quality);
    return {state,valid,text:valid?(digital?(row.value?'ON':'OFF'):format(row.value)+(row.unit?' '+row.unit:'')):'--',
        raw:valid&&Array.isArray(row.raw)?row.raw.join(' / '):'--',
        description:valid?'Valid feedback':qualityLabel(state)};
}
function render(){
    const q=$('ioSearch').value.trim().toLowerCase(),health=$('ioHealth');
    health.textContent=latest?.connected?'● '+(latest.mode||'PLC')+' CONNECTED':'● '+(latest?.mode||'PLC')+' OFFLINE';health.dataset.state=latest?.connected?'ok':'error';
    for(const g of groups){
        const rows=latest?.groups?.[g]??[],visible=rows.filter(r=>(r.name+' '+r.address).toLowerCase().includes(q)),target=$( 'rows'+g),fragment=document.createDocumentFragment();
        $('count'+g).textContent=visible.length+' / '+rows.length+' channels'+(latest?.group_quality?.[g]?' · '+groupLabel(latest.group_quality[g].quality,latest.connected):'');
        for(const r of visible){
            const tr=node('tr'),label=node('td'),name=node('strong',r.name),addr=node('small',r.address);addr.className='io-address';label.append(name,addr);tr.append(label);
            const reading=ioReading(r,g,latest.connected);
            if(g==='DI'||g==='DO'){
                const td=node('td'),indicator=node('span',reading.text);indicator.className='io-indicator';indicator.dataset.state=reading.state;indicator.title=reading.description;indicator.setAttribute('aria-label',reading.valid?reading.text:reading.description);if(!reading.valid)indicator.dataset.feedback='unavailable';td.append(indicator);tr.append(td);
            }else{
                const raw=node('td',reading.raw);raw.className='io-raw';
                const value=node('td',reading.text);value.className='io-scaled';if(!reading.valid){for(const cell of [raw,value]){cell.dataset.feedback='unavailable';cell.title=reading.description;cell.setAttribute('aria-label',reading.description)}}tr.append(raw,value);
            }
            fragment.append(tr);
        }
        if(!visible.length){const tr=node('tr'),td=node('td',q?'No matching channels':'No mapped channels');td.colSpan=g==='DI'||g==='DO'?2:3;td.className='muted';tr.append(td);fragment.append(tr)}
        target.replaceChildren(fragment);
    }
}
async function poll(){try{latest=await api('/api/io','GET',undefined,AbortSignal.timeout(1500));$('error').textContent=''}catch(e){if(latest)latest={...latest,connected:false};else latest={connected:false,groups:{}};warn(e)}finally{if(!closed){render();timer=setTimeout(poll,500)}}}
$('ioSearch').oninput=render;
function edit(){
    const target=$('ioEditRows');target.replaceChildren();
    draft.forEach((r,i)=>{
        const tr=node('tr');
        for(const [k,choices] of [['group',groups],['name'],['address'],['type',types],['scale'],['offset'],['unit'],['word_order',['low_first','high_first']]]){
            const td=node('td'),el=node(choices?'select':'input');el.setAttribute('aria-label',k);
            if(choices)for(const v of choices)el.append(new Option(v,v));
            else if(k==='scale'||k==='offset'){el.type='number';el.step='any'}
            el.value=r[k];el.oninput=()=>{r[k]=k==='scale'||k==='offset'?(el.value===''?null:Number(el.value)):el.value};td.append(el);tr.append(td);
        }
        const td=node('td'),b=node('button','Remove');b.onclick=()=>{draft.splice(i,1);edit()};td.append(b);tr.append(td);target.append(tr);
    });$('addIO').disabled=draft.length>=512;
}
$('ioConfigure').onclick=async()=>{try{draft=await api('/api/io/config');$('ioConfigError').textContent='';edit();$('ioConfig').showModal()}catch(e){warn(e)}};
$('cancelIO').onclick=()=>{if(!saving)$('ioConfig').close()};
$('ioConfig').addEventListener('cancel',e=>{if(saving)e.preventDefault()});
$('addIO').onclick=()=>{if(draft.length<512){draft.push({group:'AI',name:'',address:'D1600',type:'real32',scale:1,offset:0,unit:'',word_order:'low_first'});edit();$('ioEditRows').lastElementChild.querySelector('input').focus()}};
$('saveIO').onclick=async()=>{if(saving)return;saving=true;const controls=[...$('ioConfig').querySelectorAll('input,select,button')],states=controls.map(c=>c.disabled);controls.forEach(c=>c.disabled=true);try{await api('/api/io/config','PUT',{rows:draft});$('ioConfig').close()}catch(e){$('ioConfigError').textContent=e.message}finally{saving=false;controls.forEach((c,i)=>c.disabled=states[i])}};
try{const user=await api('/api/me');$('ioConfigure').hidden=!user.permissions.includes('configure')}catch(e){warn(e)}
window.addEventListener('pagehide',()=>{closed=true;clearTimeout(timer)},{once:true});
await poll();
