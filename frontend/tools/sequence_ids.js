import {$,api,node,applyTheme,download} from '../common.js';
applyTheme();window.addEventListener('storage',applyTheme);
$('closeTool').onclick=()=>window.close();
let saved=null,preview=null,busy=false,restart=false;
function status(msg){$('idStatus').textContent=msg}
function render(){const value=preview||saved;if(!value)return;const filter=$('idSearch').value.trim().toLowerCase();
for(const [key,rows,count] of [['steps','seqRows','seqCount'],['interlocks','ilRows','ilCount']]){
const entries=Object.entries(value[key]);$(count).textContent=entries.length+' IDs';$(rows).replaceChildren();
for(const [id,label] of entries){if(filter&&!((id+' '+label).toLowerCase().includes(filter)))continue;const tr=node('tr');tr.append(node('td',id),node('td',label));$(rows).append(tr)}
if(!$(rows).children.length){const tr=node('tr'),td=node('td','No matching IDs');td.colSpan=2;tr.append(td);$(rows).append(tr)}}
$('saveIds').disabled=busy||!preview;$('discardIds').disabled=busy||!preview;$('importIds').disabled=busy;}
$('idSearch').oninput=render;$('importIds').onclick=()=>$('idFile').click();$('exportIds').onclick=()=>download('/api/sequence-ids/export');$('templateIds').onclick=()=>download('/api/sequence-ids/export?template=true');
$('idFile').onchange=async()=>{const file=$('idFile').files[0];$('idFile').value='';if(!file)return;busy=true;render();try{const r=await fetch('/api/sequence-ids/preview',{method:'POST',body:file});const value=await r.json();if(!r.ok)throw Error(value.detail||'Import failed');preview=value;status('Preview only — review both sheets and save to replace the stored descriptions.')}catch(e){status(e.message)}finally{busy=false;render()}};
$('discardIds').onclick=()=>{preview=null;render();status(restart?'Saved descriptions require dashboard restart.':'Saved descriptions loaded.')};
$('saveIds').onclick=async()=>{if(!preview||busy)return;busy=true;render();try{const result=await api('/api/sequence-ids','PUT',preview);saved=result.catalog;restart=result.restart_required;preview=null;status(restart?'Saved. Restart Dashboard when idle to apply the descriptions.':'Saved. Descriptions unchanged.')}catch(e){status(e.message)}finally{busy=false;render()}};
try{const result=await api('/api/sequence-ids');saved=result.catalog;restart=result.restart_required;render();status(restart?'Saved descriptions require dashboard restart.':'Saved descriptions loaded.')}catch(e){status(e.message)}
