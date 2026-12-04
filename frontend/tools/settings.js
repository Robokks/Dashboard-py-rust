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
    ['bytesize', 'Data bits', {choices: [[7, '7'], [8, '8']]}]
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
}

function updateMappingMessage() {
    $('emptyMappings').hidden = $('mappingFields').children.length > 0;
}

function addMapping(match = '', profile = '') {
    const row = node('div');
    row.className = 'settings-mapping-row';
    const matchInput = addField(row, 'Barcode match', match);
    const profileInput = addField(row, 'Recipe', profile);
    profileInput.setAttribute('list', 'recipeChoices');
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
        addGroup($('configFields'), 'Critical logging', 'critical', loggingFields, 'Buffered recording around critical events.');
    } else if (section === 'barcode') {
        $('barcodeFields').replaceChildren();
        addGroup($('barcodeFields'), 'Scanner connection', 'barcode', scannerFields);
        addGroup($('barcodeFields'), 'Barcode capture', 'barcode', scanFields, 'Serial-only mode can use a portion of the scan for recipe matching. Set length to 0 to match the full serial number.');
    } else {
        $('settingsJson').value = JSON.stringify(config.recipes, null, 2);
        $('mappingFields').replaceChildren();
        for (const [match, recipe] of Object.entries(config.barcode.mapping)) addMapping(match, recipe);
        updateMappingMessage();
        updateRecipeChoices(config.recipes);
    }
}

function updateRecipeChoices(recipes) {
    $('recipeChoices').replaceChildren(...Object.keys(recipes).map(name => new Option(name)));
}
if (section === 'recipes') $('settingsJson').addEventListener('input', () => {
    try {
        const recipes = JSON.parse($('settingsJson').value);
        if (recipes && typeof recipes === 'object' && !Array.isArray(recipes)) updateRecipeChoices(recipes);
    } catch { /* Keep the last valid choices while the definition is being edited. */ }
});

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
    const invalid = inputs.find(({input}) => !input.validity.valid);
    if (invalid) {
        invalid.input.focus();
        invalid.input.reportValidity();
        return;
    }
    let next;
    try {
        if (section === 'recipes') {
            const recipes = JSON.parse($('settingsJson').value);
            if (!recipes || typeof recipes !== 'object' || Array.isArray(recipes) || !Object.keys(recipes).length)
                throw Error('Enter at least one named recipe.');
            const mappings = [...$('mappingFields').children].map(row => [...row.querySelectorAll('input')].map(input => input.value.trim()));
            if (mappings.some(([match,recipe]) => !match || !recipe)) throw Error('Enter both barcode match and profile.');
            if (new Set(mappings.map(([match])=>match)).size !== mappings.length) throw Error('Duplicate barcode match.');
            if (mappings.some(([,recipe])=>!Object.hasOwn(recipes,recipe))) throw Error('Every barcode must reference a configured profile.');
            next = {recipes,mapping:Object.fromEntries(mappings)};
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
