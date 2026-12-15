"""Check ordinary actions, source spans and conservative context flags."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "spec-first-fsm/scripts"))
from routine_cues import scan


def cues(text, **metadata):
    return scan({"S1": dict(quote=text, start=0, **metadata)})


class RoutineCues(unittest.TestCase):
    def test_ordinary_actions(self):
        cases = [
            ("想存照片，按相册分组，给家人看，换封面后同步。",
             ["input", "grouping", "display", "sync"]),
            ("读者按书名搜索馆藏，管理员决定借阅顺序，到期前提醒借阅人。",
             ["lookup", "decision", "order", "reminder"]),
            ("剪辑师导入录音并试听，制片人接手，每个节目一份发给电台。",
             ["input", "preview", "effect", "grouping", "delivery"]),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                rows = cues(text)
                self.assertEqual([r["aspect"] for r in rows], expected)
                for row in rows:
                    self.assertTrue(row["check"].startswith("核对"))
                    self.assertIs(type(row["caution"]), bool)
                    self.assertEqual(text[row["start"]:row["end"]], row["quote"])

    def test_distinct_anchors(self):
        first = "📷 保存原片并保存副本，保存缩略图。"
        second = "保存成片。"
        text = f"  {first}\r\n  {second}"
        rows = scan({"S1": dict(quote=first, start=text.index(first)),
                     "S2": dict(quote=second, start=text.index(second))})
        self.assertEqual([r["clause"] for r in rows], ["S1", "S1", "S2"])
        self.assertEqual([r["start"] for r in rows],
                         [text.index(s) for s in ("保存原片", "保存缩略图", "保存成片")])
        self.assertEqual(len({r["id"] for r in rows}), len(rows))
        for row in rows:
            self.assertTrue(row["id"].isidentifier())
            self.assertEqual(text[row["start"]:row["end"]], "保存")

    def test_context_does_not_erase_actions(self):
        for text in ("好像要提醒", "编辑说提醒演员", "听说，提醒演员", "不用提醒",
                     "只提醒本人", "提前半小时提醒", "提醒吗？"):
            with self.subTest(text=text):
                row, = cues(text)
                self.assertEqual(row["aspect"], "reminder")
                self.assertTrue(row["caution"])
        self.assertTrue(cues("提醒演员。", trailing_check=True)[0]["caution"])
        self.assertTrue(cues("提醒演员。", hints=["条件或量词"])[0]["caution"])
        self.assertFalse(cues("提前提醒演员。")[0]["caution"])

    def test_no_actions(self):
        self.assertEqual(cues("手机、群里和入口。打印机库存充足。还不确定效果。"), [])
        self.assertEqual(scan({}), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
