import {$,api,node,table,warn,send,download,fill,applyTheme,subscribe} from '../common.js';
applyTheme();window.addEventListener('storage',applyTheme);$('closeTool').onclick=()=>window.close();
try{const config=await api('/api/settings');fill('recipeName',Object.keys(config.recipes))}catch(e){warn(e)}
$('downloadRecipe').onclick=async()=>{const groups=[['dlProfile','profile'],['dlSetup','setup'],['dlCalibration','calibration']].filter(([id])=>$(id).checked).map(x=>x[1]);if(!groups.length){warn('Select at least one group');return}$('downloadRecipe').disabled=true;try{if(await send('download',{recipe:$('recipeName').value,groups}))$('error').textContent='Selected recipe groups downloaded to simulator'}finally{$('downloadRecipe').disabled=false}};
