import {readFile} from 'node:fs/promises';
import test from 'node:test';
import assert from 'node:assert/strict';

const source = await readFile(new URL('../frontend/engineering-trend.js', import.meta.url));
const {limitState, trendRange, splitAtLimits, drawEngineeringTrend} =
    await import('data:text/javascript;base64,' + source.toString('base64'));

test('display limits are inclusive; either bound can be omitted', () => {
    assert.equal(limitState(10, 10, 40), 'normal');
    assert.equal(limitState(40, 10, 40), 'normal');
    assert.equal(limitState(9.99, 10, 40), 'below');
    assert.equal(limitState(40.01, 10, 40), 'above');
    assert.equal(limitState(-10, null, 40), 'normal');
    assert.equal(limitState(41, null, 40), 'above');
    assert.equal(limitState(9, 10, null), 'below');
    assert.equal(limitState(NaN, 10, 40), 'missing');
});

test('range keeps the limits and both directions of excursion visible', () => {
    const [low, high] = trendRange([-5, 55, undefined], 10, 40);
    assert.ok(low < -5 && high > 55);
    const [idleLow, idleHigh] = trendRange([], 10, 40);
    assert.ok(idleLow < 10 && idleHigh > 40);
});

test('line segments change colour at the actual threshold crossing', () => {
    assert.deepEqual(splitAtLimits(0, 40, 10, 30), [
        {start:0, end:0.25, state:'below'},
        {start:0.25, end:0.75, state:'normal'},
        {start:0.75, end:1, state:'above'}
    ]);
    assert.deepEqual(splitAtLimits(40, 0, 10, 30).map(p => p.state), ['above', 'normal', 'below']);
});

test('render uses independent units, actual readings, and live limit colours', () => {
    const labels = [], strokes = [];
    const ctx = {
        setTransform(){}, clearRect(){}, beginPath(){}, moveTo(){}, lineTo(){}, save(){}, restore(){},
        rect(){}, clip(){}, setLineDash(){}, fillRect(){}, measureText(s){return {width:s.length * 6}},
        fillText(s){labels.push(s)}, stroke(){strokes.push(this.strokeStyle)}
    };
    const canvas = {style:{}, getBoundingClientRect(){return {width:800}}, getContext(){return ctx}};
    const pressure = {tag:'p', label:'Pressure', unit:'bar', minimum:10, maximum:30, color:'blue'};
    const load = {tag:'f', label:'Load', unit:'kN', minimum:100, maximum:300, color:'green'};
    const theme = {below:'amber', above:'red', grid:'grey', text:'black', muted:'grey'};
    const now = 60000;
    drawEngineeringTrend(canvas, [pressure, load], [
        {displayTime:now-2000, p:0, f:200}, {displayTime:now-1000, p:20, f:240},
        {displayTime:now, p:45.25, f:75}
    ], 'time', theme, now, 1);
    assert.ok(labels.includes('Pressure: 45.25 bar · ABOVE MAX'));
    assert.ok(labels.includes('Load: 75 kN · BELOW MIN'));
    assert.ok(labels.every(label => !label.includes('%')));
    for (const color of ['amber', 'red', 'blue', 'green']) assert.ok(strokes.includes(color));
    labels.length = 0;
    drawEngineeringTrend(canvas, [pressure], [{displayTime:now, trendStale:true}], 'time', theme, now, 1);
    assert.ok(labels.includes('Pressure: STALE'));
});
