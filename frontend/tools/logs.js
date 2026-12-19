import {applicationSession} from './session.js';
import {$, api, node, download, fill, applyTheme} from '../common.js';

const form = $('logForm');
const recordings = $('logList');
const channelSelect = $('logChannels');
const previewLimit = 100;
const tabs = [$('graphTab'), $('tableTab')];
const chart = $('logChart');
const linePatterns = [[], [8, 4], [3, 4], [9, 3, 2, 3], [14, 4], [5, 3, 2, 3]];
const formatRange = new Intl.NumberFormat(undefined, {maximumSignificantDigits: 6});
let logFiles = [];
let channelRequest = 0;
let displayRequest = 0;
let channelsReady = false;
let loadingSamples = false;
let chartData = null;

function updateActions() {
    $('showLog').disabled = !channelsReady || loadingSamples;
    $('showLog').textContent = loadingSamples ? 'Loading samples…' : 'Display data';
    $('logExcel').disabled = $('logText').disabled = !channelsReady;
}

function clearView(message, empty = message) {
    displayRequest++;
    loadingSamples = false;
    updateActions();
    chartData = null;
    $('logStatus').textContent = message;
    $('error').hidden = true;
    $('error').textContent = '';
    for (const id of ['logFigure', 'logTableRegion', 'logTableNote']) $(id).hidden = true;
    for (const id of ['graphEmpty', 'tableEmpty']) {
        $(id).textContent = empty;
        $(id).hidden = false;
    }
}

function showError(message, error) {
    clearView(message, 'Try again or choose another recording.');
    $('error').textContent = error.message;
    $('error').hidden = false;
}

function showTab(active) {
    tabs.forEach(tab => {
        const selected = active === tab;
        tab.setAttribute('aria-selected', String(selected));
        tab.tabIndex = selected ? 0 : -1;
        $(tab.getAttribute('aria-controls')).hidden = !selected;
    });
    if (active === $('graphTab')) drawChart();
}

for (const tab of tabs) {
    tab.onclick = () => showTab(tab);
    tab.onkeydown = event => {
        if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
        event.preventDefault();
        const next = event.key === 'Home' ? tabs[0] : event.key === 'End' ? tabs[1] : tabs.find(other => other !== tab);
        showTab(next);
        next.focus();
    };
}

function logPath() {
    return '/api/logs/' + encodeURIComponent(recordings.value);
}

async function loadChannels() {
    const request = ++channelRequest;
    const oldChannels = new Set([...channelSelect.selectedOptions].map(option => option.value));
    const preserveChannels = channelSelect.dataset.recording === recordings.value;
    const record = recordings.value;
    channelSelect.replaceChildren();
    channelSelect.disabled = true;
    channelsReady = false;
    if (!record) {
        clearView('No recordings found.', 'Record a test or change the year and date filters.');
        return;
    }
    clearView('Loading channel list…');
    try {
        const data = await api(logPath() + '?count=1');
        if (request !== channelRequest) return;
        channelSelect.replaceChildren(...data.channels.map(name => new Option(name, name, false, preserveChannels && oldChannels.has(name))));
        channelSelect.dataset.recording = record;
        channelSelect.disabled = !data.channels.length;
        channelsReady = true;
        clearView('Ready to display.', 'Select Display data to load the requested samples.');
    } catch (error) {
        if (request === channelRequest) showError('Could not load channels.', error);
    }
}

async function filterLogs() {
    const year = $('logYear').value;
    const matchesYear = logFiles.filter(log => !year || log.date.slice(0, 4) === year);
    fill('logDate', matchesYear.map(log => log.date), 'All dates');
    const date = $('logDate').value;
    const matches = matchesYear.filter(log => !date || log.date === date);
    const previous = recordings.value;
    recordings.replaceChildren(...matches.map(log => new Option(
        log.kind === 'critical' && log.retention_seconds ? 'Critical · ' + log.date + ' · Last 1 hour' : [log.serial || 'Unregistered', 'Repeat ' + (log.repeat ?? '—'), log.kind+(log.archived?' · Archived':'')].join(' · '), log.id
    )));
    if (matches.some(log => log.id === previous)) recordings.value = previous;
    recordings.disabled = !matches.length;
    if (!matches.length) recordings.append(new Option('No recordings found', ''));
    await loadChannels();
}

