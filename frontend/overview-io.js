import {$, api, node} from './common.js';

const refreshMs = 500;
const keyOf = name => name.trim().replace(/\s+/g, ' ').toLowerCase();
const groupTitles = {DO: 'Output indications', DI: 'Input feedback'};
const groupNames = {DO: 'Output', DI: 'Feedback'};
const presenceChannel = keyOf('TEST UNIT PRESENCE');
const fixtureUp = keyOf('FIXTURE CYL.-1 UP');
const fixtureDown = keyOf('FIXTURE CYL.-1 DOWN');
const mimicGroups = [
    {title: 'LH Home', home: true, rows: [
        {label: 'Servo Home', DI: 'LH SERVO HOME'},
        {label: 'Program Home', DI: 'LH PROGRAM HOME'}
    ]},
    {title: 'Fixture cylinder 1', rows: [
        {label: 'Up', DO: 'FIXTURE CYL.-1 UP', DI: 'FIXTURE CYL.-1 UP'},
        {label: 'Down', DO: 'FIXTURE CYL.-1 DOWN', DI: 'FIXTURE CYL.-1 DOWN'}
    ]},
    {title: 'Position lock', rows: [
        {label: 'Lock', DO: 'POSITION LOCK', DI: 'POSITION LOCK'},
        {label: 'Unlock', DO: 'POSITION UNLOCK', DI: 'POSITION UNLOCK'}
    ]},
    {title: 'RH Home', home: true, rows: [
        {label: 'Servo Home', DI: 'RH SERVO HOME'},
        {label: 'Program Home', DI: 'RH PROGRAM HOME'}
    ]},
    {title: 'Machine feedback', rows: [
        {label: 'Machine home', DO: 'MACHINE HOME INDICATION'},
        {label: 'Test unit present', DI: 'TEST UNIT PRESENCE'}
    ]}
];

const labels = {
    waiting: 'Waiting',
    unmapped: 'Unmapped',
    unavailable: 'Unavailable',
    stale: 'Feedback unavailable',
    invalid: 'Invalid',
    on: 'ON',
    off: 'OFF'
};

function statusFor(channel, connected) {
    if (!connected) return 'stale';
    if (!channel) return 'unmapped';
    if (channel.quality === 'stale') return 'stale';
    if (channel.quality === 'good' && typeof channel.value === 'boolean') {
        return channel.value ? 'on' : 'off';
    }
    return channel.quality === 'invalid' ? 'invalid' : 'unavailable';
}

export function updateIndicator(indicator, state) {
    if (indicator.dataset.state === state) return;
    const label = labels[state];
    indicator.dataset.state = state;
    indicator.textContent = state === 'stale' || state === 'unavailable' ? '--' : indicator.closest('.press-io') && state !== 'on' && state !== 'off' ? '—' : label;
    const description = indicator.dataset.channel + ' ' + groupNames[indicator.dataset.group] + ' · ' + label;
    indicator.title = description;
    indicator.setAttribute('aria-label', description);
}

export function startOverviewIO(configuration, updatePresence, updateFixture, updateAdapters) {
    const groups = ['DO', 'DI'];
    const configured = Object.fromEntries(groups.map(group => [
        group, new Set(configuration[group].map(keyOf))
    ]));
    const indicators = {DO: new Map(), DI: new Map()};

    function createIndicator(group, name) {
        const indicator = node('span');
        indicator.className = 'overview-io-state';
        indicator.dataset.group = group;
        indicator.dataset.channel = name;
        indicators[group].set(keyOf(name), indicator);
        return indicator;
    }

    if (updatePresence) {
        const mimic = $('pressIO');
        for (const {title, rows, home} of mimicGroups) {
            const table = node('table');
            const caption = table.createCaption();
            caption.textContent = title;
            // The four home lamps remain visible even with a legacy profile or no mapping.
            // Their values are resolved from the active read-only DI map on every poll.
            if (home) table.classList.add('home-feedback');
            const show = (row, group) => row[group] && (home || configured[group].has(keyOf(row[group])));
            const columns = groups.filter(group => rows.some(row => show(row, group)));
            if (!columns.length) continue;
            const header = table.createTHead().insertRow();
            const signalHeading = node('th', 'Signal');
            signalHeading.scope = 'col';
            header.append(signalHeading);
            for (const group of columns) {
                const heading = node('th', home ? 'Feedback' : group);
                heading.scope = 'col';
                heading.title = groupNames[group];
                header.append(heading);
            }
            const body = table.createTBody();
            for (const row of rows) {
                const line = body.insertRow();
                const name = node('th', row.label);
                name.scope = 'row';
                line.append(name);
                for (const group of columns) {
                    const cell = line.insertCell();
                    if (show(row, group)) {
                        cell.append(createIndicator(group, row[group]));
                    }
                }
            }
            mimic.append(table);
        }
        mimic.hidden = !mimic.childElementCount;
    }

    const container = $('overviewIOGroups');
    const inputsOnly = Boolean(updatePresence);
    const sideGroups = inputsOnly ? ['DI'] : groups;
    if (inputsOnly) {
        $('overviewIOTitle').textContent = 'DI feedback';
        container.classList.add('overview-io-inputs-only');
        container.setAttribute('aria-label', 'Digital input feedback');
    }
    for (const group of sideGroups) {
        const section = node('section');
        section.className = inputsOnly ? 'overview-io-matrix' : 'overview-io-group';
        const list = node('ul');
        for (const name of configuration[group]) {
            const key = keyOf(name);
            if (indicators[group].has(key)) continue;
            const row = node('li');
            row.append(node('span', name), createIndicator(group, name));
            list.append(row);
        }
        if (!list.childElementCount) continue;
        if (!inputsOnly) {
            const heading = node('h4', groupTitles[group]);
            const groupCode = node('span', group);
            groupCode.className = 'overview-io-code';
            heading.prepend(groupCode);
            section.append(heading);
        }
        section.append(list);
        container.append(section);
    }
    const overview = $('overviewIO');
    overview.hidden = !container.childElementCount;
    overview.closest('.result-panel').classList.toggle('result-with-io', !overview.hidden);

    for (const group of groups) {
        for (const indicator of indicators[group].values()) updateIndicator(indicator, 'waiting');
    }
    let latest;
    let timer;
    let closed = false;
    function render(data) {
        updateAdapters?.(data);
        for (const group of groups) {
            const channels = new Map((data?.groups?.[group] ?? []).map(row => [keyOf(row.name), row]));
            const state = key => data ? statusFor(channels.get(key), data.connected) : 'unavailable';
            for (const [key, indicator] of indicators[group]) updateIndicator(indicator, state(key));
            if (group === 'DI' && updatePresence) {
                updatePresence(configured.DI.has(presenceChannel) ? state(presenceChannel) : 'unmapped');
                if(updateFixture)updateFixture(...[fixtureUp,fixtureDown].map(key=>configured.DI.has(key)?state(key):'unmapped'));
            }
        }
    }
    async function refresh() {
        if (closed) return;
        if (!$('main').classList.contains('hidden')) {
            try {
                latest = await api('/api/io', 'GET', undefined, AbortSignal.timeout(1500));
                if (!closed) render(latest);
            } catch {
                if (!closed) render(latest ? {...latest, connected: false} : null);
            }
        }
        if (!closed) timer = setTimeout(refresh, refreshMs);
    }
    window.addEventListener('pagehide', () => {
        closed = true;
        clearTimeout(timer);
    }, {once: true});
    refresh();
}
