"""两组二元比率的构成分解与同日硬条件核验。仅依赖 Python 标准库。"""

from datetime import date
from fractions import Fraction


def _need(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def _label(value) -> bool:
    return isinstance(value, str) and bool(value) and value == value.strip()


def _pair(value, where: str) -> tuple[int, int]:
    _need(isinstance(value, list) and len(value) == 2 and all(type(n) is int for n in value),
          f"{where} 应提供整数计数 [成功数, 总数]")
    success, total = value
    _need(0 <= success <= total and total > 0, f"{where} 成功数越界或分母非正")
    return success, total


def _components(window: dict) -> tuple[Fraction, dict, dict]:
    _need(isinstance(window, dict) and _label(window.get("period")) and _label(window.get("source")),
          "请提供比较对象名称 period 和来源 source")
    name = window["period"]
    counts = window.get("counts")
    _need(isinstance(counts, dict) and len(counts) >= 2 and all(_label(k) for k in counts),
          f"{name} 需提供至少两个有名称的分组")
    entries = {k: _pair(v, f"{name} 的 {k} 组") for k, v in counts.items()}
    success, total = _pair(window.get("totals"), f"{name} 的总表")
    _need(sum(a for a, _ in entries.values()) == success and
          sum(b for _, b in entries.values()) == total, f"{name} 分组汇总与总表不符")
    rates = {k: Fraction(a, b) for k, (a, b) in entries.items()}
    weights = {k: Fraction(b, total) for k, (_, b) in entries.items()}
    return Fraction(success, total), rates, weights


def _pct(value: Fraction) -> float:
    return float(round(value * 100, 6))


def analyse(d: dict) -> dict:
    """按输入顺序比较两组或两期。口径、窗口、分组的语义核实由调用者负责。"""
    _need(isinstance(d, dict) and _label(d.get("metric")), "请提供指标名 metric")
    _need(d.get("kind") == "binary_rate", "仅支持二元比率 binary_rate")
    checks = d.get("checks")
    _need(isinstance(checks, dict), "缺少口径核验 checks")
    for key in ("same_definition", "complete_window", "partition"):
        _need(checks.get(key) is True, f"未核实或不满足 {key}")

    periods = d.get("periods")
    _need(isinstance(periods, list) and len(periods) == 2, "需要两组或两期记录")
    base, r0, w0 = _components(periods[0])
    other, r1, w1 = _components(periods[1])
    _need(periods[0]["period"] != periods[1]["period"], "两个比较对象名称重复")
    _need(r0.keys() == r1.keys(), "分组不一致，需先定义共同分组或另列进出项")

    # 先固定第一组权重，再按第二组比率计算权重变化的贡献。校验后才取舍小数。
    fixed = sum(w0[k] * r1[k] for k in r0)
    within = fixed - base
    composition = sum((w1[k] - w0[k]) * r1[k] for k in r0)
    delta = other - base
    _need(within + composition == delta, "分解未通过恒等式检查")
    return {
        "status": "computed",
        "metric": d["metric"],
        "sources": [p["source"] for p in periods],
        "period_order": [p["period"] for p in periods],
        "overall_pct": [_pct(base), _pct(other)],
        "fixed_baseline_mix_pct": _pct(fixed),
        "delta_pp": _pct(delta),
        "within_pp": _pct(within),
        "composition_pp": _pct(composition),
        "group_pct": {k: [_pct(r0[k]), _pct(r1[k])] for k in r0},
        "weights_pct": {k: [_pct(w0[k]), _pct(w1[k])] for k in r0},
        "note": "以第一个比较对象的构成为基准。结果仅描述差异，不能单独判因。",
    }


def _date(value) -> str:
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError("请提供有效的公历日期，格式为 YYYY-MM-DD") from None
    _need(parsed.isoformat() == value, "日期格式应为 YYYY-MM-DD")
    return value


def joint(d: dict) -> dict:
    """判断目标日是否有至少一个候选满足全部硬条件。每个候选每天独立填写一行。"""
    _need(isinstance(d, dict), "请提供核验对象")
    target = _date(d.get("target_date"))
    required = d.get("required")
    _need(isinstance(required, list) and bool(required) and all(_label(k) for k in required),
          "required 应为非空条件名列表")
    _need(len(set(required)) == len(required), "required 存在重复条件")
    rows = d.get("rows")
    _need(isinstance(rows, list), "rows 应为记录列表")
    seen = set()
    results, excluded = [], []
    for row in rows:
        _need(isinstance(row, dict) and _label(row.get("candidate")), "请提供候选名 candidate")
        name, day = row["candidate"], _date(row.get("date"))
        _need((name, day) not in seen, f"{name} 在 {day} 有重复记录，请先核实并整理为一条")
        seen.add((name, day))
        checks = row.get("checks")
        _need(isinstance(checks, dict), f"{name} 在 {day} 缺少条件记录 checks")
        for key, value in checks.items():
            _need(key in required, f"条件 {key} 不在 required 中")
            _need(value is None or type(value) is bool, f"条件 {key} 只能填 true、false 或 null")
        if day != target:
            excluded.append({"candidate": name, "date": day})
            continue
        failed = [k for k in required if checks.get(k) is False]
        unknown = [k for k in required if checks.get(k) is None]
        status = "fail" if failed else "unknown" if unknown else "pass"
        results.append({"candidate": name, "date": day, "status": status,
                        "failed": failed, "unknown": unknown})

    statuses = {row["status"] for row in results}
    overall = "pass" if "pass" in statuses else "fail" if statuses == {"fail"} else "unknown"
    return {"status": "computed", "target_date": target, "overall": overall,
            "results": results, "excluded": excluded}
