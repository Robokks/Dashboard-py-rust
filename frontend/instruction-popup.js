import {$, api, node} from './common.js';

const defaultFormat = new Intl.NumberFormat(undefined, {maximumFractionDigits: 2});

function configuredContent(popup) {
    if (Array.isArray(popup.content)) return popup.content;
    const blocks = [];
    if (popup.message) blocks.push({type: 'text', text: popup.message, blink: popup.blink});
    if (popup.media) {
        const video = /\.(mp4|webm|ogv)$/i.test(popup.media);
        blocks.push({type: video ? 'video' : 'image', path: popup.media, autoplay: video, loop: video});
    }
    return blocks;
}

function applyBackgroundBlink(element, block) {
    element.classList.add('attention');
    // One interval per background phase; legacy fast settings are bounded.
    const interval = Math.max(500, Math.min(60000, Number(block.blink_ms) || 500));
    element.style.setProperty('--blink-period', (2 * interval) + 'ms');
    if (block.background) element.style.setProperty('--blink-normal', block.background);
    if (block.blink_background) element.style.setProperty('--blink-highlight', block.blink_background);
}

function renderBlock(block, popup, releaseMedia, preview = false) {
    if (block.type === 'text') {
        const paragraph = node('p');
        paragraph.className = 'instruction-text';
        paragraph.dataset.textAlign = ['left', 'center', 'right'].includes(block.text_align) ? block.text_align : 'left';
        paragraph.dataset.verticalAlign = ['top', 'center', 'bottom'].includes(block.vertical_align) ? block.vertical_align : 'top';
        paragraph.append(node('span', block.text));
        if (block.color) paragraph.style.color = block.color;
        if (block.background) paragraph.style.setProperty('--blink-normal', block.background);
        if (block.font_size) paragraph.style.fontSize = block.font_size + 'px';
        if (block.blink) applyBackgroundBlink(paragraph, block);
        return paragraph;
    }
    const figure = node('figure');
    figure.className = 'instruction-media';
    const video = block.type === 'video';
    const item = node(video ? 'video' : 'img');
    const filename = block.filename || (block.path?.startsWith('/assets/') ? block.path.split('/').pop() : '');
    const onError = () => {
        const error = node('figcaption', (video ? 'Video' : 'Image') + ' unavailable' + (filename ? ' · ' + filename : ''));
        error.className = 'instruction-media-error';
        const native=figure.querySelector('.native-preview-video');
        figure.replaceChildren(error);
        if(native)figure.append(native);
    };
    const playbackError = async () => {
        if (!figure.isConnected) return;
        if (!preview && video && item.error?.code === MediaError.MEDIA_ERR_SRC_NOT_SUPPORTED && block.url) {
            try {
                const {attachNativeVideo} = await import('./popup-video.js');
                if (figure.isConnected) {
                    releaseMedia.push(attachNativeVideo(item, {...block, occurrence: popup.occurrence}, onError));
                }
            } catch {
                if (figure.isConnected) onError();
            }
        } else {
            onError();
        }
    };
    item.addEventListener('error', playbackError, {once: true});
    if (video) {
        item.controls = true;
        item.preload = 'metadata';
        item.muted = !block.audio;
        item.loop = Boolean(block.loop);
        item.autoplay = Boolean(block.autoplay);
    } else {
        item.alt = filename || popup.title;
    }
    figure.append(item);
    if(preview && video && navigator.userAgent.includes('QtWebEngine')){
        const native=node('button','Play in native video preview');
        native.type='button';
        native.className='native-preview-video';
        native.onclick=()=>window.location.assign('/desktop/popup-video-preview?'+new URLSearchParams({path:block.path||''}));
        figure.append(native);
        item.autoplay=false;
    }
    const url = block.url || block.path || '';
    if (url.startsWith('/api/popup-media/') || url.startsWith('/assets/') || (preview && url.startsWith('/api/popup-config/preview-media?'))) item.src = url;
    else onError();
    return figure;
}

