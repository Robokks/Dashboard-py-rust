import {$,api,node,table,warn,send,download,fill,applyTheme,subscribe} from '../common.js';
applyTheme();window.addEventListener('storage',applyTheme);$('closeTool').onclick=()=>window.close();
let config=null,configInputs=[];
function addField(parent,label,value,type='text'){let l=node('label',label),input=node('input');input.type=type;if(type==='checkbox')input.checked=value;else input.value=value;l.append(input);parent.append(l);return input}
function addMapping(key='',value=''){let row=node('div');row.className='mapping-row';addField(row,'Match',key);addField(row,'Profile',value);let b=node('button','Remove');b.onclick=()=>row.remove();row.append(b);$('mappingFields').append(row)}
$('addMapping').onclick=()=>addMapping();
async function loadSettings(){try{
config=await api('/api/settings');$('settingsJson').value=JSON.stringify({recipes:config.recipes,popups:config.popups},null,2);$('configFields').replaceChildren();$('mappingFields').replaceChildren();configInputs=[];
for(let group of ['regular','critical','barcode']){let box=node('div');box.className='card';box.append(node('h3',group));for(let [key,val] of Object.entries(config[group])){if(key==='mapping')continue;let field=addField(box,key.replaceAll('_',' '),val,typeof val==='boolean'?'checkbox':typeof val==='number'?'number':'text');configInputs.push([group,key,field,typeof val])}$('configFields').append(box)}
for(let [k,v] of Object.entries(config.barcode.mapping))addMapping(k,v);
}catch(e){warn(e)}}
$('saveSettings').onclick=async()=>{try{if(!config)return;let next=structuredClone(config);for(let [g,k,f,t] of configInputs)next[g][k]=t==='boolean'?f.checked:t==='number'?Number(f.value):f.value;next.barcode.mapping=Object.fromEntries([...$('mappingFields').children].map(r=>[...r.querySelectorAll('input')].map(f=>f.value)));let advanced=JSON.parse($('settingsJson').value);next.recipes=advanced.recipes;next.popups=advanced.popups;await api('/api/settings','PUT',next);await loadSettings();$('error').textContent='Settings saved'}catch(e){warn(e)}};
$('backup').onclick=async()=>{try{let d=await api('/api/backup','POST',{});$('error').textContent='Backup created: '+d.file}catch(e){warn(e)}};
const user=await api('/api/me');if(!user.permissions.includes('backup'))$('backup').hidden=true;
await loadSettings();
