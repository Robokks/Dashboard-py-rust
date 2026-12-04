import {applicationSession} from './session.js';
import {$,api,node,table,warn,send,download,fill,applyTheme,subscribe} from '../common.js';
applyTheme();window.addEventListener('storage',applyTheme);$('closeTool').onclick=()=>window.close();
let rows=[],reportId=null;
async function load(){try{rows=await api('/api/reports');fill('reportYear',rows.map(r=>r.started.slice(0,4)),'All years');reportSelect()}catch(e){warn(e)}}
function reportSelect(){
 let r=rows.filter(x=>!$('reportYear').value||x.started.slice(0,4)===$('reportYear').value);
 fill('reportMonth',r.map(x=>x.started.slice(5,7)),'All months');
 r=r.filter(x=>!$('reportMonth').value||x.started.slice(5,7)===$('reportMonth').value);
 let byModel=$('reportMethod').value==='model';$('modelFilters').hidden=!byModel;$('serialFilter').hidden=byModel;
 if(byModel){fill('reportModel',r.map(x=>x.model||'(No model)'));r=r.filter(x=>(x.model||'(No model)')===$('reportModel').value);fill('reportDate',r.map(x=>x.started.slice(0,10)));r=r.filter(x=>x.started.slice(0,10)===$('reportDate').value);fill('reportSerial',r.map(x=>x.serial));r=r.filter(x=>x.serial===$('reportSerial').value)}
 else {r=r.filter(x=>x.serial.toLowerCase()===$('search').value.trim().toLowerCase())}
 $('reportRepeat').replaceChildren(...r.map(x=>new Option(x.repeat_no+' · '+x.started.slice(0,10),x.id)));
 reportId=null;$('reportHint').textContent=r.length?'Select repeat and Display.':'No matching tests';$('generalReport').replaceChildren();$('reportData').replaceChildren();
}
['reportYear','reportMonth','reportMethod','reportModel','reportDate','reportSerial','search'].forEach(k=>$(k).oninput=reportSelect);
$('reportRepeat').onchange=()=>{reportId=null;$('reportHint').textContent='Click Display';$('generalReport').replaceChildren();$('reportData').replaceChildren()};
$('displayReport').onclick=async()=>{let id=$('reportRepeat').value;if(!id)return;try{let d=await api('/api/reports/'+id);reportId=id;$('reportHint').textContent='Loaded test';table('generalReport',Object.entries(d.general));$('reportData').replaceChildren(...d.report.flatMap((row,i)=>Object.entries(row).map(([k,v])=>{let tr=node('tr');tr.append(node('td',i+1),node('td',k),node('td',typeof v==='object'?JSON.stringify(v):v));return tr})))}catch(e){warn(e)}};
$('reportExcel').onclick=()=>reportId&&download('/api/reports/'+reportId+'/export/xlsx');
$('reportPdf').onclick=()=>reportId&&download('/api/reports/'+reportId+'/export/pdf');
await applicationSession();
await load();
