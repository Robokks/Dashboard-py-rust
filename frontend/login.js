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
    try{await api('/api/login','POST',{name:$('loginName').value,password:$('loginPassword').value});$('loginPassword').value='';location.replace('/')}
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
