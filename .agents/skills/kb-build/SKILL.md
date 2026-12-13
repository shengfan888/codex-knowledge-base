---
name: kb-build
description: 用于接收、整理、入库或更新业务材料，把原文、表格、纪要和历史案例编成有依据的判断页、独立例外和可迁移方法。只查现有知识时用 kb-use。
---

# 收存资料并形成草稿

1. 明确要改变的决定、使用者、时间、权限和错误代价。先 `python kb.py init` 和 `python kb.py list` 查重。不同可见范围分项目保管。原件若不允许本地复制，停在来源登记和向有权者申请核验。
2. 对获准的文件执行 `python kb.py ingest S01 "路径" --owner "出具方" --scope "对象与适用范围"`。修订同一来源加 `--replace`，并存的历史条款用不同 ID。核对返回的提取文本与原件。引用位置按提取文本从 1 连续计行，写成 `S01:3-6`。表格保留表头、单位、小计和表注，核清跨页、附件、扫描图及公式。未核实处列入本地问题单，保留空 inspection。
3. 从原件独立盘点能使结论改变的条件。查别名、默认项、例外、隐性另行安排、生效区间、冲突和更正。再从真实请求反查缺口。将核对范围、原件位置、已知时间和遗留风险填写到 `maintenance/drafts/S01.json` 的 inspection，保留系统生成的哈希与警告。
4. 用 `python kb.py new J01 "能否承诺开通日期" --kind decision` 生成草稿。按用途选 concept、fact、principle、decision、exception、synthesis、case 或 method。一个判断一页，每个会改判的限制另建 exception，直接指向原件，独立设置对象与口语线索。
5. 编辑 JSON。scope 写对象和边界，tasks 写任务说法，objects 写实体与别名，signals 写隐性触发，relations 写逻辑关系，exclude 写误用条件。requires 只列先行知识页 ID，evidence 只列必要原件区间。start 含当天，end 不含当天，日期用 YYYY-MM-DD。body 写适用、反例、未知、冲突、重判及可交付范围。方法页补充输入映射、计算与验证方式，个案事实留在案例页。
6. 用 `python kb.py check` 核验。将新材料与既有对象、事项和例外对照，列出未链接的受影响页，用 `revise ID` 重审。把原件、草稿差异、未决事项和批次号交给审校人。到此停止，不代签。
