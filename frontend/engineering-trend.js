const AXIS_WINDOW = 60000;

export function limitState(value, minimum, maximum) {
    if (!Number.isFinite(value)) return 'missing';
    if (Number.isFinite(minimum) && value < minimum) return 'below';
    if (Number.isFinite(maximum) && value > maximum) return 'above';
    return 'normal';
}

// Readouts use the actual PLC engineering value, never its position within a scale.
// Compare the unrounded value so display precision cannot hide a limit violation.
export function engineeringReading(value, minimum, maximum, fresh = true, decimals = null) {
    if (!fresh) return {state:'stale', text:'STALE'};
    const state = limitState(value, minimum, maximum);
    return {state, text:state === 'missing' ? '—' :
        decimals === null ? String(value) : value.toFixed(decimals)};
}

export function axisLabel(value) {
    return String(Number(value.toPrecision(6)));
}

export function scaleFor(values, manual) {
    if (manual && Number.isFinite(manual.minimum) && Number.isFinite(manual.maximum) && manual.minimum < manual.maximum)
        return [manual.minimum, manual.maximum];
    let low = Infinity, high = -Infinity;
    for (const value of values) {
        if (Number.isFinite(value)) {
            low = Math.min(low, value);
            high = Math.max(high, value);
        }
    }
    if (!Number.isFinite(low)) return [0, 1];
    const padding = low === high ? Math.max(Math.abs(low) * 0.05, 0.01) : (high - low) * 0.06;
    return [low - padding, high + padding];
}

export function splitAtLimits(from, to, minimum, maximum) {
    const crossings = [0, 1];
    if (from !== to) {
        for (const limit of [minimum, maximum]) {
            if (!Number.isFinite(limit)) continue;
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

export function drawEngineeringTrend(canvas, plots, history, axis, theme, now, ratio, yAxes, selectedUnit) {
    if (!plots.length) return;
    const {width, height} = canvas.getBoundingClientRect();
    if (width < 100 || height < 100) return;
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
    const left = Math.min(90, width * 0.24), right = width - 18, top = 29, bottom = height - 27;
    const x = offset => left + (offset + AXIS_WINDOW) * (right - left) / AXIS_WINDOW;
    const line = (x1, y1, x2, y2, color) => {
        ctx.strokeStyle = color;
        ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
    };
    const scales = new Map();
    for (const unit of new Set(plots.map(plot => plot.unit))) {
        const sameUnit = plots.filter(plot => plot.unit === unit);
        const values = samples.filter(({sample}) => !sample.trendStale)
            .flatMap(({sample}) => sameUnit.map(plot => sample[plot.tag]));
        scales.set(unit, scaleFor(values, Object.hasOwn(yAxes, unit) ? yAxes[unit] : null));
    }
    const visibleUnit = scales.has(selectedUnit) ? selectedUnit : scales.keys().next().value;
    const [low, high] = scales.get(visibleUnit);
    ctx.fillStyle = theme.text;
    ctx.fillText('Y: ' + (visibleUnit || 'No unit') + (Object.hasOwn(yAxes, visibleUnit) ? ' · Manual' : ' · Auto'), 4, 16);
    ctx.lineWidth = 1;
    for (let i = 0; i <= 4; i++) {
        const tick = low + (high - low) * i / 4, y = bottom - (bottom - top) * i / 4;
        line(left, y, right, y, theme.grid);
        ctx.fillStyle = theme.muted;
        ctx.fillText(axisLabel(tick), 4, y + 4, left - 8);
    }
    const steps = width < 470 ? 3 : 6;
    ctx.textAlign = 'center';
    for (let i = 0; i <= steps; i++) {
        const offset = -AXIS_WINDOW + i * AXIS_WINDOW / steps, gridX = x(offset);
        line(gridX, top, gridX, bottom, theme.grid);
        const label = axis === 'elapsed' ? offset / 1000 + 's' :
            new Date(now + offset).toLocaleTimeString([], {hour:'2-digit', minute:'2-digit', second:'2-digit'});
        ctx.fillText(label, Math.min(width - ctx.measureText(label).width / 2 - 2, gridX), height - 7);
    }
    ctx.textAlign = 'start';

    ctx.save();
    ctx.beginPath(); ctx.rect(left - 1, top, right - left + 2, bottom - top); ctx.clip();
    ctx.lineWidth = 2;
    for (const plot of plots) {
        const [min, max] = scales.get(plot.unit), lo = plot.limit_minimum, hi = plot.limit_maximum;
        const posY = value => bottom - (value - min) * (bottom - top) / (max - min);
        let previous = null;
        for (const {offset, sample} of samples) {
            const value = sample[plot.tag];
            if (sample.trendStale || !Number.isFinite(value)) {
                previous = null;
                continue;
            }
            const px = x(offset), py = posY(value);
            if (previous && offset >= previous.offset) {
                for (const segment of splitAtLimits(previous.value, value, lo, hi)) {
                    const pxAt = t => previous.x + (px - previous.x) * t;
                    const pyAt = t => previous.y + (py - previous.y) * t;
                    line(pxAt(segment.start), pyAt(segment.start), pxAt(segment.end), pyAt(segment.end),
                        segment.state === 'normal' ? plot.color : theme.limit);
                }
            } else {
                ctx.fillStyle = limitState(value, lo, hi) === 'normal' ? plot.color : theme.limit;
                ctx.fillRect(px - 1, py - 1, 3, 3);
            }
            previous = {offset, value, x: px, y: py};
        }
    }
    ctx.restore();
}
