"""Cross-language real snapshot schema checks using Node (not a browser)."""
import json
from pathlib import Path
import shutil
import subprocess
import unittest

from test_regime_shadow_chart_browser import fixture

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "Node required for JavaScript contract tests")
class ChartContractTest(unittest.TestCase):
    def test_backend_to_chart_schema_and_rejection(self):
        script = r"""
const assert=require('node:assert/strict');
const fs=require('node:fs');
let element;
global.HTMLElement=class {};
global.customElements={get:()=>undefined,define:(name,cls)=>{assert.equal(name,"bxk-regime-shadow-chart");element=cls;}};
require(process.argv[1]);
const d=JSON.parse(fs.readFileSync(0,"utf8")), validate=element.validateSnapshot;
assert.equal(validate(d).score,d.score);
assert.equal(element.volText(8.97),"RISING +8.97%");
assert.equal(element.volText(-4),"FALLING -4.00%");
assert.equal(element.volText(0),"STABLE 0.00%");
assert.equal(element.volText(null),"—");
const focus=element.priceBounds(d.rows,[["remaining_upper"]],true);
const all=element.priceBounds(d.rows,[["remaining_upper"]],false);
assert.ok(all.high>focus.high);
assert.equal(focus.high,Math.max(...d.rows.map(r=>r.ohlc.high)));
function invalid(f){const copy=structuredClone(d);f(copy);assert.throws(()=>validate(copy));}
invalid(x=>x.entry_permission="APPROVED");
invalid(x=>x.observation_only=false);
invalid(x=>x.score=101);
invalid(x=>x.rows[0].ohlc.high=-1);
invalid(x=>x.rows[0].session_date="2026-12-01");
invalid(x=>x.rows[1].bar_start=x.rows[0].bar_start);
invalid(x=>x.rows[0].overlays.mean="INVALID");
invalid(x=>x.snapshot_id="wrong");
invalid(x=>x.captured_at="2026-12-15T12:00:00Z");
invalid(x=>x.dte_context="1DTE");
invalid(x=>x.rows=[]);
const empty={schema_version:d.schema_version, model_version:d.model_version, observation_only:true,
entry_permission:"NOT_AUTHORIZED",status:"WAIT / NO DATA",reason:"MARKET_CLOSED",score:null,as_of:d.as_of,snapshot_id:null,rows:[]};
assert.equal(validate(empty).reason,"MARKET_CLOSED");
assert.throws(()=>validate({...empty,score:90}));
console.log("Valid backend and unavailable payload accepted; 12 malformed cases rejected");
"""
        result = subprocess.run([NODE, "-e", script, str(ROOT/"static/regime-shadow-chart.js")],
                                input=json.dumps(fixture(),allow_nan=False), text=True,
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode,0,result.stderr)


if __name__=="__main__":
    unittest.main()
