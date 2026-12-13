"""从项目根运行 python -B -m unittest discover -s tests -p test_library.py。"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.library import Library, card, load, write


class LibraryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.lib = Library(self.root / "资料库")
        self.lib.init()
        self.initial = self.lib.current()

    def source(self, key="S", text="正文\n\n例外\n", *, replace=False, inspected=True):
        inbox = self.root / (key + ".md")
        inbox.write_bytes(text.encode())
        result = self.lib.ingest(inbox, key, "资料员", "试点", replace=replace)
        if inspected:
            self.edit(key, inspection="已逐行核对")
        return result

    def edit(self, key, **changes):
        path = self.lib.drafts / (key + ".json")
        write(path, {**load(path), **changes})

    def page(self, key="Rule", source="S", **changes):
        entry = card(key, "fact", "办理条件")
        entry.update(tasks=["办理"], evidence=[source + ":1-1"], scope="试点", body="按原件办理")
        self.lib.save({**entry, **changes})

    def approve(self):
        plan = self.lib.plan()
        self.lib.review("复核员", plan["ticket"])
        return plan

    def publish(self):
        plan = self.approve()
        result = self.lib.publish()
        self.assertEqual(result["release"], plan["release"])
        self.assertEqual(result["published"], plan["drafts"])
        self.assertEqual(self.lib.current()["release"], plan["release"])
        self.assertFalse(list(self.lib.drafts.glob("*.json")))
        return self.lib.current()

    def retire(self, key):
        self.lib.save(dict(id=key, kind="retire", reason="规则已失效"), replace=True)

    def test_first_release_freezes_input_and_keeps_audit_trail(self):
        with self.lib.writer():
            result = self.source(inspected=False)
            self.assertEqual(result["rows"], 3)
            self.assertEqual(Path(result["text"]).read_bytes(), "正文\n\n例外\n".encode())
            (self.root / "S.md").write_text("变更收件箱中的原文件", encoding="utf-8")
            self.page(evidence=["S:1-3"])
            with self.assertRaisesRegex(ValueError, "inspection"):
                self.lib.plan()
            self.edit("S", inspection="已核对原文及例外")
            plan = self.lib.plan()
            self.assertEqual(plan["drafts"], ["Rule", "S"])
            self.assertEqual(self.lib.current(), self.initial)
            current = self.publish()
        self.assertEqual(Library(self.lib.root).current(), current)
        source, page = current["entries"]["S"], current["entries"]["Rule"]
        self.assertEqual(self.lib.path(source, original=True).read_bytes(), "正文\n\n例外\n".encode())
        self.assertEqual(self.lib.read_bytes(source), "正文\n\n例外\n".encode())
        self.assertIn("S:1-3", self.lib.read_bytes(page).decode())
        snapshot = self.lib.maint / "releases" / (current["release"] + ".json")
        self.assertEqual(load(snapshot), current)
        archive = self.lib.maint / "archive" / plan["ticket"]
        self.assertEqual(load(archive / "Rule.json"), page)
        with self.assertRaises(ValueError):
            self.lib.publish()
        with self.assertRaises(ValueError):
            self.lib.save(page)
        with self.assertRaises(ValueError):
            self.lib.save({**page, "kind": "principle"}, replace=True)

    def test_review_locks_both_content_and_batch_membership(self):
        self.source()
        ticket = self.lib.plan()["ticket"]
        with self.assertRaises(ValueError):
            self.lib.publish()
        with self.assertRaises(ValueError):
            self.lib.review("  ", ticket)
        self.approve()
        self.page()
        with self.assertRaises(ValueError):
            self.lib.review("复核员", ticket)
        with self.assertRaises(ValueError):
            self.lib.publish()
        second = self.approve()
        self.edit("Rule", body="核对后才能办理")
        self.assertNotEqual(second["ticket"], self.lib.plan()["ticket"])
        with self.assertRaises(ValueError):
            self.lib.publish()
        self.assertEqual(self.lib.current(), self.initial)
        self.assertEqual(self.publish()["entries"]["Rule"]["body"], "核对后才能办理")

    def test_inconsistent_approval_record_is_rejected(self):
        self.source()
        plan = self.approve()
        approval = self.lib.maint / "review" / (plan["ticket"] + ".json")
        valid = load(approval)
        for field, replacement in [
            ("ticket", "0" * 64), ("base", "1" * 64), ("reviewer", " "), ("drafts", []), ("time", ""),
        ]:
            with self.subTest(field=field):
                write(approval, {**valid, field: replacement})
                with self.assertRaises(ValueError):
                    self.lib.publish()
                self.assertEqual(self.lib.current(), self.initial)

    def test_source_change_propagates_through_all_dependent_pages(self):
        self.source()
        self.source("Other")
        self.page("Direct")
        self.page("Indirect", "Other", requires=["Direct"])
        self.page("Decision", "Other", requires=["Indirect"])
        self.page("Independent", "Other")
        old = self.publish()
        self.source(text="补充条件", replace=True)
        for key in ("Direct", "Indirect"):
            with self.assertRaisesRegex(ValueError, "Decision"):
                self.lib.plan()
            self.lib.save(old["entries"][key], replace=True)
        with self.assertRaisesRegex(ValueError, "Decision"):
            self.lib.plan()
        self.retire("Decision")
        self.assertEqual(self.lib.current(), old)
        current = self.publish()
        self.assertNotIn("Decision", current["entries"])
        self.assertEqual(current["entries"]["Independent"], old["entries"]["Independent"])
        self.assertEqual(self.lib.read_bytes(old["entries"]["S"]), "正文\n\n例外\n".encode())
        self.assertEqual(self.lib.read_bytes(current["entries"]["S"]), "补充条件\n".encode())

    def test_retirement_cannot_leave_dangling_references(self):
        self.source()
        self.page()
        old = self.publish()
        self.retire("S")
        with self.assertRaises(ValueError):
            self.lib.plan()
        self.assertEqual(self.lib.current(), old)
        self.retire("Rule")
        self.edit("Rule", reason=" ")
        with self.assertRaises(ValueError):
            self.lib.plan()
        self.edit("Rule", reason="依据已撤下")
        self.assertEqual(self.publish()["entries"], {})

    def test_invalid_references_routes_dates_and_cycles(self):
        self.source()
        self.page()
        draft = self.lib.drafts / "Rule.json"
        valid = load(draft)
        for bad in [
            {"id": "Mismatch"}, {"tasks": []}, {"tasks": ["办理", "办理"]}, {"evidence": []},
            {"evidence": ["S:0-1"]}, {"evidence": ["S:2-1"]}, {"evidence": ["S:1-4"]},
            {"evidence": ["Missing:1-1"]}, {"requires": ["Missing"]}, {"requires": ["S"]},
            {"kind": "method"}, {"kind": "exception"}, {"start": "2026-02-29"},
            {"start": "2026-01-01", "end": "2026-01-01"},
        ]:
            with self.subTest(changes=bad):
                write(draft, {**valid, **bad})
                with self.assertRaises(ValueError):
                    self.lib.plan()
        write(draft, {**valid, "requires": ["Other"]})
        self.page("Other", requires=["Rule"])
        with self.assertRaisesRegex(ValueError, "环"):
            self.lib.plan()

    def test_restore_stages_old_content_and_retirements_for_fresh_review(self):
        self.source()
        self.page()
        first = self.publish()
        self.source(text="新版规则", replace=True)
        self.retire("Rule")
        self.page("New")
        second = self.publish()
        self.assertNotEqual(first["release"], second["release"])
        # 旧的收件副本即使已经清理，仍应能用发布区的历史原件回退。
        for original in (True, False):
            self.lib.path(first["entries"]["S"], original=original, draft=True).unlink(missing_ok=True)
        self.lib.restore(first["release"])
        self.assertEqual(self.lib.current(), second)
        self.assertEqual(self.lib.plan()["release"], first["release"])
        self.assertEqual(self.lib.plan()["changes"]["New"]["kind"], "retire")
        with self.assertRaises(ValueError):
            self.lib.publish()
        self.assertEqual(self.publish(), first)
        self.assertEqual(self.lib.read_bytes(second["entries"]["S"]), "新版规则\n".encode())

    def test_repeating_an_identical_transition_cannot_reuse_spent_approval(self):
        self.source()
        first = self.publish()
        self.source(text="更新", replace=True)
        second = self.publish()
        self.lib.restore(first["release"])
        self.assertEqual(self.publish(), first)
        self.lib.restore(second["release"])
        with self.assertRaises(ValueError):
            self.lib.publish()
        self.assertEqual(self.lib.current(), first)
        self.assertEqual(self.publish(), second)

    def test_restore_respects_pending_changes_and_validates_snapshot_first(self):
        self.source()
        first = self.publish()
        release = first["release"]
        self.page()
        with self.assertRaises(ValueError):
            self.lib.restore(release)
        self.assertEqual(self.lib.plan()["drafts"], ["Rule"])
        current = self.publish()
        snapshot = self.lib.maint / "releases" / (release + ".json")
        for bad in [{**first, "entries": {}}, {**first, "release": "0" * 64}]:
            with self.subTest(snapshot=bad):
                write(snapshot, bad)
                with self.assertRaises(ValueError):
                    self.lib.restore(release)
                self.assertFalse(list(self.lib.drafts.glob("*.json")))
                self.assertEqual(self.lib.current(), current)

    def test_changed_original_or_extracted_text_blocks_publication_after_approval(self):
        self.source()
        item = self.approve()["entries"]["S"]
        for original in (True, False):
            with self.subTest(original=original):
                path = self.lib.path(item, original=original, draft=True)
                raw = path.read_bytes()
                path.write_bytes(raw.replace("正文".encode(), "改写".encode()))
                with self.assertRaises(ValueError):
                    self.lib.publish()
                self.assertEqual(self.lib.current(), self.initial)
                path.write_bytes(raw)

    def test_changed_published_files_block_validation_and_restore(self):
        self.source()
        self.page()
        current = self.publish()
        source = current["entries"]["S"]
        for path in [self.lib.path(source, original=True), self.lib.path(source),
                     self.lib.path(current["entries"]["Rule"])]:
            with self.subTest(file=path.name):
                original = path.read_bytes()
                path.write_bytes(b"modified\n")
                with self.assertRaises(ValueError):
                    self.lib.plan()
                with self.assertRaises(ValueError):
                    self.lib.restore(current["release"])
                self.assertFalse(list(self.lib.drafts.glob("*.json")))
                path.write_bytes(original)

    def test_broken_or_missing_catalog_does_not_reinitialize_existing_library(self):
        self.source()
        first = self.publish()
        for bad in [{**first, "entries": {}}, b'{"release":"x","release":"y","entries":{}}', None]:
            with self.subTest(catalog=bad):
                if bad is None:
                    self.lib.index.unlink()
                else:
                    write(self.lib.index, bad)
                with self.assertRaises(ValueError):
                    self.lib.current()
                with self.assertRaises(ValueError):
                    self.lib.init()
                self.assertEqual(self.lib.index.exists(), bad is not None)

    def test_failed_catalog_switch_preserves_previous_release_and_allows_retry(self):
        self.source()
        first = self.publish()
        self.page()
        plan = self.approve()

        def fail_switch(path, value, **options):
            if path == self.lib.index:
                raise OSError("模拟目录切换失败")
            write(path, value, **options)

        with patch("tools.library.write", side_effect=fail_switch), self.assertRaises(OSError):
            self.lib.publish()
        self.assertEqual(self.lib.current(), first)
        self.assertEqual(self.lib.plan()["ticket"], plan["ticket"])
        self.assertEqual(self.publish()["release"], plan["release"])

    def test_edit_during_publication_stops_catalog_switch(self):
        self.source()
        first = self.publish()
        self.page()
        plan = self.approve()
        target = self.lib.path(plan["entries"]["Rule"])

        def edit_during_write(path, value, **options):
            write(path, value, **options)
            if path == target:
                self.edit("Rule", body="发布时有人修改了正文")

        with patch("tools.library.write", side_effect=edit_during_write), self.assertRaises(ValueError):
            self.lib.publish()
        self.assertEqual(self.lib.current(), first)
        self.assertNotEqual(self.lib.plan()["ticket"], plan["ticket"])
        self.assertEqual(self.publish()["entries"]["Rule"]["body"], "发布时有人修改了正文")

    def test_duplicate_draft_and_case_collision_leave_existing_page_intact(self):
        self.source()
        self.page()
        with self.assertRaises(ValueError):
            self.page(body="覆盖草稿")
        first = self.publish()
        self.assertEqual(first["entries"]["Rule"]["body"], "按原件办理")
        with self.assertRaises(ValueError):
            self.page("rule")
            self.lib.plan()
        self.assertEqual(self.lib.current(), first)

    def test_writer_lock_owned_until_exit_and_released_after_failure(self):
        other = Library(self.lib.root)
        with self.assertRaisesRegex(RuntimeError, "中断"):
            with self.lib.writer():
                with self.assertRaises(ValueError), other.writer():
                    self.fail("不应出现两个同时写入的进程")
                self.assertTrue((self.lib.maint / "writer.lock").is_dir())
                raise RuntimeError("写入中断")
        with other.writer():
            self.assertEqual(other.current(), self.initial)

    def test_file_in_place_of_required_directory_is_preserved(self):
        other = Library(self.root / "异常目录")
        other.maint.mkdir(parents=True)
        other.drafts.write_bytes(b"existing file")
        with self.assertRaises((OSError, ValueError)):
            other.init()
        self.assertEqual(other.drafts.read_bytes(), b"existing file")


if __name__ == "__main__":
    unittest.main()
