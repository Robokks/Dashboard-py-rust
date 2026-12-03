import {$,api,node} from './common.js';
const empty=()=>({tag:'',alias:'',minimum:null,maximum:null,decimals:2});
const duration=ms=>{const s=Math.max(0,Math.floor(ms/1000));return [Math.floor(s/3600),Math.floor(s/60)%60,s%60].map(v=>String(v).padStart(2,'0')).join(':')};
const colors=['#2686c8','#198754','#d97706','#9b59b6','#dc5264','#178d94'];
export async function createDisplayConfig(profile,user,onTrend){
    const tags=new Map(profile.tags.map(t=>[t.id,t]));
    const state={digital:{pages:[{name:'Page 1',slots:Array.from({length:25},(_,i)=>({...empty(),tag:profile.digital[i]??''}))}]},trend:{plots:profile.trend.map(p=>({tag:p.tag,alias:'',minimum:0,maximum:p.max,color:p.color,enabled:true}))}};
    let page=0,draft=null,kind='digital',editPage=0,latest={},good=false,saving=false,ready=false;
    const grid=$('digitalgrid'),dlg=$('displayConfig');
    function options(el,items,index){el.replaceChildren(...items.map((p,i)=>new Option(p.name,String(i))));el.value=String(index)}
    for(let i=0;i<25;i++){const c=node('div');c.className='card digital-indicator';const title=node('div');title.className='digital-name';const v=node('strong','—');v.className='digital-value';const u=node('small');u.className='digital-unit';c.append(title,v,u);grid.append(c)}
    function render(){
        state.digital.pages[page].slots.forEach((slot,i)=>{
            const c=grid.children[i],t=tags.get(slot.tag),v=latest[slot.tag];let status='unassigned',text='—';
            c.querySelector('.digital-name').textContent=slot.alias||t?.label||'Unassigned';
            c.querySelector('.digital-unit').textContent=slot.tag.endsWith('_ms')?'hh:mm:ss':t?.unit??'';
            if(slot.tag){
                if(!good){status='stale';text='STALE'}
                else if(v==null||(typeof v==='number'&&!Number.isFinite(v))||typeof v==='object'){status='missing'}
                else {status='normal';text=typeof v==='number'?(slot.tag.endsWith('_ms')?duration(v):v.toFixed(slot.decimals)):typeof v==='boolean'?(v?'ON':'OFF'):String(v);
                    if(typeof v==='number'&&((slot.minimum!==null&&v<slot.minimum)||(slot.maximum!==null&&v>slot.maximum)))status='limit';
                }
            }
            c.dataset.state=status;c.querySelector('.digital-value').textContent=text;
            c.title=slot.tag?slot.tag+(status==='limit'?' · Outside display limits':''):'Unassigned';
        });
        const h=$('digitalHealth');h.textContent=!good?'COMMUNICATION LOST · VALUES STALE':latest.bench_status===2?'MACHINE FAULT':latest.bench_status===1?'TEST RUNNING':'SYSTEM ONLINE · IDLE';
        h.dataset.state=!good?'stale':latest.bench_status===2?'fault':latest.bench_status===1?'running':'idle';
    }
    function refresh(){page=Math.min(page,state.digital.pages.length-1);options($('digitalPage'),state.digital.pages,page);render();onTrend(state.trend.plots)}
    $('digitalPage').onchange=()=>{page=Number($('digitalPage').value);render()};
    function input(row,key,type='text'){
        const el=node(type==='select'?'select':'input');el.setAttribute('aria-label',key);
        if(type==='select'){if(kind==='digital')el.append(new Option('Unassigned',''));for(const t of tags.values())el.append(new Option(t.label+' ['+t.id+']',t.id));}
        else {el.type=type;if(type==='number'){el.step=key==='decimals'?'1':'any';if(key==='decimals'){el.min='0';el.max='6'}}if(key==='alias')el.maxLength=100;}
        if(type==='checkbox')el.checked=row[key];else el.value=row[key]??'';
        el.oninput=()=>{row[key]=type==='checkbox'?el.checked:type==='number'?(el.value===''?null:Number(el.value)):el.value};return el
    }
    function editor(){
        const isDigital=kind==='digital';
        $('digitalEditControls').hidden=!isDigital;$('trendEditControls').hidden=isDigital;
        $('displayConfigTitle').textContent=isDigital?'Digital parameter configuration':'Trend parameter configuration';
        $('displayConfigNote').textContent=isDigital?'25 slots per page. Limits change indicator colour only, never PLC faults.':'Choose signals, individual scales and colours. The shared chart shows each plot as a percentage of its configured range.';
        if(isDigital){options($('editDisplayPage'),draft.pages,editPage);$('editPageName').value=draft.pages[editPage].name;$('addDisplayPage').disabled=draft.pages.length>=10;$('removeDisplayPage').disabled=draft.pages.length<=1}
        else $('addTrendPlot').disabled=draft.plots.length>=12;
        const keys=isDigital?[['tag','select'],['alias','text'],['minimum','number'],['maximum','number'],['decimals','number']]:[['tag','select'],['alias','text'],['minimum','number'],['maximum','number'],['color','color'],['enabled','checkbox']];
        const labels=isDigital?['Slot','Parameter','Alias','Min','Max','Decimals']:['Plot','Parameter','Alias','Y min','Y max','Colour','Show','Action'];
        const head=node('tr');for(const label of labels)head.append(node('th',label));$('displayEditHead').replaceChildren(head);
        $('displayEditRows').replaceChildren();
        const list=isDigital?draft.pages[editPage].slots:draft.plots;
        list.forEach((row,i)=>{const tr=node('tr');tr.append(node('td',i+1));for(const [key,type] of keys){const td=node('td');td.append(input(row,key,type));tr.append(td)}
            if(!isDigital){const td=node('td'),b=node('button','Remove');b.onclick=()=>{draft.plots.splice(i,1);editor()};td.append(b);tr.append(td)}
            $('displayEditRows').append(tr);
        });
    }
    function open(k){if(!ready||saving)return;kind=k;draft=structuredClone(state[k]);editPage=page;$('displayConfigError').textContent='';editor();dlg.showModal()}
    $('digitalConfigure').onclick=()=>open('digital');$('trendConfigure').onclick=()=>open('trend');
    $('editDisplayPage').onchange=()=>{editPage=Number($('editDisplayPage').value);editor()};
    $('editPageName').oninput=()=>{draft.pages[editPage].name=$('editPageName').value;$('editDisplayPage').selectedOptions[0].textContent=$('editPageName').value};
    $('addDisplayPage').onclick=()=>{if(draft.pages.length>=10)return;let i=1;while(draft.pages.some(p=>p.name.trim().toLowerCase()==='page '+i))i++;draft.pages.push({name:'Page '+i,slots:Array.from({length:25},empty)});editPage=draft.pages.length-1;editor()};
    $('removeDisplayPage').onclick=()=>{if(draft.pages.length<=1)return;draft.pages.splice(editPage,1);editPage=Math.min(editPage,draft.pages.length-1);editor()};
    $('addTrendPlot').onclick=()=>{if(draft.plots.length>=12)return;draft.plots.push({tag:profile.tags[0].id,alias:'',minimum:0,maximum:100,color:colors[draft.plots.length%colors.length],enabled:true});editor()};
    $('cancelDisplayConfig').onclick=()=>{if(!saving)dlg.close()};
    dlg.addEventListener('cancel',e=>{if(saving)e.preventDefault()});
    $('saveDisplayConfig').onclick=async()=>{if(saving)return;saving=true;const controls=[...dlg.querySelectorAll('button,input,select')];const previous=controls.map(c=>c.disabled);controls.forEach(c=>c.disabled=true);try{state[kind]=await api('/api/display/'+kind,'PUT',draft);refresh();dlg.close()}catch(e){$('displayConfigError').textContent=e.message}finally{saving=false;controls.forEach((c,i)=>c.disabled=previous[i])}};
    try{const [digital,trend]=await Promise.all([api('/api/display/digital'),api('/api/display/trend')]);state.digital=digital;state.trend=trend;ready=true}catch(e){$('error').textContent='Display settings unavailable: '+e.message}
    $('digitalConfigure').hidden=!ready||!user.permissions.includes('configure');$('trendConfigure').hidden=$('digitalConfigure').hidden;
    refresh();
    return {update(s,online){latest=s;good=online;render()},stale(){good=false;render()},plots(){return state.trend.plots.filter(p=>p.enabled)}};
}
