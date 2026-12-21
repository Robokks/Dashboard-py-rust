// View only: map each axis independently from actual received feedback.
// No periodic movement, extrapolation, PLC writes, or implicit homing.
export function fraction(value,axis){
    if(!axis||!Number.isFinite(value)||!Number.isFinite(axis.retracted)||!Number.isFinite(axis.extended)||axis.retracted===axis.extended)return null;
    const n=(value-axis.retracted)/(axis.extended-axis.retracted);
    return n>=0&&n<=1?n:null;
}
export function fixturePosition(up,down){
    if(up==='stale'||down==='stale')return 'stale';
    if(up==='invalid'||down==='invalid')return 'invalid';
    if(up==='unmapped'||down==='unmapped')return 'unmapped';
    if(up==='waiting'||down==='waiting')return 'waiting';
    if(!['on','off'].includes(up)||!['on','off'].includes(down))return 'unavailable';
    if(up==='on'&&down==='on')return 'conflict';
    if(up==='on')return 'up';
    if(down==='on')return 'down';
    return 'unconfirmed';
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
        stale:'Presence feedback unavailable',
        invalid:'Presence feedback invalid',
        on:'Part present',
        off:'Fixture empty'
    };
    const lift=el('pressFixtureLift'),liftRod=el('fixtureLiftRod'),fixtureLabel=el('fixtureFeedback'),fixtureTooltip=el('fixtureTooltip');
    const fixtureLabels={
        up:'UP CONFIRMED',down:'DOWN CONFIRMED',
        conflict:'LIMIT SWITCH CONFLICT',unconfirmed:'POSITION UNCONFIRMED',
        stale:'FEEDBACK UNAVAILABLE · POSITION HELD',invalid:'INVALID FEEDBACK',
        unmapped:'LIMIT INPUT UNMAPPED',waiting:'AWAITING LIMIT INPUTS',
        unavailable:'FEEDBACK UNAVAILABLE'
    };
    function renderFixture(state){
        if(lift.dataset.state===state)return;
        if(state==='up'||state==='down'){
            // Schematic travel only, not a measured cylinder stroke.
            const travel=state==='up'?28:0;
            lift.setAttribute('transform','translate(0 '+(-travel)+')');
            liftRod.setAttribute('y',169-travel);
            liftRod.setAttribute('height',4+travel);
            lift.dataset.confirmedPosition=state;
        }
        lift.dataset.state=state;
        fixtureLabel.dataset.state=state;
        fixtureLabel.textContent=fixtureLabels[state];
        fixtureTooltip.textContent='Fixture: '+fixtureLabels[state];
        lift.setAttribute('opacity',state==='up'||state==='down'?'1':'.65');
    }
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
        const status=el('pressFeedbackStatus');
        status.textContent='POSITION FEEDBACK UNAVAILABLE · last valid geometry held';
        status.dataset.feedback='unavailable';
        for(const [side] of axes){
            const label=el(side+'Feedback');
            label.textContent='--';
            label.dataset.feedback='unavailable';
        }
        renderTower('stale');
    }
    return {
        stale,
        updateFixture(up,down){renderFixture(fixturePosition(up,down));},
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
                label.dataset.feedback='good';
                if(n===null){label.textContent='INVALID / UNMAPPED';continue;}
                const travel=54*n;
                el(side+'Head').setAttribute('transform','translate('+dir*travel+' 0)');
                const rod=el(side+'Rod');
                rod.setAttribute('width',31+travel);
                if(dir<0)rod.setAttribute('x',532-travel);
                label.textContent=value.toFixed(2)+(axis.unit?' '+axis.unit:'');
                good++;
            }
            el('pressFeedbackStatus').dataset.feedback='good';
            el('pressFeedbackStatus').textContent=good===2?'LIVE POSITION FEEDBACK':good===1?'PARTIAL FEEDBACK · invalid axis held':'INVALID FEEDBACK · geometry held';
        }
    };
}
