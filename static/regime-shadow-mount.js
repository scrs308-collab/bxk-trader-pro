/* Only loaded for the authenticated, configured staging owner by the server.
   No polling until the user explicitly expands the separate SPX panel. */
(() => {
"use strict";
const panel=document.getElementById("regime-shadow-panel");
const chart=document.getElementById("regime-shadow-chart");
if(!panel||!chart||!window.BXKRegimeShadowHost)return;
let host=null;
function toggle(){
 if(panel.open){if(!host)host=window.BXKRegimeShadowHost.start(chart);}
 else if(host){host.stop();host=null;}
}
panel.addEventListener("toggle",toggle);
window.addEventListener("pagehide",()=>{if(host){host.stop();host=null;}});
window.addEventListener("pageshow",toggle);
toggle();
})();
