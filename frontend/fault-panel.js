import {node,$,api} from './common.js';
export function createFaultPanel(target){
 let previous='',selected=null;
 const top=node('section'),list=node('div'),detail=node('div');
 top.className='fv-list-section';list.className='fault-select';list.setAttribute('aria-label','Active fault list');top.append(node('h3','FAULT STATUS'),list);
 detail.className='fault-detail';
 function pane(title){const section=node('section'),text=node('p','—');section.className='fv-description';text.className='fv-text';section.append(node('h3',title),text);detail.append(section);return text}
 const cause=pane('CAUSE OF THE FAULT'),remedy=pane('REMEDY FOR THE FAULT');
 target.replaceChildren(top,detail);
 return (faults,good=true)=>{
  const signature=JSON.stringify([good,faults]);if(signature===previous)return;previous=signature;
  const count=$('faultCount'),ack=$('ack');
  count.textContent=!good?'COMMUNICATION LOST':faults.length?faults.length+' ACTIVE FAULT'+(faults.length===1?'':'S'):'NO ACTIVE FAULTS';
  count.dataset.state=!good?'stale':faults.length?'active':'healthy';
  ack.disabled=!good||!faults.length||ack.dataset.busy==='true';
  list.replaceChildren();
  if(!good||!faults.length){selected=null;list.append(node('p',good?'No active faults':'Communication lost — fault data unavailable'));cause.textContent=remedy.textContent='—';return}
  if(!faults.some(f=>f.id===selected))selected=faults[0].id;
  function select(id){selected=id;for(const b of list.children)b.setAttribute('aria-current',String(Number(b.dataset.id)===id));const f=faults.find(x=>x.id===id);cause.textContent=f.cause||'Cause not configured.';remedy.textContent=f.remedy||'Remedy not configured.'}
  for(const f of faults){const b=node('button');b.type='button';b.dataset.id=String(f.id);const code=node('strong','F'+f.id);code.className='fv-code';b.append(code,node('span',f.name||'Unconfigured fault'));b.onclick=()=>select(f.id);list.append(b)}
  select(selected);
 };
}
export function bindFaultAck(){const button=$('ack'),status=$('faultActionStatus');button.onclick=async()=>{if(button.disabled)return;button.dataset.busy='true';button.disabled=true;status.textContent='Sending acknowledgement…';try{await api('/api/sim','POST',{action:'fault_ack'});status.textContent='Acknowledgement sent; waiting for PLC fault status.'}catch(e){status.textContent='Acknowledgement not confirmed: '+e.message}finally{button.dataset.busy='false';button.disabled=$('faultCount').dataset.state!=='active'}}}
