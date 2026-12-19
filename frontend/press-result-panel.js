// Presentation only: use the same live Report-tag interpretation as Diagnostics.
const fields=['lh_press_position','rh_press_position','lh_press_load','rh_press_load','lh_result','rh_result','overall_result'];
export function pressResultView(monitor,disconnected=false){
    const good=!disconnected&&monitor?.quality==='Good';
    const quality=good?'':disconnected?'STALE':monitor?.quality==='Not mapped'?'NOT MAPPED':'UNAVAILABLE';
    const values=Object.fromEntries(fields.map(key=>{
        const value=good?monitor.values?.[key]:null;
        if(key.endsWith('_result')){
            if(value==='OK')return [key,{text:'OK',state:'ok'}];
            if(value==='NOT OK')return [key,{text:'NOT OK',state:'nok'}];
            if(value==='Not tested')return [key,{text:'Not tested',state:'neutral'}];
        }else if(typeof value==='number'&&Number.isFinite(value)){
            return [key,{text:value.toLocaleString('en-IN',{maximumFractionDigits:3}),state:'good'}];
        }
        return [key,{text:'—',state:'unavailable'}];
    }));
    return {quality,good,values};
}
export function renderPressResults(panel,monitor,disconnected=false){
    const view=pressResultView(monitor,disconnected);
    const quality=panel.querySelector('#pressResultQuality');
    quality.textContent=view.quality;
    quality.hidden=view.good;
    quality.dataset.state=view.good?'good':'unavailable';
    for(const el of panel.querySelectorAll('[data-report-key]')){
        const value=view.values[el.dataset.reportKey];
        if(value){el.textContent=value.text;el.dataset.state=value.state;}
    }
}
