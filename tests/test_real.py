"""离线检查两个公开频数表、行号引用和比率计算结果。"""

import json
import unittest
from pathlib import Path

from tools.metrics import analyse


DATA = Path(__file__).resolve().parents[1] / "examples" / "data"


def load(name):
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))


class RealDataTests(unittest.TestCase):
    def test_cited_tables_match_inputs(self):
        for name, header in (
            ("A01", "| 系别 | 录取人数 | 未录取人数 | 申请人数 |"),
            ("A02", "| 性别 | 生还人数 | 遇难人数 | 乘客人数 |"),
        ):
            lines = (DATA / f"{name}.md").read_text(encoding="utf-8").splitlines()
            for period in load(name)["periods"]:
                with self.subTest(source=period["source"]):
                    doc, span = period["source"].split(":")
                    self.assertEqual(doc, name)
                    start, end = map(int, span.split("-"))
                    self.assertTrue(1 <= start <= end <= len(lines))
                    section = lines[start - 1:end]
                    self.assertEqual(section[0], "## " + period["period"])
                    self.assertEqual(section[2], header)
                    rows = section[4:]
                    expected = {**period["counts"], "合计": period["totals"]}
                    self.assertEqual(len(rows), len(expected))
                    for line, (label, counts) in zip(rows, expected.items()):
                        group, yes, no, total = (s.strip() for s in line.strip("|").split("|"))
                        self.assertEqual(group, label)
                        self.assertEqual([int(yes), int(total)], counts)
                        self.assertEqual(int(yes) + int(no), int(total))

    # 预期值由原始 CSV 的 Freq 列独立汇总、计算，各项分别保留六位小数。
    def test_berkeley(self):
        r = analyse(load("A01"))
        self.assertEqual(r["period_order"], ["男性", "女性"])
        self.assertEqual(r["overall_pct"], [44.518766, 30.354223])
        self.assertEqual(r["fixed_baseline_mix_pct"], 51.615684)
        self.assertEqual(r["within_pp"], 7.096918)
        self.assertEqual(r["composition_pp"], -21.261460)
        self.assertEqual(r["delta_pp"], -14.164543)
        self.assertEqual(r["group_pct"], {
            "A": [62.060606, 82.407407], "B": [63.035714, 68],
            "C": [36.923077, 34.064081], "D": [33.093525, 34.933333],
            "E": [27.748691, 23.918575], "F": [5.898123, 7.038123],
        })

    def test_titanic_adult_passengers(self):
        r = analyse(load("A02"))
        self.assertEqual(r["period_order"], ["一等舱", "三等舱"])
        self.assertEqual(r["overall_pct"], [61.755486, 24.082935])
        self.assertEqual(r["fixed_baseline_mix_pct"], 29.697920)
        self.assertEqual(r["within_pp"], -32.057566)
        self.assertEqual(r["composition_pp"], -5.614985)
        self.assertEqual(r["delta_pp"], -37.672551)
        self.assertEqual(r["group_pct"], {
            "男性": [32.571429, 16.233766], "女性": [97.222222, 46.060606],
        })
