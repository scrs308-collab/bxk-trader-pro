/* Only loaded for the authenticated, configured staging owner by the server.
   No polling until the user explicitly expands the separate SPX panel. */
(() => {
"use strict";
const panel=document.getElementById("regime-shadow-panel");
const chart=document.getElementById("regime-shadow-chart");
if(!panel||!chart||!window.BXKRegimeShadowHost)return;
let host=null;
function stop(){
 if(host){const previous=host;host=null;previous.stop();}
}
function toggle(){
 if(panel.open){if(!host)host=window.BXKRegimeShadowHost.start(chart);}
 else stop();
}
// Native toggle events can be coalesced. Also observe the actual open state.
const observer=new MutationObserver(toggle);
observer.observe(panel,{attributes:true,attributeFilter:["open"]});
panel.addEventListener("toggle",toggle);
window.addEventListener("pagehide",()=>{observer.disconnect();stop();});
window.addEventListener("pageshow",()=>{observer.observe(panel,{attributes:true,attributeFilter:["open"]});toggle();});
toggle();
})();
