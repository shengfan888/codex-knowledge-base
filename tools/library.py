"""本地单写者知识库。原件与知识页按内容寻址，目录指针最后切换。"""
import json
import os
import re
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone, date
from hashlib import sha256
from pathlib import Path

from .extract import extract, SUPPORTED_EXTENSIONS

KINDS = dict(source="sources", decision="knowledge/decisions", exception="knowledge/exceptions",
             concept="knowledge/concepts", fact="knowledge/facts", principle="knowledge/principles",
             synthesis="knowledge/synthesis", case="cases", method="skills")
ROUTES = ("tasks", "objects", "signals", "relations")
LAYOUT = ["maintenance/" + p for p in ("intake", "drafts", "review", "releases", "archive")] + [
    "published/catalog", "workspace/runs", "workspace/inbox", "workspace/outputs",
    "evaluation/tasks", "evaluation/expected", "evaluation/regression",
] + ["published/" + p for p in KINDS.values()]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def name(s):
    require(isinstance(s, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", s)
            and not re.fullmatch(r"CON|AUX|PRN|NUL|COM\d|LPT\d", s, re.I),
            f"无效标识 {s}，以字母开头，仅用字母、数字、短横线和下划线")
    return s


def fs_path(path):
    """Windows 下长目录中的内容哈希文件可能超出传统路径上限。"""
    if os.name != "nt":
        return path
    full = os.path.abspath(path)
    if len(full) < 230 or full.startswith("\\\\?\\"):
        return path
    if full.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + full[2:])
    return Path("\\\\?\\" + full)


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(b):
    return sha256(b).hexdigest()


