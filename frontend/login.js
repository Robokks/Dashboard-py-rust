import {$,api} from './common.js';
// Login uses the approved light OEM theme; dashboard theme preference is retained.
const password=$('loginPassword');
$('showPassword').addEventListener('click',()=>{
    const reveal=password.type==='password';
    password.type=reveal?'text':'password';
    $('showPassword').setAttribute('aria-pressed',String(reveal));
    $('showPassword').setAttribute('aria-label',reveal?'Hide password':'Show password');
    $('showPassword').title=reveal?'Hide password':'Show password';
});
$('loginForm').addEventListener('submit',async e=>{
    e.preventDefault();$('loginSubmit').disabled=true;$('loginSubmit').textContent='Signing in…';$('loginError').textContent='';
    try{const user=await api('/api/login','POST',{name:$('loginName').value,password:$('loginPassword').value});$('loginPassword').value='';location.replace(user.operator_required?'/operator-selection':'/')}
    catch(err){$('loginError').textContent=err.message;$('loginPassword').focus()}
    finally{$('loginSubmit').disabled=false;$('loginSubmit').textContent='Sign in'}
});

const timeFormat = new Intl.DateTimeFormat(undefined, {hour: 'numeric', minute: '2-digit', second: '2-digit'});
const dateFormat = new Intl.DateTimeFormat(undefined, {year: 'numeric', month: 'long', day: 'numeric'});
function showClock() {
    const now = new Date();
    $('loginClock').dateTime = now.toISOString();
    $('loginTime').textContent = timeFormat.format(now);
    $('loginDate').textContent = dateFormat.format(now);
}
showClock();
const clockTimer = setInterval(showClock, 1000);
window.addEventListener('pagehide', () => clearInterval(clockTimer), {once: true});

try {
    const profile = await api('/api/profile');
    $('loginRig').textContent = profile.title;
    document.title = profile.title + ' — Login';
    if(profile.application_name){
        document.title=profile.application_name+' — Login';
        $('loginHeading').textContent=profile.application_name+' login';
        document.querySelector('.login-subtitle').textContent='Sign in to access '+profile.application_name;
    }
    $('passwordLocation').textContent = profile.bootstrap_password_location || 'Project data folder / initial-admin-password.txt';
    if (profile.client_logo) {
        const logo = $('loginClientLogo');
        logo.alt = profile.client_logo.alt;
        logo.onload = () => { logo.hidden = false; };
        logo.src = '/assets/' + profile.client_logo.asset;
    }
} catch {
    $('passwordLocation').textContent = 'Project data folder / initial-admin-password.txt';
}

if(location.pathname==='/operator-selection'){
    const dialog=$('operatorSelection'),choice=$('operatorChoice'),ok=$('confirmOperator'),err=$('operatorSelectionError');
    dialog.addEventListener('cancel',e=>e.preventDefault());
    dialog.showModal();
    choice.onchange=()=>{ok.disabled=!choice.value};
    $('cancelOperator').onclick=async()=>{try{await api('/api/logout','POST',{})}finally{location.replace('/login')}};
    $('operatorSelectionForm').onsubmit=async e=>{
        e.preventDefault();if(!choice.value||ok.disabled)return;
        ok.disabled=true;choice.disabled=true;err.textContent='';
        try{await api('/api/operator-selection','POST',{id:choice.value});location.replace('/')}
        catch(e){err.textContent=e.message;choice.disabled=false;ok.disabled=!choice.value}
    };
    try{
        const info=await api('/api/operator-selection');
        if(!info.required)location.replace('/');
        $('operatorAccount').textContent='Signed in as '+info.account+'. Select the operator for production records.';
        for(const operator of info.operators)choice.add(new Option(operator.id+' — '+operator.name,operator.id));
        if(!info.operators.length)err.textContent='No operators configured. Sign out and ask an administrator to configure the operator list in Shift Entry.';
    }catch(e){err.textContent=e.message}
}
