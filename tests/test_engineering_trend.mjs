import {readFile} from 'node:fs/promises';
import test from 'node:test';
import assert from 'node:assert/strict';

const source = await readFile(new URL('../frontend/engineering-trend.js', import.meta.url));
const {limitState, engineeringReading, scaleFor, splitAtLimits, drawEngineeringTrend} =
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

test('auto scale uses samples only, and manual bounds are exact', () => {
    const [low, high] = scaleFor([-5, 55, undefined], null);
    assert.ok(low < -5 && high > 55);
    assert.deepEqual(scaleFor([-5, 55], {minimum:10, maximum:20}), [10, 20]);
    assert.deepEqual(scaleFor([], null), [0, 1]);
    assert.ok(scaleFor([0], null)[1] > 0);
});

test('line segments change colour at the actual threshold crossing', () => {
    assert.deepEqual(splitAtLimits(0, 40, 10, 30), [
        {start:0, end:0.25, state:'below'},
        {start:0.25, end:0.75, state:'normal'},
        {start:0.75, end:1, state:'above'}
    ]);
    assert.deepEqual(splitAtLimits(40, 0, 10, 30).map(p => p.state), ['above', 'normal', 'below']);
});

test('one chart overlays both units, and only explicit alarm limits colour red', () => {
    const labels = [], strokes = [], clips = [], points = [];
    const ctx = {
        setTransform(){}, clearRect(){}, beginPath(){}, moveTo(x,y){points.push([x,y])}, lineTo(){}, save(){}, restore(){},
        rect(...rect){clips.push(rect)}, clip(){}, fillRect(){}, measureText(s){return {width:s.length * 6}},
        fillText(s){labels.push(s)}, stroke(){strokes.push(this.strokeStyle)}
    };
    const canvas = {getBoundingClientRect(){return {width:800,height:360}}, getContext(){return ctx}};
    const pressure = {tag:'p', label:'Pressure', unit:'bar', minimum:0, maximum:20, color:'blue',
        limit_minimum:10,limit_maximum:30};
    const load = {tag:'f', label:'Load', unit:'kN', minimum:0, maximum:100, color:'green'};
    const theme = {limit:'red', grid:'grey', text:'black', muted:'grey'};
    const now = 60000;
    const history = [
        {displayTime:now-2000, p:12, f:200}, {displayTime:now-1000, p:20, f:240},
        {displayTime:now, p:25, f:175}
    ];
    const axes = {bar:{minimum:10,maximum:20}};
    drawEngineeringTrend(canvas,[pressure,load],history,'time',theme,now,1,axes,'bar');
    assert.ok(labels.includes('Y: bar · Manual'));
    assert.ok(labels.includes('20') && labels.includes('10'));
    assert.ok(labels.every(label=>!label.includes('%')));
    assert.equal(clips.length,1);
    assert.ok(strokes.includes('blue') && strokes.includes('green'));
    assert.ok(!strokes.includes('red'), 'Out-of-view data must not turn red');
    history[2].p=35;
    drawEngineeringTrend(canvas,[pressure,load],history,'time',theme,now,1,{},'kN');
    assert.ok(labels.includes('Y: kN · Auto'));
    assert.ok(strokes.includes('red'), 'Only the configured signal alarm colours red');
});

test('unset alarm thresholds never split or colour a trace', () => {
    assert.deepEqual(splitAtLimits(-100,200,null,null), [{start:0,end:1,state:'normal'}]);
    assert.deepEqual(splitAtLimits(0,10,null,5).map(x=>x.state), ['normal','above']);
});

test('trend and digital readouts share actual engineering values and raw limit comparisons', () => {
    for (const value of [-125.75, 0, 2500.5]) {
        assert.equal(engineeringReading(value,null,null).text,String(value));
        assert.equal(engineeringReading(value,null,null,true,2).text,value.toFixed(2));
    }
    assert.deepEqual(engineeringReading(10,10,40,true,2), {state:'normal',text:'10.00'});
    assert.deepEqual(engineeringReading(40,10,40,true,2), {state:'normal',text:'40.00'});
    // Rounding for presentation must not affect the alarm.
    assert.deepEqual(engineeringReading(9.999,10,40,true,2), {state:'below',text:'10.00'});
    assert.deepEqual(engineeringReading(40.001,10,40,true,2), {state:'above',text:'40.00'});
    assert.deepEqual(engineeringReading(250,0,100,false,2), {state:'stale',text:'STALE'});
    assert.deepEqual(engineeringReading(undefined,0,100), {state:'missing',text:'—'});
    assert.deepEqual(engineeringReading(Infinity,0,100), {state:'missing',text:'—'});
});

test('stale samples cannot distort auto Y scale or create an alarm trace', () => {
    const labels=[], strokes=[];
    const ctx={
        setTransform(){},clearRect(){},beginPath(){},moveTo(){},lineTo(){},save(){},restore(){},
        rect(){},clip(){},fillRect(){},measureText(s){return {width:s.length*6}},
        fillText(s){labels.push(s)},stroke(){strokes.push(this.strokeStyle)}
    };
    const canvas={getBoundingClientRect(){return {width:800,height:360}},getContext(){return ctx}};
    const plot={tag:'p',unit:'bar',color:'blue',limit_minimum:0,limit_maximum:40};
    const theme={limit:'red',grid:'grey',text:'black',muted:'grey'};
    drawEngineeringTrend(canvas,[plot],[
        {displayTime:58000,p:20},{displayTime:59000,p:5000,trendStale:true},{displayTime:60000,p:30}
    ],'time',theme,60000,1,{},'bar');
    assert.ok(labels.includes('19.4') && labels.includes('30.6'));
    assert.ok(!strokes.includes('red'));
});
