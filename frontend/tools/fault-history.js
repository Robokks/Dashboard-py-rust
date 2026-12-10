import {$,api,node} from '../common.js';
const stamp=value=>{const d=new Date(value);return Number.isFinite(d.getTime())?new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Kolkata',day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'}).format(d):'—'};
const display=v=>v===null||v===undefined||v===''?'—':typeof v==='boolean'?(v?'Yes':'No'):String(v);
export function bindFaultHistory(){
    const modal=$('faultHistoryDialog'),pageSize=100;let offset=0,more=false,generation=0;
    function details(row){
        const g=row.general||{};
        const items=[['Fault name',row.name],['Fault ID',row.fault_id],['Occurred (IST)',stamp(row.captured)],
            ['Cause',row.cause],['Remedy',row.remedy],['Operator',g.operator],['Shift',g.shift],
            ['Serial no.',g.serial],['Model',g.model],['Part no.',g.part],['Repeat no.',g.repeat_no],
            ['Machine mode',g.mode],['Bench status',g.bench_status],['Sequence running',g.sequence_on],['PLC step',g.step],
            ['Definition source',row.definition_source]];
        $('fhDetails').replaceChildren(...items.flatMap(([k,v])=>[node('dt',k),node('dd',display(v))]));
    }
    async function load(){
        const current=++generation;more=false;$('fhNext').disabled=true;$('fhPrevious').disabled=true;
        $('fhStatus').textContent='Loading fault history…';$('fhRows').replaceChildren();$('fhDetails').replaceChildren();$('fhPage').textContent='';
        try{
            const params=new URLSearchParams({offset:String(offset),limit:String(pageSize),from_date:$('fhFrom').value,to_date:$('fhTo').value});
            const result=await api('/api/fault-history?'+params);
            if(current!==generation)return;
            more=result.has_more;
            for(const row of result.rows){
                const tr=node('tr'),g=row.general||{};
                for(const v of [stamp(row.captured),row.fault_id,row.name,g.operator,g.shift,g.serial])tr.append(node('td',display(v)));
                const cell=node('td'),button=node('button','View');button.type='button';button.onclick=()=>details(row);cell.append(button);tr.append(cell);$('fhRows').append(tr);
            }
            $('fhStatus').textContent=result.rows.length?'Most recent faults first. Select View for general details.':'No fault records found.';
            $('fhPage').textContent='Page '+(Math.floor(offset/pageSize)+1);
            if(result.rows.length)details(result.rows[0]);
        }catch(e){if(current===generation)$('fhStatus').textContent=e.message||'Unable to load fault history';}
        finally{if(current===generation){$('fhPrevious').disabled=offset===0;$('fhNext').disabled=!more;}}
    }
    $('faultHistory').onclick=()=>{offset=0;modal.showModal();load()};
    $('fhClose').onclick=()=>modal.close();
    $('fhFilters').onsubmit=e=>{e.preventDefault();offset=0;load()};
    $('fhPrevious').onclick=()=>{if(offset>=pageSize){offset-=pageSize;load()}};
    $('fhNext').onclick=()=>{if(more){offset+=pageSize;load()}};
    modal.addEventListener('close',()=>{generation++});
}
