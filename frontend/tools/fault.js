import {$,api,warn,send,applyTheme,subscribe} from '../common.js';
import {createFaultPanel,bindFaultAck,faultFeedbackGood} from '../fault-panel.js?v=4';
applyTheme();window.addEventListener('storage',applyTheme);$('closeTool').onclick=()=>window.close();
const user=await api('/api/me');
bindFaultAck();
const render=createFaultPanel($('faults'));
subscribe(d=>{render(d.active_fault_details||[],faultFeedbackGood(d),user.permissions.includes('simulate')&&d.read_healthy===true&&d.writes_enabled===true&&!d.fault_reset_block_reason,user.permissions.includes('simulate'),d.acknowledged_faults||[],d.fault_reset_block_reason||'');},()=>render([],false,false));
if(user.permissions.includes('configure')){
    $('faultConfig').hidden=false;$('faultConfig').onclick=()=>{$('catalogAdmin').showModal()};
    $('cancelFaultConfig').onclick=()=>$('catalogAdmin').close();
    const refresh=async()=>{$('catalogCount').textContent=(await api('/api/fault-catalog')).count+' configured fault definitions'};
    await refresh();
    $('importFaultCatalog').onclick=async()=>{try{const f=$('faultFile').files[0];if(!f)throw Error('Select CSV or XLSX');
        const kind=f.name.toLowerCase().endsWith('.csv')?'csv':'xlsx';
        const r=await fetch('/api/fault-catalog?kind='+kind,{method:'PUT',body:f});
        if(!r.ok)throw Error((await r.json()).detail);
        await refresh();$('error').textContent='Fault catalog imported';
    }catch(e){warn(e)}};
}

import {bindFaultHistory} from './fault-history.js?v=8';
bindFaultHistory();
