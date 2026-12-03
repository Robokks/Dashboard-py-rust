import {$,api,warn,send,applyTheme,subscribe} from '../common.js';
import {createFaultPanel} from '../fault-panel.js';
applyTheme();window.addEventListener('storage',applyTheme);$('closeTool').onclick=()=>window.close();
const user=await api('/api/me');
$('ack').onclick=()=>send('fault_ack');
const render=createFaultPanel($('faults'));
subscribe(d=>{render(d.active_fault_details||[],!!d.telegram.connected&&!d.error);$('ack').disabled=!d.telegram.connected;},()=>render([],false));
if(user.permissions.includes('configure')){
    $('faultConfig').hidden=false;$('faultConfig').onclick=()=>{$('catalogAdmin').hidden=!$('catalogAdmin').hidden};
    const refresh=async()=>{$('catalogCount').textContent=(await api('/api/fault-catalog')).count+' configured fault definitions'};
    await refresh();
    $('importFaultCatalog').onclick=async()=>{try{const f=$('faultFile').files[0];if(!f)throw Error('Select CSV or XLSX');
        const kind=f.name.toLowerCase().endsWith('.csv')?'csv':'xlsx';
        const r=await fetch('/api/fault-catalog?kind='+kind,{method:'PUT',body:f});
        if(!r.ok)throw Error((await r.json()).detail);
        await refresh();$('error').textContent='Fault catalog imported';
    }catch(e){warn(e)}};
}
