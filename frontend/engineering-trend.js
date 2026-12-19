const AXIS_WINDOW = 60000;

export function limitState(value, minimum, maximum) {
    if (!Number.isFinite(value)) return 'missing';
    if (Number.isFinite(minimum) && value < minimum) return 'below';
    if (Number.isFinite(maximum) && value > maximum) return 'above';
    return 'normal';
}

export function axisLabel(value) {
    return String(Number(value.toPrecision(6)));
}

export function trendRange(values, minimum, maximum) {
    let low = minimum, high = maximum;
    for (const value of values) {
        if (Number.isFinite(value)) {
            low = Math.min(low, value);
            high = Math.max(high, value);
        }
    }
    const padding = (high - low) * 0.06;
    return [low - padding, high + padding];
}

export function splitAtLimits(from, to, minimum, maximum) {
    const crossings = [0, 1];
    if (from !== to) {
        for (const limit of [minimum, maximum]) {
            const t = (limit - from) / (to - from);
            if (t > 0 && t < 1) crossings.push(t);
        }
    }
    crossings.sort((a, b) => a - b);
    return crossings.slice(1).map((end, i) => {
        const start = crossings[i];
        const midpoint = from + (to - from) * (start + end) / 2;
        return {start, end, state: limitState(midpoint, minimum, maximum)};
    });
}

export function drawEngineeringTrend(canvas, plots, history, axis, theme, now, ratio) {
    if (!plots.length) return;
    const rowHeight = 192;
    const height = rowHeight * plots.length + 27;
    if (canvas.style.height !== height + 'px') canvas.style.height = height + 'px';
    const width = canvas.getBoundingClientRect().width;
    if (width < 100) return;
    const pixelWidth = Math.round(width * ratio), pixelHeight = Math.round(height * ratio);
    if (canvas.width !== pixelWidth) canvas.width = pixelWidth;
    if (canvas.height !== pixelHeight) canvas.height = pixelHeight;
    const ctx = canvas.getContext('2d');
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    ctx.font = '12px system-ui';
    const lastElapsed = history.at(-1)?.elapsed_ms ?? 0;
    const samples = history.map(sample => ({
        offset: axis === 'elapsed' ? (sample.elapsed_ms ?? lastElapsed) - lastElapsed : sample.displayTime - now,
        sample
    })).filter(({offset}) => Number.isFinite(offset) && offset >= -AXIS_WINDOW && offset <= 0);
    const left = Math.min(95, width * 0.25), right = width - 14;
    const x = offset => left + (offset + AXIS_WINDOW) * (right - left) / AXIS_WINDOW;
    const colors = {below: theme.below, above: theme.above};
    const line = (x1, y1, x2, y2, color) => {
        ctx.strokeStyle = color;
        ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
    };

    plots.forEach((plot, index) => {
        const {minimum, maximum, tag, unit, label} = plot;
        const row = index * rowHeight, top = row + 32, bottom = row + rowHeight - 10;
        const [low, high] = trendRange(samples.map(({sample}) => sample[tag]), minimum, maximum);
        const y = value => bottom - (value - low) * (bottom - top) / (high - low);
        const latest = history.at(-1);
        const value = latest?.[tag], state = limitState(value, minimum, maximum);
        const current = latest?.trendStale ? 'STALE' : state === 'missing' ? '—' :
            String(value) + (unit ? ' ' + unit : '') +
            (state === 'below' ? ' · BELOW MIN' : state === 'above' ? ' · ABOVE MAX' : '');
        ctx.fillStyle = colors[state] || theme.text;
        ctx.fillText(label + ': ' + current, 4, row + 17, width - 8);
        ctx.lineWidth = 1;
        for (let i = 0; i <= 6; i++) {
            const gridX = left + (right - left) * i / 6;
            line(gridX, top, gridX, bottom, theme.grid);
        }
        for (let i = 0; i <= 4; i++) {
            const tick = low + (high - low) * i / 4;
            const gridY = y(tick);
            line(left, gridY, right, gridY, theme.grid);
            ctx.fillStyle = theme.muted;
            ctx.fillText(axisLabel(tick), 4, gridY + 4, left - 8);
        }

        ctx.save();
        ctx.beginPath(); ctx.rect(left - 1, top, right - left + 2, bottom - top); ctx.clip();
        ctx.setLineDash([5, 4]);
        line(left, y(minimum), right, y(minimum), theme.below);
        line(left, y(maximum), right, y(maximum), theme.above);
        ctx.setLineDash([]);
        ctx.lineWidth = 2;
        let previous = null;
        for (const {offset, sample} of samples) {
            const value = sample[tag];
            if (sample.trendStale || !Number.isFinite(value)) {
                previous = null;
                continue;
            }
            const px = x(offset), py = y(value);
            if (previous && offset >= previous.offset) {
                for (const segment of splitAtLimits(previous.value, value, minimum, maximum)) {
                    const pxAt = t => previous.x + (px - previous.x) * t;
                    const pyAt = t => previous.y + (py - previous.y) * t;
                    line(pxAt(segment.start), pyAt(segment.start), pxAt(segment.end), pyAt(segment.end),
                        colors[segment.state] || plot.color);
                }
            } else {
                ctx.fillStyle = colors[limitState(value, minimum, maximum)] || plot.color;
                ctx.fillRect(px - 1, py - 1, 3, 3);
            }
            previous = {offset, value, x: px, y: py};
        }
        ctx.restore();
    });

    ctx.fillStyle = theme.muted;
    ctx.textAlign = 'center';
    for (let i = 0; i <= (width < 470 ? 3 : 6); i++) {
        const steps = width < 470 ? 3 : 6;
        const offset = -AXIS_WINDOW + i * AXIS_WINDOW / steps;
        const label = axis === 'elapsed' ? offset / 1000 + 's' :
            new Date(now + offset).toLocaleTimeString([], {hour:'2-digit', minute:'2-digit', second:'2-digit'});
        const gridX = x(offset), labelWidth = ctx.measureText(label).width;
        ctx.fillText(label, Math.min(width - labelWidth / 2 - 2, gridX), height - 8);
    }
    ctx.textAlign = 'start';
}