async function loadLogs() {
    channelRequest++;
    channelsReady = false;
    clearView('Loading recorded tests…');
    for (const id of ['refreshLogs', 'logYear', 'logDate', 'logList', 'logChannels']) $(id).disabled = true;
    try {
        logFiles = await api('/api/logs');
        fill('logYear', logFiles.map(log => log.date.slice(0, 4)), 'All years');
        $('logYear').disabled = $('logDate').disabled = !logFiles.length;
        await filterLogs();
    } catch (error) {
        showError('Could not load recorded tests.', error);
    } finally {
        $('refreshLogs').disabled = false;
    }
}

function logQuery() {
    return new URLSearchParams({
        channels: [...channelSelect.selectedOptions].map(option => option.value).join(','),
        start: $('logStart').value,
        count: $('logCount').value
    });
}

function renderTable(channels, rows, start) {
    const heading = node('tr');
    for (const channel of ['Sample', ...channels]) {
        const cell = node('th', channel);
        cell.scope = 'col';
        heading.append(cell);
    }
    const head = node('thead');
    head.append(heading);
    const body = node('tbody');
    rows.slice(0, previewLimit).forEach((row, index) => {
        const line = node('tr');
        line.append(node('td', start + index), ...row.map(value => node('td', value ?? '—')));
        body.append(line);
    });
    $('logTable').replaceChildren(head, body);
    $('logTableRegion').hidden = false;
    $('tableEmpty').hidden = true;
    const note = $('logTableNote');
    note.hidden = rows.length <= previewLimit;
    note.textContent = 'Preview shows the first ' + previewLimit + ' samples. Export includes the full selection.';
}

function renderGraph(channels, rows, start) {
    const traces = [];
    channels.forEach((name, channel) => {
        if (name === 'timestamp') return;
        let min = Infinity;
        let max = -Infinity;
        for (const row of rows) {
            const value = row[channel];
            if (!Number.isFinite(value)) continue;
            min = Math.min(min, value);
            max = Math.max(max, value);
        }
        if (Number.isFinite(min)) traces.push({name, channel, min, max});
    });
    if (!traces.length) {
        $('graphEmpty').textContent = 'This selection has no numeric channels. Open Table to view its samples.';
        return;
    }
    chartData = {rows, traces, start};
    $('logLegend').replaceChildren(...traces.map((trace, index) => {
        const item = node('li');
        const swatch = node('span');
        swatch.className = 'log-swatch';
        swatch.style.setProperty('--trace-color', 'var(--log-trace-' + index % linePatterns.length + ')');
        swatch.style.borderTopStyle = index % linePatterns.length ? 'dashed' : 'solid';
        swatch.setAttribute('aria-hidden', 'true');
        item.append(swatch, node('strong', trace.name), node('span', formatRange.format(trace.min) + ' – ' + formatRange.format(trace.max)));
        return item;
    }));
    $('graphEmpty').hidden = true;
    $('logFigure').hidden = false;
    drawChart();
}

