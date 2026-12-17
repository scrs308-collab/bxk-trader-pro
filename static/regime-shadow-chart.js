/* Isolated observation-only chart. No broker calls, network, or scanner state. */
(() => {
"use strict";
const states = ["WAIT / NO DATA", "UNFAVORABLE", "CAUTION", "FAVORABLE"];
const colors = {"WAIT / NO DATA":"#9badc1",UNFAVORABLE:"#fa8791",CAUTION:"#efc36a",FAVORABLE:"#4bd4a0"};
const overlays = [
 ["mean","Session mean","#f2c96d",[],"mean"],
 ["opening_upper","Opening expected move","#7aabf2",[4,4],"opening"],
 ["opening_lower","Opening expected move","#7aabf2",[4,4],"opening"],
 ["remaining_upper","Remaining expected move","#aa91f3",[],"remaining"],
 ["remaining_lower","Remaining expected move","#aa91f3",[],"remaining"],
 ["put_screen","Put screen","#54ccaa",[5,3],"screens"],
 ["call_screen","Call screen","#fa8791",[5,3],"screens"]
];
const metrics = [["IV / RV","ivrv"],["VIX1D / VIX","vix_ratio"],["VIX1D 15m","vol_change_15m"],["ADX","adx"],["ATR ratio","atr_ratio"],["Opening EM","opening_em"],["Opening EM used","opening_em_used"],["Remaining EM","remaining_em"]];
const num = v => typeof v === "number" && Number.isFinite(v);
const scoreOk = v => v === null || (Number.isInteger(v) && v >= 0 && v <= 100);
const fmt = (v,p=2) => num(v) ? v.toFixed(p) : "—";
const volText = v => !num(v) ? "—" : (v>3?"RISING ":v< -3?"FALLING ":"STABLE ")+(v>0?"+":"")+fmt(v,2)+"%";
function priceBounds(rows,lines,focus){
 const candles=rows.flatMap(r=>[r.ohlc.high,r.ohlc.low]);
 const vals=focus?candles:[...candles,...rows.flatMap(r=>lines.map(([k])=>r.overlays[k])).filter(num)];
 const low=Math.min(...vals),high=Math.max(...vals),pad=Math.max((high-low)*.08,.5);
 return {low,high,pad};
}
const stamp = v => typeof v === "string" && /(?:Z|[+-]\d{2}:\d{2})$/.test(v) ? Date.parse(v) : NaN;
const dateFmt = new Intl.DateTimeFormat("en-US",{timeZone:"America/New_York",month:"short",day:"numeric",hour:"numeric",minute:"2-digit",second:"2-digit"});
const clockFmt = new Intl.DateTimeFormat("en-US",{timeZone:"America/New_York",hour:"numeric",minute:"2-digit"});
const labelTime = v => dateFmt.format(stamp(v))+" ET";
const dayFmt = new Intl.DateTimeFormat("en-CA",{timeZone:"America/New_York",year:"numeric",month:"2-digit",day:"2-digit"});
function sessionDate(t){const p=Object.fromEntries(dayFmt.formatToParts(t).map(x=>[x.type,x.value]));return p.year+"-"+p.month+"-"+p.day;}
function validate(d) {
 if (!d || d.schema_version !== "bxk-regime-shadow-1" || d.observation_only !== true ||
     d.entry_permission !== "NOT_AUTHORIZED" || d.model_version !== "INTEGRATED_0930_SHADOW_DRAFT" ||
     !states.includes(d.status) || !scoreOk(d.score) || !num(stamp(d.as_of)) ||
     !Array.isArray(d.rows) || d.rows.length > 780) throw Error("Invalid shadow report");
 if (!d.rows.length) {
   if(d.status!=="WAIT / NO DATA" || d.score!==null || d.snapshot_id!==null || typeof d.reason!=="string") throw Error("Invalid unavailable state");
   return d;
 }
 const capture=stamp(d.captured_at), asof=stamp(d.as_of);
 if(d.symbol!=="SPX" || d.bar_minutes!==5 || d.dte_context!=="0DTE_PROXY_ONLY" ||
    !num(capture) || capture>asof || asof-capture>60000 || typeof d.source!=="string" ||
    !d.source || typeof d.dataset_id!=="string" || !d.config || !Number.isInteger(d.config.confirm_bars) || d.config.confirm_bars<1) throw Error("Invalid snapshot metadata");
 let last=0, prevDay="";
 for(const r of d.rows){
   const t=stamp(r.bar_start), e=stamp(r.bar_end), o=r.ohlc;
   if(!num(t)||e-t!==300000||t%300000!==0||t<=last||e>capture||
      sessionDate(t)!==r.session_date||!o||![o.open,o.high,o.low,o.close].every(v=>num(v)&&v>0)||
      o.low>Math.min(o.open,o.close)||o.high<Math.max(o.open,o.close)||
      !states.includes(r.regime)||!scoreOk(r.score)||!Array.isArray(r.reasons)||!r.reasons.every(x=>typeof x==="string")||
      !r.metrics||!r.overlays||typeof r.snapshot_id!=="string"||!Number.isInteger(r.confirmation)||r.confirmation<0||
      (r.session_date===prevDay && t-last!==300000)||
      !overlays.every(([k])=>r.overlays[k]===null||(num(r.overlays[k])&&r.overlays[k]>0))) throw Error("Malformed candle or overlay");
   last=t; prevDay=r.session_date;
 }
 const tail=d.rows.at(-1);
 if(tail.snapshot_id!==d.snapshot_id||tail.score!==d.score||tail.regime!==d.status) throw Error("Snapshot identity mismatch");
 return d;
}
const css=`
:host{display:block;color:#eaf1f9;font:14px system-ui,sans-serif;--edge:#2d4054;--muted:#a9bbcb;color-scheme:dark}
*{box-sizing:border-box}.panel{background:#101b28;border:1px solid var(--edge);border-radius:12px;overflow:hidden}
header,.summary,.controls,.metrics,.foot{padding:14px 16px}header{display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;align-items:center}
h2{font-size:19px;margin:0 0 4px}p{margin:0;color:var(--muted)}.tag{font-weight:650;color:#c6d6e5;border:1px solid #40566c;border-radius:6px;padding:5px 8px;font-size:12px}
.summary{display:flex;flex-wrap:wrap;align-items:center;gap:24px;border-top:1px solid var(--edge);border-bottom:1px solid var(--edge)}
small{display:block;color:var(--muted);font-size:12px;margin-bottom:4px}strong{font-variant-numeric:tabular-nums}.score{font-size:32px}.status{font-weight:750;font-size:18px}
.controls{display:flex;flex-wrap:wrap;gap:12px;align-items:center}label{display:flex;align-items:center;gap:6px;color:var(--muted);font-size:13px}
select,button{font:inherit;background:#18283a;color:#eaf1f9;border:1px solid #40566c;border-radius:5px;padding:5px 8px}button{cursor:pointer}button:disabled{opacity:.5;cursor:default}
input{accent-color:#92baff}.cursor{flex:1;min-width:150px}.cursor input{flex:1;min-width:70px}.chart{padding:0 12px}canvas{width:100%;height:380px;display:block;background:#0b1520;border-radius:6px}
.legend{display:flex;gap:12px;flex-wrap:wrap;padding:10px 16px}.legend label{font-size:12px}.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(100px,1fr));gap:9px}
.metric{background:#0d1824;border:1px solid #26394b;border-radius:6px;padding:9px}.metric strong{font-size:19px}.foot{border-top:1px solid var(--edge);display:grid;gap:6px;overflow-wrap:anywhere;font-size:12px}
#reason{color:#eaf1f9}#mode{color:#efc36a;font-weight:700}.hidden{display:none!important}
@media(max-width:520px){header,.summary,.controls,.metrics,.foot{padding:11px}.summary{gap:14px}.chart{padding:0 5px}canvas{height:300px}.score{font-size:28px}.status{font-size:16px}}
`;
class BXKRegimeShadowChart extends HTMLElement {
 constructor(){
   super(); this.attachShadow({mode:"open"});
   this.shadowRoot.innerHTML=`<style>${css}</style><section class="panel" aria-label="SPX observation-only regime chart">
   <header><div><h2>SPX Regime</h2><p>5-minute candles · 0DTE proxy</p></div><span class="tag">Observation only</span></header>
   <div class="summary" aria-live="polite"><div><small>Regime score</small><strong id="score" class="score">—</strong></div><div><small>Market regime</small><strong id="status" class="status">WAIT / NO DATA</strong></div><div><small>Confirmation</small><strong id="confirm">—</strong></div><div><small>Closed bar (ET)</small><strong id="bar">—</strong></div></div>
   <div class="controls"><label>Session <select id="session" disabled></select></label><label class="cursor">Through <input id="cursor" type="range" min="0" max="0" value="0" disabled></label><button id="latest" disabled>Latest</button><label>Zoom <select id="zoom"><option value="78">Full session</option><option value="24">2 hours</option><option value="12">1 hour</option></select></label><label>Scale <select id="price-scale"><option value="candles">Candle focus</option><option value="all">All overlays</option></select></label></div>
   <div class="chart"><canvas id="canvas" role="img" aria-label="SPX five-minute candlesticks and regime bands"></canvas></div>
   <div class="legend"><label><input type="checkbox" data-overlay="mean" checked><span style="color:#f2c96d">Session mean</span></label><label><input type="checkbox" data-overlay="opening" checked><span style="color:#7aabf2">Opening EM</span></label><label><input type="checkbox" data-overlay="remaining" checked><span style="color:#aa91f3">Remaining EM</span></label><label><input type="checkbox" data-overlay="screens"><span style="color:#54ccaa">Strike screens</span></label></div>
   <p id="scale-note" style="padding:0 16px 4px;font-size:12px"></p><div class="metrics" id="metrics"></div><div class="foot"><div id="mode">No data</div><div id="reason" role="status">Waiting for shadow snapshot.</div><p id="source"></p><details id="parity" hidden><summary>TradingView comparison · observation only</summary><p id="parity-open"></p><p id="parity-ref"></p><p id="parity-vol"></p><p id="parity-remaining"></p></details><p>Regime and strike screens are research only; not trade approval or executable option strikes.</p></div></section>`;
   this.$=id=>this.shadowRoot.getElementById(id);
   this.report=null;this.clock=null;this.mode="history";this.rows=[];this.lastAsOf=-Infinity;this.follow=true;
   this.$("session").addEventListener("change",()=>{this.follow=false;this.pick();});
   this.$("cursor").addEventListener("input",()=>{this.follow=false;this.render();});
   this.$("latest").addEventListener("click",()=>{this.follow=true;if(this.report?.rows.length){this.$("session").value=this.report.rows.at(-1).session_date;this.pick();}});
   this.$("zoom").addEventListener("change",()=>this.render());
   this.$("price-scale").addEventListener("change",()=>this.render());
   this.shadowRoot.querySelectorAll("[data-overlay]").forEach(x=>x.addEventListener("change",()=>this.render()));
 }
 connectedCallback(){this.observer=new ResizeObserver(()=>this.render());this.observer.observe(this.$("canvas"));this.timer=setInterval(()=>this.checkFresh(),1000);this.render();}
 disconnectedCallback(){this.observer?.disconnect();clearInterval(this.timer);}
 clear(reason="Waiting for shadow snapshot.") {
   this.report=null;this.rows=[];this.$("session").replaceChildren();this.$("session").disabled=true;this.$("cursor").disabled=true;this.$("latest").disabled=true;
   this.$("score").textContent="—";this.$("status").textContent=reason.startsWith("MARKET CLOSED")?"MARKET CLOSED":"WAIT / NO DATA";this.$("status").style.color=colors["WAIT / NO DATA"];
   this.$("confirm").textContent=this.$("bar").textContent="—";this.$("metrics").replaceChildren();this.$("source").textContent="";this.$("parity").hidden=true;this.$("mode").textContent="No current data";this.$("reason").textContent=reason;this.draw([]);
 }
 // Host chooses historical display explicitly; shadow display enforces local freshness.
 // Delayed shadow responses are dropped. Invalid/new unavailable responses clear old information.
 setSnapshot(data,{mode="history",clock=null}={}){
   if(!["history","shadow","closed"].includes(mode)){this.clear("Unsupported display mode");return false;}
   if(mode!==this.mode){this.lastAsOf=-Infinity;this.follow=true;}
   this.mode=mode;
   let d;
   try{d=validate(structuredClone(data));}
   catch{this.clear("Invalid snapshot; display cleared.");return false;}
   const asof=stamp(d.as_of);
   if(mode==="shadow"&&asof<this.lastAsOf)return false;
   if(mode==="shadow"||mode==="closed"){
     // Accept time only from the authenticated response, not the PC wall clock.
     // Upper bound (server timestamp + entire request RTT + monotonic elapsed)
     // is deliberately conservative for expiration. No future tolerance.
     if(!clock||![clock.serverMs,clock.received,clock.uncertaintyMs].every(num)||
        clock.uncertaintyMs<0||clock.uncertaintyMs>8000||
        performance.now()<clock.received||performance.now()-clock.received>8000){
       this.clear("Server clock unavailable; display cleared.");return false;
     }
     if(asof>clock.serverMs){this.clear("Future snapshot; display cleared.");return false;}
     this.clock={...clock};
   }
   if(!d.rows.length){this.lastAsOf=asof;this.clear(d.reason.replaceAll("_"," "));return true;}
   if(mode==="closed"){
     const review=d.session_review, tail=d.rows.at(-1), close=stamp(review?.close_at);
     if(!review||typeof review.complete!=="boolean"||!num(close)||close>clock.serverMs||
        clock.serverMs-close>7*86400000||tail.session_date!==review.session_date||
        (review.complete?stamp(tail.bar_end)!==close:stamp(tail.bar_end)>=close)){
       this.clear("Invalid closed session review.");return false;
     }
   }
   if(mode==="shadow"&&!this.isFresh(d)){this.clear("Stale or future snapshot; display cleared.");return false;}
   this.lastAsOf=asof;
   const oldDay=this.$("session").value, oldTime=this.rows[Number(this.$("cursor").value)]?.bar_start;
   this.report=d;
   const dates=[...new Set(d.rows.map(r=>r.session_date))];
   this.$("session").replaceChildren(...dates.map(date=>{const option=document.createElement("option");option.textContent=option.value=date;return option;}));
   this.$("session").disabled=this.$("latest").disabled=false;
   this.$("session").value=!this.follow&&dates.includes(oldDay)?oldDay:dates.at(-1);this.pick(this.follow?null:oldTime);return true;
 }
 isFresh(d){
   if(!this.clock)return false;
   const elapsed=performance.now()-this.clock.received;
   if(!num(elapsed)||elapsed<0)return false;
   const now=this.clock.serverMs+this.clock.uncertaintyMs+elapsed, capture=stamp(d.captured_at), end=stamp(d.rows.at(-1).bar_end);
   return this.clock.serverMs>=stamp(d.as_of)&&now-stamp(d.as_of)<=60000&&now-capture<=60000&&now-end<=420000;
 }
 checkFresh(){if(this.mode==="shadow"&&this.report&&!this.isFresh(this.report))this.clear("Snapshot expired; waiting for refreshed data.");}
 pick(oldTime=null){
   this.rows=this.report.rows.filter(r=>r.session_date===this.$("session").value);
   const idx=this.rows.findIndex(r=>r.bar_start===oldTime);
   this.$("cursor").max=String(this.rows.length-1);this.$("cursor").value=String(idx>=0?idx:this.rows.length-1);this.$("cursor").disabled=false;this.render();
 }
 render(){
   if(!this.report||!this.rows.length){this.draw([]);return;}
   const end=Number(this.$("cursor").value), r=this.rows[end];if(!r)return;
   const visible=this.rows.slice(Math.max(0,end+1-Number(this.$("zoom").value)),end+1);
   const latest=r.snapshot_id===this.report.snapshot_id;
   this.$("score").textContent=r.score===null?"—":r.score+"/100";this.$("status").textContent=this.mode==="closed"?"MARKET CLOSED":r.regime;this.$("status").style.color=colors[r.regime];
   this.$("confirm").textContent=r.confirmation+" / "+this.report.config.confirm_bars;this.$("bar").textContent=labelTime(r.bar_end);
   this.$("mode").textContent=this.mode==="closed"?(this.report.session_review.complete?"CLOSED SESSION · HISTORICAL ONLY":"INCOMPLETE CLOSED SESSION · FINAL BAR MISSING"):this.mode==="history"?"HISTORICAL / OFFLINE":latest?"SHADOW · CURRENT SNAPSHOT":"SHADOW · HISTORICAL BAR";
   this.$("reason").textContent=(this.mode==="closed"?r.regime+" · ":"")+(r.reasons.map(x=>x.replaceAll("_"," ")).join(" · ")||"No model warning");
   this.$("source").textContent=this.report.source+" · Candle "+labelTime(r.bar_start)+" – "+labelTime(r.bar_end)+" · Captured "+labelTime(this.report.captured_at)+" · Fixed 09:30 anchor · "+(this.report.technical_history==="POSTCLOSE_SPX"?"Post-close ADX/ATR history · ":"")+this.report.model_version;
   this.$("metrics").replaceChildren(...metrics.map(([name,k])=>{const el=document.createElement("div"),a=document.createElement("small"),b=document.createElement("strong");el.className="metric";a.textContent=name;b.textContent=k==="vol_change_15m"?volText(r.metrics[k]):k==="opening_em_used"&&num(r.metrics[k])?fmt(r.metrics[k]*100,1)+"%":fmt(r.metrics[k]);el.append(a,b);return el;}));
   const d=r.parity_diagnostics;
   const time=v=>num(stamp(v))?clockFmt.format(stamp(v))+" ET":"—";
   const pct=v=>num(v)?fmt(v*100,2)+"%":"—";
   this.$("parity").hidden=!d?.fixed_open||!d?.vix1d||!d?.remaining;
   if(!this.$("parity").hidden){
     const f=d.fixed_open,q=d.chart_0935_comparison,v=d.vix1d,k=d.remaining;
     this.$("parity-open").textContent="BXK official · "+time(f.bar_start)+" open "+fmt(f.price)+" · VIX1D "+fmt(f.vix1d)+" · Opening EM ±"+fmt(f.expected_move)+" · Used "+pct(f.used);
     this.$("parity-ref").textContent=q?"Observed TradingView 09:35 reset (comparison only) · Open "+fmt(q.price)+" · VIX1D "+fmt(q.vix1d)+" · Opening EM ±"+fmt(q.expected_move)+" · Used "+pct(q.used):"Observed TradingView 09:35 reset · Not yet settled";
     this.$("parity-vol").textContent="VIX1D candle starts · "+time(v.bar_start)+" = "+fmt(v.close)+" · 15m prior "+time(v.prior_bar_start)+" = "+fmt(v.prior_close)+" · "+volText(r.metrics.vol_change_15m);
     this.$("parity-remaining").textContent="Remaining EM · SPX close "+fmt(k.spx_close)+" · "+(Number.isInteger(k.minutes)?k.minutes:"—")+" min to "+time(k.session_close)+" · ±"+fmt(r.metrics.remaining_em);
   }
   this.draw(visible);
 }
 draw(rows){
   const c=this.$("canvas"),w=c.clientWidth,h=c.clientHeight;if(!w||!h)return;const dpr=window.devicePixelRatio||1;c.width=Math.round(w*dpr);c.height=Math.round(h*dpr);
   const ctx=c.getContext("2d");ctx.scale(dpr,dpr);ctx.fillStyle="#0b1520";ctx.fillRect(0,0,w,h);ctx.font="12px system-ui";
   if(!rows.length){this.$("scale-note").textContent="";ctx.fillStyle="#a9bbcb";ctx.textAlign="center";ctx.fillText("Waiting for valid shadow data",w/2,h/2);return;}
   const active=new Set([...this.shadowRoot.querySelectorAll("[data-overlay]:checked")].map(e=>e.dataset.overlay));
   const lines=overlays.filter(x=>active.has(x[4])), focus=this.$("price-scale").value==="candles";
   const {low,high,pad}=priceBounds(rows,lines,focus);
   const clipped=focus&&lines.some(([k])=>rows.some(r=>num(r.overlays[k])&&(r.overlays[k]<low-pad||r.overlays[k]>high+pad)));
   this.$("scale-note").textContent=clipped?"Some enabled overlays are outside this price scale. Select All overlays to see them.":"";
   const l=12,right=w-66,top=12,bottom=h-30,step=(right-l)/rows.length;
   if(step<=0)return;
   const y=v=>top+(high+pad-v)/(high-low+2*pad)*(bottom-top),x=i=>l+step*(i+.5);
   rows.forEach((r,i)=>{ctx.globalAlpha=.12;ctx.fillStyle=colors[r.regime];ctx.fillRect(l+i*step,top,step+.2,bottom-top);ctx.globalAlpha=1;ctx.fillStyle=colors[r.regime];ctx.fillRect(l+i*step,top,step,3);});
   ctx.font="11px system-ui";ctx.textAlign="left";for(let i=0;i<5;i++){const v=low-pad+(high-low+2*pad)*i/4;ctx.strokeStyle="#293b4b";ctx.beginPath();ctx.moveTo(l,y(v));ctx.lineTo(right,y(v));ctx.stroke();ctx.fillStyle="#a9bbcb";ctx.fillText(v.toFixed(1),right+4,y(v)+3);}
   ctx.save();ctx.beginPath();ctx.rect(l,top,right-l,bottom-top);ctx.clip();
   for(const [key,,color,dash] of lines){ctx.strokeStyle=color;ctx.setLineDash(dash);ctx.lineWidth=1.3;ctx.beginPath();let previous=false;rows.forEach((r,i)=>{const v=r.overlays[key];if(!num(v)){previous=false;return;}if(previous)ctx.lineTo(x(i),y(v));else ctx.moveTo(x(i),y(v));previous=true;});ctx.stroke();}ctx.setLineDash([]);ctx.lineWidth=1;ctx.restore();
   rows.forEach((r,i)=>{const o=r.ohlc,color=o.close>=o.open?"#4bd4a0":"#fa8791";ctx.strokeStyle=ctx.fillStyle=color;ctx.beginPath();ctx.moveTo(x(i),y(o.high));ctx.lineTo(x(i),y(o.low));ctx.stroke();const bw=Math.max(1,Math.min(12,step*.64));ctx.fillRect(x(i)-bw/2,Math.min(y(o.open),y(o.close)),bw,Math.max(1,Math.abs(y(o.open)-y(o.close))));});
   ctx.fillStyle="#a9bbcb";ctx.textAlign="center";const labels=w<410?[0,rows.length-1]:[0,Math.floor((rows.length-1)/2),rows.length-1];for(const i of new Set(labels))ctx.fillText(clockFmt.format(stamp(rows[i].bar_start)),Math.max(35,Math.min(right-25,x(i))),h-8);
 }
}
BXKRegimeShadowChart.validateSnapshot = validate;
BXKRegimeShadowChart.priceBounds = priceBounds;
BXKRegimeShadowChart.volText = volText;
if(!customElements.get("bxk-regime-shadow-chart"))customElements.define("bxk-regime-shadow-chart",BXKRegimeShadowChart);
})();

