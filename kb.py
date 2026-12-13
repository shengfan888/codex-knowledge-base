"""Codex 文件知识库命令行。Python 3.10+。"""
import argparse
import json
import sys
from pathlib import Path

from tools.library import Library, KINDS, card, name
from tools.runtime import Session

ROOT = Path(__file__).resolve().parent


def parser():
    p = argparse.ArgumentParser(description="本地知识库 · 原件、判断、方法、任务")
    p.add_argument("--demo", action="store_true", help="使用隔离的演练库")
    p.add_argument("--run", help="本次任务号，绑定一个发布版本")
    subs = p.add_subparsers(dest="cmd", required=True)

    def command(key, label, *fields):
        sub = subs.add_parser(key, help=label)
        for field in fields:
            sub.add_argument(field)
        return sub

    command("init", "建立本地目录")
    command("demo", "构建隔离演练库")
    command("replay", "回放隔离演练，检查激活、证据、迁移和反例")
    command("list", "查看当前在用条目")
    cmd = command("ingest", "收存原件，生成待检查的来源草稿", "id", "path")
    cmd.add_argument("--owner", required=True)
    cmd.add_argument("--scope", required=True)
    cmd.add_argument("--replace", action="store_true")
    cmd = command("new", "创建知识页草稿", "id", "title")
    cmd.add_argument("--kind", choices=list(KINDS)[1:], default="decision")
    command("impact", "追查当前依赖及历史任务对条目的采纳", "id")
    command("revise", "复制已发布条目到草稿区", "id")
    command("retire", "提交停用草稿", "id", "reason")
    command("restore", "将历史快照恢复为待审草稿", "release")
    command("check", "校验草稿、依赖及原件并生成审定批次")
    command("review", "登记人工审定结果", "ticket", "reviewer")
    command("publish", "发布已审定的同一批次")
    cmd = command("attach", "绑定仅供本任务使用的材料，不进入正式库", "id", "path")
    cmd.add_argument("--origin", required=True)
    cmd = command("query", "按四条路径查询候选", "question")
    cmd.add_argument("--date", help="业务选版日期，YYYY-MM-DD")
    cmd = command("read", "按行读取原件或知识页", "id")
    cmd.add_argument("--start", type=int, default=1)
    cmd.add_argument("--end", type=int)
    cmd = command("search", "搜索原件文字，之后用 read 查证", "term")
    cmd.add_argument("--limit", type=int, default=25)
    cmd = command("calc", "比率分解或同日联合核验")
    cmd.add_argument("method", choices=["rates", "joint"])
    cmd.add_argument("path")
    cmd = command("record", "登记实际采纳的证据与结论")
    cmd.add_argument("state", choices=["supported", "hold", "conflict"])
    cmd.add_argument("claim")
    for flag in ("pages", "adopt", "skip"):
        cmd.add_argument("--" + flag, nargs="+", default=[])
    cmd.add_argument("--reason", default="")
    cmd.add_argument("--computed", action="store_true")
    return p


def execute(a):
    op = a.cmd
    lib = Library(ROOT / "workspace/demo" if a.demo or op in ("demo", "replay") else ROOT)
    if op == "init":
        return lib.init()
    if op in ("demo", "replay"):
        from tools.demo import install
        from tools.replay import replay
        with lib.writer():
            setup = install(lib, ROOT / "examples")
            return setup if op == "demo" else replay(lib, ROOT / "examples")
    if op == "list":
        snap = lib.current()
        return dict(release=snap["release"], items=[
            {k: d[k] for k in ("id", "kind", "title", "scope")} for d in snap["entries"].values()])
    if op == "impact":
        return lib.impact(a.id)
    if op == "check":
        p = lib.plan()
        return {k: p[k] for k in ("base", "ticket", "drafts", "release")}
    if op in ("ingest", "new", "revise", "retire", "restore", "review", "publish"):
        with lib.writer():
            if op == "ingest":
                return lib.ingest(a.path, a.id, a.owner, a.scope, a.replace)
            if op == "new":
                return lib.save(card(a.id, a.kind, a.title))
            if op == "revise":
                return lib.save(lib.current()["entries"][name(a.id)], replace=True)
            if op == "retire":
                return lib.save(dict(id=a.id, kind="retire", reason=a.reason), replace=True)
            if op == "restore":
                return lib.restore(a.release)
            if op == "review":
                return lib.review(a.reviewer, a.ticket)
            return lib.publish()
    run = Session(lib, a.run)
    if op == "attach":
        return run.attach(a.id, Path(a.path), a.origin)
    if op == "query":
        return run.query(a.question, a.date)
    if op == "read":
        return run.read(a.id, a.start, a.end)
    if op == "search":
        return run.search(a.term, a.limit)
    if op == "calc":
        return run.calc(a.method, Path(a.path))
    if op == "record":
        return run.record(a.state, a.claim, a.pages, a.adopt, a.reason, a.skip, a.computed)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        print(json.dumps(execute(parser().parse_args()), ensure_ascii=False, indent=2))
    except (ValueError, TypeError, KeyError, OSError, AttributeError, RecursionError) as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        sys.exit(2)
