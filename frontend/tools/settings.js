import {$, api, node, applyTheme} from '../common.js';

applyTheme();
window.addEventListener('storage', applyTheme);
$('closeTool').onclick = () => window.close();

const section = document.body.dataset.settingsSection;

const loggingFields = [
    ['enabled', 'Enable logging', {type: 'checkbox'}],
    ['interval_ms', 'Sample interval (ms)', {type: 'number', min: 20, max: 60000, required: true}],
    ['max_mb', 'Maximum size (MB)', {type: 'number', min: 1, max: 4096, required: true}],
    ['post_sec', 'Post-trigger duration (s)', {type: 'number', min: 0, max: 3600, required: true}],
    ['folder', 'Log folder', {required: true}]
];
const scannerFields = [
    ['port', 'Serial port', {placeholder: 'e.g. COM3'}],
    ['baud', 'Baud rate', {type: 'number', min: 300, max: 115200, required: true}],
    ['parity', 'Parity', {choices: [['N', 'None'], ['E', 'Even'], ['O', 'Odd']]}],
    ['stopbits', 'Stop bits', {choices: [[1, '1'], [2, '2']]}],
    ['bytesize', 'Data bits', {choices: [[7, '7'], [8, '8']]}],
    ['dtr','Enable DTR (Data Terminal Ready)',{type:'checkbox'}],
    ['rts','Enable RTS (Request To Send)',{type:'checkbox'}]
];
const plcFields = [
    ['plc_barcode_address','Barcode start address',{placeholder:'D register address',maxLength:8,required:true,pattern:'[Dd][0-9]{1,7}'}],
    ['plc_barcode_bytes','String capacity (bytes)',{type:'number',min:1,max:100,required:true}],
    ['plc_barcode_byte_order','Input byte order',{wide:true,choices:[['low_first','Low byte first (0x4241 → AB)'],['high_first','High byte first (0x4142 → AB)']]}]
];
const workflowFields = [
    ['scanner_enabled','Enable barcode scanner',{type:'checkbox'}],
    ['scanner_source','Barcode source',{wide:true,choices:[['pc','PC scanner (COM port)'],['plc','PLC scanner (D registers)']]}],
    ['profile_download','Enable profile download',{type:'checkbox'}],
    ['combined_timestamp','Combine barcode and timestamp / master log',{type:'checkbox'}],
    ['default_serial','Default serial number (scanner disabled)',{wide:true,maxLength:100}]
];
const scanFields = [
    ['scan_order', 'Scan order', {wide: true, choices: [['part_serial', 'Part number, then serial number'], ['serial', 'Serial number only']]}],
    ['serial_start', 'Serial start position', {type: 'number', min: 0, max: 100, required: true}],
    ['serial_length', 'Serial length', {type: 'number', min: 0, max: 100, required: true}]
];

let config;
let inputs = [];
let busy = false;

function addField(parent, title, value, attributes = {}) {
    const label = node('label');
    const {choices, wide, ...properties} = attributes;
    if (wide) label.classList.add('settings-wide');
    const input = node(choices ? 'select' : 'input');
    Object.assign(input, properties);
    if (choices) input.append(...choices.map(([key, name]) => new Option(name, key)));
    if (input.type === 'checkbox') {
        input.checked = value;
        label.className = 'settings-check';
        label.append(input, node('span', title));
    } else {
        input.value = value;
        label.append(node('span', title), input);
    }
    parent.append(label);
    return input;
}

function addGroup(container, title, group, fields, description = '') {
    const card = node('section');
    card.className = 'card settings-card';
    card.append(node('h2', title));
    if (description) {
        const note = node('p', description);
        note.className = 'muted';
        card.append(note);
    }
    const grid = node('div');
    grid.className = 'settings-field-grid';
    for (const [key, label, attributes] of fields) {
        const value = config[group][key];
        const input = addField(grid, label, value, attributes);
        inputs.push({group, key, input, valueType: typeof value});
    }
    card.append(grid);
    container.append(card);
    return card;
}

function updateMappingMessage() {
    $('emptyMappings').hidden = $('mappingFields').children.length > 0;
}

