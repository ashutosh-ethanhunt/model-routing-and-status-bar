import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "examples/plan.json"
CLI = ROOT / "orchestrate.py"


class Flow(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name)
        self.cmd = [sys.executable,CLI,"--db",self.path/"run.sqlite","--json"]

    def call(self,*args,fail=False):
        r = subprocess.run(self.cmd+list(args),capture_output=True,text=True,timeout=10)
        if fail:
            self.assertNotEqual(r.returncode,0)
            return
        self.assertEqual(r.returncode,0,r.stderr)
        return json.loads(r.stdout)

    def init(self,host="codex",*models,slots="4",plan=PLAN,**kwargs):
        return self.call("init",host,plan,"--slots",slots,"--models",*models,**kwargs)

    def finish(self,key,model):
        self.call("start",key,model,"ack")
        return self.call("done",key,"checked fixture")

    def test_codex(self):
        self.init("codex","gpt-6.3-astra","gpt-6-luna","gpt-6.2-sol","gpt-6.1-terra")
        v = self.finish("scope","gpt-6.3-astra")
        self.assertEqual(v["next"]["sources"][0],"gpt-6-luna")
        self.assertEqual(v["next"]["build"][0],"gpt-6.2-sol")
        self.call("start","sources","gpt-6-luna","ack")
        v = self.call("start","build","gpt-6.2-sol","ack")
        self.assertIn("sources=gpt-6-luna, build=gpt-6.2-sol",v["bar"])
        self.call("start","guide","gpt-6.2-sol","early",fail=True)

    def test_antigravity(self):
        self.init("antigravity","Helium","Neon")
        self.finish("scope","Neon")
        for k in ["sources","build","guide"]:
            self.finish(k,"Helium")
        self.finish("checks","Neon")
        self.call("start","audit","Neon","ack")
        self.call("block","audit","defect")
        v = self.call("reopen","build","fix")
        self.assertIn("2/6",v["bar"])
        self.call("done","audit","premature",fail=True)
        for k in ["build","guide"]:
            self.finish(k,"Helium")
        self.finish("checks","Neon")
        self.assertIn("6/6",self.finish("audit","Neon")["bar"])

    def test_claude(self):
        v = self.init("claude","fable","sonnet",slots="1")
        self.assertEqual(v["next"]["scope"],["fable","alternative"])
        self.finish("scope","fable")
        self.call("start","build","sonnet","ack")
        self.call("start","sources","sonnet","ack",fail=True)
        self.call("block","build","quota")
        self.call("refresh","--slots","1","--models","opus")
        self.call("retry","build","resolved")
        self.finish("build","opus")

    def test_graph(self):
        f = self.path/"bad.json"
        for key,needs in [("checks",["scope"]),("guide",["guide"]),("audit",["unknown"])]:
            data = json.loads(PLAN.read_text())
            data[key]["needs"] = needs
            f.write_text(json.dumps(data))
            self.init(plan=f,fail=True)

    def test_solo(self):
        self.init(slots="0")
        self.init(fail=True)
        self.call("start","scope","@current","local")
        self.call("done","scope"," ",fail=True)
        self.assertIn("0/6",self.call("status")["bar"])

    def test_native_layout(self):
        cmd = [sys.executable,ROOT/"install.py",self.path]
        subprocess.run(cmd,check=True,capture_output=True)
        for name in (".agents",".claude"):
            folder = self.path/name/"skills/model-orchestrator"
            self.assertIn("name: model-orchestrator",(folder/"SKILL.md").read_text())
            subprocess.run([sys.executable,folder/"scripts/route.py","--help"],check=True,capture_output=True)
        self.assertNotEqual(subprocess.run(cmd,capture_output=True).returncode,0)

    def test_watch(self):
        self.init()
        with subprocess.Popen(self.cmd+["watch"],stdout=subprocess.PIPE,text=True) as p:
            try:
                self.assertIn("0/6",json.loads(p.stdout.readline())["bar"])
                self.finish("scope","@current")
                for _ in range(2):
                    if "1/6" in json.loads(p.stdout.readline())["bar"]:
                        break
                else:
                    self.fail("no update")
            finally:
                p.terminate()

    def test_config(self):
        config = json.loads((ROOT/"src/model-orchestrator/routes.json").read_text())
        config.update(max_workers=1,fallback="stop")
        config["hosts"]["codex"]["plan"] = ["custom-1"]
        file = self.path/"rules.json"
        file.write_text(json.dumps(config))
        v = self.call("init","codex",PLAN,"--config",file,"--slots","5","--models","sol")
        self.assertIn("no eligible model",v["bar"])
        self.call("refresh","--slots","5","--models","custom-1","sol")
        v = self.finish("scope","custom-1")
        self.assertEqual(len(v["next"]),1)

    def test_terra(self):
        data = json.loads(PLAN.read_text())
        data["sources"]["role"]="visual"
        path = self.path/"visual.json"
        path.write_text(json.dumps(data))
        self.init("codex","gpt-6.1-terra","gpt-6.3-astra",plan=path)
        self.assertEqual(self.finish("scope","gpt-6.3-astra")["next"]["sources"][0],"gpt-6.1-terra")

    def test_resume_older_run(self):
        import sqlite3
        self.init()
        db = sqlite3.connect(self.path/"run.sqlite")
        with db:
            old = json.loads(db.execute("SELECT body FROM run").fetchone()[0])
            del old["run"]
            db.execute("UPDATE run SET body=?",(json.dumps(old),))
            db.execute("DROP TABLE snapshots")
        db.close()
        self.assertEqual(self.call("status")["run"],"run")
        self.finish("scope","@current")
