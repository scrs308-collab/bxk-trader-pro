/* Owner-only staging replay. Files are read in browser memory, never sent. */
(() => {
  "use strict";
  const $ = id => document.getElementById("cp-" + id);
  const ET = new Intl.DateTimeFormat("en-US", {timeZone:"America/New_York",year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hourCycle:"h23"});
  const nums = n => Array.from({length:n}, (_, i) => 940 + i);
  const csv = s => (s.match(/("(?:[^"]|"")*"|[^,]*)(,|$)/g) || []).map(x=>x.replace(/,$/,"").replace(/^"|"$/g,"").replace(/""/g,'"'));
  function read(text) {
    const lines = text.trim().split(/\r?\n/), keys = csv(lines.shift()).map(x=>x.trim().toLowerCase());
    for (const k of ["time","high","low","close"]) if (!keys.includes(k)) throw Error("Use a 1-minute TradingView CSV with time, high, low and close.");
    const get=(r,k)=>r[keys.indexOf(k)], days=new Map();
    for (const line of lines) {
      const r=csv(line), t=get(r,"time")?.trim() || "";
      let ts;
      if (/^\d{10}$/.test(t)) ts=1000*Number(t);
      else if (/^\d{13}$/.test(t)) ts=Number(t);
      else if (/T\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})$/i.test(t)) ts=Date.parse(t);
      else throw Error("CSV time must be Unix time or ISO time with an offset.");
      if (!Number.isFinite(ts) || ts%60000) throw Error("CSV bars must start on exact minutes.");
      const p=Object.fromEntries(ET.formatToParts(ts).map(({type,value})=>[type,value]));
      const minute=Number(p.hour)*60+Number(p.minute), day=p.year+"-"+p.month+"-"+p.day;
      if(minute<940||minute>959) continue;
      if(!days.has(day)) days.set(day,new Map());
      const bars=days.get(day);
      if(bars.has(minute)) throw Error("Duplicate bars make the replay ambiguous.");
      const number=k=>{const x=get(r,k)?.trim();return x ? Number(x) : NaN;};
      const high=number("high"),low=number("low"),close=number("close"),volume=number("volume");
      if([high,low,close].every(x=>Number.isFinite(x)&&x>0)&&high>=close&&close>=low) bars.set(minute,{high,low,close,volume});
    }
    return days;
  }
  const med = arr => {const v=[...arr].sort((a,b)=>a-b), i=Math.floor(v.length/2);return v.length%2?v[i]:(v[i-1]+v[i])/2;};
  const vol = day => {
    if (!day) return null;
    const v=nums(15).slice(10).map(i=>day.get(i)?.volume);
    return v.every(x=>Number.isFinite(x)&&x>=0) ? v.reduce((a,b)=>a+b,0) : null;
  };
  function replay(spx, es, day) {
    const s=spx.get(day), e=es.get(day);
    if (!s||!e||nums(15).some(i=>!s.has(i)||!e.has(i))) return null;
    const setup=nums(10).map(i=>s.get(i)), close=s.get(954).close, esMove=e.get(954).close-e.get(949).close;
    const direction=close>Math.max(...setup.map(x=>x.high))&&esMove>0?"Upward pressure":
      close<Math.min(...setup.map(x=>x.low))&&esMove<0?"Downward pressure":"No signal";
    const history=[...es.keys()].filter(k=>k<day).sort().map(k=>vol(es.get(k))).filter(v=>v!==null).slice(-20);
    const current=vol(e), base=history.length>=10 ? med(history) : null;
    const final=nums(20).slice(15).every(i=>s.has(i)) ? s.get(959).close : null;
    return {direction,ratio:current!==null && base>0 ? current/base : null,n:history.length,outcome:final!==null?final-close:null};
  }
  if (typeof module!=="undefined"&&module.exports) module.exports={read,replay};
  if (typeof document==="undefined"||!$("run")) return;
  const indicators = {
    "Upward pressure":["↑","Upward pressure"],
    "Downward pressure":["↓","Downward pressure"],
    "No signal":["↔","No clear pressure"],
    "unavailable":["—","Data unavailable"],
    "pending":["—","Not run yet"]
  };
  function show(message, state="unavailable") {
    const [arrow, title]=indicators[state];
    $("arrow").textContent=arrow;
    $("headline").textContent=title;
    $("result").textContent=message;
  }
  async function run() {
    const s=$("spx").files[0],e=$("es").files[0];
    if(!s || !e || !$("day").value) return show("Data unavailable: select both files and the replay date.");
    if(s.size>10000000||e.size>10000000) return show("Data unavailable: use exports under 10 MB each.");
    $("run").disabled=true;
    try {
      const day=$("day").value;
      const [sText,eText]=await Promise.all([s.text(),e.text()]);
      if (s!==$("spx").files[0] || e!==$("es").files[0] || day!==$("day").value) return;
      const result=replay(read(sText),read(eText),day);
      if(!result) return show("Data unavailable: both exports need all 15 matching one-minute bars from 3:40 through 3:55 p.m. ET on this date.");
      const volume=result.ratio===null?"ES volume context unavailable":"ES volume: "+result.ratio.toFixed(2)+"× the median of "+result.n+" earlier sessions (not a filter)";
      const outcome=result.outcome===null?"4:00 chart outcome unavailable":"3:55 to 4:00 SPX chart move: "+(result.outcome>=0?"+":"")+result.outcome.toFixed(2)+" points";
      show(day+" · "+volume+". "+outcome+".",result.direction);
    } catch(e) { show("Data unavailable: "+e.message); }
    finally { $("run").disabled=false; }
  }
  // Server performs acquisition; the browser only reads the owner's result.
  async function live() {
    const heading=$("live-headline"), detail=$("live-result");
    if (!heading || !detail || document.hidden || live.busy || !document.getElementById("closing-pressure-panel").open) return;
    live.busy=true;
    try {
      const response=await fetch("/api/regime/closing-pressure",{cache:"no-store",credentials:"same-origin"});
      if (response.status===401||response.status===403) {
        heading.textContent="Sign in required";detail.textContent="Reload and sign in to view the observation.";return;
      }
      if(!response.ok) throw Error("Feed status unavailable");
      const state=await response.json();
      if(state.status==="observed"){
        const [arrow,title]=indicators[state.direction];
        heading.textContent=arrow+" "+title;
        detail.textContent=state.session+" · "+state.contract+" · 15 completed 1-minute bars · ES move: "+
          state.es_move.toFixed(2)+" pts · ES 3:50–3:55 volume: "+
          (state.es_volume===null?"unavailable":state.es_volume.toLocaleString())+
          " · historical volume ratio unavailable · captured "+
          new Date(state.captured_at).toLocaleTimeString("en-US",{timeZone:"America/New_York"})+" ET"+
          (Number.isFinite(state.outcome)&&Number.isFinite(state.close_price)?" · Actual 3:55–4:00 SPX move: "+(state.outcome>=0?"+":"")+state.outcome.toFixed(2)+" pts · Close "+state.close_price.toFixed(2):" · Final SPX move not yet verified");
      }else{
        const labels={disabled:"Live feed not enabled",waiting:"Waiting until 3:55 p.m. ET",
          capturing:"Waiting for settled candles",no_session:"No full cash session",
          unavailable:"Data unavailable"};
        heading.textContent=labels[state.status]||"Data unavailable";
        detail.textContent=state.status==="waiting" && state.preflight ?
          (state.preflight.status==="verified" ? "One-minute SPX and ES verified"+(state.preflight.volume_available?" · ES volume verified.": " · ES volume unavailable.") : "Feed check failed; the scheduled decision will attempt a fresh capture.") :
          "Observation only. No signal without a complete, verified SPX and ES capture.";
      }
    } catch {heading.textContent="Data unavailable";detail.textContent="Could not read the current server observation.";}
    finally{live.busy=false;}
  }
  if($("live-headline")){
    live();setInterval(live,5000);
    document.getElementById("closing-pressure-panel").addEventListener("toggle",live);
    document.addEventListener("visibilitychange",live);
    window.addEventListener("focus",live);
  }
  $("run").addEventListener("click",run);
  for(const id of ["spx","es","day"]) $(id).addEventListener("change",()=>show("Select Run replay to evaluate your inputs.","pending"));
})();
