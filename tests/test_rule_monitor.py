"""Project policies on the read-only HEAD strip shared by Review and Lab."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import test_regression_monitor as monitor


FIXTURES = r"""
const rulesUrl="/api/workspace/project-map/rules";
const ban={kind:"deny",from:"billing",to:"checkout"};
const project=(rules=[ban])=>({ok:true,workspace_path:path,project_id:"a".repeat(64),
  revision:"b".repeat(64),rules});
const prices="billing/prices.py", checkout="checkout/order.py";
const files=[prices,checkout].map(path=>({path,module_id:path.split("/")[0]}));
const edge=(from,to)=>({from,to,kind:"import"});
const forward=edge(prices,checkout), reverse=edge(checkout,prices);
const graph=(before=[],after=[forward])=>report({architecture:{status:"ok",
  before:{files,edges:before},after:{files,edges:after}}});
let prefs=()=>reply(project()), git=()=>reply(graph());
respond=url=>url===rulesUrl ? prefs() : git();
const shown=(slot,value)=>!slot.hidden && slot.innerHTML.includes(value);
const reads=()=>calls.filter(c=>c.url===rulesUrl).length;
async function settle(){for(let n=0;n<16;n++) await Promise.resolve();}
"""


@unittest.skipUnless(monitor.ENGINE, "Requires JavaScriptCore or Node")
class RuleMonitorTests(unittest.TestCase):
    def run_case(self, case):
        modules = ["map-health", "map-health-trend", "map-regressions", "map-rules",
                   "map-regression-view", "map-regression-monitor"]
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "rule-monitor.js"
            script.write_text("\n".join([
                monitor.SETUP, *((monitor.UI / (name + ".js")).read_text(encoding="utf-8") for name in modules),
                monitor.INIT, FIXTURES, "(async()=>{", case, 'log("ok");})().catch(e=>log(e+" "+e.stack));',
            ]), encoding="utf-8")
            run = subprocess.run([monitor.ENGINE, str(script)], capture_output=True, encoding="utf-8", timeout=10)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertEqual(run.stdout.strip(), "ok", run.stdout + run.stderr)

    def test_directed_rule_alone_and_with_cycles_read_only_bound_jump(self):
        self.run_case(r"""
await monitor.activate("review");
check(shown(review,"1 new violation") && shown(review,"View violations") &&
  !shown(review,"No regressions detected") && !shown(review,"Regression alerts"),"standalone rule alert");
english=false;
fire("vibedoc:lang-changed");
check(shown(review,"新增违规 1") && reads()===1,"translate without another request");
review.click();
const target=jumps[0];
check(target.binding==="one" && target.path===path && target.scope==="workspace" &&
  target.ruleRevision===project().revision,"bind the jump to the Git snapshot and policy revision");
git=()=>reply(graph([reverse],[reverse,forward]));
await monitor.activate("lab");
check(review.hidden && shown(lab,"架构回归预警 · 2") && shown(lab,"新增违规 1"),"both categories");
check(calls.length===4 && calls.every(({url,options})=>!options.method && !options.body &&
  options.cache==="no-store" && (url===rulesUrl || url.includes("/git?scope="))),"only Git and rules GETs");
""")

    def test_resolved_existing_and_empty_rules_do_not_trigger_new_alerts(self):
        self.run_case(r"""
for(const after of [[],[forward]]){
  git=()=>reply(graph([forward],after));
  await monitor.activate("lab");
  check(shown(lab,"No regressions detected") && !shown(lab,"violation"),"no new violation");
}
git=()=>reply(graph());
prefs=()=>reply(project([]));
await monitor.refresh();
check(shown(lab,"No regressions detected") && shown(lab,"View rules"),"original no-rule strip");
""")

    def test_failed_rule_check_never_gives_all_clear_or_hides_graph_alerts(self):
        self.run_case(r"""
for(const invalid of [{ok:false},reply({...project(),workspace_path:"/other"})]){
  prefs=()=>invalid;
  await monitor.activate("review");
  check(shown(review,"Rule check unavailable") && !shown(review,"No regressions detected"),"no false all-clear");
}
git=()=>reply(graph([reverse],[reverse,forward]));
await monitor.refresh();
check(shown(review,"Regression alerts · 2") && shown(review,"Rule check unavailable"),"retain graph alerts");
const n=reads();
git=()=>reply(report({architecture:{status:"partial"}}));
await monitor.refresh();
check(shown(review,"Retry") && reads()===n,"skip partial snapshots");
remote="active";
await monitor.refresh();
check(review.hidden && reads()===n,"no remote project preferences");
""")

    def test_invalidated_jump_and_late_policy_reply_cannot_change_another_project(self):
        self.run_case(r"""
await monitor.activate("lab");
const old=lab.click;
fire("vibedoc:rules-changed",{workspace:"/other"});
check(!timers.size,"ignore another workspace");
fire("vibedoc:rules-changed",{workspace:path});
old();
check(timers.size===1 && !jumps.length && shown(lab,"aria-busy"),"invalidate old rule binding now");
let finish;
const oldProject=project();
prefs=()=>new Promise(resolve=>finish=resolve);
const pending=flush();
await settle();
path="/two";
prefs=()=>reply(project([]));
await fire("vibedoc:workspace-changed");
finish(reply(oldProject));
await pending;
check(shown(lab,"No regressions detected") && !shown(lab,"unavailable") && !shown(lab,"violation"),
  "late old rule lookup cannot overwrite a valid new result");
""")
