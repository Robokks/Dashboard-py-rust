import {$,api,node,table,warn,send,download,fill,applyTheme,subscribe} from '../common.js';
applyTheme();window.addEventListener('storage',applyTheme);$('closeTool').onclick=()=>window.close();
async function refresh(){try{const c=await api('/api/settings');$('tagSummary').textContent=c.tags.length+' configured tags'}catch(e){warn(e)}}
$('exportTags').onclick=()=>download('/api/tags/workbook');
$('importTags').onclick=async()=>{try{let f=$('tagFile').files[0];if(!f)throw Error('Select workbook');let r=await fetch('/api/tags/workbook',{method:'PUT',body:f});if(!r.ok)throw Error((await r.json()).detail);await refresh();$('error').textContent='Workbook imported'}catch(e){warn(e)}};
await refresh();
