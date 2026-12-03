import {node} from './common.js';
// Rebuild only when the active list changes, preserve the selected fault.
export function createFaultPanel(target){
    let previous='',selected=null;
    function render(faults,good=true){
        const signature=JSON.stringify([good,faults]);
        if(signature===previous)return;
        previous=signature;target.replaceChildren();
        if(!good){target.append(node('p','Communication lost; fault data is stale'));return}
        if(!faults.length){selected=null;target.append(node('p','No active faults'));return}
        if(!faults.some(f=>f.id===selected))selected=faults[0].id;
        const list=node('div');list.className='fault-select';
        const detail=node('div');detail.className='fault-detail';
        function select(id){selected=id;for(const b of list.children)b.setAttribute('aria-current',String(Number(b.dataset.id)===id));detail.replaceChildren();
            const f=faults.find(x=>x.id===id);
            for(const [label,text] of [['Cause of the fault',f.cause],['Remedy for the fault',f.remedy]]){const box=node('div');box.className='card';box.append(node('h3',label),node('p',text));detail.append(box)}}
        for(const f of faults){const b=node('button',f.id+' — '+f.name);b.dataset.id=String(f.id);b.onclick=()=>select(f.id);list.append(b)}
        target.append(list,detail);select(selected);
    }
    return render;
}
