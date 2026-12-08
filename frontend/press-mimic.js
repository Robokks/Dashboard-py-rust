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
    const lamps=[...el('pressTower').querySelectorAll('[data-lamp]')];
    const towerFeedback=el('towerFeedback');
    const workpiece=el('pressWorkpiece');
    const presence=el('pressPresence');
    const presenceLabels={
        waiting:'Awaiting presence input',
        unmapped:'Presence input unmapped',
        unavailable:'Presence unavailable',
        stale:'Presence feedback stale',
        invalid:'Presence feedback invalid',
        on:'Part present',
        off:'Fixture empty'
    };
    let towerState;
    function renderTower(state){
        if(state===towerState)return;
        towerState=state;
        for(const lamp of lamps)lamp.setAttribute('aria-current',String(lamp.dataset.lamp===state));
        const active=lamps.find(lamp=>lamp.dataset.lamp===state);
        towerFeedback.textContent=active?active.textContent.trim():state==='stale'?'Communication disconnected':'Status unavailable';
        towerFeedback.classList.toggle('tower-feedback-announcement',!!active);
    }
    function stale(){
        el('pressFeedbackStatus').textContent='STALE FEEDBACK · last valid geometry held';
        for(const [side] of axes)el(side+'Feedback').textContent='STALE';
        renderTower('stale');
    }
    return {
        stale,
        updatePresence(state){
            if(presence.dataset.state===state)return;
            workpiece.toggleAttribute('hidden',state!=='on');
            presence.dataset.state=state;
            presence.textContent=presenceLabels[state];
        },
        watchdog(){if(lastFresh&&Date.now()-lastFresh>1000)stale();},
        update(sample,valid){
            if(!valid){lastRevision=null;stale();return;}
            if(sample.revision===lastRevision){this.watchdog();return;}
            lastRevision=sample.revision;lastFresh=Date.now();
            // Canonical telegram bench_status: 0 idle, 1 running, 2 fault, 3 emergency stop.
            const state=Number.isInteger(sample.bench_status)?['idle','run','fault','estop'][sample.bench_status]:undefined;
            renderTower(state??'unavailable');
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