function addMapping(match = '', profile = '') {
    const row = node('div');
    row.className = 'settings-mapping-row';
    const matchInput = addField(row, 'Barcode match', match);
    const choices = [['', 'Select profile'], ...Object.keys(config.recipes).map(name => [name, name])];
    addField(row, 'Profile', profile, {choices, required: true});
    const remove = node('button', 'Remove');
    remove.type = 'button';
    remove.onclick = () => {
        row.remove();
        updateMappingMessage();
        $('addMapping').focus();
    };
    row.append(remove);
    $('mappingFields').append(row);
    updateMappingMessage();
    return matchInput;
}
if (section === 'recipes') $('addMapping').onclick = () => addMapping().focus();

function renderSettings(value) {
    config = value;
    inputs = [];
    if (section === 'logging') {
        $('configFields').replaceChildren();
        addGroup($('configFields'), 'Regular logging', 'regular', loggingFields, 'Scheduled recording during the test.');
        addGroup($('configFields'), 'Critical logging', 'critical', loggingFields, 'One yearly rolling file: sequence ON through the configured post-trigger duration; retains the last hour.');
    } else if (section === 'barcode') {
        $('barcodeFields').replaceChildren();
        addGroup($('barcodeFields'), 'Test identification workflow', 'barcode', workflowFields, 'Disable scanner for a fixed serial number. Choose serial-only to omit part and model. Combined mode commits the master log before barcode ACK.');
        const pcCard=addGroup($('barcodeFields'), 'Scanner connection', 'barcode', scannerFields);
        const plcCard=addGroup($('barcodeFields'), 'PLC barcode input', 'barcode', plcFields, 'Command 1 means the PLC barcode is ready. Map serial_swapped (STRING) in PLC write for the serial and repeat number.');
        addGroup($('barcodeFields'), 'Barcode capture', 'barcode', scanFields, 'Serial-only mode can use a portion of the scan for recipe matching. Set length to 0 to match the full serial number.');
        const find=k=>inputs.find(x=>x.key===k).input;
        const update=()=>{
            const enabled=find('scanner_enabled').checked;
            const plc=enabled&&find('scanner_source').value==='plc';
            find('scanner_source').disabled=!enabled;
            find('default_serial').disabled=enabled;
            find('default_serial').required=!enabled;
            if(!enabled||plc)find('scan_order').value='serial';
            if(plc)find('combined_timestamp').checked=true;
            find('scan_order').disabled=!enabled||plc;
            find('combined_timestamp').disabled=plc;
            pcCard.hidden=!enabled||plc;
            plcCard.hidden=!plc;
            for(const [k] of scannerFields)find(k).disabled=!enabled||plc;
            for(const [k] of plcFields)find(k).disabled=!plc;
            for(const k of ['serial_start','serial_length'])find(k).disabled=!enabled;
        };
        find('scanner_enabled').onchange=update;find('scanner_source').onchange=update;find('profile_download').onchange=update;update();
    } else {
        $('mappingFields').replaceChildren();
        for (const [match, recipe] of Object.entries(config.barcode.mapping)) addMapping(match, recipe);
        updateMappingMessage();
    }
}

function setStatus(message, state = '') {
    const element = $('error');
    element.textContent = message;
    element.dataset.state = state;
}

function setBusy(value) {
    busy = value;
    $('settingsFields').disabled = busy || !config;
    $('saveSettings').disabled = busy || !config;
}

