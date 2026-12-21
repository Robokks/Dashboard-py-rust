import {$,api,node} from './common.js';
import {engineeringReading} from './engineering-trend.js?v=3';
const empty=()=>({tag:'',alias:'',minimum:null,maximum:null,decimals:2,background:'#163c35',text_color:'#8ee3b3'});
const duration=ms=>{const s=Math.max(0,Math.floor(ms/1000));return [Math.floor(s/3600),Math.floor(s/60)%60,s%60].map(v=>String(v).padStart(2,'0')).join(':')};
const colors=['#2686c8','#198754','#d97706','#9b59b6','#dc5264','#178d94'];
export async function createDisplayConfig(profile,user,onTrend){
    const tags=new Map();
    const state={digital:{pages:[{name:'Page 1',slots:Array.from({length:25},empty)}]},trend:{x_axis:'time',plots:[],y_axes:{}}};
    const optionLabel=t=>t.label+(t.unit?' ('+t.unit+')':'')+' ['+t.id+']'+(Number.isInteger(t.index)?' · Word '+t.index:'');
    let page=0,draft=null,kind='digital',editPage=0,latest={},good=false,faultGood=true,activeFault=false,saving=false,ready=false,mapEditStale=false;
    const grid=$('digitalgrid'),dlg=$('displayConfig');
    function options(el,items,index){el.replaceChildren(...items.map((p,i)=>new Option(p.name,String(i))));el.value=String(index)}
    for(let i=0;i<25;i++){const c=node('div');c.className='card digital-indicator';const title=node('div');title.className='digital-name';const v=node('strong','—');v.className='digital-value';const u=node('small');u.className='digital-unit';c.append(title,v,u);grid.append(c)}
    function render(){
        state.digital.pages[page].slots.forEach((slot,i)=>{
            const c=grid.children[i],t=tags.get(slot.tag),v=slot.tag==='bench_status'&&Object.hasOwn(latest,'plc_bench_status_code')?latest.plc_bench_status_code:slot.tag==='machine_mode'&&Object.hasOwn(latest,'plc_machine_mode_code')?latest.plc_machine_mode_code:latest[slot.tag];let status='unassigned',text='—';
            c.querySelector('.digital-name').textContent=slot.alias||t?.label||'Unassigned';
            const unit=slot.tag==='bench_status'&&good?({0:'IDLE',1:'RUN',2:'FAULT',3:'E-STOP'}[latest.bench_status]||'Unknown'):slot.tag==='machine_mode'&&good?({0:'AUTO',2:'MANUAL',3:'MAINTENANCE'}[latest.machine_mode]||'Unknown'):slot.tag.endsWith('_ms')?'hh:mm:ss':t?.unit??'';
            c.style.setProperty('--indicator-bg',slot.background);
            c.style.setProperty('--indicator-fg',slot.text_color);
            if(slot.tag){
                if(!good){status='stale';text='--'}
                else if(v==null||(typeof v==='number'&&!Number.isFinite(v))||typeof v==='object'){status='missing'}
                else if(typeof v==='number'){
                    const reading=engineeringReading(v,slot.minimum,slot.maximum,true,slot.decimals);
                    status=reading.state;text=slot.tag.endsWith('_ms')?duration(v):reading.text;
                }
                else {status='normal';text=typeof v==='boolean'?(v?'ON':'OFF'):String(v)}
            }
            const limitLabel=status==='below'?'LOW LIMIT':status==='above'?'HIGH LIMIT':'';
            c.querySelector('.digital-unit').textContent=[unit,limitLabel].filter(Boolean).join(' · ');
            c.dataset.state=status;c.querySelector('.digital-value').textContent=text;
            c.title=slot.tag?slot.tag+' · Signal min: '+(slot.minimum??'Off')+' · Signal max: '+(slot.maximum??'Off')+
                (limitLabel?' · '+limitLabel:''):'Unassigned';
        });
        const h=$('digitalHealth');h.textContent=!good?'COMMUNICATION LOST · VALUES UNAVAILABLE':latest.bench_status===3?'EMERGENCY STOP':latest.bench_status===2?'MACHINE FAULT':latest.bench_status===1?'TEST RUNNING':latest.bench_status===0?'SYSTEM ONLINE · IDLE':'MACHINE STATUS UNAVAILABLE';const faultNotice=$('digitalFaultArrayStatus');faultNotice.hidden=faultGood&&!activeFault&&good;faultNotice.dataset.state=good&&faultGood?'active':'stale';faultNotice.textContent=!good||!faultGood?'FAULT ARRAY FEEDBACK UNAVAILABLE':'ACTIVE FAULTS · See Fault Viewer';
        h.dataset.state=!good?'stale':latest.bench_status===3||latest.bench_status===2?'fault':latest.bench_status===1?'running':latest.bench_status===0?'idle':'stale';
    }
    function refresh(){page=Math.min(page,state.digital.pages.length-1);options($('digitalPage'),state.digital.pages,page);render();onTrend(state.trend.plots,state.trend.x_axis,tags,state.trend.y_axes||{})}
    $('digitalPage').onchange=()=>{page=Number($('digitalPage').value);render()};
    function input(row,key,type='text'){
        const el=node(type==='select'?'select':'input');el.setAttribute('aria-label',key);
        if(type==='select'){if(kind==='digital')el.append(new Option('Unassigned',''));for(const t of tags.values())el.append(new Option(optionLabel(t),t.id));}
        else {el.type=type;if(type==='number'){el.step=key==='decimals'?'1':'any';if(key==='decimals'){el.min='0';el.max='6'}}if(key==='alias')el.maxLength=100;}
        if(type==='checkbox')el.checked=row[key];else el.value=row[key]??'';
        el.oninput=()=>{row[key]=type==='checkbox'?el.checked:type==='number'?(el.value===''?null:Number(el.value)):el.value};return el
    }
    function editTrendAxes(){
        const units=[...new Set(draft.plots.map(plot=>tags.get(plot.tag)?.unit||''))];
        const axes=draft.y_axes||{};
        draft.y_axes=Object.fromEntries(Object.entries(axes).filter(([unit])=>units.includes(unit)));
        const rows=$('trendYAxes');
        rows.replaceChildren();
        for(const unit of units){
            const title=unit||'No unit';
            const group=node('div');group.className='trend-axis';
            const name=node('strong',title);
            const mode=node('select');
            mode.setAttribute('aria-label','Y scale mode for '+title);
            mode.append(new Option('Auto','auto'),new Option('Manual','manual'));
            const manual=Object.hasOwn(draft.y_axes,unit);
            mode.value=manual?'manual':'auto';
            const bounds=manual?draft.y_axes[unit]:{minimum:null,maximum:null};
            const inputs=['minimum','maximum'].map(key=>{
                const label=node('label',key==='minimum'?'Y min':'Y max'), el=node('input');
                el.type='number';el.step='any';el.value=bounds[key]??'';el.disabled=!manual;
                el.setAttribute('aria-label','Y '+key+' for '+title);
                el.oninput=()=>{bounds[key]=el.value===''?null:Number(el.value)};
                label.append(el);group.append(label);return el;
            });
            mode.onchange=()=>{
                if(mode.value==='manual')Object.defineProperty(draft.y_axes,unit,{value:bounds,writable:true,enumerable:true,configurable:true});
                else delete draft.y_axes[unit];
                inputs.forEach(el=>el.disabled=mode.value!=='manual');
            };
            group.prepend(name,mode);rows.append(group);
        }
    }
    function editor(){
        const isDigital=kind==='digital';
        $('digitalEditControls').hidden=!isDigital;$('trendEditControls').hidden=isDigital;
        $('displayConfigTitle').textContent=isDigital?'Digital parameter configuration':'Trend parameter configuration';
        $('displayConfigNote').textContent=isDigital?'25 slots per page. Parameters from the active PLC Telegram map. Limits change indicator colour only.':'All enabled signals share one chart. Set Auto or Manual Y display ranges by unit. Optional signal limits below control red, independently of the Y range.';
        if(isDigital){options($('editDisplayPage'),draft.pages,editPage);$('editPageName').value=draft.pages[editPage].name;$('addDisplayPage').disabled=draft.pages.length>=10;$('removeDisplayPage').disabled=draft.pages.length<=1}
        else {
            $('trendXAxis').value=draft.x_axis;
            editTrendAxes();
            const selected=new Set(draft.plots.map(p=>p.tag));
            $('trendAvailable').replaceChildren(...[...tags.values()].filter(t=>!selected.has(t.id)).map(t=>new Option(optionLabel(t),t.id)));
            $('trendSelected').replaceChildren(...draft.plots.map(p=>new Option((p.alias||tags.get(p.tag)?.label||p.tag)+' ['+p.tag+']',p.tag)));
            $('addTrendPlot').disabled=draft.plots.length>=12||!$('trendAvailable').options.length;
            $('removeTrendPlot').disabled=!draft.plots.length;
        }
        const keys=isDigital?[['tag','select'],['alias','text'],['minimum','number'],['maximum','number'],['decimals','number'],['background','color'],['text_color','color']]:[['alias','text'],['limit_minimum','number'],['limit_maximum','number'],['color','color'],['enabled','checkbox']];
        const labels=isDigital?['Slot','Parameter','Alias','Signal min','Signal max','Precision','Background','Text']:['Plot','Parameter','Alias','Signal low limit','Signal high limit','Colour','Show'];
        const head=node('tr');for(const label of labels)head.append(node('th',label));$('displayEditHead').replaceChildren(head);
        $('displayEditRows').replaceChildren();
        const list=isDigital?draft.pages[editPage].slots:draft.plots;
        list.forEach((row,i)=>{const tr=node('tr');tr.append(node('td',i+1));if(!isDigital)tr.append(node('td',tags.get(row.tag)?.label||row.tag));for(const [key,type] of keys){const td=node('td');td.append(input(row,key,type));tr.append(td)}
            $('displayEditRows').append(tr);
        });
    }
    async function open(k){if(!ready||saving)return;try{const [catalog,current]=await Promise.all([api('/api/display-parameters'),api('/api/display/'+k)]);tags.clear();for(const t of catalog)tags.set(t.id,t);state[k]=current;kind=k;draft=structuredClone(current);mapEditStale=false;editPage=Math.min(page,state.digital.pages.length-1);$('displayConfigError').textContent='';editor();dlg.showModal()}catch(e){$('error').textContent='Display parameters unavailable: '+e.message}}
    $('digitalConfigure').onclick=()=>open('digital');$('trendConfigure').onclick=()=>open('trend');
    $('editDisplayPage').onchange=()=>{editPage=Number($('editDisplayPage').value);editor()};
    $('editPageName').oninput=()=>{draft.pages[editPage].name=$('editPageName').value;$('editDisplayPage').selectedOptions[0].textContent=$('editPageName').value};
    $('addDisplayPage').onclick=()=>{if(draft.pages.length>=10)return;let i=1;while(draft.pages.some(p=>p.name.trim().toLowerCase()==='page '+i))i++;draft.pages.push({name:'Page '+i,slots:Array.from({length:25},empty)});editPage=draft.pages.length-1;editor()};
    $('removeDisplayPage').onclick=()=>{if(draft.pages.length<=1)return;draft.pages.splice(editPage,1);editPage=Math.min(editPage,draft.pages.length-1);editor()};
    $('trendXAxis').onchange=()=>{draft.x_axis=$('trendXAxis').value};
    $('addTrendPlot').onclick=()=>{if(draft.plots.length>=12)return;const chosen=[...$('trendAvailable').selectedOptions];const add=(chosen.length?chosen:[$('trendAvailable').options[0]]).filter(Boolean).slice(0,12-draft.plots.length);for(const option of add){const tag=tags.get(option.value);draft.plots.push({tag:option.value,alias:'',minimum:0,maximum:100,limit_minimum:null,limit_maximum:null,color:colors[draft.plots.length%colors.length],enabled:true})}editor()};
    $('removeTrendPlot').onclick=()=>{const chosen=new Set([...$('trendSelected').selectedOptions].map(o=>o.value));if(!chosen.size&&draft.plots.length)chosen.add(draft.plots.at(-1).tag);draft.plots=draft.plots.filter(p=>!chosen.has(p.tag));editor()};
    $('trendAvailable').ondblclick=()=>$('addTrendPlot').click();$('trendSelected').ondblclick=()=>$('removeTrendPlot').click();
    $('cancelDisplayConfig').onclick=()=>{if(!saving)dlg.close()};
    dlg.addEventListener('cancel',e=>{if(saving)e.preventDefault()});
    $('saveDisplayConfig').onclick=async()=>{if(saving)return;if(mapEditStale){$('displayConfigError').textContent='Tag map changed. Close and reopen this editor before saving.';return}saving=true;const controls=[...dlg.querySelectorAll('button,input,select')];const previous=controls.map(c=>c.disabled);controls.forEach(c=>c.disabled=true);try{state[kind]=await api('/api/display/'+kind,'PUT',draft);refresh();dlg.close()}catch(e){$('displayConfigError').textContent=e.message}finally{saving=false;controls.forEach((c,i)=>c.disabled=previous[i])}};
    try{const [catalog,digital,trend]=await Promise.all([api('/api/display-parameters'),api('/api/display/digital'),api('/api/display/trend')]);for(const t of catalog)tags.set(t.id,t);state.digital=digital;state.trend=trend;ready=true}catch(e){$('error').textContent='Display settings unavailable: '+e.message}
    $('digitalConfigure').hidden=!ready||!user.permissions.includes('configure');$('trendConfigure').hidden=$('digitalConfigure').hidden;
    refresh();
    async function reload(){
        try{
            const [catalog,digital,trend]=await Promise.all([api('/api/display-parameters'),api('/api/display/digital'),api('/api/display/trend')]);
            tags.clear();for(const t of catalog)tags.set(t.id,t);
            state.digital=digital;state.trend=trend;ready=true;refresh();
            if(dlg.open){mapEditStale=true;$('displayConfigError').textContent='Tag map changed. Close and reopen this editor before saving.'}
            return true;
        }catch(e){$('error').textContent='Could not refresh display parameters: '+e.message;return false}
    }
    return {reload,update(s,online,faultAvailable=true,faultActive=false){latest=s;good=online;faultGood=faultAvailable;activeFault=faultActive;render()},stale(){good=false;render()},plots(){return state.trend.plots.filter(p=>p.enabled)}};
}
