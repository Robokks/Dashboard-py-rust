// Interactive report XY plots. Appearance is stored per side, never in test data.
const NS='http://www.w3.org/2000/svg';
const W=540,H=288,L=80,R=520,T=14,B=242;
const defaults=side=>({color:side==='LH'?'#1769b0':'#b56b16',width:2,style:'solid',grid:true,xticks:5,yticks:5});
const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
const finite=(v,fallback)=>Number.isFinite(v)?v:fallback;
const validColor=v=>typeof v==='string'&&/^#[0-9a-f]{6}$/i.test(v);
export function sanitizeStyle(side,s={}){
    const d=defaults(side);
    return {color:validColor(s.color)?s.color:d.color,width:clamp(finite(s.width,d.width),.5,8),
        style:['solid','dash','dot'].includes(s.style)?s.style:d.style,grid:typeof s.grid==='boolean'?s.grid:d.grid,
        xticks:Math.round(clamp(finite(s.xticks,d.xticks),2,12)),yticks:Math.round(clamp(finite(s.yticks,d.yticks),2,12))};
}
export function graphBounds(points){
    let xmin=Infinity,xmax=-Infinity,ymin=Infinity,ymax=-Infinity;
    for(const [x,y] of points){xmin=Math.min(xmin,x);xmax=Math.max(xmax,x);ymin=Math.min(ymin,y);ymax=Math.max(ymax,y)}
    if(xmin===xmax){xmin-=.5;xmax+=.5}if(ymin===ymax){ymin-=.5;ymax+=.5}
    const dx=(xmax-xmin)*.025,dy=(ymax-ymin)*.04;
    return {xmin:xmin-dx,xmax:xmax+dx,ymin:ymin-dy,ymax:ymax+dy};
}
export function validRange(v){
    const dx=v.xmax-v.xmin,dy=v.ymax-v.ymin;
    return Object.values(v).every(Number.isFinite)&&Number.isFinite(dx)&&Number.isFinite(dy)&&dx>0&&dy>0;
}
export function zoomRange(v,factor,fx=.5,fy=.5,base=v){
    const sx=v.xmax-v.xmin,sy=v.ymax-v.ymin;
    const nx=clamp(sx*factor,(base.xmax-base.xmin)*1e-6,(base.xmax-base.xmin)*1000);
    const ny=clamp(sy*factor,(base.ymax-base.ymin)*1e-6,(base.ymax-base.ymin)*1000);
    const cx=v.xmin+sx*fx,cy=v.ymin+sy*fy;
    const next={xmin:cx-nx*fx,xmax:cx+nx*(1-fx),ymin:cy-ny*fy,ymax:cy+ny*(1-fy)};
    return validRange(next)?next:v;
}
export function panRange(v,dx,dy){
    const sx=(v.xmax-v.xmin)*dx,sy=(v.ymax-v.ymin)*dy;
    const next={xmin:v.xmin+sx,xmax:v.xmax+sx,ymin:v.ymin+sy,ymax:v.ymax+sy};
    return validRange(next)?next:v;
}
function el(tag,text,cls){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n}
function svg(tag,attrs={},text){const n=document.createElementNS(NS,tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));if(text!==undefined)n.textContent=text;return n}
function button(text,title,fn){const n=el('button',text,'quiet');n.type='button';n.title=title;n.setAttribute('aria-label',title);n.addEventListener('click',fn);return n}
let clipId=0;
export function curvePanel(side,data){
    const panel=el('div',undefined,'servo-curve-card'),heading=el('h3',side+' Servo Press'),header=el('div',undefined,'servo-curve-header');header.append(heading);panel.append(header);
    const points=data?.points||[];
    if(!points.length){panel.append(el('p',data?.status||'No matching drive data'));return panel}
    const base=graphBounds(points),key='servoReportGraphStyle-v1-'+side;
    let prefs;try{prefs=sanitizeStyle(side,JSON.parse(localStorage.getItem(key)||'{}')||{})}catch{prefs=defaults(side)}
    let view={...base},drag=null;
    const plot=svg('svg',{viewBox:'0 0 '+W+' '+H,role:'img','aria-label':side+' press distance in mm versus load in N',class:'servo-curve-plot'});
    const controls=el('div',undefined,'servo-graph-toolbar'),settings=el('dialog',undefined,'servo-graph-settings');
    settings.id='servoProps-'+(++clipId);
    const modalHeader=el('div',undefined,'servo-property-header'),title=el('h2',side+' graph properties');title.id=settings.id+'-title';
    settings.setAttribute('aria-labelledby',title.id);
    const close=()=>settings.close();
    modalHeader.append(title,button('Close',side+' close graph properties',close));
    const props=button('Properties',side+' graph properties',()=>{if(settings.open)return;syncRange();syncStyle();message.textContent='';settings.showModal();props.setAttribute('aria-expanded','true')});
    props.setAttribute('aria-haspopup','dialog');props.setAttribute('aria-expanded','false');props.setAttribute('aria-controls',settings.id);
    settings.addEventListener('close',()=>{props.setAttribute('aria-expanded','false');props.focus()});
    controls.append(button('+',side+' zoom in',()=>zoom(.75)),button('−',side+' zoom out',()=>zoom(1/.75)),button('Fit',side+' fit all data',fit),props);
    header.append(controls);panel.append(plot);
    const footer=el('div',undefined,'servo-curve-footer');
    footer.append(el('small',(data.status==='Synthetic demo data'?'Synthetic demo · ':'')+points.length+' samples'),el('small','Scroll to zoom · Drag to pan · Double-click to fit','servo-graph-hint'));panel.append(footer,settings);
    const inputs={};
    function field(name,label,type,value,attributes={}){
        const l=el('label',label),input=el('input');input.type=type;if(type==='checkbox')l.className='servo-checkbox';
        for(const [k,v] of Object.entries(attributes))input.setAttribute(k,v);
        if(type==='checkbox')input.checked=value;else input.value=value;
        inputs[name]=input;l.append(input);return l;
    }
    const styleGroup=el('div',undefined,'servo-property-grid');
    styleGroup.append(field('color','Plot color','color',prefs.color),field('width','Line thickness (px)','number',prefs.width,{min:.5,max:8,step:.5}));
    const lineLabel=el('label','Line style'),select=el('select');
    for(const [value,label] of [['solid','Solid'],['dash','Dashed'],['dot','Dotted']]){const o=el('option',label);o.value=value;select.append(o)}select.value=prefs.style;inputs.style=select;lineLabel.append(select);
    styleGroup.append(lineLabel,field('grid','Show grid','checkbox',prefs.grid),field('xticks','X ticks','number',prefs.xticks,{min:2,max:12,step:1}),field('yticks','Y ticks','number',prefs.yticks,{min:2,max:12,step:1}));
    const rangeGroup=el('div',undefined,'servo-property-grid');
    for(const [name,label] of [['xmin','X min (mm)'],['xmax','X max (mm)'],['ymin','Y min (N)'],['ymax','Y max (N)']])rangeGroup.append(field(name,label,'number',view[name],{step:'any'}));
    const message=el('small',undefined,'servo-property-message');message.setAttribute('role','status');
    const appearance=el('section',undefined,'servo-property-section'),axes=el('section',undefined,'servo-property-section'),body=el('div',undefined,'servo-property-body');
    appearance.append(el('h3','Plot appearance'),styleGroup,button('Reset style',side+' reset graph appearance',()=>{prefs=defaults(side);syncStyle();saveStyle();draw();message.textContent=''}));
    axes.append(el('h3','Axis limits'),rangeGroup,button('Autoscale',side+' automatic axis scale',fit));
    body.append(appearance,axes);
    const actions=el('div',undefined,'servo-property-actions'),applyButton=button('Apply ranges',side+' apply axis ranges and properties',apply);applyButton.className='primary';
    actions.append(message,applyButton,button('Done',side+' finish graph properties',close));
    settings.append(modalHeader,body,actions);
    for(const name of ['color','width','style','grid','xticks','yticks'])inputs[name].addEventListener('change',()=>{readStyle();draw()});
    function syncStyle(){for(const k of ['color','width','style','xticks','yticks'])inputs[k].value=prefs[k];inputs.grid.checked=prefs.grid}
    function saveStyle(){try{localStorage.setItem(key,JSON.stringify(prefs))}catch{}}
    function readStyle(){prefs=sanitizeStyle(side,{color:inputs.color.value,width:inputs.width.valueAsNumber,style:inputs.style.value,grid:inputs.grid.checked,xticks:inputs.xticks.valueAsNumber,yticks:inputs.yticks.valueAsNumber});syncStyle();saveStyle()}
    function syncRange(){for(const k of ['xmin','xmax','ymin','ymax'])inputs[k].value=Number(view[k].toPrecision(12))}
    function apply(){
        const next=Object.fromEntries(['xmin','xmax','ymin','ymax'].map(k=>[k,inputs[k].valueAsNumber]));
        if(!validRange(next)){message.textContent='Enter finite axis limits with minimum below maximum.';return}
        view=next;readStyle();draw();message.textContent='';
    }
    function fit(){view={...base};syncRange();message.textContent='';draw()}
    function zoom(factor,fx=.5,fy=.5){view=zoomRange(view,factor,fx,fy,base);syncRange();draw()}
    const clip='servoPlotClip-'+clipId;
    function fmt(value,span){const decimals=clamp(Math.ceil(-Math.log10(span))+2,0,8);return Number(value.toFixed(decimals)).toLocaleString('en-IN',{maximumFractionDigits:decimals})}
    function draw(){
        const {xmin,xmax,ymin,ymax}=view,dx=xmax-xmin,dy=ymax-ymin;
        const X=x=>L+(x-xmin)/dx*(R-L),Y=y=>B-(y-ymin)/dy*(B-T);
        const defs=svg('defs'),mask=svg('clipPath',{id:clip});mask.append(svg('rect',{x:L,y:T,width:R-L,height:B-T}));defs.append(mask);
        plot.replaceChildren(defs);
        for(let i=0;i<prefs.xticks;i++){const x=xmin+dx*i/(prefs.xticks-1),px=X(x);
            if(prefs.grid)plot.append(svg('line',{x1:px,y1:T,x2:px,y2:B,stroke:'currentColor',opacity:.13}));
            plot.append(svg('line',{x1:px,y1:B,x2:px,y2:B+4,stroke:'currentColor'}),svg('text',{x:px,y:B+16,'text-anchor':'middle',fill:'currentColor','font-size':10},fmt(x,dx/(prefs.xticks-1))));
        }
        for(let i=0;i<prefs.yticks;i++){const y=ymin+dy*i/(prefs.yticks-1),py=Y(y);
            if(prefs.grid)plot.append(svg('line',{x1:L,y1:py,x2:R,y2:py,stroke:'currentColor',opacity:.13}));
            plot.append(svg('line',{x1:L-4,y1:py,x2:L,y2:py,stroke:'currentColor'}),svg('text',{x:L-7,y:py+3,'text-anchor':'end',fill:'currentColor','font-size':10},fmt(y,dy/(prefs.yticks-1))));
        }
        plot.append(svg('rect',{x:L,y:T,width:R-L,height:B-T,fill:'none',stroke:'currentColor',opacity:.65}),
            svg('text',{x:(L+R)/2,y:H-7,'text-anchor':'middle',fill:'currentColor','font-size':12},'Distance (mm)'),
            svg('text',{x:15,y:(T+B)/2,transform:'rotate(-90 15 '+(T+B)/2+')','text-anchor':'middle',fill:'currentColor','font-size':12},'Load (N)'));
        const group=svg('g',{'clip-path':'url(#'+clip+')'});
        if(points.length===1)group.append(svg('circle',{cx:X(points[0][0]),cy:Y(points[0][1]),r:Math.max(2,prefs.width),fill:prefs.color}));
        else group.append(svg('polyline',{points:points.map(([x,y])=>X(x).toFixed(2)+','+Y(y).toFixed(2)).join(' '),fill:'none',stroke:prefs.color,'stroke-width':prefs.width,'stroke-dasharray':prefs.style==='dash'?'8 5':prefs.style==='dot'?'2 4':'none','stroke-linejoin':'round','stroke-linecap':'round','vector-effect':'non-scaling-stroke'}));
        plot.append(group);
    }
    function pos(e){const matrix=plot.getScreenCTM();if(!matrix)return null;const p=plot.createSVGPoint();p.x=e.clientX;p.y=e.clientY;return p.matrixTransform(matrix.inverse())}
    const inside=p=>p&&p.x>=L&&p.x<=R&&p.y>=T&&p.y<=B;
    plot.addEventListener('wheel',e=>{const p=pos(e);if(!inside(p))return;e.preventDefault();zoom(e.deltaY<0?.8:1.25,(p.x-L)/(R-L),(B-p.y)/(B-T))},{passive:false});
    plot.addEventListener('pointerdown',e=>{const p=pos(e);if(e.button!==0||!inside(p))return;drag={p,view:{...view},id:e.pointerId};plot.setPointerCapture(e.pointerId);plot.classList.add('dragging');e.preventDefault()});
    plot.addEventListener('pointermove',e=>{if(!drag||e.pointerId!==drag.id)return;const p=pos(e);if(!p)return;view=panRange(drag.view,-(p.x-drag.p.x)/(R-L),(p.y-drag.p.y)/(B-T));syncRange();draw()});
    function stop(e){if(!drag||e.pointerId!==drag.id)return;drag=null;plot.classList.remove('dragging')}
    for(const event of ['pointerup','pointercancel','lostpointercapture'])plot.addEventListener(event,stop);
    plot.addEventListener('dblclick',e=>{if(inside(pos(e)))fit()});
    draw();return panel;
}