function drawChart() {
    if (!chartData || $('graphPanel').hidden) return;
    const {width, height} = chart.getBoundingClientRect();
    if (width < 100 || height < 90) return;
    const {rows, traces, start} = chartData;
    const ratio = window.devicePixelRatio || 1;
    chart.width = Math.round(width * ratio);
    chart.height = Math.round(height * ratio);
    const ctx = chart.getContext('2d');
    ctx.scale(ratio, ratio);
    const styles = getComputedStyle(chart);
    const left = 50, right = width - 20, top = 20, bottom = height - 52;
    ctx.font = '12px "Segoe UI", sans-serif';
    ctx.fillStyle = styles.getPropertyValue('--muted').trim();
    ctx.strokeStyle = styles.getPropertyValue('--line').trim();
    ctx.textBaseline = 'middle';
    ctx.textAlign = 'right';
    for (let tick = 0; tick <= 4; tick++) {
        const y = bottom - tick / 4 * (bottom - top);
        ctx.beginPath();
        ctx.moveTo(left, y);
        ctx.lineTo(right, y);
        ctx.stroke();
        ctx.fillText(tick * 25 + '%', left - 7, y);
    }
    ctx.textAlign = 'center';
    const xTicks = Math.min(4, rows.length - 1);
    for (let tick = 0; tick <= xTicks; tick++) {
        const fraction = xTicks ? tick / xTicks : .5;
        ctx.fillText(String(start + Math.round(fraction * (rows.length - 1))), left + fraction * (right - left), bottom + 14);
    }
    ctx.fillText('Sample index', (left + right) / 2, height - 13);

    const last = rows.length - 1;
    const stride = Math.max(1, Math.ceil(rows.length / Math.max(800, width * 2)));
    traces.forEach(({channel, min, max}, index) => {
        const color = styles.getPropertyValue('--log-trace-' + index % linePatterns.length).trim();
        ctx.strokeStyle = ctx.fillStyle = color;
        ctx.lineWidth = 2;
        ctx.setLineDash(linePatterns[index % linePatterns.length]);
        ctx.beginPath();
        let continuing = false;
        for (let sample = 0; sample <= last; sample = sample === last ? last + 1 : Math.min(last, sample + stride)) {
            const value = rows[sample][channel];
            if (!Number.isFinite(value)) {
                continuing = false;
                continue;
            }
            const x = left + (last ? sample / last : .5) * (right - left);
            const y = bottom - (max === min ? .5 : (value - min) / (max - min)) * (bottom - top);
            if (continuing) ctx.lineTo(x, y);
            else {
                ctx.fillRect(x - 1, y - 1, 2, 2);
                ctx.moveTo(x, y);
            }
            continuing = true;
        }
        ctx.stroke();
    });
}

async function displayLog(event) {
    event.preventDefault();
    if (!channelsReady || loadingSamples) return;
    const start = Number($('logStart').value);
    const query = logQuery();
    clearView('Loading samples…');
    loadingSamples = true;
    updateActions();
    const request = displayRequest;
    try {
        const {channels, rows} = await api(logPath() + '?' + query);
        if (request !== displayRequest) return;
        if (!rows.length) {
            clearView('No samples in this range.', 'Adjust Start sample or Samples and try again.');
            return;
        }
        $('logStatus').textContent = rows.length.toLocaleString() + (rows.length === 1 ? ' sample' : ' samples')
            + ' · ' + channels.length + (channels.length === 1 ? ' channel' : ' channels');
        renderTable(channels, rows, start);
        renderGraph(channels, rows, start);
    } catch (error) {
        if (request === displayRequest) showError('Could not display samples.', error);
    } finally {
        if (request === displayRequest) {
            loadingSamples = false;
            updateActions();
        }
    }
}

function exportLog(format) {
    if (channelsReady && form.reportValidity()) download(logPath() + '/export/' + format + '?' + logQuery());
}

function themeChanged() {
    applyTheme();
    drawChart();
}
themeChanged();
window.addEventListener('storage', themeChanged);
new ResizeObserver(drawChart).observe(chart);
$('closeTool').onclick = () => window.close();
$('refreshLogs').onclick = loadLogs;
$('logYear').onchange = $('logDate').onchange = filterLogs;
recordings.onchange = loadChannels;
for (const field of [channelSelect, $('logStart'), $('logCount')]) {
    field.onchange = () => {
        if (channelsReady) clearView('Selection changed.', 'Select Display data to load the requested samples.');
    };
}
form.onsubmit = displayLog;
$('logExcel').onclick = () => exportLog('xlsx');
$('logText').onclick = () => exportLog('txt');
await applicationSession();
await loadLogs();
