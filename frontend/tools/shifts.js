import {$,api,node,applyTheme} from '../common.js';
applyTheme();
$('closeTool').onclick=()=>window.close();
let busy=false,loaded=false;
function update(){
    $('addShift').disabled=busy||!loaded||$('shiftRows').rows.length>=12;
    $('saveShifts').disabled=busy||!loaded;
    for(const el of $('shiftRows').querySelectorAll('input,button'))el.disabled=busy;
}
function add(row={name:'',start:'',end:''}){
    const tr=node('tr');
    for(const [key,title] of [['name','Shift name'],['start','Start time'],['end','End time']]){
        const td=node('td'),input=node('input');
        input.type=key==='name'?'text':'time';input.required=true;input.value=row[key];
        if(key==='name')input.maxLength=32;
        input.setAttribute('aria-label',title+' '+($('shiftRows').rows.length+1));
        td.append(input);tr.append(td);
    }
    const td=node('td'),button=node('button','Remove');button.type='button';
    button.onclick=()=>{tr.remove();update()};td.append(button);tr.append(td);$('shiftRows').append(tr);update();
}
function render(data){
    $('shiftRows').replaceChildren();data.shifts.forEach(add);
    $('currentShift').textContent='Current shift: '+data.current;
    loaded=true;update();
}
$('addShift').onclick=()=>{if($('shiftRows').rows.length<12)add()};
$('shiftForm').onsubmit=async e=>{
    e.preventDefault();if(busy||!loaded)return;
    const shifts=[...$('shiftRows').rows].map(tr=>{const [name,start,end]=[...tr.querySelectorAll('input')].map(el=>el.value);return {name:name.trim(),start,end}});
    busy=true;update();
    try{render(await api('/api/shifts','PUT',{shifts}));$('error').textContent='Configuration saved.'}
    catch(e){$('error').textContent=e.message}
    finally{busy=false;update()}
};
try{render(await api('/api/shifts'));$('error').textContent=''}catch(e){$('error').textContent=e.message}
