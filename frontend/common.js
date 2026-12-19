// Shared same-origin API and basic DOM helpers.
export const $=id=>document.getElementById(id);
export const node=(tag,text)=>{const el=document.createElement(tag);el.textContent=text??'';return el};
export async function api(path,method="GET",body,signal){
    const r=await fetch(path,{method,signal,headers:{"Content-Type":"application/json"},body:body===undefined?undefined:JSON.stringify(body)});
    if(r.status===401&&location.pathname!=='/login'&&path!=='/api/login'){location.replace('/login');throw Error('Login required')}
    if(!r.ok){let msg='Request failed ('+r.status+')',detail;try{detail=(await r.json()).detail;msg=typeof detail==='string'?detail:detail?.message||msg}catch{}const err=Error(msg);err.detail=detail;throw err}
    return r.json();
}
export function table(id,items){$(id).replaceChildren(...items.map(([k,v])=>{let tr=node('tr');tr.append(node('td',k),node('td',typeof v==='object'?JSON.stringify(v):v));return tr}))}
export function warn(e){$('error').textContent=e.message||String(e)}
export async function send(action,extra={}){try{await api('/api/sim','POST',{action,...extra});$('error').textContent='';return true}catch(e){warn(e);return false}}
export function download(path){const a=document.createElement('a');a.href=path;a.download='';a.click()}
export function fill(id,values,all){let el=$(id),prev=el.value;el.replaceChildren(...(all!==undefined?[new Option(all,'')]:[]),...[...new Set(values)].map(v=>new Option(v,v)));if([...el.options].some(o=>o.value===prev))el.value=prev}
export function applyTheme(){document.body.classList.toggle('light',localStorage.getItem('theme')!=='dark')}
export function toggleTheme(){document.body.classList.toggle('light');localStorage.setItem('theme',document.body.classList.contains('light')?'light':'dark')}
export function subscribe(render,onLost=()=>{}){
    let socket,timer,closed=false;
    const connect=()=>{if(closed)return;socket=new WebSocket('ws://'+location.host+'/ws');socket.onmessage=e=>render(JSON.parse(e.data));socket.onclose=()=>{if(closed)return;onLost();timer=setTimeout(connect,1000)}};
    connect();window.addEventListener('pagehide',()=>{closed=true;clearTimeout(timer);socket?.close()},{once:true});
}
