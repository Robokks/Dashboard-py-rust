import {$,api,node} from '../common.js';
const stamp=value=>{const d=new Date(value);return Number.isFinite(d.getTime())?new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Kolkata',day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'}).format(d):'—'};
const duration=v=>v===null||v===undefined?'—':Math.floor(v/3600)+'h '+Math.floor(v%3600/60)+'m '+Math.floor(v%60)+'s';
const display=v=>v===null||v===undefined||v===''?'—':typeof v==='boolean'?(v?'Yes':'No'):String(v);
export function bindFaultHistory(){
    const modal=$('faultHistoryDialog'),pageSize=100;let offset=0,more=false,generation=0;
    function details(row){
        const g=row.general||{};
        const items=[['Fault name',row.name],['Fault ID',row.fault_id],['Occurred (IST)',stamp(row.captured)],['Cleared (IST)',stamp(row.cleared||'')],['Time to clear',duration(row.duration_s)],['Status',row.status],['Feedback gap',row.uncertain?'Yes — duration uncertain':'No recorded gap'],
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
                for(const v of [stamp(row.captured),stamp(row.cleared||''),duration(row.duration_s),row.status,row.fault_id,row.name,g.operator,g.shift,g.serial])tr.append(node('td',display(v)));
                const cell=node('td'),button=node('button','View');button.type='button';button.onclick=()=>details(row);cell.append(button);tr.append(cell);$('fhRows').append(tr);
            }
            $('fhStatus').textContent=result.rows.length?'Most recent faults first. Select View for general details.':'No fault records found.';
            $('fhPage').textContent='Page '+(Math.floor(offset/pageSize)+1);
            if(result.rows.length)details(result.rows[0]);
        }catch(e){if(current===generation)$('fhStatus').textContent=e.message||'Unable to load fault history';}
        finally{if(current===generation){$('fhPrevious').disabled=offset===0;$('fhNext').disabled=!more;}}
    }
    let analysisGeneration=0;
    function resetAnalysis(){analysisGeneration++;$('fhAnalysisPanel').hidden=true;$('fhAnalysisRows').replaceChildren();}
    $('fhAnalysis').onclick=async()=>{
        const current=++analysisGeneration;
        $('fhAnalysisPanel').hidden=false;$('fhAnalysisStatus').textContent='Loading analysis…';$('fhAnalysisRows').replaceChildren();
        try{
            const params=new URLSearchParams({from_date:$('fhFrom').value,to_date:$('fhTo').value});
            const a=await api('/api/fault-analysis?'+params);
            if(current!==analysisGeneration)return;
            $('fhAnalysisStatus').textContent='Occurrences: '+a.total+' | Cleared: '+a.closed+' | Open/unconfirmed: '+a.open+' | Legacy unknown: '+a.unknown+' | Uncertain: '+a.uncertain+' | Cumulative observed duration: '+duration(a.total_s)+' | Mean time to clear: '+duration(a.avg_s);
            for(const g of a.groups){
                const tr=node('tr'),bar=node('progress');bar.max=Math.max(1,a.total);bar.value=g.count;
                const cell=node('td');cell.append(bar,node('span',' '+(a.total?100*g.count/a.total:0).toFixed(1)+'%'));
                tr.append(node('td',g.name+' (#'+g.fault_id+')'),node('td',g.count),cell);
                for(const v of [g.closed,g.open,duration(g.total_s),duration(g.avg_s),duration(g.max_s)])tr.append(node('td',display(v)));
                $('fhAnalysisRows').append(tr);
            }
        }catch(e){if(current===analysisGeneration)$('fhAnalysisStatus').textContent=e.message||'Unable to load analysis';}
    };
    $('faultHistory').onclick=()=>{offset=0;resetAnalysis();modal.showModal();load()};
    $('fhClose').onclick=()=>modal.close();
    $('fhFilters').onsubmit=e=>{e.preventDefault();offset=0;resetAnalysis();load()};
    $('fhPrevious').onclick=()=>{if(offset>=pageSize){offset-=pageSize;load()}};
    $('fhNext').onclick=()=>{if(more){offset+=pageSize;load()}};
    modal.addEventListener('close',()=>{generation++;resetAnalysis()});
}
