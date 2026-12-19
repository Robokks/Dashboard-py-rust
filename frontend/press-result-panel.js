// Presentation only: render the committed report snapshot until a timestamp clears it.
const fields=['lh_press_position','rh_press_position','lh_press_load','rh_press_load','lh_result','rh_result','overall_result'];
export function pressResultView(monitor,disconnected=false){
    const saved=monitor?.dashboard_saved;
    const good=Boolean(saved)&&!disconnected;
    const quality=disconnected?'OFFLINE':monitor?.quality==='Not mapped'?'NOT MAPPED':'';
    const values=Object.fromEntries(fields.map(key=>{
        const value=saved?.values?.[key];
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
    quality.hidden=!view.quality;
    quality.dataset.state=view.good?'good':'unavailable';
    for(const el of panel.querySelectorAll('[data-report-key]')){
        const value=view.values[el.dataset.reportKey];
        if(value){el.textContent=value.text;el.dataset.state=value.state;}
    }
}
