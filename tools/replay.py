"""在现有演练库运行可重复的端到端回放，保留每个任务的工具记录。"""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from .library import load, require
from .runtime import Session, calculate


def replay(lib, examples):
    batch = "R" + uuid4().hex[:10]
    checks = {}

    def trial(suffix, prompt, ids, day=None):
        task = Session(lib, batch + suffix)
        found = [r["id"] for r in task.query(prompt, day)["candidates"]]
        require(set(ids) <= set(found), f"{prompt} 缺少 {set(ids) - set(found)}")
        return task

    sign = datetime.fromisoformat("2026-10-31T16:30:00+00:00")
    day = sign.astimezone(timezone(timedelta(hours=8))).date().isoformat()
    task = trial("Case", "C1 用公司账号进去，两天能开好吗", ["J01", "K01", "X01"], day)
    for key in ["J01", "K01", "X01", "P1", "P2", "C1"]:
        task.read(key)
    task.record("hold", "C1 需要另行排期，暂不承诺两天", ["J01", "K01", "X01"],
                ["P1:2-4", "P2:2-6", "C1:2-5"], "技术组书面排期与最新状态待核", [])
    checks["C1"] = dict(batch_date=day, status="hold")

    task = trial("Old", "标准版 SSO 是否按通用时限开通", ["J01", "X01"], "2026-10-31")
    for key in ["J01", "X01", "P1", "P2"]:
        task.read(key)
    task.record("supported", "旧批次单点登录按交付组确认齐备后 72 个连续小时计算", ["J01"],
                ["P1:2-4", "P2:2-6"], "旧批次不适用新批次的单独排期条款", ["X01"])
    checks["old"] = "72h"

    for key, expected in [("A01", -14.164543), ("A02", -37.672551)]:
        task = trial(key, "总体比例的差能否全部归于分组构成", ["M01"])
        for page in dict.fromkeys(["M01", "A01", key]):
            task.read(page)
        result = task.calc("rates", examples / "data" / (key + ".json"))
        require(result["delta_pp"] == expected, "总差复核失败")
        adopted = ["A01:3-28"] + (["A02:3-20"] if key == "A02" else [])
        task.record("supported", f"{key} 组内差 {result['within_pp']}，构成差 {result['composition_pp']}，单位为百分点",
                    ["M01"], adopted, "", [], True)
        checks[key] = {k: result[k] for k in ("delta_pp", "within_pp", "composition_pp")}

    task = trial("Joint", "同一款产品能否同时满足到货条件", ["M02"])
    for page in ["M02", "B1"]:
        task.read(page)
    status = task.calc("joint", examples / "policy/B1.json")["overall"]
    require(status == "unknown", "不可拼接明日与今天的状态")
    task.record("hold", "目标日能否同时满足尚不确定", ["M02"], ["B1:2-4"], "待核乙的送达日期", [], True)
    checks["joint"] = status

    data = load(examples / "data/A02.json")
    for key in ("P95", "口径改变"):
        bad = dict(data)
        if key == "P95":
            bad["kind"] = "percentile"
        else:
            bad["checks"] = dict(data["checks"], same_definition=False)
        try:
            calculate("rates", bad)
        except ValueError as e:
            checks[key] = str(e)
        else:
            raise ValueError(f"{key} 本应停用比率分解")
    return dict(batch=batch, results=checks, logs=str(lib.root / "workspace/runs"))
