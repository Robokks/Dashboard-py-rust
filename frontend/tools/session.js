import {api,$} from '../common.js';
export async function applicationSession(){
    const me=await api('/api/me');
    const p=await api('/api/profile');
    if(p.application_name){
        const header=document.querySelector('.tool-header h1');
        if(header)header.textContent=p.application_name;
        document.title=p.application_name+' | Dynaspede';
        const close=$('closeTool');
        close.textContent='Sign out';
        close.onclick=async()=>{try{await api('/api/logout','POST',{});location.replace('/login')}catch(e){location.replace('/login')}};
        const timer=setInterval(()=>api('/api/me').catch(()=>location.replace('/login')),5000);
        window.addEventListener('pagehide',()=>clearInterval(timer),{once:true});
    }
    return me;
}
