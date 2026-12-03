import {$,api,node,table,warn,send,download,fill,applyTheme,subscribe} from '../common.js';
applyTheme();window.addEventListener('storage',applyTheme);$('closeTool').onclick=()=>window.close();
const perms=['view','simulate','reports','logs','configure','users','backup'];
for(let p of perms){let label=node('label'),input=node('input');input.type='checkbox';input.value=p;input.checked=['view','simulate','reports','logs'].includes(p);label.append(input,document.createTextNode(p));$('permissionList').append(label)}
async function loadUsers(){try{let u=await api('/api/users');table('userList',u.map(x=>[x.name,x.role+' · '+x.permissions.join(', ')]));$('audit').textContent=JSON.stringify(await api('/api/audit'),null,2)}catch(e){warn(e)}}
$('saveUser').onclick=async()=>{try{await api('/api/users','POST',{name:$('userName').value,password:$('userPassword').value,role:$('userRole').value,permissions:[...$('permissionList').querySelectorAll('input:checked')].map(x=>x.value)});$('userPassword').value='';loadUsers()}catch(e){warn(e)}};
await loadUsers();
