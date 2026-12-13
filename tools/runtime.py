"""按任务、对象、例外与关系找候选。每次任务绑定发布版本。"""
import re
import json
from pathlib import Path
from datetime import date

from .library import Library, ROUTES, load, digest, name, now, fs_path, require, span, write, decode
from .metrics import analyse, joint


def norm(s):
    return re.sub(r"\s+", "", s).casefold()


def route(entries, question, when=None):
    if when:
        require(date.fromisoformat(when).isoformat() == when, "日期格式为 YYYY-MM-DD")
    text = norm(question)
    result = {}
    order = []

    def add(k, why):
        v = entries[k]
        if k in result:
            for route_name, values in why.items():
                result[k]["hits"].setdefault(route_name, []).extend(values)
            return
        status = "in"
        if v["start"] or v["end"]:
            if not when:
                status = "need_date"
            elif (v["start"] and when < v["start"]) or (v["end"] and when >= v["end"]):
                status = "outside"
        result[k] = dict(id=k, kind=v["kind"], title=v["title"], scope=v["scope"],
                         hits=why, date_scope=status, exclude=v["exclude"],
                         caution=[s for s in v["exclude"] if norm(s) in text],
                         requires=v["requires"], evidence=v["evidence"])
        for other in v["requires"]:
            add(other, {"required_by": [k]})
        order.append(k)

    for k, item in entries.items():
        if item["kind"] == "source":
            continue
        hits = {f: [s for s in item[f] if norm(s) in text] for f in ROUTES}
        if any(hits.values()) or norm(k) == text:
            add(k, {f: a for f, a in hits.items() if a} or {"id": [k]})
    subjects = {norm(obj) for k in order if entries[k]["kind"] == "decision" for obj in entries[k]["objects"]}
    for k, item in entries.items():
        if k not in result and item["kind"] == "exception":
            match = [v for v in item["objects"] if norm(v) in subjects]
            if match:
                add(k, {"related_objects": match})
    return [result[k] for k in order]


def covers(refs, target, entries):
    key, start, end = span(target, entries)
    for sid, a, b in sorted(span(r, entries) for r in refs):
        if key == sid and a <= start:
            start = max(start, b + 1)
    return start > end


def calculate(method, data):
    return {"rates": analyse, "joint": joint}[method](data)


