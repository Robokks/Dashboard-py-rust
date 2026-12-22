import {$,api,node} from './common.js';

export function adapterRows(config,io){
 const key=name=>typeof name==='string'?name.trim().replace(/\s+/g,' ').toLowerCase():'';
 const channels=Array.isArray(io?.groups?.DI)?io.groups.DI:[];
 const names=Array.isArray(config?.names)?config.names:[];
 const selected=Array.isArray(config?.selection)&&config.selection.length===names.length&&config.selection.every(v=>typeof v==='boolean')?config.selection:null;
 const order=Array.isArray(config?.order)&&config.order.length===names.length&&new Set(config.order).size===names.length&&config.order.every(n=>names.includes(n))?config.order:names;
 return order.map((name,position)=>{
  const index=names.indexOf(name);
  const matches=channels.filter(row=>key(row.name)===key(name));
  const row=matches.length===1?matches[0]:null;
  const state=io?.connected!==true?'unavailable':matches.length>1?'ambiguous':!row?'unmapped':row.quality==='good'&&typeof row.value==='boolean'?(row.value?'on':'off'):'unavailable';
  return {name,index,position,required:selected?.[index]===true,state,address:row?.address??''};
 });
}

// Display-only: adapter choices are saved by the model window; DI is actual PLC feedback.
export function startAdapterPresence(){
 const root=$('adapterPresence'),left=$('adapterLeft'),right=$('adapterRight'),heading=$('adapterPresenceModel');
 let config=null,io=null,last='',closed=false,timer;
 const captions={on:'PARKED',off:'UNPARKED',unavailable:'--',unmapped:'UNMAPPED',ambiguous:'AMBIGUOUS'};
 function render(){
  const rows=adapterRows(config,io);
  const signature=JSON.stringify([config?.model,config?.variant,config?.selection,rows,config===null]);
  if(signature===last)return;
  last=signature;
  root.hidden=false;
  heading.textContent=config===null?'Selection unavailable':config.model?'Model: '+config.model+(config.variant?' / '+config.variant:'')+(Array.isArray(config.selection)?'':' · selection not saved'):'No model selected';
  if(!rows.length){left.replaceChildren(node('span',config===null?'Adapter configuration unavailable':'No adapters configured'));right.replaceChildren();return;}
  const card=r=>{
   const el=node('div');el.className='adapter-presence-item';el.dataset.required=String(r.required);el.dataset.state=r.state;
   const name=node('span',r.name);name.className='adapter-presence-name';
   const status=node('span',captions[r.state]);status.className='adapter-presence-state';
   const required=node('span',r.required?'Required':'Not selected');required.className='adapter-presence-required';
   el.title='Position '+(r.position+1)+' · PLC bit '+r.index+' · '+r.name+(r.address?' · '+r.address:'')+' · '+captions[r.state]+' · '+(r.required?'Required by saved variant':'Not selected');
   el.append(name,status,required);return el;
  };
  left.replaceChildren(...rows.slice(0,4).map(card));
  right.replaceChildren(...rows.slice(4).map(card));
 }
 async function refresh(){
  if(closed)return;
  try{
   const next=await api('/api/adapter-display','GET',undefined,AbortSignal.timeout(1500));
   if(!closed){config=next;render();}
  }catch{if(!closed){config=null;render();}}
  if(!closed)timer=setTimeout(refresh,2000);
 }
 window.addEventListener('pagehide',()=>{closed=true;clearTimeout(timer);},{once:true});
 render();refresh();
 return data=>{io=data;render();};
}
