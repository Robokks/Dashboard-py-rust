// Qt WebEngine delegates unsupported codecs to the desktop multimedia player.
export function attachNativeVideo(item, block, onError) {
    const channel = window.nativePopupVideo;
    if (!channel || !block.occurrence) {
        onError();
        return () => {};
    }

    const frame = document.createElement('div');
    frame.setAttribute('role', 'img');
    frame.setAttribute('aria-label', 'Instruction video');
    Object.assign(frame.style, {
        width: '100%', aspectRatio: '16 / 9', maxHeight: '43vh', background: '#0f1b26'
    });
    const control = document.createElement('button');
    control.type = 'button';
    control.textContent = 'Loading video…';
    control.disabled = true;
    control.style.marginTop = '6px';
    item.replaceWith(frame, control);

    const key = crypto.randomUUID();
    let bridge;
    let stopped = false;
    let lastBounds = '';
    let raf = 0;
    const observer = new ResizeObserver(scheduleLayout);

    function layout() {
        raf = 0;
        if (!bridge || stopped) return;
        const body = frame.closest('.instruction-body');
        if (!body || !frame.closest('dialog[open]')) {
            cleanup();
            return;
        }
        const rect = frame.getBoundingClientRect();
        const clip = body.getBoundingClientRect();
        const x = Math.max(0, rect.left, clip.left);
        const y = Math.max(0, rect.top, clip.top);
        const right = Math.min(innerWidth, rect.right, clip.right);
        const bottom = Math.min(innerHeight, rect.bottom, clip.bottom);
        const bounds = [rect.left, rect.top, rect.width, rect.height, x, y,
            Math.max(0, right - x), Math.max(0, bottom - y)].map(Math.round);
        const signature = bounds.join(',');
        if (signature !== lastBounds) bridge.position(key, bounds);
        lastBounds = signature;
    }

    function scheduleLayout() {
        if (!raf && !stopped) raf = requestAnimationFrame(layout);
    }

    function playback(id, playing) {
        if (id === key && !stopped) control.textContent = playing ? 'Pause video' : 'Play video';
    }

    function failed(id) {
        if (id !== key || stopped) return;
        cleanup();
        onError();
    }

    function cleanup() {
        if (stopped) return;
        stopped = true;
        cancelAnimationFrame(raf);
        observer.disconnect();
        window.removeEventListener('scroll', scheduleLayout, true);
        window.removeEventListener('resize', scheduleLayout);
        window.removeEventListener('pagehide', cleanup);
        if (bridge) {
            bridge.failed.disconnect(failed);
            bridge.playback.disconnect(playback);
            bridge.release(key);
        }
    }

    control.onclick = () => bridge?.toggle(key);
    window.addEventListener('scroll', scheduleLayout, true);
    window.addEventListener('resize', scheduleLayout);
    window.addEventListener('pagehide', cleanup, {once: true});
    channel.then(native => {
        if (stopped) return;
        bridge = native;
        bridge.failed.connect(failed);
        bridge.playback.connect(playback);
        playback(key, Boolean(block.autoplay));
        bridge.acquire(key, block.occurrence, block.url || block.path, ok => {
            if (stopped) return;
            if (!ok) {
                failed(key);
                return;
            }
            control.disabled = false;
            observer.observe(frame);
            const body = frame.closest('.instruction-body');
            if (body) observer.observe(body);
            const content = frame.closest('.instruction-content');
            if (content) observer.observe(content);
            scheduleLayout();
        });
    }).catch(() => failed(key));
    return cleanup;
}