$('settings').onsubmit = async event => {
    event.preventDefault();
    if (!config || busy) return;
    const invalid = inputs.find(({input}) => !input.disabled&&!input.validity.valid);
    if (invalid) {
        invalid.input.focus();
        invalid.input.reportValidity();
        return;
    }
    let next;
    try {
        if (section === 'recipes') {
            const mappings = [...$('mappingFields').children].map(row => [
                row.querySelector('input').value.trim(), row.querySelector('select').value
            ]);
            if (mappings.some(([match,recipe]) => !match || !recipe)) throw Error('Enter both barcode match and profile.');
            if (new Set(mappings.map(([match])=>match)).size !== mappings.length) throw Error('Duplicate barcode match.');
            if (mappings.some(([,recipe])=>!Object.hasOwn(config.recipes,recipe))) throw Error('Every barcode must reference a configured profile.');
            next = {mapping:Object.fromEntries(mappings)};
        } else {
            next = section === 'logging' ? structuredClone({regular:config.regular,critical:config.critical}) : {barcode:structuredClone(config.barcode)};
            for (const {group,key,input,valueType} of inputs)
                next[group][key] = valueType === 'boolean' ? input.checked : valueType === 'number' ? Number(input.value) : input.value;
            if (section === 'barcode') delete next.barcode.mapping;
        }
    } catch(error) {
        setStatus(error.message, 'error');
        return;
    }
    setBusy(true);
    setStatus('Saving configuration…');
    try {
        renderSettings(await api('/api/settings/'+section,'PUT',next));
        setStatus('Configuration saved.', 'ok');
    } catch(error) {
        setStatus(error.message,'error');
    } finally { setBusy(false); }
};

try {
    renderSettings(await api('/api/settings'));
    setStatus('');
} catch(error) {
    setStatus(error.message,'error');
} finally { setBusy(false); }

if($('databaseConfig')){try{const user=await api('/api/me');$('databaseConfig').hidden=user.role!=='Admin';$('databaseConfig').onclick=()=>window.open('/tools/database','database-config','popup,width=780,height=560')}catch{}}

if($('optionalFeatures')){
 try{const user=await api('/api/me');$('optionalFeatures').hidden=user.role!=='Admin'}catch{}
 $('optionalFeatures').onclick=async()=>{try{const value=await api('/api/features');$('nlpEnabled').checked=value.nlp_enabled;$('featureStatus').textContent='';$('featureDialog').showModal()}catch(e){setStatus(e.message,'error')}};
 $('featureCancel').onclick=()=>$('featureDialog').close();
 $('featureSave').onclick=async()=>{const btn=$('featureSave');btn.disabled=true;try{await api('/api/features','PUT',{nlp_enabled:$('nlpEnabled').checked});$('featureStatus').textContent='Saved. Report Viewer updates automatically.'}catch(e){$('featureStatus').textContent=e.message}finally{btn.disabled=false}};
}

if($('autoOutputs')){
 const refresh=async()=>{try{const {status}=await api('/api/automatic-outputs');$('autoHealth').textContent='Worker: '+status.state+' | Pending: '+status.pending+' | Archived: '+status.archived+(status.error?' | Error: '+status.error:'')+(status.last_pdf?' | Last PDF: '+status.last_pdf:'')+(status.last_csv?' | Last CSV: '+status.last_csv:'')}catch(e){$('autoHealth').textContent=e.message}};
 $('autoOutputs').onclick=async()=>{try{const {config}=await api('/api/automatic-outputs');$('archiveEnabled').checked=config.archive_enabled;$('retentionDays').value=config.retention_days;$('pdfEnabled').checked=config.pdf_enabled;$('pdfRoot').value=config.pdf_root;$('csvEnabled').checked=config.csv_enabled;$('csvRoot').value=config.csv_root;$('autoStatus').textContent='';$('autoDialog').showModal();refresh()}catch(e){setStatus(e.message,'error')}};
 $('autoClose').onclick=()=>$('autoDialog').close();
 $('autoSave').onclick=async()=>{const btn=$('autoSave');btn.disabled=true;try{await api('/api/automatic-outputs','PUT',{archive_enabled:$('archiveEnabled').checked,retention_days:Number($('retentionDays').value),pdf_enabled:$('pdfEnabled').checked,pdf_root:$('pdfRoot').value.trim(),csv_enabled:$('csvEnabled').checked,csv_root:$('csvRoot').value.trim()});$('autoStatus').textContent='Saved successfully.';refresh()}catch(e){$('autoStatus').textContent=e.message}finally{btn.disabled=false}};
 for(const btn of document.querySelectorAll('[data-output-browse]'))btn.onclick=()=>{const id=btn.dataset.outputBrowse;location.assign('/desktop/automatic-output-browse?field='+encodeURIComponent(id)+'&path='+encodeURIComponent($(id).value))};
 setInterval(()=>{if($('autoDialog').open)refresh()},3000);
}
