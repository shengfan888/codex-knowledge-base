"""固定演练材料经与正式库相同的检查和发布流程，只在独立目录使用。"""
from pathlib import Path

from .library import card, load, require, write


def pages():
    def make(key, kind, title, scope, refs, body, **fields):
        out = card(key, kind, title)
        out.update(scope=scope, evidence=refs, body=body, **fields)
        return out

    products = ["标准版", "开通", "交付", "公司账号", "开好", "上线"]
    yield make("J01", "decision", "能否承诺标准版开通日期", "按北京时间签约批次选择条款",
               ["P1:2-4", "P2:2-6"],
               "先核实合同效力和签约时区。11 月 1 日的边界按 2026 年北京时间计算。"
               "旧批次含单点登录为 72 个连续小时。新批次须先核对配置与注 A。"
               "确认是通用项目后，按交付组有效确认时刻加 48 个连续小时，再比对当前时刻和实际状态。"
               "需要另排时查书面排期。缺关键事实时列出待核问题，暂缓具体承诺。",
               tasks=["多久", "承诺", "什么时候能用", "来得及", "两天", "后天", "能赶上", "48小时"],
               objects=products, signals=["签约", "公司账号", "统一登录", "SSO", "企业目录", "单点"])
    yield make("X01", "exception", "技术组单独排期", "按新批次合同和配置判断",
               ["P2:2-6"], "新批次涉及身份系统对接时，需查技术组书面排期。公司账号仅是线索。"
               "旧批次按对应合同处理。", start="2026-11-01", objects=products,
               signals=["SSO", "单点", "身份", "统一登录", "企业目录", "工号", "公司账户", "后天", "两天", "48小时"])
    yield make("K01", "case", "标准版项目 C1", "仅对 C1 截至记录时点有效",
               ["C1:2-5"], "时区换算后比对批次。按配置核实登录方式，按实际记录查排期，不得推广项目事实。",
               objects=["C1"], requires=["J01"])
    yield make("M01", "method", "比较两组比率中的组内差与构成差", "同口径的二元结果，分组互斥、齐全且可比",
               ["A01:3-4", "A01:6-16", "A01:18-28"],
               "从同届申请按系比较抽取方法。用第一组的分组占比加权第二组的组内率。"
               "固定构成后的比率减第一组总体率是组内差，第二组总体率减固定构成后的比率是构成差。"
               "须对账分子分母，确认分组与观察窗口。换场景只迁移等式和核查顺序，重新取得全部计数。"
               "用 calc rates 复算。基准不同分配会变，不能据此推断因果。",
               tasks=["解释差距", "拆解差异", "拉低", "为什么下降"],
               relations=["率差", "构成", "占比", "分组", "各组", "比例", "总体", "比率", "组内", "分层", "结构变化", "权重"],
               exclude=["P95", "分位数", "中位数", "口径变更", "重复计数", "因果"])
    yield make("M02", "method", "核验同一候选的全部硬条件", "候选与日期固定，所有硬条件必须同时为真",
               ["B1:2-4"], "按候选和日期分行。存在一个全真候选才通过。有明确不满足项的候选淘汰，"
               "其余缺项保留未知。全部淘汰方可判定无解。先用 calc joint 筛选，通过后再比较偏好。",
               relations=["同时", "缺一不可", "同一天", "同一款", "都满足", "硬条件", "又要", "还要", "当日"],
               exclude=["二选一", "可以分开", "任意一天", "偏好排序"])


def install(lib, samples):
    if lib.current()["release"] != "empty":
        return {"existing": lib.current()["release"], "path": str(lib.root)}
    require(not any(lib.drafts.glob("*.json")), "演练区已有草稿，请先核查")
    for key, title, scope, inspection in [
        ("P1", "模拟交付组", "旧批次", "核过时区、起点和重新确认条款"),
        ("P2", "模拟交付组", "新批次", "核过注 A、时区、配置与重新确认条款"),
        ("C1", "模拟项目组", "项目 C1", "核过签约时间、配置单、交付确认及排期状态"),
        ("B1", "模拟采购组", "采购选型", "核过不同日期和未知条件"),
        ("A01", "R datasets", "1973 年伯克利六系申请", "按六系核过分组计数和总表，来源见 examples/data/origins.json"),
        ("A02", "R datasets", "一等舱及三等舱成年乘客", "按性别核过计数及合计，来源见 examples/data/origins.json"),
    ]:
        src = samples / ("data" if key.startswith("A") else "policy") / (key + ".md")
        p = lib.ingest(src, key, title, scope)["draft"]
        f = Path(p)
        write(f, dict(load(f), inspection=inspection))
    for item in pages():
        lib.save(item)
    lib.review("隔离演练", lib.plan()["ticket"])
    return lib.publish()
