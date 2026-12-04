import {$, api, node, applyTheme} from '../common.js';

applyTheme();
window.addEventListener('storage', applyTheme);
$('closeTool').onclick = () => window.close();

const tabs = [...document.querySelectorAll('.settings-nav [role=tab]')];
function showPanel(tab) {
    for (const button of tabs) {
        const active = button === tab;
        button.setAttribute('aria-selected', String(active));
        button.tabIndex = active ? 0 : -1;
        $(button.getAttribute('aria-controls')).hidden = !active;
    }
    document.querySelector('.settings-content').scrollTop = 0;
}
for (const [index, tab] of tabs.entries()) {
    tab.onclick = () => showPanel(tab);
    tab.onkeydown = event => {
        const destinations = {ArrowLeft: (index + tabs.length - 1) % tabs.length,
            ArrowRight: (index + 1) % tabs.length, Home: 0, End: tabs.length - 1};
        if (!Object.hasOwn(destinations, event.key)) return;
        event.preventDefault();
        const next = tabs[destinations[event.key]];
        showPanel(next);
        next.focus();
    };
}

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
$('addMapping').onclick = () => addMapping().focus();

function renderSettings(value) {
    config = value;
    inputs = [];
    $('configFields').replaceChildren();
    $('barcodeFields').replaceChildren();
    $('mappingFields').replaceChildren();
    addGroup($('configFields'), 'Regular logging', 'regular', loggingFields, 'Scheduled recording during the test.');
    addGroup($('configFields'), 'Critical logging', 'critical', loggingFields, 'Buffered recording around critical events.');
    addGroup($('barcodeFields'), 'Scanner connection', 'barcode', scannerFields);
    addGroup($('barcodeFields'), 'Barcode capture', 'barcode', scanFields, 'Serial-only mode can use a portion of the scan for recipe matching. Set length to 0 to match the full serial number.');
    for (const [match, recipe] of Object.entries(config.barcode.mapping)) addMapping(match, recipe);
    updateMappingMessage();
    $('recipeChoices').replaceChildren(...Object.keys(config.recipes).map(name => new Option(name)));
    $('settingsJson').value = JSON.stringify(config.recipes, null, 2);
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
    $('backup').disabled = busy;
}

$('settings').onsubmit = async event => {
    event.preventDefault();
    if (!config || busy) return;
    const invalid = inputs.find(({input}) => !input.validity.valid);
    if (invalid) {
        showPanel(invalid.group === 'barcode' ? $('barcodeTab') : $('loggingTab'));
        invalid.input.focus();
        invalid.input.reportValidity();
        return;
    }
    let recipes;
    try {
        recipes = JSON.parse($('settingsJson').value);
        if (!recipes || typeof recipes !== 'object' || Array.isArray(recipes) || !Object.keys(recipes).length) {
            throw Error('Enter an object containing at least one named recipe.');
        }
    } catch (error) {
        showPanel($('recipesTab'));
        $('settingsJson').focus();
        setStatus('Invalid recipe JSON. ' + error.message, 'error');
        return;
    }
    const next = structuredClone({regular: config.regular, critical: config.critical, barcode: config.barcode, recipes});
    for (const {group, key, input, valueType} of inputs) {
        next[group][key] = valueType === 'boolean' ? input.checked : valueType === 'number' ? Number(input.value) : input.value;
    }
    next.barcode.mapping = Object.fromEntries([...$('mappingFields').children].map(row =>
        [...row.querySelectorAll('input')].map(input => input.value)
    ));
    setBusy(true);
    setStatus('Saving configuration…');
    try {
        renderSettings(await api('/api/settings', 'PUT', next));
        setStatus('Configuration saved.', 'ok');
    } catch (error) {
        setStatus(error.message, 'error');
    } finally {
        setBusy(false);
    }
};

$('backup').onclick = async () => {
    if (busy) return;
    setBusy(true);
    setStatus('Creating backup…');
    try {
        const result = await api('/api/backup', 'POST', {});
        setStatus('Backup created: ' + result.file, 'ok');
    } catch (error) {
        setStatus(error.message, 'error');
    } finally {
        setBusy(false);
    }
};

try {
    const [user, value] = await Promise.all([api('/api/me'), api('/api/settings')]);
    renderSettings(value);
    $('backup').hidden = !user.permissions.includes('backup');
    setStatus('');
} catch (error) {
    setStatus(error.message, 'error');
} finally {
    setBusy(false);
}
