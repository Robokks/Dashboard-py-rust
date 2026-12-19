import {$,node,api} from '../common.js';
export function setupRawTCP(){
    let active=false,busy=false,cursor=0,frames=[],selected=null,timer=null,enabled=false;
    const fmt=n=>Number.isFinite(n)?n.toLocaleString():'—';
    function draw(){
        const direction=$('rawDirection').value,q=$('rawFilter').value.trim().toLowerCase();
        const visible=frames.filter(e=>(!direction||direction===e.direction)&&(!q||(e.message+' '+e.hex+' '+(e.end_code||'')).toLowerCase().includes(q))).slice().reverse();
        $('rawFrames').replaceChildren(...visible.map(e=>{
            const tr=node('tr');tr.tabIndex=0;tr.dataset.selected=String(selected?.id===e.id);
            const pick=()=>{selected=e;draw()};
            tr.onclick=pick;tr.onkeydown=ev=>{if(ev.key==='Enter'||ev.key===' '){ev.preventDefault();pick()}};
            for(const v of [new Date(e.timestamp).toLocaleTimeString('en-GB',{hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false,fractionalSecondDigits:3}),e.direction,e.length,e.message,e.end_code??'—',e.elapsed_ms??'—'])tr.append(node('td',v));
            return tr;
        }));
        if(!visible.length){const tr=node('tr'),td=node('td','No captured frames');td.colSpan=6;tr.append(td);$('rawFrames').append(tr)}
        $('rawHex').textContent=selected?(selected.hex||selected.message):'Select a frame.';
    }
    async function refresh(){
        if(!active||busy)return;
        busy=true;
        try{
            const d=await api('/api/diagnostics/tcp?after='+cursor);
            cursor=d.cursor;frames.push(...d.events);frames=frames.slice(-200);
            $('rawEndpoint').textContent=d.endpoint+' · '+(d.connected?'TCP connected':'Disconnected');
            $('rawStatus').textContent=d.capturing?'Capturing · '+d.remaining_s+' s remaining':d.connected&&!d.tx_frames?'TCP connected; no SLMP requests transmitted. Configure actual read tags.':'Capture stopped';
            if(d.dropped)$('rawStatus').textContent+=' · '+d.dropped+' frames skipped (buffer limit)';
            const stats=[['TX frames',d.tx_frames],['RX frames',d.rx_frames],['TX bytes',d.tx_bytes],['RX bytes',d.rx_bytes],['Errors',d.errors],['Last response (ms)',d.last_response_ms]];
            $('rawStats').replaceChildren(...stats.flatMap(([k,v])=>[node('dt',k),node('dd',fmt(v))]));
            enabled=true;draw();
        }catch(e){enabled=false;$('rawStatus').textContent=e.message}
        finally{busy=false;for(const id of ['rawStart','rawStop','rawClear'])$(id).disabled=!enabled}
    }
    async function control(action){
        if(busy||!enabled)return;
        busy=true;
        try{await api('/api/diagnostics/tcp','PUT',{action});if(action!=='stop'){frames=[];selected=null;cursor=0;draw()}}
        catch(e){$('rawStatus').textContent=e.message}
        finally{busy=false;await refresh()}
    }
    $('rawStart').onclick=()=>control('start');$('rawStop').onclick=()=>control('stop');$('rawClear').onclick=()=>control('clear');
    $('rawFilter').oninput=draw;$('rawDirection').onchange=draw;
    window.addEventListener('pagehide',()=>clearInterval(timer),{once:true});
    return {visible(value){active=value;clearInterval(timer);if(active){refresh();timer=setInterval(refresh,500)}}};
}
