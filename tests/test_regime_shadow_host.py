"""Exercise the opt-in dashboard refresh controller with Node mock transport."""
import shutil
import subprocess
from pathlib import Path
import unittest

NODE=shutil.which("node")
ROOT=Path(__file__).resolve().parents[1]


@unittest.skipUnless(NODE,"Node required")
class ShadowHostTest(unittest.TestCase):
    def test_read_only_polling_visibility_and_authorization(self):
        script=r"""
const assert=require('node:assert/strict');
const tick=()=>new Promise(r=>setImmediate(r));
global.window={};
const listeners=new Map();
const doc={hidden:false,addEventListener:(k,v)=>listeners.set(k,v),removeEventListener:k=>listeners.delete(k)};
const events=[], requests=[];
const chart={setSnapshot:(d,o)=>events.push(['snapshot',d,o]),clear:r=>events.push(['clear',r])};
const fetcher=(url,options)=>new Promise(resolve=>requests.push({url,options,resolve}));
require(process.argv[1]);
const response=(status,d)=>({status,ok:status===200,headers:{get:()=> 'application/json'},json:async()=>d});
(async()=>{
 const host=window.BXKRegimeShadowHost.start(chart,{fetcher,documentRef:doc});
 assert.equal(requests.length,1);
 const r=requests[0];assert.equal(r.url,'/api/regime-shadow/snapshot');assert.equal(r.options.method,'GET');
 assert.equal(r.options.credentials,'same-origin');assert.equal(r.options.cache,'no-store');assert.equal(r.options.redirect,'error');
 await host.refresh();assert.equal(requests.length,1);
 doc.hidden=true;listeners.get('visibilitychange')();assert.equal(r.options.signal.aborted,true);
 r.resolve(response(200,{old:true}));await tick();assert.equal(events.filter(x=>x[0]==='snapshot').length,0);
 doc.hidden=false;listeners.get('visibilitychange')();assert.equal(requests.length,2);
 requests[1].resolve(response(200,{new:true}));await tick();
 assert.deepEqual(events.at(-1),['snapshot',{new:true},{mode:'shadow'}]);
 host.refresh();assert.equal(requests.length,3);
 requests[2].resolve(response(403,{}));await tick();
 assert.match(events.at(-1)[1],/denied/);assert.equal(listeners.size,0);
 await host.refresh();assert.equal(requests.length,3);
 host.stop();
})().catch(e=>{console.error(e);process.exit(1)});
"""
        r=subprocess.run([NODE,"-e",script,str(ROOT/"static/regime-shadow-host.js")],capture_output=True,text=True,timeout=10)
        self.assertEqual(r.returncode,0,r.stderr)


if __name__=="__main__":
    unittest.main()
