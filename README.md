# Codex 知识库

把项目根目录作为工作区在 Codex 中打开。原件、判断页和方法按需读取，入库、查证、迁移和审校由四个项目级 Skill 分工。只需 Python 3.10 以上版本，无需向量库、模型密钥或外部检索服务。

[知识库设计总纲](知识库设计总纲.md) · [项目入口](AGENTS.md)

## 第一次使用

在项目根目录运行以下命令。

```powershell
python kb.py init
python kb.py demo
python kb.py replay
```

`init` 建立本地正式库。后两条命令只使用 `workspace/demo/` 下的隔离库。已有演练内容会保留。现在可以在 Codex 新会话中直接提问。

> 用演练库。销售问 C1 照常用公司账号进去，能答应两天内开好吗？给我一段对客回复，另列内部判断理由，不发送。

> 用演练库。A02 里三等舱成年乘客的生还率更低，光靠男女比例不同能解释吗？以一等舱为参照，给出可复算的结果。

> 用演练库。两家门店等待时长的 P95 是 3 和 9 分钟，客流比为 3∶1，能确定合并后的 P95 吗？

演练包含两组[真实历史数据](examples/data/origins.json)和虚构的开通、采购材料。回放检查工具流程。另开会话用自然语言提问，才能观察 Agent 是否主动发现、使用或排除知识。

## 建立自己的库

把允许本地保存的资料放在 `workspace/inbox/`。另开会话，给出资料的出具方、适用范围和希望解决的判断。可以直接用自然语言，也可以点名 Skill。

| 入口 | 可以这样说 |
|---|---|
| [$kb-build](.agents/skills/kb-build/SKILL.md) | 整理收件区的交付制度，提炼销售能否承诺日期的条件，独立登记例外，先交草稿。 |
| [$kb-review](.agents/skills/kb-review/SKILL.md) | 按原件复核本批草稿，列出影响、疑点和审定批次。等我确认后再发布。 |
| [$kb-use](.agents/skills/kb-use/SKILL.md) | 这个客户能按原日期交付吗？分别列出已确认事实和待核问题。 |
| [$kb-transfer](.agents/skills/kb-transfer/SKILL.md) | 换到新业务，核对哪些条件仍成立。重新取数，验证结论在何种情况下会改变。 |

`maintenance/` 保留收件、草稿、审定记录及版本快照。`published/` 是本地已发布库，含目录、原件、知识页、案例和方法页。`workspace/runs/` 区分工具返回、实际采纳与结论。`evaluation/` 分开存放业务试题、预期结果和回归用例。

**正式库的发布只在本机生效。** 上述四个目录默认由 Git 忽略。公开项目只维护通用程序、文档和演练材料。另行备份本地库，按权限分开存放业务材料。Git 忽略规则和审定署名均不提供访问控制。

## 检查和维护

```powershell
python kb.py --help
python kb.py --demo query "C1 的公司账号能用吗"
python kb.py --demo read P2 --start 2 --end 6
python kb.py --demo impact P2
python kb.py check
python -B -m unittest discover -s tests
```

不加 `--demo` 时，日常查证和维护都指向正式库。使用 `--run 任务号` 留痕，换版后用新任务号重查。本次补充材料可用 `python kb.py --run Q1 attach U01 "文件路径" --origin "用户提供"` 只绑定到本任务。每个库同一时间只安排一人写入。发布中断先查 `list`、`check` 和审定状态，确认无写进程后再处理残留锁。

默认支持 TXT、Markdown、CSV、TSV、JSON、JSONL。需要读取 PDF、DOCX、XLSX 时，在当前 Python 环境执行 `python -m pip install -r requirements-optional.txt`。扫描件、图片、版式和公式仍需对照原件核实。

目录按词语、别名和关系定位候选。命令会校验结构、版本、依赖、证据区间和计算输入。适用范围、材料效力和答复是否忠实仍需判断。框架不代发消息、不审批、不调用外部业务系统。
