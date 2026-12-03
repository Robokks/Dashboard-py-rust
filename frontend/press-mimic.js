// View only: map each axis independently from actual received feedback.
// No periodic movement, extrapolation, PLC writes, or implicit homing.
export function fraction(value,axis){
    if(!axis||!Number.isFinite(value)||!Number.isFinite(axis.retracted)||!Number.isFinite(axis.extended)||axis.retracted===axis.extended)return null;
    const n=(value-axis.retracted)/(axis.extended-axis.retracted);
    return n>=0&&n<=1?n:null;
}
export function createPressMimic(doc,config){
    const el=id=>doc.getElementById(id);
    let lastFresh=0,lastRevision=null;
    const axes=[['lh',1,config?.lh],['rh',-1,config?.rh]];
    function stale(){el('pressFeedbackStatus').textContent='STALE FEEDBACK · last valid geometry held';for(const [side] of axes)el(side+'Feedback').textContent='STALE';}
    return {
        stale,
        watchdog(){if(lastFresh&&Date.now()-lastFresh>1000)stale();},
        update(sample,valid){
            if(!valid){lastRevision=null;stale();return;}
            if(sample.revision===lastRevision){this.watchdog();return;}
            lastRevision=sample.revision;lastFresh=Date.now();
            let good=0;
            for(const [side,dir,axis] of axes){
                const value=axis?sample[axis.tag]:undefined;
                const n=fraction(value,axis);
                const label=el(side+'Feedback');
                if(n===null){label.textContent='INVALID / UNMAPPED';continue;}
                const travel=54*n;
                el(side+'Head').setAttribute('transform','translate('+dir*travel+' 0)');
                const rod=el(side+'Rod');
                rod.setAttribute('width',31+travel);
                if(dir<0)rod.setAttribute('x',532-travel);
                label.textContent=value.toFixed(2)+(axis.unit?' '+axis.unit:'');
                good++;
            }
            el('pressFeedbackStatus').textContent=good===2?'LIVE POSITION FEEDBACK':good===1?'PARTIAL FEEDBACK · invalid axis held':'INVALID FEEDBACK · geometry held';
        }
    };
}
