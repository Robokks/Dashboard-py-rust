import {$,api,node,applyTheme} from '../common.js';
applyTheme();
window.addEventListener('storage',applyTheme);
$('closeTool').onclick=()=>window.close();

let busy=false,active='shift';
const loaded={shift:false,operator:false}, dirty={shift:false,operator:false}, messages={shift:null,operator:null};
const tb={shift:'shiftRows',operator:'operatorRows'};
function message(text,state=''){messages[active]={text,state};update()}
function update(){
    const n=$('operatorRows').rows.length;
    $('operatorCount').textContent=loaded.operator?n+' operator'+(n===1?'':'s'):'Loading operators…';
    $('operatorEmpty').hidden=!loaded.operator||n!==0;
    $('addShift').disabled=busy||!loaded.shift||$('shiftRows').rows.length>=12;
    $('addOperator').disabled=busy||!loaded.operator||n>=1000;
    $('saveShifts').disabled=busy||!loaded[active];
    $('saveShifts').textContent=busy?'Saving…':active==='shift'?'Save shifts':'Save operators';
    for(const kind of ['shift','operator']){
        const rows=$(tb[kind]), enabled=!busy&&active===kind&&loaded[kind];
        const count=rows.rows.length;
        for(const el of rows.querySelectorAll('input,button')){
            el.disabled=!enabled||(el.tagName==='BUTTON'&&kind==='shift'&&count<=1);
        }
    }
    $('shiftTab').disabled=$('operatorTab').disabled=busy;
    const status=messages[active]||{text:dirty[active]?'Unsaved changes':loaded[active]?'All changes saved':'Loading…',state:''};
    $('error').textContent=status.text;$('error').dataset.state=status.state;
}
function changed(kind){
    dirty[kind]=true;messages[kind]=null;update();
}
function appendRow(kind,row,fields){
    const tbody=$(tb[kind]),tr=node('tr');
    for(const [key,title,type,length] of fields){
        const td=node('td'),input=node('input');
        input.type=type;input.required=true;input.value=row[key]??'';
        if(length)input.maxLength=length;
        input.setAttribute('aria-label',title+' '+(tbody.rows.length+1));
        input.addEventListener('input',()=>changed(kind));
        td.append(input);tr.append(td);
    }
    const td=node('td'),button=node('button','Remove');
    button.className='production-remove';button.type='button';button.setAttribute('aria-label','Remove '+(kind==='shift'?'shift':'operator'));
    button.onclick=()=>{if(kind==='shift'&&tbody.rows.length<=1)return;tr.remove();changed(kind)};
    td.append(button);tr.append(td);tbody.append(tr);return tr;
}
function add(row={name:'',start:'',end:''}){
    return appendRow('shift',row,[['name','Shift name','text',32],['start','Start time','time'],['end','End time','time']]);
}
function addOperator(row={id:'',name:''}){
    return appendRow('operator',row,[['id','Operator ID','text',32],['name','Operator name','text',100]]);
}
function render(kind,data){
    $(tb[kind]).replaceChildren();
    if(kind==='shift'){
        data.shifts.forEach(add);
        $('currentShift').textContent='Current shift: '+data.current;
    }else data.operators.forEach(addOperator);
    loaded[kind]=true;dirty[kind]=false;messages[kind]=null;update();
}
function tab(name){
    if(busy)return;
    active=name;$('shiftPanel').hidden=name!=='shift';$('operatorPanel').hidden=name!=='operator';
    for(const [id,k] of [['shiftTab','shift'],['operatorTab','operator']]){
        $(id).setAttribute('aria-selected',String(k===name));$(id).tabIndex=k===name?0:-1;
    }
    update();
}
for(const [id,kind] of [['shiftTab','shift'],['operatorTab','operator']]){
    $(id).onclick=()=>tab(kind);
    $(id).onkeydown=e=>{
        if(!['ArrowLeft','ArrowRight','Home','End'].includes(e.key))return;
        e.preventDefault();const next=e.key==='Home'?'shift':e.key==='End'?'operator':kind==='shift'?'operator':'shift';
        tab(next);$(next==='shift'?'shiftTab':'operatorTab').focus();
    };
}
$('addShift').onclick=()=>{
    if($('addShift').disabled)return;
    const row=add();changed('shift');row.querySelector('input').focus();
};
$('addOperator').onclick=()=>{
    if($('addOperator').disabled)return;
    const row=addOperator();changed('operator');row.querySelector('input').focus();
};
$('shiftForm').onsubmit=async e=>{
    e.preventDefault();if(busy||!loaded[active])return;
    const kind=active, rows=[...$(tb[kind]).rows];
    const values=rows.map(tr=>[...tr.querySelectorAll('input')].map(el=>el.value.trim()));
    const payload=kind==='shift'?{shifts:values.map(([name,start,end])=>({name,start,end}))}:{operators:values.map(([id,name])=>({id,name}))};
    busy=true;update();
    try{
        render(kind,await api(kind==='shift'?'/api/shifts':'/api/operators','PUT',payload));
        message(kind==='shift'?'Shift configuration saved.':'Operator list saved.','saved');
    }catch(err){message(err.message,'error')}
    finally{busy=false;update()}
};
async function load(kind,path){
    try{render(kind,await api(path))}
    catch(err){messages[kind]={text:err.message,state:'error'};update()}
}
update();
await Promise.all([load('shift','/api/shifts'),load('operator','/api/operators')]);
