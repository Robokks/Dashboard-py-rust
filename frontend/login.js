import {$,api,applyTheme} from './common.js';
applyTheme();
try {const p=await api('/api/profile');$('passwordLocation').textContent='%USERPROFILE%\\.dashboard-sim\\'+p.id+'\\initial-admin-password.txt'}catch{$('passwordLocation').textContent='Project data folder / initial-admin-password.txt'}
$('loginForm').addEventListener('submit',async e=>{
    e.preventDefault();$('loginSubmit').disabled=true;$('loginError').textContent='';
    try{await api('/api/login','POST',{name:$('loginName').value,password:$('loginPassword').value});$('loginPassword').value='';location.replace('/')}
    catch(err){$('loginError').textContent=err.message;$('loginPassword').focus()}
    finally{$('loginSubmit').disabled=false}
});
