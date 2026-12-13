"""在仓库根目录运行 python -B -m unittest discover -s tests -p test_metrics.py。"""

import unittest
from copy import deepcopy

from tools.metrics import analyse, joint


RATES = {
    "metric": "办结率",
    "kind": "binary_rate",
    "checks": {"same_definition": True, "complete_window": True, "partition": True},
    "periods": [
        {"period": "甲站", "source": "甲站台账", "totals": [68, 100],
         "counts": {"普通": [64, 80], "复杂": [4, 20]}},
        {"period": "乙站", "source": "乙站台账", "totals": [42, 100],
         "counts": {"复杂": [24, 80], "普通": [18, 20]}},
    ],
}

DAY = "2028-02-29"
OTHER_DAY = "2028-03-01"


def row(name, checks, day=DAY):
    return {"candidate": name, "date": day, "checks": checks}


def request(*rows):
    return {"target_date": DAY, "required": ["有货", "可送达"], "rows": list(rows)}


class RatesTests(unittest.TestCase):
    def test_higher_in_each_group_lower_overall(self):
        result = analyse(RATES)
        self.assertEqual(result["status"], "computed")
        self.assertEqual(result["period_order"], ["甲站", "乙站"])
        self.assertEqual(result["sources"], ["甲站台账", "乙站台账"])
        self.assertEqual(result["group_pct"], {"普通": [80, 90], "复杂": [20, 30]})
        self.assertEqual(result["weights_pct"], {"普通": [80, 20], "复杂": [20, 80]})
        self.assertEqual(result["overall_pct"], [68, 42])
        self.assertEqual(result["fixed_baseline_mix_pct"], 78)
        self.assertEqual(result["within_pp"], 10)
        self.assertEqual(result["composition_pp"], -36)
        self.assertEqual(result["delta_pp"], -26)

    def test_equal_rates_different_counts(self):
        d = deepcopy(RATES)
        d["periods"][1].update(counts={"普通": [8, 10], "复杂": [2, 10]}, totals=[10, 20])
        r = analyse(d)
        self.assertEqual((r["within_pp"], r["composition_pp"], r["delta_pp"]), (0, -18, -18))

    def test_exact_fractions_and_boundary_rates(self):
        d = deepcopy(RATES)
        for p in d["periods"]:
            p.update(counts={"甲": [0, 1], "乙": [1, 3], "丙": [3, 3]}, totals=[4, 7])
        r = analyse(d)
        self.assertEqual(r["overall_pct"], [57.142857, 57.142857])
        self.assertEqual(r["group_pct"]["乙"], [33.333333, 33.333333])
        self.assertEqual((r["within_pp"], r["composition_pp"], r["delta_pp"]), (0, 0, 0))

    def test_requires_explicit_checks(self):
        for key in RATES["checks"]:
            for value in (None, False, 1, "true"):
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    analyse({**RATES, "checks": {**RATES["checks"], key: value}})
        with self.assertRaises(ValueError):
            analyse({**RATES, "checks": {}})

    def test_invalid_windows(self):
        for patch in ({"period": "甲站"}, {"source": ""}, {"totals": [41, 100]},
                      {"totals": [42, 101]}, {"counts": {"全部": [42, 100]}},
                      {"counts": {"普通": [18, 20], "其他": [24, 80]}}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                d = deepcopy(RATES)
                d["periods"][1].update(patch)
                analyse(d)

    def test_invalid_pairs(self):
        for value in ([0, 0], [81, 80], [-1, 80], [24.0, 80], [True, 80], [24], None):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "复杂"):
                d = deepcopy(RATES)
                d["periods"][1]["counts"]["复杂"] = value
                analyse(d)

    def test_invalid_request(self):
        for d in (None, {}, {**RATES, "kind": "mean"}, {**RATES, "periods": []}):
            with self.subTest(d=d), self.assertRaises(ValueError):
                analyse(d)


class JointTests(unittest.TestCase):
    def test_one_complete_candidate_suffices(self):
        r = joint(request(row("甲", {}), row("乙", {"有货": False}),
                          row("丙", {"有货": True, "可送达": True})))
        self.assertEqual((r["status"], r["target_date"], r["overall"]), ("computed", DAY, "pass"))
        self.assertEqual([item["status"] for item in r["results"]], ["unknown", "fail", "pass"])
        self.assertEqual(r["results"][0]["unknown"], ["有货", "可送达"])

    def test_no_combination_across_candidates_or_dates(self):
        r = joint(request(row("甲", {"有货": True}), row("乙", {"有货": None, "可送达": True}),
                          row("甲", {"可送达": True}, OTHER_DAY),
                          row("丙", {"有货": True, "可送达": True}, OTHER_DAY)))
        self.assertEqual(r["overall"], "unknown")
        self.assertEqual([item["unknown"] for item in r["results"]], [["可送达"], ["有货"]])
        self.assertEqual(r["excluded"], [{"candidate": "甲", "date": OTHER_DAY},
                                         {"candidate": "丙", "date": OTHER_DAY}])

    def test_failed_condition_dominates_unknown_within_row(self):
        failed = row("甲", {"有货": False, "可送达": None})
        r = joint(request(failed))
        self.assertEqual(r["overall"], "fail")
        self.assertEqual(r["results"], [{"candidate": "甲", "date": DAY, "status": "fail",
                                        "failed": ["有货"], "unknown": ["可送达"]}])
        self.assertEqual(joint(request(failed, row("乙", {})))["overall"], "unknown")

    def test_no_target_date_records(self):
        for d in (request(), request(row("甲", {"有货": False}, OTHER_DAY))):
            r = joint(d)
            self.assertEqual(r["results"], [])
            self.assertEqual(r["overall"], "unknown")

    def test_invalid_request(self):
        for d in (None, {}, {**request(), "target_date": None},
                  {**request(), "target_date": "2027-02-29"},
                  {**request(), "required": []}, {**request(), "required": ["有货", "有货"]},
                  {**request(), "rows": {}}, request(row("", {})), request(row("甲", None)),
                  request(row("甲", {}, "20280229")), request(row("甲", {"有货": 1})),
                  request(row("甲", {"有货": "false"})), request(row("甲", {"有获": True})),
                  request(row("甲", {"有货": True}), row("甲", {"可送达": True}))):
            with self.subTest(d=d), self.assertRaises(ValueError):
                joint(d)
