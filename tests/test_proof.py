import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/model-orchestrator/scripts"))
import proof


class CompletionProof(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.state = {"root": str(self.root), "tasks": {}}
        self.tasks = self.state["tasks"]
        self.attempts = 0

    def start(self, name, role, needs=(), writes=()):
        self.attempts += 1
        task = self.tasks[name] = dict(
            role=role,
            needs=list(needs),
            writes=list(writes),
            attempt=f"{self.attempts:032x}",
            state="active",
        )
        task["input_revision"] = proof.revision(self.state, name)

    def evidence(self, name, **fields):
        return dict(
            attempt=self.tasks[name]["attempt"], revision=proof.revision(self.state, name), **fields
        )

    def finish(self, name, evidence=None):
        record = proof.verify(self.state, name, "Recorded the checked result", evidence)
        self.tasks[name].update(proof=record, state="done")
        return record

    def file(self, name, contents):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents)
        return path

    def test_path_validation_and_conflicts(self):
        for invalid in (
            None,
            "src",
            [7],
            [""],
            ["../outside"],
            ["src/../lib"],
            ["src//a"],
            ["./src"],
            ["src/"],
            ["/tmp/a"],
            ["C:/a"],
            ["src\\a"],
            ["src/a:log"],
            [".orchestration/run.sqlite"],
            ["src", "src"],
        ):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "writes"):
                proof.validate_task({"writes": invalid})
        proof.validate_task({})
        proof.validate_task({"writes": ["src/main.py", "review notes.md"]})
        self.assertTrue(proof.conflicts({"writes": ["src"]}, {"writes": ["src/main.py"]}))
        self.assertTrue(
            proof.conflicts({"writes": ["Résumé"]}, {"writes": ["RE\u0301SUME\u0301/a"]})
        )
        self.assertFalse(proof.conflicts({"writes": ["src"]}, {"writes": ["src-old/main.py"]}))
        self.assertFalse(proof.conflicts({"writes": ["src"]}, {}))

    def test_noncoding_work_can_finish_with_a_result_note(self):
        self.start("scope", "plan")
        for note in ("", "   ", "...", "Done."):
            with self.subTest(note=note), self.assertRaisesRegex(ValueError, "completion note"):
                proof.verify(self.state, "scope", note, None)
        record = self.finish("scope")
        self.assertEqual(record["note"], "Recorded the checked result")
        self.assertEqual(record["paths"], {})
        self.assertEqual(proof.stale(self.state), [])

    def test_test_and_review_require_structured_evidence(self):
        self.start("test", "test")
        valid = self.evidence(
            "test", command="python -m unittest", exit_code=0, output="Ran 6 tests. OK."
        )
        for evidence, error in (
            (None, "evidence"),
            ([], "evidence"),
            (dict(valid, exit_code=False), "exit_code"),
            (dict(valid, exit_code=1), "exit_code"),
            (dict(valid, command=" "), "command"),
            (dict(valid, output=""), "output"),
            (dict(valid, attempt="old"), "attempt"),
            (dict(valid, revision="old"), "revision"),
            (dict(valid, output_sha256="typo"), "output_sha256"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                proof.verify(self.state, "test", "Checked the entire test suite", evidence)
        output_hash = hashlib.sha256(b"Ran 6 tests. OK.\n").hexdigest()
        self.assertEqual(
            self.finish("test", dict(valid, output_sha256=output_hash))["evidence"][
                "output_sha256"
            ],
            output_hash,
        )
        self.start("review", "review", ["test"])
        review = self.evidence("review", reviewer="local reviewer", verdict="pass")
        for evidence, error in (
            (dict(review, verdict="fail"), "verdict"),
            (dict(review, reviewer="  "), "reviewer"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                proof.verify(self.state, "review", "Reviewed the suite output", evidence)
        self.finish("review", review)
        self.assertEqual(proof.stale(self.state), [])

    def test_declared_outputs_and_artifacts_detect_changes_transitively(self):
        self.start("article", "author", writes=["article.md"])
        article = self.file("article.md", b"Findings")
        self.file("notes/source.txt", b"Sample")
        record = self.finish("article", self.evidence("article", artifacts=["notes"]))
        self.assertEqual(
            record["paths"]["article.md"]["article.md"], hashlib.sha256(b"Findings").hexdigest()
        )
        self.assertEqual(record["paths"]["notes"]["notes"], "directory")
        self.start("test", "test", ["article"])
        self.finish(
            "test",
            self.evidence(
                "test",
                command="inspect article.md and notes",
                exit_code=0,
                output="All quotes have sources.",
            ),
        )
        self.start("review", "review", ["test"])
        review = self.evidence("review", reviewer="editor", verdict="pass")
        article.write_bytes(b"New findings")
        self.assertEqual(proof.stale(self.state), ["article", "test"])
        with self.assertRaisesRegex(ValueError, "stale dependencies"):
            self.finish("review", review)
        article.write_bytes(b"Findings")
        self.finish("review", review)
        self.file("notes/new.txt", b"new artifact")
        self.assertEqual(proof.stale(self.state), ["article", "test", "review"])

    def test_serialized_tasks_can_update_a_previously_written_subtree(self):
        self.start("build", "implement", writes=["src"])
        self.file("src/main.py", b"initial")
        unaffected = self.file("src/keep.py", b"retained")
        self.finish("build")
        self.start("edit", "implement", ["build"], ["src/main.py", "src/new/extra.py"])
        self.file("src/main.py", b"updated")
        self.file("src/new/extra.py", b"new")
        self.assertEqual(proof.stale(self.state), ["build"])
        self.finish("edit")
        self.assertEqual(proof.stale(self.state), [])
        unaffected.unlink()
        self.assertEqual(proof.stale(self.state), ["build", "edit"])

    def test_gate_cannot_write_a_previously_verified_output(self):
        self.start("build", "implement", writes=["src"])
        self.file("src/main.py", b"initial")
        self.finish("build")
        self.start("test", "test", ["build"], ["src/main.py"])
        with self.assertRaisesRegex(ValueError, "test writes must be separate"):
            self.finish(
                "test", self.evidence("test", command="check", exit_code=0, output="verified")
            )

    def test_test_receipt_cannot_be_rebound_to_changed_inputs(self):
        self.start("build", "implement", writes=["product.txt"])
        self.file("product.txt", b"before")
        self.finish("build")
        self.start("test", "test", ["build"])
        previous = self.tasks["test"]["input_revision"]
        self.start("other", "author", writes=["product.txt"])
        self.file("product.txt", b"after")
        self.finish("other")
        after = self.evidence("test", command="check", exit_code=0, output="Rechecked.")
        self.assertNotEqual(previous, after["revision"])
        with self.assertRaisesRegex(ValueError, "changed since"):
            self.finish("test", after)

    def test_write_after_gate_in_same_chain_keeps_the_earlier_gate_valid(self):
        self.start("draft", "author", writes=["product.txt"])
        self.file("product.txt", b"draft")
        self.finish("draft")
        self.start("test", "test", ["draft"])
        self.finish(
            "test", self.evidence("test", command="check", exit_code=0, output="Draft checked.")
        )
        self.start("revise", "author", ["test"], ["product.txt"])
        self.file("product.txt", b"revised draft")
        self.finish("revise")
        self.assertEqual(proof.stale(self.state), [])

    def test_missing_unsafe_and_ledger_outputs_are_rejected(self):
        self.start("build", "implement", writes=["missing"])
        with self.assertRaisesRegex(ValueError, "cannot inspect output"):
            self.finish("build")
        self.tasks["build"]["writes"] = []
        with self.assertRaisesRegex(ValueError, "artifacts"):
            self.finish("build", self.evidence("build", artifacts=["../outside"]))
        ledger = self.file("tracking/run.db", b"database")
        self.state["ledger"] = str(ledger)
        with self.assertRaisesRegex(ValueError, "ledger"):
            self.finish("build", self.evidence("build", artifacts=["tracking"]))

    def test_symlinked_output_is_rejected_without_reading_target(self):
        self.file("target/a", b"data")
        try:
            (self.root / "link").symlink_to(self.root / "target", target_is_directory=True)
        except OSError as error:
            self.skipTest(f"symlink creation unavailable: {error}")
        self.start("build", "implement", writes=["link/a"])
        with self.assertRaisesRegex(ValueError, "symbolic links"):
            self.finish("build")


if __name__ == "__main__":
    unittest.main()
