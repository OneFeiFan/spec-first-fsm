"""One local handoff, with synthetic replies and no model calls."""
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import discovery_session as session


class DiscoverySession(unittest.TestCase):
    def test_handoff(self):
        self.run_session("15")

    def test_grounded(self):
        self.run_session("17")

    def test_independent(self):
        self.run_session("18")

    def run_session(self, trial):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()) as log:
            folder = Path(tmp) / "一次试用"
            session.start(folder, "我想查作品", trial)
            self.assertEqual(session.read(folder / "version.json")["research"], session.TRIALS[trial][0])
            self.assertEqual(len(list((folder / "tasks").glob("*.txt"))), 4)
            with self.assertRaises(FileExistsError):
                session.start(folder, "第二件事")
            draft = [dict(id="Q", items=[dict(scene="同一幅画", decision="题字算吗",
                    left="收录", right="不收录")], prompt="原问题？", why="影响检索", notes="假设")]
            session.write(folder / session.DRAFT, draft)
            for n, p in enumerate(session.BEFORE):
                session.write(folder / p, [dict(id="Q", anticipated=["题字", "作者", "年代", str(n)])])
            session.match(folder)
            for p in session.MATCHES:
                session.write(folder / p, [dict(id="Q", matches={"B1": [1, "判断题字"]})])
            guard = dict(id="Q", locked={"B1": "影响收录"}, later=[], cosmetic={})
            task = (folder / "tasks/2-protect.txt").read_text(encoding="utf8")
            self.assertEqual("contingent" in task, int(trial) >= 16)
            if int(trial) >= 16:
                guard["contingent"] = {}
            session.write(folder / session.PROTECTION, [guard])
            session.review(folder)
            self.assertEqual(session.read(folder / "panel/Q/votes.json")["cases"][0]["votes"], {"B1": 3})
            task = (folder / "tasks/3-review.txt").read_text(encoding="utf8")
            self.assertIn("frozen/research/spec-first-fsm", task)
            self.assertIn("attempts/A/first.json", task)
            self.assertIn("primary/Q.json", task)
            self.assertNotIn("{study}", task)
            self.assertEqual("--independent" in task, int(trial) >= 18)
            prediction = (folder / "tasks/1-reader-1.txt").read_text(encoding="utf8")
            self.assertEqual("少写界面控件" in prediction, int(trial) >= 18)
            draft[0]["prompt"] = "审议首问？"
            session.write(folder / "attempts/B/first.json", draft)
            log.seek(0)
            log.truncate()
            session.first(folder)
            self.assertEqual(log.getvalue().strip(), "审议首问？")
            (folder / session.BEFORE[0]).write_text("[]", encoding="utf8")
            with self.assertRaisesRegex(ValueError, "封存"):
                session.first(folder)


if __name__ == "__main__":
    unittest.main()
