import {$,applyTheme} from '../common.js';
applyTheme();window.addEventListener('storage',applyTheme);$('closeTool').onclick=()=>window.close();
$('openDeployment').onclick=()=>location.assign('/desktop/deployment-manager');