export function createInstructionPopup(tags, canRespond, {preview = false} = {}) {
    const dialog = $('instruction');
    const title = $('popupTitle');
    const content = $('popupMessage');
    const body = dialog.querySelector('.instruction-body');
    const buttons = $('popupButtons');
    const status = $('popupStatus');
    const tagsById = new Map(tags.map(tag => [tag.id, tag]));
    let current;

    dialog.addEventListener('cancel', event => {event.preventDefault();if(preview)close()});

    function close() {
        if (!current) return;
        for (const release of current.releaseMedia) release();
        for (const video of content.querySelectorAll('video')) {
            video.pause();
            video.removeAttribute('src');
            video.load();
        }
        if (dialog.open) dialog.close();
        dialog.style.removeProperty('--popup-width');
        dialog.style.removeProperty('--popup-height');
        content.replaceChildren();
        body.classList.remove('attention', 'positioned-text');
        for (const key of ['--blink-period', '--blink-normal', '--blink-highlight']) body.style.removeProperty(key);
        current = undefined;
    }

    function setStatus(text, state = '') {
        if (status.textContent !== text) status.textContent = text;
        status.dataset.state = state;
    }

    function setControls() {
        for (const button of buttons.children) button.disabled = current.busy || Boolean(current.response);
    }

    function showResponse(label) {
        current.response = label;
        setStatus(label + ' recorded. Waiting for ' + current.triggerLabel + ' to change.', 'recorded');
        setControls();
    }

    async function respond(option) {
        const request = current;
        if (preview) {setStatus('Preview: '+(option.display_label || option.label)+' selected. No PLC write.');return;}
        if (!request || request.busy || request.response) return;
        request.busy = true;
        setControls();
        setStatus('Sending response…');
        try {
            await api('/api/sim', 'POST', {
                action: 'popup_response', id: request.popup.id, occurrence: request.popup.occurrence, button: option.label
            });
            if (current === request) showResponse(option.display_label || option.label);
        } catch (error) {
            if (current === request && !request.response) setStatus(error.message, 'error');
        } finally {
            if (current === request) {
                request.busy = false;
                setControls();
            }
        }
    }

    function show(popup, simulation) {
        const triggerLabel = popup.trigger === 'step' ? 'step ' + popup.value : 'popup ID ' + popup.value;
        current = {popup, triggerLabel, busy: false, response: '', readings: [], releaseMedia: []};
        for (const [key, property, min, max] of [
            ['width_px', '--popup-width', 320, 3840], ['height_px', '--popup-height', 300, 2160]
        ]) {
            const size = Number(popup[key]);
            if (Number.isInteger(size) && size >= min && size <= max) dialog.style.setProperty(property, size+'px');
            else dialog.style.removeProperty(property);
        }
        title.textContent = popup.title || 'Untitled popup';
        $('popupIdentifier').textContent = 'Popup ID ' + popup.id + (popup.trigger === 'step' ? '   ·   Step ' + popup.value : '');
        const blocks = configuredContent(popup);
        body.classList.toggle('positioned-text', blocks.some(block => block.type === 'text' && ['center','bottom'].includes(block.vertical_align)));
        content.replaceChildren(...blocks.map(block => renderBlock(block, popup, current.releaseMedia, preview)));
        // The first enabled text block also controls the popup body background.
        // Header, readings, response buttons and media retain their normal styling.
        const attention = blocks.find(block => block.type === 'text' && block.blink);
        if (attention) applyBackgroundBlink(body, attention);
        if(preview && !content.childElementCount)content.append(node('p','No instruction content configured. Add text, an image or a video.'));

        const values = $('popupValues');
        values.replaceChildren();
        for (const id of popup.parameters || []) {
            const tag = tagsById.get(id);
            const options = popup.parameter_options?.[id] || {};
            const candidate = options.precision === '' || options.precision == null ? undefined : Number(options.precision);
            const precision = Number.isInteger(candidate) && candidate >= 0 && candidate <= 12 ? candidate : undefined;
            const format = Number.isInteger(precision) ? new Intl.NumberFormat(undefined, {
                minimumFractionDigits: precision, maximumFractionDigits: precision
            }) : defaultFormat;
            const field = node('div');
            const reading = node('span', '—');
            const unit = node('small', options.unit || tag?.unit);
            const advisory = node('span', 'Outside configured limits');
            advisory.className = 'instruction-limit';
            advisory.hidden = true;
            const value = node('dd');
            value.append(reading, unit);
            field.append(node('dt', options.alias || tag?.label || id.replaceAll('_', ' ')), value, advisory);
            values.append(field);
            current.readings.push({id, field, reading, unit, advisory, options, format});
        }
        $('popupReadings').hidden = !current.readings.length;

        buttons.replaceChildren();
        if (canRespond && simulation) {
            for (const option of popup.buttons || []) {
                const button = node('button', option.display_label || option.label);
                button.type = 'button';
                if (/^(ok|confirm|accept|yes)$/i.test(option.label)) button.className = 'primary';
                button.addEventListener('click', () => respond(option));
                buttons.append(button);
            }
        }
        if(preview) setStatus('PREVIEW ONLY · Sample readings · No PLC writes');
        else setStatus(buttons.childElementCount ? 'Awaiting operator response.' : 'Waiting for ' + triggerLabel + ' to change.');
        dialog.showModal();
        title.focus();
    }

    function render(data, good) {
        const popup = data.popup;
        if (!good || !popup || $('barcode').open || $('fault').open) {
            close();
            return;
        }
        if (!current || current.popup.occurrence !== popup.occurrence) {
            close();
            show(popup, data.mode === 'SIMULATION ONLY');
        }
        if (popup.response && !current.response) {
            const option = popup.buttons.find(button => button.label === popup.response.button);
            showResponse(option?.display_label || popup.response.button);
        }
        for (const {id, field, reading, unit, advisory, options, format} of current.readings) {
            const value = data.telegram[id];
            const numeric = Number.isFinite(value);
            const text = numeric ? format.format(value) : typeof value === 'boolean' ? (value ? 'ON' : 'OFF') :
                typeof value === 'string' ? value : '—';
            if (reading.textContent !== text) reading.textContent = text;
            unit.hidden = !numeric || !unit.textContent;
            const outside = numeric && ((Number.isFinite(options.min) && value < options.min) ||
                (Number.isFinite(options.max) && value > options.max));
            field.dataset.outside = String(outside);
            advisory.hidden = !outside;
        }
    }
    function showPreview(popup) {
        if(!preview)return;
        close();
        show(popup,true);
        for(const {reading,format} of current.readings)reading.textContent=format.format(0);
    }
    return {close, render, showPreview};
}
