import {$,api,applyTheme} from './common.js';
applyTheme();
const password=$('loginPassword');
$('showPassword').addEventListener('click',()=>{
    const reveal=password.type==='password';
    password.type=reveal?'text':'password';
    $('showPassword').setAttribute('aria-pressed',String(reveal));
    $('showPassword').setAttribute('aria-label',reveal?'Hide password':'Show password');
    $('showPassword').title=reveal?'Hide password':'Show password';
});
try {const p=await api('/api/profile');$('loginRig').textContent=p.title;$('passwordLocation').textContent='%USERPROFILE%\\.dashboard-sim\\'+p.id+'\\initial-admin-password.txt'}catch{$('passwordLocation').textContent='Project data folder / initial-admin-password.txt'}
$('loginForm').addEventListener('submit',async e=>{
    e.preventDefault();$('loginSubmit').disabled=true;$('loginSubmit').textContent='Signing in…';$('loginError').textContent='';
    try{await api('/api/login','POST',{name:$('loginName').value,password:$('loginPassword').value});$('loginPassword').value='';location.replace('/')}
    catch(err){$('loginError').textContent=err.message;$('loginPassword').focus()}
    finally{$('loginSubmit').disabled=false;$('loginSubmit').textContent='Sign in'}
});
