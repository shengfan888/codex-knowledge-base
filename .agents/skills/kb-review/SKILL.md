---
name: kb-review
description: 用于知识库的审校验收、依赖影响分析、版本发布、规则停用、回退与回归测试。需有真实审定结果才登记发布，普通建库到草稿为止。
---

# 验收、变更与恢复

1. 用 `python kb.py list`、`python kb.py check` 核对当前版本、草稿和 ticket。比对草稿、提取文本与原件，重点查隐性限制、时间边界、例外独立入口和未知分支。任何新增来源都按事项与对象查一遍旧页，缺少依赖边也可能受影响。
2. 先用 `python kb.py impact ID` 查依赖和以往任务。用 `python kb.py revise ID` 重开依赖页，核对正文和来源行号。失效条目用 `python kb.py retire ID "原因"` 提交停用。范围有冲突时先撤下不能确认的判断。新旧批次并存要保留历史依据。
3. 运行 `python -B -m unittest discover -s tests`。在隔离副本验证正例、近邻反例、隐藏线索、缺证、改判和迁移。业务题与答案分开放在 evaluation/tasks 和 evaluation/expected，失败题脱敏归入 evaluation/regression。
4. 向责任人展示本批差异、测试结果、未决项和 check 返回的完整 ticket。只在获得针对该批次的明确审定和发布授权后运行 `python kb.py review 批次号 "审定人"`、`python kb.py publish`。命令登记署名，身份由团队核实。草稿改变重新审定。中断后先查当前版本和草稿，不盲目重试。
5. 发布后在新任务号下回放受影响问题，按旧版本和采纳位置追查成稿与已交付结果，必要时交负责人更正。用 `python kb.py restore 历史版本号` 恢复为草稿，核对其后更正、撤权和停用记录，重新审定再发布。
