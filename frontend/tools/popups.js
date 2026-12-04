import {$, api, applyTheme, node} from '../common.js';

applyTheme();
window.addEventListener('storage', applyTheme);
$('closeTool').onclick = () => window.close();

let definitions = [];
let busy = true;

function setStatus(message, state = '') {
    $('importStatus').textContent = message;
    $('importStatus').dataset.state = state;
}

function addTable(title, headings, rows) {
    if (!rows.length) return;
    const section = node('section');
    section.className = 'definition-group';
    const scroll = node('div');
    scroll.className = 'table-wrap';
    const table = node('table');
    table.className = 'engineering-table';
    table.setAttribute('aria-label', title);
    const head = table.createTHead().insertRow();
    for (const heading of headings) {
        const cell = node('th', heading);
        cell.scope = 'col';
        head.append(cell);
    }
    const body = table.createTBody();
    for (const values of rows) {
        const row = body.insertRow();
        for (const value of values) row.insertCell().textContent = value === '' || value == null ? '—' : value;
    }
    scroll.append(table);
    section.append(node('h3', title), scroll);
    $('definitionSections').append(section);
}

function contentRows(popup) {
    const content = popup.content ?? [];
    const rows = content.map(item => {
        const properties = [];
        if (item.type === 'text') {
            if (item.blink) properties.push(item.blink_ms ? `Blink every ${item.blink_ms} ms` : 'Blink');
            if (item.font_size) properties.push(`${item.font_size} px`);
            if (item.color) properties.push('Text ' + item.color);
            if (item.background) properties.push('Background ' + item.background);
        } else if (item.type === 'video') {
            properties.push(item.autoplay ? 'Autoplay' : 'Play manually');
            if (item.loop) properties.push('Loop');
            properties.push(item.audio ? 'Sound on' : 'Muted');
        }
        return [item.type, item.type === 'text' ? item.text : item.path, properties.join(' · ')];
    });
    if (!content.length) {
        if (popup.message) rows.push(['text', popup.message, popup.blink ? 'Blink' : '']);
        if (popup.media) rows.push(['media', popup.media, '']);
    }
    return rows;
}

function showDefinition() {
    const popup = definitions[$('popupList').selectedIndex];
    $('popupPreview').hidden = !popup;
    $('emptyPreview').hidden = Boolean(popup);
    $('definitionSections').replaceChildren();
    if (!popup) return;
    $('definitionTitle').textContent = popup.title;
    const trigger = popup.trigger === 'step' ? 'Step' : 'Telegram popup ID';
    const state = popup.enabled === false ? 'Disabled' : 'Enabled';
    $('definitionTrigger').textContent = [`Popup ${popup.id}`, `${trigger} ${popup.value}`,
        popup.popup_type, state].filter(Boolean).join(' · ');
    addTable('Instruction content', ['Type', 'Text or file location', 'Display options'], contentRows(popup));
    addTable('Live parameters', ['Telegram tag', 'Alias', 'Unit', 'Decimals', 'Min', 'Max'],
        popup.parameters.map(tag => {
            const options = popup.parameter_options?.[tag] ?? {};
            return [tag, options.alias, options.unit, options.precision, options.min, options.max];
        }));
    addTable('Response buttons', ['Button', 'PLC write', 'Destination', 'Type', 'Value'],
        popup.buttons.map(button => {
            const write = button.write_enabled ?? Boolean(button.address);
            return [button.display_label || button.label, write ? 'Yes' : 'No', write ? button.address : '',
                write ? button.type : '', write ? button.value : ''];
        }));
}

function loadDefinitions(result) {
    const selected = $('popupList').value;
    definitions = result.popups;
    $('popupList').replaceChildren(...definitions.map(popup =>
        new Option(`${popup.id} · ${popup.title}`, String(popup.id))));
    const previous = definitions.findIndex(popup => String(popup.id) === selected);
    $('popupList').selectedIndex = previous >= 0 ? previous : definitions.length ? 0 : -1;
    $('popupList').disabled = !definitions.length;
    $('definitionCount').textContent = `${definitions.length} definition${definitions.length === 1 ? '' : 's'}`;
    $('emptyPreview').textContent = 'Import a popup master file to view its definitions.';
    showDefinition();
}
$('popupList').onchange = showDefinition;

function fileError(file) {
    if (!/\.(?:xlsx?|csv)$/i.test(file.name)) return 'Select an .xls, .xlsx or .csv file.';
    if (file.size === 0) return 'The selected file is empty. Choose a file containing popup definitions.';
    if (file.size > 4 * 1024 * 1024) return 'The popup master file exceeds the 4 MB import limit.';
    return '';
}

function setControls() {
    const file = $('masterFile').files[0];
    $('masterFile').disabled = busy;
    $('importFile').disabled = busy || !file || Boolean(fileError(file));
}

$('masterFile').onchange = () => {
    const file = $('masterFile').files[0];
    const error = file && fileError(file);
    setControls();
    setStatus(error || (file ? 'Ready to import ' + file.name + '.' : ''), error ? 'error' : '');
};

$('popupImport').onsubmit = async event => {
    event.preventDefault();
    const file = $('masterFile').files[0];
    if (busy || !file || fileError(file)) return;
    busy = true;
    setControls();
    setStatus('Validating and importing ' + file.name + '…');
    try {
        const query = new URLSearchParams({filename: file.name});
        const response = await fetch('/api/popup-config/import?' + query, {method: 'POST', body: file});
        const result = await response.json().catch(() => null);
        if (!response.ok) throw Error(result?.detail || `Import failed (HTTP ${response.status}).`);
        loadDefinitions(result);
        $('masterFile').value = '';
        setStatus(`Imported ${file.name}. ${$('definitionCount').textContent} saved.`, 'ok');
    } catch (error) {
        setStatus(error.message, 'error');
        $('importStatus').focus();
    } finally {
        busy = false;
        setControls();
    }
};

try {
    loadDefinitions(await api('/api/popup-config'));
    setStatus('');
} catch (error) {
    $('emptyPreview').textContent = 'Current definitions could not be loaded.';
    setStatus(error.message, 'error');
} finally {
    busy = false;
    setControls();
}
