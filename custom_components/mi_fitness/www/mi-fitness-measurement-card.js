/* Original measurement timestamps, not HA recorder timestamps. */
class MiFitnessMeasurementCard extends HTMLElement {
  constructor() { super(); this.attachShadow({mode:'open'}); this.content=document.createElement('div'); this.shadowRoot.append(this.content); }
  setConfig(c) { if (!c.entity) throw new Error('entity is required'); this.config=c; this.hours=c.hours===48?48:24; this.render(); }
  set hass(h) { this._hass=h; if(this.expandedCard)this.expandedCard.hass=h; const s=h.states[this.config?.entity]; if(s!==this._state){this._state=s;this.render();} }
  getCardSize(){return 5;}
  openExpanded(){
    if(this.config.expanded || this.expandedDialog?.open)return;
    const dialog=document.createElement('dialog');
    dialog.setAttribute('aria-label',this.config.title||'Measurement history');
    dialog.style.cssText='box-sizing:border-box;width:min(94vw,1100px);max-width:94vw;max-height:90dvh;overflow:auto;padding:12px;border:1px solid var(--divider-color);border-radius:16px;background:var(--card-background-color);color:var(--primary-text-color)';
    const close=document.createElement('button');close.textContent='✕';close.setAttribute('aria-label','Close');close.style.cssText='display:block;margin:0 0 8px auto;font-size:22px;background:transparent;color:inherit;border:0;cursor:pointer';
    close.onclick=()=>dialog.close();dialog.append(close);
    const chart=document.createElement('mi-fitness-measurement-card-v4');chart.setConfig({...this.config,hours:this.hours,expanded:true});if(this._hass)chart.hass=this._hass;dialog.append(chart);
    this.expandedDialog=dialog;this.expandedCard=chart;
    dialog.addEventListener('close',()=>{dialog.remove();this.expandedDialog=null;this.expandedCard=null;});
    dialog.addEventListener('click',e=>{if(e.target===dialog){const r=dialog.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)dialog.close();}});
    this.shadowRoot.append(dialog);dialog.showModal();chart.render();close.focus();
  }
  connectedCallback(){
    if(typeof ResizeObserver!=='undefined'){
      this._resizeObserver=new ResizeObserver(()=>{const width=this.clientWidth;const viewportHeight=window.innerHeight;if(width>0&&(width!==this._lastWidth||viewportHeight!==this._lastViewportHeight)){this._lastWidth=width;this._lastViewportHeight=viewportHeight;this.render();}});
      this._resizeObserver.observe(this);
    }
    this.render();
  }
  disconnectedCallback(){this._resizeObserver?.disconnect();if(this.expandedDialog?.open)this.expandedDialog.close();}
  geometry(svg,left){
    const width=Math.max(120,svg.getBoundingClientRect().width || this.clientWidth-32 || 360);
    const height=this.config.expanded?Math.max(180,Math.min(440,Math.floor(window.innerHeight*.53))):180;
    return {width,height,left,right:width-12,top:15,bottom:height-35};
  }
  render(){
    if(!this.config)return;
    const root=this.content; root.replaceChildren();
    const el=(tag,text,parent)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(parent)parent.append(n);return n;};
    el('style',`dialog::backdrop{background:rgba(0,0,0,.55)}:host{display:block;min-width:0}ha-card{padding:16px}header{display:flex;align-items:center;justify-content:space-between;gap:8px}button{background:var(--secondary-background-color);color:var(--primary-text-color);border:1px solid var(--divider-color);border-radius:8px;padding:6px 10px;cursor:pointer}button.active{border-color:var(--primary-color)}svg{width:100%;display:block;touch-action:pan-y;cursor:crosshair}small{color:var(--secondary-text-color)}.value{font-size:26px;margin:10px 0}.detail{min-height:24px;font-size:14px}.sleep-summary{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin:12px 0}.sleep-summary div{padding:8px;border-left:3px solid var(--divider-color)}.sleep-summary strong{display:block;font-size:14px;margin-top:4px;font-weight:500}svg text{fill:var(--secondary-text-color);font-size:11px}`,root);
    const card=el('ha-card',undefined,root), head=el('header',undefined,card);el('strong',this.config.title||'Measurement history',head);
    const controls=el('div',undefined,head);for(const h of [24,48]){let b=el('button',`${h}h`,controls);b.className=h===this.hours?'active':'';b.onclick=()=>{this.hours=h;this.render();};}
    if(!this.config.expanded){card.style.cursor='pointer';card.addEventListener('click',e=>{if(!e.composedPath().some(n=>n.tagName==='BUTTON'))this.openExpanded();});}
    const s=this._state,a=s?.attributes||{},unit=a.unit_of_measurement||'';const end=Date.now()/1000,start=end-this.hours*3600;
    if(this.config.mode==='sleep'){this.renderSleep(card,el,s,a,start,end);return;}
    const rows=(Array.isArray(a.samples_48h)?a.samples_48h:[]).filter(p=>Array.isArray(p)&&Number.isFinite(p[0])&&Number.isFinite(p[1])&&p[0]>=start&&p[0]<=end).sort((a,b)=>a[0]-b[0]);
    const fmt=t=>new Date(t*1000).toLocaleString(undefined,{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit'});
    if(!s||s.state==='unavailable'||a.sample_sync_failed){el('p','Data unavailable — waiting for successful sync.',card);return;}
    if(!rows.length){el('p','No measurements in this window.',card);return;}
    el('div',`${this.config.mode==='interval' ? (s.state==='unknown'?'—':Number(s.state).toLocaleString(undefined,{maximumFractionDigits:1})) : rows.at(-1)[1]} ${unit}${this.config.mode==='interval'?' · 今日':''}`,card).className='value';el('small',`${rows.length} samples · Latest: ${fmt(rows.at(-1)[0])}`,card);
    const lower=this.config.mode==='interval'?0:Math.floor(Math.min(...rows.map(p=>p[1]))/5)*5, upper=Math.max(lower+5,Math.ceil(Math.max(...rows.map(p=>p[1]))/5)*5);
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('role','img');svg.setAttribute('aria-label','Measurement samples by actual time');card.append(svg);const g=this.geometry(svg,42);svg.setAttribute('viewBox',`0 0 ${g.width} ${g.height}`);svg.style.height=`${g.height}px`;
    const draw=(tag,attrs,text)=>{let n=document.createElementNS(svg.namespaceURI,tag);for(let [k,v] of Object.entries(attrs))n.setAttribute(k,v);if(text!==undefined)n.textContent=text;svg.append(n);return n;};
    const x=t=>g.left+(t-start)/(end-start)*(g.right-g.left),y=v=>g.bottom-(v-lower)/(upper-lower)*(g.bottom-g.top),color=this.config.color|| (unit==='%'?'#2196f3':'#e65b63');
    const yTicks=Math.max(3,Math.floor((g.bottom-g.top)/42));for(let i=0;i<=yTicks;i++){let v=lower+(upper-lower)*i/yTicks;draw('line',{x1:g.left,x2:g.right,y1:y(v),y2:y(v),stroke:'var(--divider-color)'});draw('text',{x:g.left-4,y:y(v)+3,'text-anchor':'end'},String(Math.round(v*10)/10));}
    const ticks=Math.max(1,Math.floor((g.right-g.left)/85));for(let i=0;i<=ticks;i++){let t=start+(end-start)*i/ticks;draw('text',{x:x(t),y:g.bottom+18,'text-anchor':i===0?'start':i===ticks?'end':'middle'},new Date(t*1000).toLocaleTimeString(undefined,{hour:'2-digit',minute:'2-digit'}));}
    // Do not connect long gaps as though measurements were continuous.
    let segment=[];const flush=()=>{if(segment.length>1)draw('polyline',{points:segment.map(p=>`${x(p[0])},${y(p[1])}`).join(' '),fill:'none',stroke:color,'stroke-width':1.5});segment=[];};
    if(this.config.mode!=='interval')for(const p of rows){if(segment.length&&p[0]-segment.at(-1)[0]>1800)flush();segment.push(p);}flush();
    const detail=el('div',`${fmt(rows.at(-1)[0])} · ${rows.at(-1)[1]} ${unit}`,card);detail.className='detail';
    if(this.config.mode==='interval'){for(const p of rows)draw('line',{x1:x(p[0]),x2:x(p[0]),y1:y(0),y2:y(p[1]),stroke:color,'stroke-width':2});}
    else for(const p of rows)draw('circle',{cx:x(p[0]),cy:y(p[1]),r:2,fill:color});
    const guide=draw('line',{x1:0,x2:0,y1:g.top,y2:g.bottom,stroke:'var(--primary-text-color)','stroke-dasharray':'4 3','stroke-width':1,visibility:'hidden','pointer-events':'none'});
    const marker=draw('circle',{cx:0,cy:0,r:4,fill:color,stroke:'var(--card-background-color)','stroke-width':2,visibility:'hidden','pointer-events':'none'});
    const select=e=>{
      const pos=svg.createSVGPoint();pos.x=e.clientX;pos.y=e.clientY;
      const local=pos.matrixTransform(svg.getScreenCTM().inverse());
      const t=start+Math.max(0,Math.min(1,(local.x-g.left)/(g.right-g.left)))*(end-start);
      const p=rows.reduce((a,b)=>Math.abs(b[0]-t)<Math.abs(a[0]-t)?b:a);
      guide.setAttribute('x1',x(p[0]));guide.setAttribute('x2',x(p[0]));guide.setAttribute('visibility','visible');
      marker.setAttribute('cx',x(p[0]));marker.setAttribute('cy',y(p[1]));marker.setAttribute('visibility','visible');
      detail.textContent=`${fmt(p[0])} · ${p[1]} ${unit}`;
    };
    svg.addEventListener('pointermove',select);svg.addEventListener('pointerdown',select);
    svg.addEventListener('pointerleave',e=>{if(e.pointerType==='mouse'){guide.setAttribute('visibility','hidden');marker.setAttribute('visibility','hidden');}});

    el('small',this.config.mode==='interval'?'实际分时记录 · 非累计曲线':'Original measurement time · gaps are not interpolated',card);
  }
  renderSleep(card,el,s,a,start,end){
    const stages=(Array.isArray(a.stages)?a.stages:[]).filter(p=>Number.isFinite(p.start)&&Number.isFinite(p.end)&&p.end>p.start&&p.end>start&&p.start<end);
    if(!s||s.state==='unavailable'||!stages.length){el('p','暂无此时间范围的睡眠分期',card);return;}
    const mins=Number(s.state);el('div',Number.isFinite(mins)?`${Math.floor(mins/60)}小时${mins%60}分`:'—',card).className='value';
    const fmt=t=>new Date(t*1000).toLocaleString(undefined,{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'});
    el('small',`${fmt(stages[0].start)} — ${fmt(stages.at(-1).end)}`,card);
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('role','img');svg.setAttribute('aria-label','睡眠分期时间轴');card.append(svg);const g=this.geometry(svg,48);svg.setAttribute('viewBox',`0 0 ${g.width} ${g.height}`);svg.style.height=`${g.height}px`;
    const draw=(tag,attrs,text)=>{const n=document.createElementNS(svg.namespaceURI,tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);if(text!==undefined)n.textContent=text;svg.append(n);return n;};
    const types=[['awake','清醒','#f59e0b'],['rem','REM','#a78bfa'],['light','浅睡','#60a5fa'],['deep','深睡','#6366f1']];
    const x=t=>g.left+(t-start)/(end-start)*(g.right-g.left);const rowHeight=(g.bottom-g.top)/4;
    types.forEach(([key,label,col],i)=>{const y=g.top+i*rowHeight+(rowHeight-20)/2;draw('text',{x:g.left-5,y:y+13,'text-anchor':'end'},label);draw('line',{x1:g.left,x2:g.right,y1:y+20,y2:y+20,stroke:'var(--divider-color)'});for(const p of stages.filter(p=>p.label===key)){const r=draw('rect',{x:x(Math.max(start,p.start)),y,width:Math.max(0.5,x(Math.min(end,p.end))-x(Math.max(start,p.start))),height:20,rx:2,fill:col});r.addEventListener('pointerenter',()=>detail.textContent=`${label} · ${fmt(p.start)} — ${fmt(p.end)}`);r.addEventListener('click',()=>detail.textContent=`${label} · ${fmt(p.start)} — ${fmt(p.end)}`);}});
    const ticks=Math.max(1,Math.floor((g.right-g.left)/85));for(let i=0;i<=ticks;i++){const t=start+(end-start)*i/ticks;draw('text',{x:x(t),y:g.bottom+18,'text-anchor':i===0?'start':i===ticks?'end':'middle'},new Date(t*1000).toLocaleTimeString(undefined,{hour:'2-digit',minute:'2-digit'}));}
    const detail=el('div','悬停或触摸查看实际分期',card);detail.className='detail';
    const guide=draw('line',{x1:0,x2:0,y1:g.top,y2:g.bottom,stroke:'var(--primary-text-color)','stroke-dasharray':'4 3',visibility:'hidden','pointer-events':'none'});
    const select=e=>{const pos=svg.createSVGPoint();pos.x=e.clientX;pos.y=e.clientY;const local=pos.matrixTransform(svg.getScreenCTM().inverse());const t=start+Math.max(0,Math.min(1,(local.x-g.left)/(g.right-g.left)))*(end-start);guide.setAttribute('x1',x(t));guide.setAttribute('x2',x(t));guide.setAttribute('visibility','visible');const p=stages.find(p=>p.start<=t&&t<p.end);const label=p?types.find(a=>a[0]===p.label)?.[1]:null;detail.textContent=p?`${fmt(t)} · ${label||p.label} · ${fmt(p.start)} — ${fmt(p.end)} · ${Math.round((p.end-p.start)/60)}分钟`:`${fmt(t)} · 无测量记录`;};
    svg.addEventListener('pointermove',select);svg.addEventListener('pointerdown',select);svg.addEventListener('pointerleave',e=>{if(e.pointerType==='mouse')guide.setAttribute('visibility','hidden');});
    const summary=el('div',undefined,card);summary.className='sleep-summary';
    const allStages=(a.stages||[]).filter(p=>Number.isFinite(p.start)&&Number.isFinite(p.end)&&p.end>p.start);
    const duration=key=>{const minutes=Math.round(allStages.filter(p=>p.label===key).reduce((sum,p)=>sum+p.end-p.start,0)/60);return `${Math.floor(minutes/60)}小时${minutes%60}分`;};
    const clock=value=>{const ms=Date.parse(value);return Number.isFinite(ms)?fmt(ms/1000):'—';};
    const metrics=[['浅睡',duration('light'),'#60a5fa'],['深睡',duration('deep'),'#6366f1'],['快速眼动 (REM)',duration('rem'),'#a78bfa'],['清醒',duration('awake'),'#f59e0b'],['入睡时间',clock(a.bedtime)],['醒来时间',clock(a.wake_up_time)]];
    for(const [label,value,color] of metrics){const item=el('div',undefined,summary);if(color)item.style.borderLeftColor=color;el('small',label,item);el('strong',value,item);}
    el('small',`睡眠效率 ${a.efficiency??'—'}% · 觉醒 ${a.awake_count??'—'}次`,card);
  }
}
if(!customElements.get('mi-fitness-measurement-card'))customElements.define('mi-fitness-measurement-card',MiFitnessMeasurementCard);
if(!customElements.get('mi-fitness-measurement-card-v4'))customElements.define('mi-fitness-measurement-card-v4',class extends MiFitnessMeasurementCard {});
if(!customElements.get('mi-fitness-measurement-card-v3'))customElements.define('mi-fitness-measurement-card-v3',class extends MiFitnessMeasurementCard {});
if(!customElements.get('mi-fitness-measurement-card-v2'))customElements.define('mi-fitness-measurement-card-v2',class extends MiFitnessMeasurementCard {});
window.customCards=window.customCards||[];window.customCards.push({type:'mi-fitness-measurement-card-v4',name:'Mi Fitness Measurement History',description:'24/48-hour original heart rate or SpO₂ samples'});