def packed(d):
    return (json.dumps(d, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


def unique(items):
    obj = {}
    for k, v in items:
        require(k not in obj, f"重复字段 {k}")
        obj[k] = v
    return obj


def decode(b):
    return json.loads(b.decode("utf-8-sig"), object_pairs_hook=unique,
                      parse_constant=lambda x: require(False, f"非法数字 {x}"))


def load(p):
    return decode(p.read_bytes())


def write(p, value, *, immutable=False):
    data = value if isinstance(value, bytes) else packed(value)
    p.parent.mkdir(parents=True, exist_ok=True)
    if immutable and p.exists():
        require(p.read_bytes() == data, f"已有内容不同，停止覆盖 {p}")
        return
    with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as tmp:
        tmp.write(data)
    try:
        os.replace(tmp.name, p)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def span(ref, entries):
    m = re.fullmatch(r"([A-Za-z][\w-]*):([1-9]\d*)-([1-9]\d*)", ref)
    require(m, f"位置格式应为 ID:起-止，收到 {ref}")
    sid, lo, hi = m[1], int(m[2]), int(m[3])
    doc = entries.get(sid, {})
    require(doc.get("kind") == "source" and lo <= hi <= doc["n"], f"原件不存在或越界 {ref}")
    return sid, lo, hi


def deps(item):
    return set(item.get("requires", [])) | {s.split(":")[0] for s in item.get("evidence", [])}


def card(key, kind, title):
    require(kind in KINDS and kind != "source", "请选择知识页类型")
    return dict(id=name(key), kind=kind, title=title, scope="", tasks=[], objects=[], signals=[],
                relations=[], exclude=[], requires=[], evidence=[], body="", start="", end="")


def check_item(item, entries):
    key = name(item["id"])
    kind = item["kind"]
    require(kind in KINDS, f"{key} 类型不支持")
    for k in ("title", "scope", "body") if kind != "source" else ("title", "scope", "owner", "inspection"):
        require(isinstance(item.get(k), str) and item[k].strip(), f"{key} 需填写 {k}")
    if kind == "source":
        require(item["ext"] in SUPPORTED_EXTENSIONS and item["n"] >= 1, "原件格式或行数不正确")
        return
    for k in (*ROUTES, "exclude", "requires", "evidence"):
        a = item[k]
        require(isinstance(a, list) and all(isinstance(v, str) and v.strip() for v in a)
                and len(a) == len(set(a)), f"{key}.{k} 应为无重复的字符串列表")
    require(item["evidence"] and any(item[k] for k in ROUTES), f"{key} 缺证据或入口")
    require(kind != "method" or item["relations"] and item["exclude"], f"{key} 缺可迁移关系或禁用条件")
    require(kind != "exception" or item["objects"] or item["signals"], f"{key} 缺独立例外入口")
    for t in ("start", "end"):
        if item[t]:
            require(date.fromisoformat(item[t]).isoformat() == item[t], "日期应为 YYYY-MM-DD")
    require(not item["start"] or not item["end"] or item["start"] < item["end"], f"{key} 生效区间为空")
    for ref in item["evidence"]:
        span(ref, entries)
    for other in item["requires"]:
        require(other in entries and entries[other]["kind"] != "source", f"{key} 前置页缺失 {other}")


class Library:
    def __init__(self, base):
        self.root = Path(base)
        self.maint = self.root / "maintenance"
        self.drafts = self.maint / "drafts"
        self.pub = self.root / "published"
        self.index = self.pub / "catalog/current.json"

    def init(self):
        for d in LAYOUT:
            (self.root / d).mkdir(parents=True, exist_ok=True)
        return {"library": str(self.root), "release": self.current()["release"]}

    @contextmanager
    def writer(self):
        self.init()
        lock = self.maint / "writer.lock"
        try:
            lock.mkdir()
        except FileExistsError:
            raise ValueError("有写入在进行。若进程异常退出，请先核查 writer.lock") from None
        try:
            yield
        finally:
            lock.rmdir()

    def current(self):
        if not self.index.exists():
            require(not any((self.maint / "archive").glob("*/*.json")), "发布指针丢失，须从快照恢复")
            return {"release": "empty", "entries": {}}
        manifest = load(self.index)
        require(isinstance(manifest, dict) and isinstance(manifest.get("entries"), dict)
                and isinstance(manifest.get("release"), str)
                and all(isinstance(item, dict) and item.get("id") == k for k, item in manifest["entries"].items()),
                "目录结构错误")
        if manifest == {"release": "empty", "entries": {}}:
            return manifest
        require(manifest["release"] == digest(packed(manifest["entries"])), "目录校验失败")
        return manifest

    def path(self, item, original=False, draft=False):
        key = name(item["id"])
        if item["kind"] == "source":
            require(item["ext"] in SUPPORTED_EXTENSIONS and re.fullmatch("[0-9a-f]{64}", item["hash"])
                    and (original or re.fullmatch("[0-9a-f]{64}", item["text_hash"])), "原件标识不正确")
            folder = (self.maint / "intake" if draft else self.pub / "sources") / key / item["hash"]
            return fs_path(folder / ("original" + item["ext"] if original else item["text_hash"] + ".txt"))
        return fs_path(self.pub / KINDS[item["kind"]] / key / (digest(packed(item)) + ".md"))

    def read_bytes(self, item, draft=False):
        p = self.path(item, draft=draft)
        if item["kind"] == "source":
            require(digest(self.path(item, True, draft).read_bytes()) == item["hash"], "原件校验失败")
            data = p.read_bytes()
            require(digest(data) == item["text_hash"] and len(data.decode().splitlines()) == item["n"],
                    "提取文本校验失败")
            return data
        data = self.markdown(item)
        if not draft:
            require(p.read_bytes() == data, f"{item['id']} 发布页已改变")
        return data

    @staticmethod
    def markdown(item):
        return (f"# {item['title']}\n\n{item['scope']}\n\n{item['body'].strip()}\n\n"
                f"原件位置　{'、'.join(item['evidence'])}\n").encode()

    def save(self, item, *, replace=False):
        key = name(item["id"])
        existing = self.current()["entries"].get(key)
        require(not existing or replace, f"{key} 已发布，更新需显式指定")
        require(not existing or item["kind"] in (existing["kind"], "retire"), "同一 ID 不允许改类型")
        p = self.drafts / (key + ".json")
        require(not p.exists(), f"已有草稿 {p}，请先核对")
        write(p, item)
        return {"draft": str(p)}

    def ingest(self, path, key, owner, scope, replace=False):
        path = fs_path(Path(path))
        raw = path.read_bytes()
        item = dict(id=name(key), title=path.name, kind="source", owner=owner, scope=scope,
                    ext=path.suffix.lower(), hash=digest(raw), captured=now(), inspection="")
        require(item["ext"] in SUPPORTED_EXTENSIONS, f"不支持的格式 {item['ext']}")
        write(self.path(item, True, True), raw, immutable=True)
        lines, warnings = extract(self.path(item, True, True))
        b = ("\n".join(lines) + "\n").encode()
        item.update(n=len(lines), warnings=warnings, text_hash=digest(b))
        write(self.path(item, draft=True), b, immutable=True)
        return {**self.save(item, replace=replace), "text": str(self.path(item, draft=True)),
                "rows": len(lines), "warnings": warnings}

    def plan(self):
        base = self.current()
        old = base["entries"]
        items = old.copy()
        changes = {}
        for p in sorted(self.drafts.glob("*.json")):
            entry = load(p)
            key = name(p.stem)
            require(entry["id"] == key, f"文件名与 ID 不一致 {key}")
            changes[key] = entry
            if entry.get("kind") == "retire":
                require(key in old and entry["reason"].strip(), "停用需已发布的 ID 及原因")
                items.pop(key)
            else:
                require(key not in old or old[key]["kind"] == entry["kind"], f"{key} 类型改变")
                items[key] = entry
        require(len({k.lower() for k in items}) == len(items), "ID 大小写冲突")
        for key, entry in items.items():
            check_item(entry, items)
            self.read_bytes(entry, draft=key in changes)
        touched = {k for k in changes if changes[k] != old.get(k)}
        while True:
            impacted = {k for k, v in old.items() if deps(v) & touched}
            if impacted <= touched:
                break
            touched |= impacted
        require(not touched - changes.keys(),
                f"需重审依赖页，逐项 revise 或 retire {sorted(touched - changes.keys())}")
        seen = set()

        def visit(k, path):
            require(k not in path, f"前置依赖成环 {k}")
            if k not in seen:
                for other in items[k].get("requires", []):
                    visit(other, path | {k})
                seen.add(k)
        for key in items:
            visit(key, set())
        fingerprint = digest(packed([base["release"], changes]))
        return dict(base=base["release"], ticket=fingerprint, drafts=sorted(changes),
                    release=digest(packed(items)), entries=items, changes=changes)

    def review(self, reviewer, ticket):
        p = self.plan()
        require(p["drafts"] and ticket == p["ticket"] and reviewer.strip(), "无草稿、审定批次已变化或未署名")
        approval = dict(reviewer=reviewer, time=now(), ticket=ticket, base=p["base"], drafts=p["drafts"])
        write(self.maint / "review" / (ticket + ".json"), approval)
        return approval

    def publish(self):
        p = self.plan()
        ticket = p["ticket"]
        f = self.maint / "review" / (ticket + ".json")
        require(p["drafts"] and f.exists(), "缺少当前批次的审定记录")
        approval = load(f)
        require(all(approval.get(k) == p[k] for k in ("ticket", "base", "drafts"))
                and all(isinstance(approval.get(k), str) and approval[k].strip() for k in ("reviewer", "time")),
                "审定记录无效")
        if p["base"] == "empty" and not self.index.exists():
            write(self.index, self.current())
        for key, item in p["changes"].items():
            if item["kind"] == "source":
                write(self.path(item, True), self.path(item, True, True).read_bytes(), immutable=True)
            if item["kind"] != "retire":
                write(self.path(item), self.read_bytes(item, draft=True), immutable=True)
            write(self.maint / "archive" / ticket / (key + ".json"), item, immutable=True)
        manifest = {k: p[k] for k in ("release", "entries")}
        write(self.maint / "releases" / (p["release"] + ".json"), manifest, immutable=True)
        require(self.plan()["ticket"] == ticket, "发布时草稿发生变化")
        write(self.maint / "review" / "history" / (digest(packed(approval)) + ".json"), approval, immutable=True)
        f.unlink()
        write(self.index, manifest)
        for key in p["drafts"]:
            src = self.drafts / (key + ".json")
            if load(src) == p["changes"][key]:
                src.unlink()
        return {"release": p["release"], "published": p["drafts"]}

    def impact(self, key):
        name(key)
        current = self.current()
        impacted = {key}
        while True:
            new = {k for k, v in current["entries"].items() if deps(v) & impacted}
            if new <= impacted:
                break
            impacted |= new
        tasks = []
        for path in sorted((self.root / "workspace/runs").glob("*/events.jsonl")):
            for line in path.read_bytes().splitlines():
                ev = decode(line)
                if ev.get("event") != "record":
                    continue
                refs = set(ev["adopted"]) - set(ev.get("task_inputs", []))
                used = set(ev["pages"]) | set(ev["skipped"]) | {r.split(":")[0] for r in refs}
                if impacted & used:
                    tasks.append(dict(run=path.parent.name, release=ev["release"], state=ev["state"],
                                      used=sorted(impacted & used), at=ev["at"]))
        return dict(id=key, active=key in current["entries"], dependents=sorted(impacted - {key}),
                    records=tasks, scope="当前显式依赖与本地已登记的结论，另查未链接的新增限制")

    def restore(self, release):
        require(re.fullmatch("[a-f0-9]{64}", release), "版本号无效")
        snapshot = load(self.maint / "releases" / (release + ".json"))
        require(snapshot["release"] == release and digest(packed(snapshot["entries"])) == release, "快照校验失败")
        require(not any(self.drafts.glob("*.json")), "恢复前请先处理在审草稿")
        current = self.current()["entries"]
        require(all(current[k]["kind"] == snapshot["entries"][k]["kind"]
                    for k in current.keys() & snapshot["entries"].keys()), "历史 ID 类型不兼容，需先整理冲突")
        for item in snapshot["entries"].values():
            self.read_bytes(item)
            if item["kind"] == "source":
                for original in (False, True):
                    write(self.path(item, original, True), self.path(item, original).read_bytes(), immutable=True)
        for item in snapshot["entries"].values():
            self.save(item, replace=True)
        for k in self.current()["entries"].keys() - snapshot["entries"].keys():
            self.save(dict(id=k, kind="retire", reason="回到 " + release), replace=True)
        return {"staged": release, "next": "check"}
