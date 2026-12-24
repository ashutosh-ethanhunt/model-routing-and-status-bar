import json
import subprocess
import sys
from test_cli import Tracker, ROOT

BRIDGE = ROOT / "src/model-orchestrator/scripts/bridge.py"


class Events(Tracker):
    def test_restart_and_duplicates(self):
        run = self.init("codex", "astra")
        job = self.start("scope", "astra")
        signal = dict(
            host="codex",
            task="scope",
            run_id=run["run_id"],
            attempt=job["attempt"],
            handle=job["handle"],
            signal="running",
            sequence=1,
            observed_model="astra",
        )

        def feed(*events):
            p = subprocess.run(
                [sys.executable, BRIDGE, "--db", self.path / "run.sqlite"],
                input="".join(json.dumps(e) + "\n" for e in events),
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertNotIn("Traceback", p.stderr)
            return [json.loads(line) for line in p.stdout.splitlines()]

        first, dup = feed(signal, signal)
        self.assertEqual(first["version"], dup["version"])
        self.assertTrue(dup["duplicate"])
        for e in [
            dict(signal, host="claude"),
            dict(signal, sequence=0),
            dict(signal, handle="fake"),
            dict(signal, signal="done"),
            dict(signal, command="invalid"),
        ]:
            self.assertIn("error", feed(e)[0])
        finished = dict(signal, sequence=3, signal="finished")
        self.assertEqual(feed(finished)[0]["done"], 0)
        self.assertTrue(feed(finished)[0]["duplicate"])
        self.assertIn("error", feed(dict(signal, sequence=2))[0])
        self.assertEqual(self.accept("scope", job)["done"], 1)
