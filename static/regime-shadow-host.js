/* Opt-in host controller. Does not auto-mount or touch any trading controls. */
(() => {
"use strict";
const ENDPOINT="/api/regime-shadow/snapshot";
function start(chart, {fetcher=window.fetch.bind(window), periodMs=15000, timeoutMs=8000, documentRef=document}={}) {
 if(typeof chart?.setSnapshot!=="function"||typeof chart?.clear!=="function")throw Error("Shadow chart required");
 if(!Number.isInteger(periodMs)||periodMs<10000||!Number.isInteger(timeoutMs)||timeoutMs<1000||timeoutMs>=periodMs)throw Error("Invalid refresh interval");
 let running=true, generation=0, active=null, timer=null;
 function cancel(){generation++;if(active){active.abort();active=null;}clearTimeout(timer);timer=null;}
 function schedule(){if(running&&!documentRef.hidden)timer=setTimeout(refresh,periodMs);}
 async function refresh(){
   if(!running||documentRef.hidden||active)return;
   clearTimeout(timer);timer=null;
   const id=++generation, controller=new AbortController();active=controller;
   const started=performance.now();
   const deadline=setTimeout(()=>controller.abort(),timeoutMs);
   try{
     const response=await fetcher(ENDPOINT,{method:"GET",credentials:"same-origin",cache:"no-store",redirect:"error",signal:controller.signal,headers:{"Accept":"application/json"}});
     if(!running||generation!==id)return;
     if(response.status===401||response.status===403){stop("Shadow access denied.");return;}
     if(!response.ok||!response.headers.get("content-type")?.includes("application/json"))throw Error("Invalid response");
     const data=await response.json();
     if(!running||generation!==id)return;
     if(controller.signal.aborted)throw Error("Shadow request expired");
     const received=performance.now(), elapsed=received-started;
     const raw=response.headers.get("X-BXK-Server-Time");
     const serverMs=typeof raw==="string"&&/(?:Z|[+-]\d{2}:\d{2})$/.test(raw)?Date.parse(raw):NaN;
     if(!Number.isFinite(serverMs)||!Number.isFinite(elapsed)||elapsed<0||elapsed>timeoutMs)
       throw Error("Unverified server clock");
     chart.setSnapshot(data,{mode:data.session_review?"closed":"shadow",clock:{serverMs,received,uncertaintyMs:elapsed}});
   }catch{
     if(running&&id===generation)chart.clear("Shadow request unavailable; waiting for refresh.");
   }finally{
     clearTimeout(deadline);
     if(running&&id===generation){active=null;schedule();}
   }
 }
 function visibility(){
   if(documentRef.hidden){cancel();chart.clear("Shadow display paused while hidden.");}
   else if(running){refresh();}
 }
 function stop(reason="Shadow display stopped."){
   running=false;cancel();documentRef.removeEventListener("visibilitychange",visibility);chart.clear(reason);
 }
 documentRef.addEventListener("visibilitychange",visibility);
 if(!documentRef.hidden)refresh();
 return Object.freeze({stop,refresh});
}
window.BXKRegimeShadowHost=Object.freeze({start});
})();

