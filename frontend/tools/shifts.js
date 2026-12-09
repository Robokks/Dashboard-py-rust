import {$,api,node,applyTheme} from '../common.js';
applyTheme();
$('closeTool').onclick=()=>window.close();
let busy=false,loaded=false,operatorLoaded=false,active='shift';
function update(){
    $('addShift').disabled=busy||!loaded||$('shiftRows').rows.length>=12;
    $('saveShifts').disabled=busy||!(active==='shift'?loaded:operatorLoaded);
    $('addOperator').disabled=busy||!operatorLoaded||$('operatorRows').rows.length>=1000;
    for(const el of $('operatorRows').querySelectorAll('input,button'))el.disabled=busy;
    $('shiftTab').disabled=busy;$('operatorTab').disabled=busy;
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
    e.preventDefault();if(busy)return;
    if(active==='operator'){await saveOperators();return}
    if(!loaded)return;
    const shifts=[...$('shiftRows').rows].map(tr=>{const [name,start,end]=[...tr.querySelectorAll('input')].map(el=>el.value);return {name:name.trim(),start,end}});
    busy=true;update();
    try{render(await api('/api/shifts','PUT',{shifts}));$('error').textContent='Configuration saved.'}
    catch(e){$('error').textContent=e.message}
    finally{busy=false;update()}
};
try{render(await api('/api/shifts'));$('error').textContent=''}catch(e){$('error').textContent=e.message}

function addOperator(row={id:'',name:''}){
    const tr=node('tr');
    for(const [key,title,length] of [['id','Operator ID',32],['name','Operator name',100]]){
        const td=node('td'),input=node('input');input.value=row[key];input.maxLength=length;input.setAttribute('aria-label',title);td.append(input);tr.append(td);
    }
    const td=node('td'),button=node('button','Remove');button.type='button';button.onclick=()=>{tr.remove();update()};td.append(button);tr.append(td);$('operatorRows').append(tr);update();
}
function renderOperators(data){$('operatorRows').replaceChildren();data.operators.forEach(addOperator);operatorLoaded=true;update()}
function tab(name){
    active=name;$('shiftPanel').hidden=name!=='shift';$('operatorPanel').hidden=name!=='operator';
    for(const [id,k] of [['shiftTab','shift'],['operatorTab','operator']]){$(id).setAttribute('aria-selected',String(k===name));$(id).classList.toggle('quiet',k!==name)}
    for(const input of $('shiftRows').querySelectorAll('input'))input.required=name==='shift';
    $('saveShifts').textContent=name==='shift'?'Save configuration':'Save operators';$('error').textContent='';update();
}
$('shiftTab').onclick=()=>tab('shift');
$('operatorTab').onclick=()=>tab('operator');
$('addOperator').onclick=()=>{if($('operatorRows').rows.length<1000)addOperator()};
async function saveOperators(){
    if(!operatorLoaded)return;
    const operators=[...$('operatorRows').rows].map(tr=>{const [id,name]=[...tr.querySelectorAll('input')].map(el=>el.value.trim());return {id,name}});
    busy=true;update();
    try{renderOperators(await api('/api/operators','PUT',{operators}));$('error').textContent='Operator list saved.'}
    catch(e){$('error').textContent=e.message}
    finally{busy=false;update()}
}
try{renderOperators(await api('/api/operators'))}catch(e){$('error').textContent=e.message}
