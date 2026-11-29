"""Final explorer integration checks; all fixtures and settings are disposable."""

from __future__ import annotations

import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify_enhancements as support

from real.search import SearchResult, SearchResultsModel
from result_tree import ResultTreeStore, TreeRecord, comparison_records
from snapshot import build_snapshot
from snapshot_compare import SnapshotChangeKind, compare_snapshots

APP, wait_for = support.APP, support.wait_for


class IntegrationChecks(unittest.TestCase):
    close_window = support.WindowChecks.close_window

    def setUp(self):
        support.WindowChecks.setUp(self)
        self.addCleanup(APP.clipboard().clear)

    def test_comparison_metadata_and_deleted_items_are_not_content_proofs(self):
        root = self.base / "snapshot"
        root.mkdir()
        (root / "deleted.txt").write_text("before", encoding="utf-8")
        before = build_snapshot(root)
        self.addCleanup(before.close)
        (root / "deleted.txt").unlink()
        after = build_snapshot(root)
        self.addCleanup(after.close)
        comparison = compare_snapshots(before, after, include_unchanged=True)
        self.addCleanup(comparison.close)
        deleted = comparison.page(kinds=[SnapshotChangeKind.DELETED])
        self.assertEqual(len(deleted), 1)
        self.assertIsNone(deleted[0].after)
        self.assertNotIn("digest", deleted[0].before)

    def test_search_categories_do_not_resolve_to_actionable_paths(self):
        model = SearchResultsModel()
        self.addCleanup(model.close)
        path = self.base / "한글 space.txt"
        model.append_results([SearchResult(str(path), path.name, False)])
        self.assertIsNone(model.path_from_index(model.index(1, 0)))
        self.assertEqual(model.path_from_index(model.file_index(path)), path)

    def test_snapshot_hierarchy_preserves_move_candidates_and_ghosts(self):
        from PySide6.QtCore import Qt

        from ui.result_tree import ResultTreeModel

        root = self.base / "snapshot"
        (root / "src").mkdir(parents=True)
        (root / "src/old.txt").write_text("move", encoding="utf-8")
        (root / "deleted.txt").write_text("delete", encoding="utf-8")
        before = build_snapshot(root)
        self.addCleanup(before.close)
        (root / "src/old.txt").rename(root / "src/new.txt")
        (root / "deleted.txt").unlink()
        (root / "added.txt").write_text("new", encoding="utf-8")
        after = build_snapshot(root)
        self.addCleanup(after.close)
        comparison = compare_snapshots(
            before, after, include_unchanged=True, ignore_directory_times=True
        )
        self.addCleanup(comparison.close)
        store = ResultTreeStore().build(comparison_records(comparison, "snapshot"))
        self.addCleanup(store.close)
        self.assertEqual(
            store.node(store.ensure("src/new.txt"))[4], "renamed_candidate"
        )
        old = store.node(store.ensure("src/old.txt"))
        self.assertIsNone(__import__("json").loads(old[5])["after"])
        self.assertGreaterEqual(store.node(store.ensure("src"))[-1], 2)
        store.filter(["deleted"])
        model = ResultTreeModel(store)
        index = model.index(0, 0)
        model.fetchMore(index)
        ghost = model.index(0, 0, index)
        self.assertEqual(model.data(ghost), "deleted.txt")
        self.assertFalse(
            model.flags(ghost)
            & (
                Qt.ItemFlag.ItemIsEditable
                | Qt.ItemFlag.ItemIsDragEnabled
                | Qt.ItemFlag.ItemIsDropEnabled
            )
        )

    def test_folder_tree_distinguishes_metadata_and_verified_hashes(self):
        import os

        from folder_compare import compare_folders

        left, right = self.base / "left", self.base / "right"
        left.mkdir()
        right.mkdir()
        (left / "same.txt").write_bytes(b"AA")
        (right / "same.txt").write_bytes(b"BB")
        modified = (left / "same.txt").stat().st_mtime_ns
        os.utime(right / "same.txt", ns=(modified, modified))
        metadata = compare_folders(left, right)
        self.addCleanup(metadata.close)
        entry = next(
            r for r in comparison_records(metadata, "folder") if r.path == "same.txt"
        )
        self.assertEqual(entry.status, "unchanged")
        self.assertIn("not verified", entry.basis)
        verified = compare_folders(left, right, verify_content=True)
        self.addCleanup(verified.close)
        entry = next(
            r for r in comparison_records(verified, "folder") if r.path == "same.txt"
        )
        self.assertEqual(entry.status, "modified")
        self.assertIn("SHA-256", entry.basis)

    def test_plan_tree_is_simulation_evidence_with_conflict_status(self):
        from pathlib import PurePosixPath

        from plan_diff import (
            ChangeKind,
            IssueCode,
            IssueKind,
            PlanChange,
            PlanSimulation,
            SimulationIssue,
        )
        from planning import ConflictPolicy

        change = PlanChange(
            "one",
            ChangeKind.MOVED,
            PurePosixPath("src/a"),
            PurePosixPath("dest/a"),
            ConflictPolicy.ERROR,
        )
        simulation = PlanSimulation(
            (change,),
            (
                SimulationIssue(
                    "one", IssueKind.CONFLICT, IssueCode.TARGET_EXISTS, "Target exists"
                ),
            ),
        )
        entries = list(comparison_records(simulation, "plan"))
        self.assertEqual({e.path for e in entries}, {"src/a", "dest/a"})
        self.assertTrue(
            all(
                e.status == "conflict" and "no files changed" in e.basis
                for e in entries
            )
        )
        self.assertTrue(entries[0].after["planned"])

    def test_comparison_tree_paging_filters_and_cancellation(self):
        from snapshot import SnapshotCancelled
        from ui.result_tree import ResultTreeModel

        store = ResultTreeStore().build(
            TreeRecord(
                f"wide/item_{n:05}.txt",
                "modified" if n % 2 else "unchanged",
                {},
                {},
                "metadata",
            )
            for n in range(12000)
        )
        self.addCleanup(store.close)
        store.filter(["modified"], "item_0")
        model = ResultTreeModel(store)
        root = model.index(0, 0)
        model.fetchMore(root)
        wide = model.index(0, 0, root)
        model.fetchMore(wide)
        self.assertEqual(model.rowCount(wide), 256)
        self.assertTrue(model.canFetchMore(wide))
        self.assertLessEqual(len(store.paths), 4096)
        self.assertLessEqual(len(model.nodes), 4096)
        cancelled = threading.Event()
        cancelled.set()
        other = ResultTreeStore()
        with self.assertRaises(SnapshotCancelled):
            other.build(
                [TreeRecord("file", "error", None, None, "error")], cancelled=cancelled
            )
        self.assertTrue(other.closed)
        for unsafe in ("../bad", "/absolute"):
            with self.assertRaises(ValueError):
                store.add(TreeRecord(unsafe, "created", None, {}, "invalid"))

    def test_comparison_dialog_read_only_and_close_during_worker(self):
        from ui.result_tree import ComparisonTreeDialog
        from write_policy import policy

        root = self.base / "comparison"
        root.mkdir()
        (root / "before.txt").touch()
        before = build_snapshot(root)
        self.addCleanup(before.close)
        (root / "before.txt").unlink()
        after = build_snapshot(root)
        self.addCleanup(after.close)
        source = compare_snapshots(before, after, include_unchanged=True)
        self.addCleanup(source.close)
        policy.set_read_only(True)
        dialog = ComparisonTreeDialog(source, "snapshot", self.window)
        dialog.show()
        wait_for(lambda: dialog.thread is None)
        self.assertIsNotNone(dialog.store)
        dialog.reject()
        self.assertIsNone(dialog.store)
        dialog.deleteLater()
        pending = ComparisonTreeDialog(source, "snapshot", self.window)
        pending.show()
        pending.reject()
        wait_for(lambda: pending.thread is None and not pending.isVisible())
        pending.deleteLater()


if __name__ == "__main__":
    unittest.main()
