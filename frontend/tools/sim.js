import {$,api,node,table,warn,send,download,fill,applyTheme,subscribe} from '../common.js';
applyTheme();window.addEventListener('storage',applyTheme);$('closeTool').onclick=()=>window.close();
document.querySelectorAll('[data-act]').forEach(b=>b.onclick=()=>send(b.dataset.act,b.dataset.command?{command:+b.dataset.command}:{}));
$('ackFailure').onclick=()=>send('inject_ack_failure',{count:2});$('inject').onclick=()=>send('fault',{index:0,id:205});$('clear').onclick=()=>send('clear_fault',{index:0});$('disconnect').onclick=()=>send('connect',{enabled:false});$('reconnect').onclick=()=>send('connect',{enabled:true});$('popupTest').onclick=()=>send('popup',{id:105});$('popupClear').onclick=()=>send('popup',{id:0});
subscribe(d=>{$('commandMode').textContent=d.auto_commands?'Automatic PC command processing':'Manual PC command processing';for(const k of ['timestamp','datalog'])document.querySelector('[data-act="'+k+'"]').hidden=d.auto_commands},()=>warn('Connection lost'));
