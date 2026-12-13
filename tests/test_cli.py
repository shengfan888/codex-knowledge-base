"""在全新目录调用真实命令行，避免污染当前工作库。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.library import load, write


class CliTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cwd = Path(temp.name) / "新项目"
        original = Path(__file__).resolve().parents[1]
        for folder in ("tools", "examples"):
            shutil.copytree(original / folder, self.cwd / folder, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copyfile(original / "kb.py", self.cwd / "kb.py")

    def cli(self, *args, fail=False):
        run = subprocess.run([sys.executable, "-B", "kb.py", *args], cwd=self.cwd, capture_output=True)
        self.assertEqual(run.returncode, 2 if fail else 0, (run.stderr, run.stdout))
        return json.loads(run.stdout.decode())

    def test_replay_and_impact_are_isolated(self):
        self.cli("init")
        r = self.cli("replay")
        self.assertEqual(r["results"]["C1"]["status"], "hold")
        self.assertEqual(r["results"]["A02"]["within_pp"], -32.057566)
        self.assertEqual(self.cli("list")["items"], [])
        impact = self.cli("--demo", "impact", "P2")
        self.assertEqual(impact["dependents"], ["J01", "K01", "X01"])
        self.assertEqual({x["state"] for x in impact["records"]}, {"supported", "hold"})
        self.assertIn("existing", self.cli("demo"))

    def test_true_empty_library_round_trip(self):
        src = self.cwd / "试用期.md"
        src.write_text("新版\n试用满七日暂停。\n合作机构另行约定。\n", encoding="utf-8")
        draft = Path(self.cli("ingest", "R1", str(src), "--owner", "运营", "--scope", "新版")["draft"])
        self.assertIn("inspection", self.cli("check", fail=True)["error"])
        write(draft, dict(load(draft), inspection="已核第三行另约条款"))
        page = Path(self.cli("new", "T1", "试用是否结束")["draft"])
        write(page, dict(load(page), scope="新版", tasks=["还能用吗"], objects=["试用"],
                         body="先核合作机构的单独约定，再判断七日。", evidence=["R1:1-3"]))
        self.cli("review", self.cli("check")["ticket"], "测试审核员")
        self.cli("publish")
        pref = ("--run", "Trial")
        res = self.cli(*pref, "query", "明天还能用吗")
        self.assertEqual(res["candidates"][0]["id"], "T1")
        self.cli(*pref, "read", "T1")
        self.cli(*pref, "read", "R1", "--end", "2")
        self.cli(*pref, "record", "supported", "通用条款", "--pages", "T1", "--adopt", "R1:1-3", fail=True)
        self.cli(*pref, "read", "R1", "--start", "3")
        self.cli(*pref, "record", "hold", "待核是否另有约定", "--adopt", "R1:1-3", "--reason", "缺客户类型")
        self.assertEqual(self.cli("impact", "R1")["records"][0]["state"], "hold")

    def test_indirect_exception_must_be_read_before_skipping(self):
        self.cli("demo")
        pref = ("--demo", "--run", "Edge")
        rows = self.cli(*pref, "query", "C1", "--date", "2026-10-31")["candidates"]
        ex = next(x for x in rows if x["id"] == "X01")
        self.assertIn("related_objects", ex["hits"])
        self.cli(*pref, "read", "P1")
        result = self.cli(*pref, "record", "supported", "摘录旧条款", "--adopt", "P1:2-4",
                          "--skip", "X01", "--reason", "旧版", fail=True)
        self.assertIn("例外", result["error"])

    def test_task_input_is_local_and_separate_from_method(self):
        self.cli("demo")
        pref = ("--demo", "--run", "Rooms")
        self.assertEqual(self.cli(*pref, "query", "查一下 A02")["sources"][0]["id"], "A02")
        doc = self.cwd / "hotel.txt"
        doc.write_text("乙酒店 2026 年 12 月 18 日可供 40 间房，会场待核。", encoding="utf-8")
        self.cli(*pref, "attach", "U01", str(doc), "--origin", "本次提供")
        self.cli(*pref, "attach", "B1", str(doc), "--origin", "本次提供", fail=True)
        self.assertTrue(self.cli(*pref, "read", "U01")["local"])
        self.cli("--demo", "--run", "Other", "read", "U01", fail=True)
        self.assertEqual(self.cli("--demo", "search", "乙酒店")["total"], 0)
        self.cli(*pref, "query", "同一天同时满足")
        self.cli(*pref, "read", "M02")
        self.cli(*pref, "read", "B1")
        data = self.cwd / "room.json"
        write(data, dict(target_date="2026-12-18", required=["客房", "会场"], evidence=["U01:1-1"],
                         rows=[dict(candidate="乙酒店", date="2026-12-18", checks={"客房": True, "会场": None})]))
        self.assertEqual(self.cli(*pref, "calc", "joint", str(data))["overall"], "unknown")
        args = (*pref, "record", "hold", "待确认", "--computed", "--reason", "缺会场", "--pages", "M02",
                "--adopt", "B1:2-4")
        self.cli(*args, fail=True)
        self.assertEqual(self.cli(*args, "U01:1-1")["task_inputs"], ["U01:1-1"])
        self.assertFalse(self.cli("--demo", "impact", "U01")["records"])

    def test_input_repeated_keys_rejected(self):
        (self.cwd / "bad.json").write_bytes(b'{"metric":"X","metric":"Y"}')
        self.assertIn("重复字段", self.cli("calc", "rates", "bad.json", fail=True)["error"])


if __name__ == "__main__":
    unittest.main()