class Session:
    def __init__(self, lib, run=None):
        self.lib = lib
        self.catalog = lib.current()
        self.entries = self.catalog["entries"]
        self.release = self.catalog["release"]
        self.log = None
        self.events = []
        self.local = {}
        if run:
            self.log = lib.root / "workspace/runs" / name(run) / "events.jsonl"
            self.inputs = Library(self.log.parent / "inputs")
            if self.log.exists():
                self.events = [decode(line) for line in self.log.read_bytes().splitlines()]
                require(all(e["release"] == self.release for e in self.events), "版本已变化，请更换任务号重新核对")

                for e in self.events:
                    if e["event"] == "attach":
                        key = name(e["id"])
                        item = load(self.inputs.drafts / (key + ".json"))
                        require(item == e["snapshot"], f"{key} 任务材料已改变，请建新任务")
                        self.local[key] = self.entries[key] = item

    def attach(self, key, path, origin):
        require(self.log and origin.strip(), "任务材料需 --run 和出具方")
        require(name(key).lower() not in {k.lower() for k in self.entries}, "条目已存在，请另用任务材料编号")
        result = self.inputs.ingest(path, key, origin, "本次任务提供，尚未独立核实")
        item = load(Path(result["draft"]))
        self.emit("attach", id=key, snapshot=item)
        self.local[key] = self.entries[key] = item
        return dict(id=key, scope=item["scope"], rows=item["n"], warnings=item["warnings"])

    def data(self, key):
        if key in self.local:
            return self.inputs.read_bytes(self.local[key], draft=True)
        return self.lib.read_bytes(self.entries[key])

    def emit(self, action, **data):
        if self.log:
            require(self.release == self.lib.current()["release"], "发布版本已切换，请重查")
            self.log.parent.mkdir(parents=True, exist_ok=True)
            e = dict(at=now(), release=self.release, event=action, **data)
            with self.log.open("a", encoding="utf-8") as f:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
            self.events.append(e)

    def query(self, question, when=None):
        rows = route(self.entries, question, when)
        sources = [dict(id=k, title=v["title"], scope=v["scope"], local=k in self.local)
                   for k, v in self.entries.items() if v["kind"] == "source" and
                   (re.search(rf"(?<![A-Za-z0-9_-]){re.escape(k)}(?![A-Za-z0-9_-])", question, re.I)
                    or norm(v["title"]) in norm(question))]
        self.emit("query", question=question, date=when, candidates=[r["id"] for r in rows],
                  sources=[s["id"] for s in sources])
        return dict(release=self.release, candidates=rows, sources=sources,
                    fallback="search" if not rows and not sources else None)

    def read(self, key, lo=1, hi=None):
        item = self.entries[key]
        data = self.data(key)
        lines = data.decode().splitlines()
        if hi is None:
            hi = min(len(lines), lo + 79)
        require(1 <= lo <= hi <= len(lines), f"范围越界，全文共 {len(lines)} 行")
        receipt = dict(id=key, start=lo, end=hi, total=len(lines), hash=digest(data))
        self.emit("read", **receipt)
        if item["kind"] == "source":
            doc = self.inputs if key in self.local else self.lib
            receipt.update(original=str(doc.path(item, True, key in self.local)), sha256=item["hash"],
                           local=key in self.local, scope=item["scope"], owner=item["owner"],
                           warnings=item["warnings"], inspection=item["inspection"])
        return dict(**receipt, lines=[f"{n}  {lines[n-1]}" for n in range(lo, hi+1)])

    def search(self, term, limit=25):
        require(norm(term) and limit > 0, "需非空查找词和正上限")
        hits = []
        for k, item in self.entries.items():
            if item["kind"] == "source":
                for i, line in enumerate(self.data(k).decode().splitlines(), 1):
                    if norm(term) in norm(line):
                        hits.append({"id": k, "line": i, "text": line})
        self.emit("search", term=term, count=len(hits))
        return dict(matches=hits[:limit], total=len(hits), truncated=len(hits) > limit)

    def covered(self, ref):
        sid, a, b = span(ref, self.entries)
        self.data(sid)
        for lo, hi in sorted((e["start"], e["end"]) for e in self.events
                             if e["event"] == "read" and e["id"] == sid):
            if lo <= a:
                a = max(a, hi + 1)
        require(a > b, f"未完整返回 {ref}")

    def calc(self, method, path):
        raw = path.read_bytes()
        data = decode(raw)
        out = calculate(method, data)
        if self.log:
            refs = out.get("sources", data.get("evidence", []))
            require(isinstance(refs, list) and refs, "留痕计算需要原件位置，联合核验请提供 evidence")
            for ref in refs:
                self.covered(ref)
            copy = fs_path(self.log.parent / (digest(raw) + ".json"))
            write(copy, raw, immutable=True)
            self.emit("calc", method=method, input_hash=digest(raw), refs=refs,
                      file=str(path.resolve()), output=out)
        return out

    def record(self, state, claim, pages, adopt, reason, skip, computed=False):
        require(self.log and claim.strip(), "需指定 --run 并提供结论")
        require(state in ("supported", "hold", "conflict"), "未知状态")
        queries = [e for e in self.events if e["event"] == "query"]
        require(queries, "先 query 再登记结论")
        require(not set(skip) & set(pages), "采纳与排除不能重叠")
        for ref in adopt:
            self.covered(ref)
        for k in pages:
            require(self.entries[k]["kind"] != "source", "请用 --adopt 登记原件")
            require(any(e["event"] == "read" and e["id"] == k for e in self.events), f"请完整读取 {k}")
        if state == "supported":
            require(adopt, "确证结论必须采纳已返回的原件位置")
            exceptions = {k for q in queries for k in q["candidates"] if self.entries[k]["kind"] == "exception"}
            require(exceptions - set(pages) == set(skip), "须逐项处理命中的例外，排除须指定 --skip 并说明理由")
            for k in skip:
                require(any(e["event"] == "read" and e["id"] == k and e["start"] == 1
                            and e["end"] == e["total"] for e in self.events), f"须先核对例外 {k}")
                for ref in self.entries[k]["evidence"]:
                    self.covered(ref)
            for k in pages:
                item = self.entries[k]
                require(item["kind"] != "source", "请用 --adopt 登记原件")
                self.lib.read_bytes(item)
                require(any(e["event"] == "read" and e["id"] == k and e["start"] == 1
                            and e["end"] == e["total"] for e in self.events), f"须一次完整读取 {k}")
                require(set(item["requires"]) <= set(pages), f"缺前置判断 {k}")
                when = queries[-1]["date"]
                if item["start"] or item["end"]:
                    require(when and (not item["start"] or when >= item["start"])
                            and (not item["end"] or when < item["end"]), f"{k} 未核实适用日期")
                for ref in item["evidence"]:
                    require(covers(adopt, ref, self.entries), f"结论未采纳必要原件范围 {ref}")
        if state != "supported" or skip:
            require(reason.strip(), "需具体写出缺口、冲突或排除理由")
        if computed:
            calcs = [e for e in self.events if e["event"] == "calc"]
            require(calcs, "请先在同一任务运行 calc")
            c = calcs[-1]
            require(digest(Path(c["file"]).read_bytes()) == c["input_hash"], "计算输入已变，须重算")
            snapshot = fs_path(self.log.parent / (c["input_hash"] + ".json"))
            require(digest(snapshot.read_bytes()) == c["input_hash"], "留存的计算输入已变")
            require(all(covers(adopt, ref, self.entries) for ref in c["refs"]), "未采纳本次计算使用的位置")
        local_refs = [r for r in adopt if r.split(":")[0] in self.local]
        result = dict(state=state, claim=claim, pages=pages, adopted=adopt, task_inputs=local_refs,
                      skipped=skip, reason=reason, computed=computed)
        self.emit("record", **result)
        return result
