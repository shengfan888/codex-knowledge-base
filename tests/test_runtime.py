"""用独立临时库演练从发布、查证到登记结论的全过程。"""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.library import Library, card, digest, load, write
from tools.runtime import Session


START, END = "2028-01-01", "2029-01-01"
RULES = """按签约日选择适用条款。
标准版开通时限为 48 小时。
交付组确认资料齐备后起算。
按连续小时计算。
需要对接身份系统时以技术组排期为准。
"""
HOTELS = """2028-01-01 甲店会场可用。
当天甲店客房待确认。
上周甲店订出 2/4，乙店订出 1/4。
本周甲店订出 3/4，乙店订出 1/4。
"""


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.lib = Library(self.root / "库")
        self.lib.init()
        self.ingest("S", RULES)
        self.ingest("H", HOTELS)
        self.page("P", "fact", "签约日期", ["S:1-1"], tasks=["核实签约日"])
        self.page("D", "decision", "开通时限", ["S:2-4"], requires=["P"],
                  signals=["两天内能用吗"], tasks=["起草回信"], start=START, end=END)
        # 例外独立登记。D 与 P 均未链接 E。
        self.page("E", "exception", "技术排期", ["S:5-5"], objects=["标准版"],
                  signals=["公司账号", "SSO"], start=START, end=END)
        self.page("M", "method", "按对象核对", ["H:1-2"], relations=["同一家"],
                  exclude=["允许拆分"])
        self.publish()
        self.s = Session(self.lib, "task")

    def ingest(self, key, text, replace=False):
        path = self.root / f"{key}.txt"
        path.write_text(text, encoding="utf-8")
        result = self.lib.ingest(path, key, "资料组", "测试用记录", replace=replace)
        draft = Path(result["draft"])
        write(draft, {**load(draft), "inspection": "已核对全文和行号"})

    def page(self, key, kind, title, evidence, **fields):
        item = card(key, kind, title)
        item.update(body=title, scope="测试业务", evidence=evidence, **fields)
        self.lib.save(item)

    def publish(self):
        self.lib.review("复核组", self.lib.plan()["ticket"])
        return self.lib.publish()["release"]

    def test_colloquial_independent_exception_and_prerequisite(self):
        rows = self.s.query("帮我起草回信，标准版两天内能用吗？")["candidates"]
        by_id = {r["id"]: r for r in rows}
        self.assertEqual(set(by_id), {"P", "D", "E"})
        self.assertLess(list(by_id).index("P"), list(by_id).index("D"))
        self.assertEqual(by_id["P"]["hits"]["required_by"], ["D"])
        self.assertEqual(by_id["D"]["hits"]["signals"], ["两天内能用吗"])
        self.assertEqual(by_id["D"]["hits"]["tasks"], ["起草回信"])
        self.assertEqual(by_id["E"]["hits"]["objects"], ["标准版"])
        self.assertEqual(by_id["E"]["date_scope"], "need_date")
        for q in ("能用公司账号登录吗？", "支持 s s o 吗？"):
            with self.subTest(question=q):
                self.assertEqual([r["id"] for r in self.s.query(q)["candidates"]], ["E"])

    def test_method_caution_and_search_fallback(self):
        rows = self.s.query("原本要订同一家，现在允许拆分")["candidates"]
        self.assertEqual(rows[0]["hits"]["relations"], ["同一家"])
        self.assertEqual(rows[0]["caution"], ["允许拆分"])
        self.assertEqual(self.s.query("订出多少？")["fallback"], "search")
        hits = self.s.search("订出", limit=1)
        self.assertEqual((hits["total"], hits["truncated"]), (2, True))
        self.assertEqual(hits["matches"][0]["line"], 3)
        with self.assertRaises(ValueError):
            self.s.covered("H:3-3")

    def test_date_interval_and_missing_date(self):
        for i, (when, scope) in enumerate(((None, "need_date"), ("2027-12-31", "outside"),
                                           (START, "in"), ("2028-12-31", "in"), (END, "outside"))):
            with self.subTest(date=when):
                s = Session(self.lib, f"date{i}")
                row, = s.query("公司账号", when)["candidates"]
                self.assertEqual(row["date_scope"], scope)
                s.read("E")
                s.read("S", 5, 5)
                args = ("supported", "应查技术排期", ["E"], ["S:5-5"], "", [])
                if scope == "in":
                    self.assertEqual(s.record(*args)["state"], "supported")
                else:
                    with self.assertRaisesRegex(ValueError, "日期"):
                        s.record(*args)

    def test_record_requires_complete_reads_and_adoption(self):
        s = self.s
        pages, refs = ["P", "D"], ["S:1-4"]
        args = ("supported", "按连续小时计算", pages, refs, "", [])
        with self.assertRaisesRegex(ValueError, "query"):
            s.record(*args)
        s.query("两天内能用吗？", START)
        s.read("P")
        s.read("D", 1, 2)
        s.read("S", 3, 4)
        s.read("S", 1, 1)
        with self.assertRaisesRegex(ValueError, "未完整"):
            s.record(*args)
        s.read("S", 2, 2)
        with self.assertRaisesRegex(ValueError, "完整读取"):
            s.record(*args)
        s.read("D")
        with self.assertRaisesRegex(ValueError, "前置"):
            s.record("supported", "按连续小时计算", ["D"], refs, "", [])
        with self.assertRaisesRegex(ValueError, "必要原件"):
            s.record("supported", "按连续小时计算", pages, ["S:1-3"], "", [])
        resumed = Session(self.lib, "task")
        self.assertEqual(resumed.record(*args)["adopted"], refs)
        self.assertEqual(sum(e["event"] == "record" for e in resumed.events), 1)

    def test_exception_must_be_addressed_even_after_followup(self):
        s = self.s
        s.query("标准版两天内能用吗？", START)
        s.query("两天内能用吗？", START)
        for key in ("P", "D", "E", "S"):
            s.read(key)
        base = ("supported", "通用条款以资料齐备为起点", ["P", "D"], ["S:1-5"])
        with self.assertRaisesRegex(ValueError, "例外"):
            s.record(*base, "", [])
        with self.assertRaisesRegex(ValueError, "理由"):
            s.record(*base, "", ["E"])
        result = s.record(*base, "只摘录通用条款，未判断具体项目", ["E"])
        self.assertEqual(result["skipped"], ["E"])
        with self.assertRaisesRegex(ValueError, "重叠"):
            s.record("supported", "应查技术排期", ["E"], ["S:5-5"], "已核", ["E"])

    def test_hold_and_conflict_require_explanation(self):
        self.s.query("标准版能否开通？")
        for state in ("hold", "conflict"):
            with self.subTest(state=state):
                with self.assertRaisesRegex(ValueError, "理由"):
                    self.s.record(state, "暂缓答复", [], [], " ", [])
                r = self.s.record(state, "暂缓答复", [], [], "签约日待核实", [])
                self.assertEqual(r["state"], state)

    def test_joint_requires_returned_evidence_and_unchanged_input(self):
        s = self.s
        s.query("甲店有会场和客房吗？")
        path = self.root / "条件.json"
        data = dict(required=["会场", "客房"], target_date=START,
                    rows=[dict(candidate="甲店", date=START, checks={"会场": True})])
        write(path, data)
        with self.assertRaisesRegex(ValueError, "evidence"):
            s.calc("joint", path)
        refs = ["H:1-2"]
        write(path, {**data, "evidence": refs})
        s.read("H", 1, 1)
        with self.assertRaisesRegex(ValueError, "未完整"):
            s.calc("joint", path)
        s.read("H", 2, 2)
        args = ("supported", "甲店客房尚未确认", [], refs, "", [], True)
        with self.assertRaisesRegex(ValueError, "calc"):
            s.record(*args)
        self.assertEqual(s.calc("joint", path)["overall"], "unknown")
        raw = path.read_bytes()
        self.assertEqual((s.log.parent / (digest(raw) + ".json")).read_bytes(), raw)
        path.write_bytes(raw + b"\n")
        with self.assertRaisesRegex(ValueError, "输入已变"):
            s.record(*args)
        s.calc("joint", path)
        self.assertTrue(s.record(*args)["computed"])

    def test_rates_must_adopt_both_sources_and_recheck_original(self):
        s = self.s
        s.query("两周预订率差多少？")
        receipt = s.read("H", 3, 4)
        refs = ["H:3-3", "H:4-4"]
        path = self.root / "预订.json"
        write(path, dict(metric="预订率", kind="binary_rate",
                         checks=dict(same_definition=True, complete_window=True, partition=True),
                         periods=[dict(period=label, source=ref, totals=[n + 1, 8],
                                       counts={"甲店": [n, 4], "乙店": [1, 4]})
                                  for label, ref, n in zip(("上周", "本周"), refs, (2, 3))]))
        self.assertEqual(s.calc("rates", path)["delta_pp"], 12.5)
        with self.assertRaisesRegex(ValueError, "未采纳"):
            s.record("supported", "增加 12.5 个百分点", [], refs[:1], "", [], True)
        Path(receipt["original"]).write_text("变更", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "原件校验"):
            s.record("supported", "增加 12.5 个百分点", [], refs, "", [], True)

    def test_new_exception_without_links_invalidates_old_run(self):
        q = "两天内能用吗？"
        self.assertEqual([r["id"] for r in self.s.query(q, START)["candidates"]], ["P", "D"])
        self.page("N", "exception", "排期补充说明", ["S:5-5"], signals=["两天内能用吗"])
        self.assertNotIn("N", Session(self.lib).entries)
        release = self.publish()
        with self.assertRaisesRegex(ValueError, "版本"):
            self.s.query(q, START)
        with self.assertRaisesRegex(ValueError, "版本"):
            Session(self.lib, "task")
        current = Session(self.lib, "next").query(q, START)
        self.assertEqual(current["release"], release)
        self.assertEqual({r["id"] for r in current["candidates"]}, {"P", "D", "N"})

    def test_source_revision_changes_receipts_only_after_publish(self):
        self.s.query("两天内能用吗？", START)
        self.ingest("S", RULES.replace("48", "72"), replace=True)
        with self.assertRaisesRegex(ValueError, "重审"):
            self.lib.plan()
        old = self.s.entries
        for key in ("P", "D", "E"):
            self.lib.save(old[key], replace=True)
        before = self.s.read("S", 2, 2)
        self.assertIn("48", before["lines"][0])
        self.publish()
        with self.assertRaisesRegex(ValueError, "版本"):
            self.s.record("supported", "时限为 48 小时", [], ["S:2-2"], "", [])
        after = Session(self.lib, "fresh").read("S", 2, 2)
        self.assertIn("72", after["lines"][0])
        self.assertNotEqual(before["sha256"], after["sha256"])
        self.assertIn("48", Path(before["original"]).read_text(encoding="utf-8"))
