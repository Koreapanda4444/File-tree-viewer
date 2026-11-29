"""Final explorer integration checks; all fixtures and settings are disposable."""

from __future__ import annotations

import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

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

    def test_clipboard_native_effects_quoted_paths_and_malformed_inputs(self):
        from PySide6.QtCore import QMimeData, QUrl

        from real.file_clipboard import (
            DROP_EFFECT,
            FILE_MIME,
            file_mime,
            read_file_mime,
        )

        path = self.base / "한글 and space.txt"
        path.touch()
        data = file_mime([path])
        self.assertEqual(data.text(), str(path))
        self.assertEqual(read_file_mime(data)[0], [path])
        native = QMimeData()
        native.setUrls([QUrl.fromLocalFile(str(path))])
        native.setData(DROP_EFFECT, (2).to_bytes(4, "little"))
        self.assertTrue(read_file_mime(native)[1])
        native.setData(DROP_EFFECT, b"\2")
        self.assertFalse(read_file_mime(native)[1])
        text = QMimeData()
        text.setText('"' + str(path) + '"')
        self.assertEqual(read_file_mime(text), ([path], False, None))
        for invalid in ("relative.txt", "https://example.invalid/file", ""):
            text.setText(invalid)
            with self.assertRaises(ValueError):
                read_file_mime(text)
        data.setData(FILE_MIME, b'{"entries":[]}')
        with self.assertRaises(ValueError):
            read_file_mime(data)

    def test_external_cut_move_clears_only_consumed_clipboard_and_undoes(self):
        from PySide6.QtCore import QMimeData, QUrl

        from real.file_clipboard import DROP_EFFECT

        root = self.base / "root"
        root.mkdir()
        destination = root / "destination"
        destination.mkdir()
        source = root / "원본.txt"
        source.write_text("safe", encoding="utf-8")
        page = self.window.real_page
        page.set_root(root)
        wait_for(lambda: page.model.root.inventory is not None)
        native = QMimeData()
        native.setUrls([QUrl.fromLocalFile(str(source))])
        native.setData(DROP_EFFECT, (2).to_bytes(4, "little"))
        APP.clipboard().setMimeData(native)
        page.file_commands.paste(destination)
        wait_for(lambda: not page.operation_is_running)
        self.assertTrue((destination / source.name).exists())
        self.assertFalse(source.exists())
        clipboard = APP.clipboard().mimeData()
        self.assertFalse(clipboard is not None and clipboard.hasUrls())
        page.undo_last_operation()
        wait_for(lambda: not page.operation_is_running)
        self.assertEqual(source.read_text(encoding="utf-8"), "safe")
        self.assertFalse((destination / source.name).exists())

    def test_drop_target_and_modifiers_preserve_engine_owned_moves(self):
        from PySide6.QtCore import QModelIndex, QPointF, Qt
        from PySide6.QtGui import QDropEvent

        from real.file_clipboard import file_mime

        root = self.base / "drop"
        (root / "nested").mkdir(parents=True)
        path = root / "nested/file.txt"
        path.touch()
        page = self.window.real_page
        page.set_root(root)
        page.file_revealer.start(path)
        wait_for(lambda: page.current_preview_path == path)
        drop = page.file_drop
        self.assertEqual(drop.destination(page.folder_view, QModelIndex()), path.parent)
        index = page.browse_model.mapFromSource(page.model.index_for_path(path))
        self.assertEqual(drop.destination(page.tree, index), path.parent)
        for modifier, expected in (
            (Qt.KeyboardModifier.ControlModifier, "copy"),
            (Qt.KeyboardModifier.ShiftModifier, "move"),
            (
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
                None,
            ),
        ):
            event = QDropEvent(
                QPointF(1, 1),
                Qt.DropAction.CopyAction | Qt.DropAction.MoveAction,
                file_mime([path]),
                Qt.MouseButton.LeftButton,
                modifier,
            )
            self.assertEqual(drop.choose_action(page.tree, event), expected)
            if expected:
                drop.accept_worker_owned_transfer(event)
                self.assertEqual(event.dropAction(), Qt.DropAction.CopyAction)
        page.search_view_active = True
        with self.assertRaises(ValueError):
            drop.destination(page.tree, QModelIndex())
        page.search_view_active = False

    def test_open_requests_are_literal_and_missing_associations_are_reported(self):
        from fs_ops import operation_error
        from ui.external_open import open_external

        path = self.base / "한글 & spaces.txt"
        path.touch()
        with patch(
            "ui.external_open.QDesktopServices.openUrl", return_value=True
        ) as request:
            self.assertTrue(open_external(path, self.window))
            self.assertEqual(request.call_args.args[0].toLocalFile(), str(path))
        with (
            patch(
                "ui.external_open.QFileDialog.getOpenFileName",
                return_value=(str(path), ""),
            ),
            patch(
                "ui.external_open.QProcess.startDetached", return_value=(True, 10)
            ) as run,
        ):
            self.assertTrue(open_external(path, self.window, choose_program=True))
            self.assertEqual(run.call_args.args, (str(path), [str(path)]))
        with (
            patch("ui.external_open.QDesktopServices.openUrl", return_value=False),
            patch("ui.external_open.QMessageBox.warning") as warning,
        ):
            self.assertFalse(open_external(path, self.window))
            self.assertTrue(warning.called)
        error = OSError("network unavailable")
        error.winerror = 53
        self.assertIn("Reconnect", operation_error(error))
        path.unlink()
        with patch("ui.external_open.QMessageBox.warning"):
            self.assertFalse(open_external(path, self.window))

    @unittest.skipUnless(sys.platform == "win32", "Windows NTFS junction check")
    def test_windows_junction_and_long_path_file_safety(self):
        import subprocess

        from file_operations import FileOperationTask

        root = self.base / "target"
        root.mkdir()
        (root / "keep.txt").write_text("keep")
        junction = self.base / "junction"
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(junction), str(root)],
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        destination = self.base / "destination"
        destination.mkdir()
        changes, errors = FileOperationTask(
            "copy", sources=[junction], destination=destination
        ).run()
        self.assertEqual(changes, [])
        self.assertTrue(errors)
        self.assertEqual((root / "keep.txt").read_text(), "keep")
        deep = self.base
        for n in range(16):
            deep /= f"long_segment_{n:02}_folder"
        try:
            deep.mkdir(parents=True)
            source = deep / "한글 long.txt"
            source.write_text("long", encoding="utf-8")
        except OSError as error:
            self.skipTest(
                "Long paths unavailable under this Windows policy: " + str(error)
            )
        changes, errors = FileOperationTask(
            "copy", sources=[source], destination=destination
        ).run()
        self.assertFalse(errors)
        self.assertEqual(len(changes), 1)
        self.assertEqual(
            (destination / source.name).read_text(encoding="utf-8"), "long"
        )


if __name__ == "__main__":
    unittest.main()
