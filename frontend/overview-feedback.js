// Exact active PLC tag names. Never substitute press load or an assumed address.
export const SERVO_TORQUE_TAGS=new Set(['T0_LH SERVO TORQUE','T0_RH SERVO TORQUE']);
export function servoTorqueFeedback(telegram,key){
    if(!SERVO_TORQUE_TAGS.has(key))return undefined;
    const mapped=telegram?.mapped_tags??{};
    const exact=Object.hasOwn(mapped,key)?mapped[key]:Object.hasOwn(telegram??{},key)?telegram[key]:undefined;
    if(exact===undefined)return 'UNMAPPED';
    return typeof exact==='number'&&Number.isFinite(exact)?exact:'INVALID';
}

// Use the same unavailable state for invalid PLC feedback and socket loss.
// Keep the quality state visible without presenting a last-known value as live.
export function setOverviewFeedback(element,healthy,formattedValue){
    element.textContent=healthy?(formattedValue??'—'):'--';
    element.dataset.feedback=healthy?'good':'unavailable';
    if(healthy)element.removeAttribute('title');
    else element.title='PLC feedback unavailable';
}
