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
        old_entry = before.entry("src/old.txt")
        new_entry = after.entry("src/new.txt")
        has_identity_evidence = (
            old_entry.identity is not None
            and old_entry.identity == new_entry.identity
            and old_entry.modified_ns == new_entry.modified_ns
            and old_entry.size == new_entry.size
        )
        self.assertEqual(
            store.node(store.ensure("src/new.txt"))[4],
            "renamed_candidate" if has_identity_evidence else "created",
        )
        old = store.node(store.ensure("src/old.txt"))
        self.assertIsNone(__import__("json").loads(old[5])["after"])
        if not has_identity_evidence:
            self.assertEqual(old[4], "deleted")
        self.assertGreaterEqual(store.node(store.ensure("src"))[-1], 2)
        store.filter(["deleted"])
        model = ResultTreeModel(store)
        index = model.index(0, 0)
        model.fetchMore(index)
        ghost = next(
            child
            for row in range(model.rowCount(index))
            if model.data(child := model.index(row, 0, index)) == "deleted.txt"
        )
        self.assertEqual(model.data(ghost), "deleted.txt")
        self.assertFalse(
            model.flags(ghost)
            & (
                Qt.ItemFlag.ItemIsEditable
                | Qt.ItemFlag.ItemIsDragEnabled
                | Qt.ItemFlag.ItemIsDropEnabled
            )
        )

    def test_explicit_snapshot_candidates_keep_both_read_only_locations(self):
        from types import SimpleNamespace

        from snapshot_compare import SnapshotChange

        def changes():
            yield SnapshotChange(
                SnapshotChangeKind.RENAMED,
                "src/old.txt",
                "src/new.txt",
                {"identity": "recorded-file-id", "size": 4},
                {"identity": "recorded-file-id", "size": 4},
                "Unique matching filesystem identity and metadata; candidate only",
            )

        records = list(
            comparison_records(SimpleNamespace(iter_changes=changes), "snapshot")
        )
        self.assertEqual({r.path for r in records}, {"src/old.txt", "src/new.txt"})
        self.assertTrue(all(r.status == "renamed_candidate" for r in records))
        self.assertTrue(all("candidate only" in r.basis for r in records))
        ghost = next(r for r in records if r.path == "src/old.txt")
        self.assertIsNone(ghost.after)
        self.assertIsNotNone(ghost.before)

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

    def test_path_references_cannot_be_pasted_as_file_transfers(self):
        from real.file_clipboard import path_reference_mime, read_file_mime

        path = self.base / "copied-path.txt"
        path.touch()
        data = path_reference_mime([path])
        self.assertEqual(data.text(), str(path))
        self.assertFalse(data.hasUrls())
        with self.assertRaisesRegex(ValueError, "path text only"):
            read_file_mime(data)

    def test_read_only_models_offer_only_copy_for_external_drags(self):
        from PySide6.QtCore import Qt

        from real.search_tree import SearchTreeModel
        from write_policy import policy

        source = SearchResultsModel()
        self.addCleanup(source.close)
        store = ResultTreeStore().build([])
        self.addCleanup(store.close)
        tree = SearchTreeModel(store, self.base, source)
        models = (self.window.real_page.model, source, tree)
        for enabled in (True, False):
            policy.set_read_only(enabled)
            for model in models:
                actions = model.supportedDragActions()
                self.assertTrue(actions & Qt.DropAction.CopyAction)
                self.assertEqual(bool(actions & Qt.DropAction.MoveAction), not enabled)

    def test_korean_new_interfaces_and_translation_format_fields(self):
        import json
        from string import Formatter

        from file_operations import OperationProgress
        from ui.i18n import set_language, tr
        from ui.operation_results import OperationResultsModel
        from ui.result_tree import localized_evidence

        catalog = json.loads(
            (Path(__file__).resolve().parents[1] / "ui/translations/ko.json").read_text(
                encoding="utf-8"
            )
        )
        formatter = Formatter()
        fields = lambda value: {
            name for _, name, _, _ in formatter.parse(value) if name is not None
        }
        for source, translated in catalog.items():
            self.assertEqual(fields(source), fields(translated), source)
        set_language("ko")
        self.addCleanup(lambda: set_language("en"))
        self.assertNotEqual(tr("Tree comparison…"), "Tree comparison…")
        evidence = "Matching metadata; contents not verified"
        self.assertNotEqual(localized_evidence(evidence), evidence)
        results = OperationResultsModel()
        results.reset_operation("copy", 1)
        results.progress = OperationProgress(
            "copy", "/source", "/target", 1, 1, 7, 7, 7, 7, "Completed"
        )
        text = results.progress_text()
        self.assertIn("/source", text)
        self.assertNotIn("Source:", text)
        self.assertNotIn("{source_path}", text)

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
            self.assertEqual(Path(request.call_args.args[0].toLocalFile()), path)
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

    def test_search_tree_deduplicates_content_hits_and_bounds_details(self):
        from real.search_tree import SearchTreeModel, search_records

        source = SearchResultsModel()
        self.addCleanup(source.close)
        path = self.base / "src/file.txt"
        source.append_results(
            [
                SearchResult(str(path), path.name, False, n + 1, 2, "hit")
                for n in range(90)
            ]
        )
        store = ResultTreeStore().build(search_records(source.database_path, self.base))
        self.addCleanup(store.close)
        model = SearchTreeModel(store, self.base, source)
        index = model.file_index(path)
        self.assertTrue(index.isValid())
        self.assertEqual(model.payload(index)["match_count"], 90)
        self.assertEqual(len(model.payload(index)["matches"]), 64)
        self.assertEqual(store.node(1)[-1], 90)
        self.assertIsNone(model.path_from_index(model.parent(index)))
        self.assertFalse(model.mimeData([model.parent(index)]).hasUrls())

    def test_search_tree_list_toggle_selection_preview_and_virtual_safety(self):
        from PySide6.QtCore import QItemSelectionModel

        from real.search_tree import SearchTreeModel
        from ui.i18n import set_choice_text

        root = self.base / "search"
        (root / "nested").mkdir(parents=True)
        paths = [root / "nested/file_a.txt", root / "nested/file_b.txt"]
        for path in paths:
            path.write_text(path.name, encoding="utf-8")
        page = self.window.real_page
        page.set_root(root)
        set_choice_text(page.search_tree.choice, "Tree results")
        page.search_input.setText("file_")
        page.start_search()
        wait_for(
            lambda: (
                not page.search_is_running
                and page.search_tree.thread is None
                and isinstance(page.tree.model(), SearchTreeModel)
            )
        )
        model = page.tree.model()
        self.assertTrue(page.quick_access.isHidden())
        page.tree.setCurrentIndex(model.file_index(paths[0]))
        wait_for(lambda: not page.preview_is_running)
        self.window.open_quick_look_from_pane(page)
        dialog = self.window.quick_look_dialog
        wait_for(lambda: dialog.session.thread is None)
        self.assertEqual(dialog.path, paths[0])
        dialog.reject()
        wait_for(lambda: self.window.quick_look_dialog is None)
        page.tree.selectionModel().select(
            model.file_index(paths[1]),
            QItemSelectionModel.SelectionFlag.Select
            | QItemSelectionModel.SelectionFlag.Rows,
        )
        self.assertEqual(set(page.selected_paths()), set(paths))
        set_choice_text(page.search_tree.choice, "List results")
        self.assertIs(page.tree.model(), page.search_results)
        wait_for(lambda: not page.search_tree.restore_timer.isActive())
        self.assertEqual(set(page.selected_paths()), set(paths))
        set_choice_text(page.search_tree.choice, "Tree results")
        wait_for(
            lambda: (
                page.search_tree.thread is None
                and isinstance(page.tree.model(), SearchTreeModel)
            )
        )
        model = page.tree.model()
        parent = model.parent(model.file_index(paths[0]))
        page.tree.setCurrentIndex(parent)
        self.assertTrue(page.has_virtual_selection)
        self.assertFalse(page.mutations_available())
        self.assertFalse(page.new_file_button.isEnabled())
        with patch("ui.real_explorer.QInputDialog.getText") as request:
            page.create_new_file()
            request.assert_not_called()
        page.file_commands.copy_paths()
        self.assertEqual(APP.clipboard().text(), str(paths[0].parent))
        self.assertTrue(paths[0].exists())
        page.jump_to_item(str(paths[0]))
        wait_for(lambda: not page.search_view_active)
        wait_for(lambda: page.current_preview_path == paths[0])
        self.assertFalse(page.quick_access.isHidden())

    def test_new_search_discards_running_old_projection_and_closes_cleanly(self):
        from real.search_tree import SearchTreeModel, search_records
        from ui.i18n import set_choice_text

        page = self.window.real_page
        first, second = self.base / "first", self.base / "second"
        first.mkdir()
        second.mkdir()
        (first / "file_old.txt").touch()
        latest = second / "file_latest.txt"
        latest.touch()
        started = threading.Event()

        def delayed(database_path, root, *, cancelled):
            started.set()
            cancelled.wait(0.1)
            yield from search_records(database_path, root, cancelled=cancelled)

        with patch("ui.search_tree.search_records", side_effect=delayed):
            page.set_root(first)
            page.search_input.setText("file_")
            set_choice_text(page.search_tree.choice, "Tree results")
            page.start_search()
            wait_for(started.is_set)
            wait_for(lambda: not page.search_is_running)
            page.clear_search()
            page.set_root(second)
            page.search_input.setText("file_")
            page.start_search()
            wait_for(
                lambda: (
                    not page.search_is_running
                    and page.search_tree.thread is None
                    and isinstance(page.tree.model(), SearchTreeModel)
                    and page.tree.model().file_index(latest).isValid()
                )
            )
            self.assertEqual(page.tree.model().root, second)
            self.assertEqual(page.search_results.total_count, 1)
            page.search_tree.updated(final=True)
            page.search_tree.request()
            self.window.close()
            wait_for(lambda: not self.window.isVisible())
            self.assertIsNone(page.search_tree.thread)

    def test_main_window_waits_for_comparison_projection_shutdown(self):
        from ui.result_tree import ComparisonTreeDialog

        root = self.base / "comparison_close"
        root.mkdir()
        (root / "file.txt").touch()
        before = build_snapshot(root)
        self.addCleanup(before.close)
        source = compare_snapshots(before, before, include_unchanged=True)
        self.addCleanup(source.close)
        dialog = ComparisonTreeDialog(source, "snapshot", self.window)
        dialog.show()
        self.window.close()
        wait_for(lambda: not self.window.isVisible() and dialog.thread is None)
        self.assertIsNone(dialog.store)

    def test_operation_progress_counts_real_bytes_and_unknown_directory_totals(self):
        from file_operations import FileOperationTask

        root = self.base / "bytes"
        root.mkdir()
        source = root / "large.bin"
        source.write_bytes(b"x" * (3 * 1024**2 + 7))
        destination = root / "out"
        destination.mkdir()
        seen = []
        changes, errors = FileOperationTask(
            "copy", sources=[source], destination=destination
        ).run(progress_details=seen.append)
        self.assertFalse(errors)
        self.assertEqual(len(changes), 1)
        self.assertEqual(seen[-1].bytes_done, source.stat().st_size)
        self.assertEqual(seen[-1].bytes_total, source.stat().st_size)
        self.assertEqual(seen[-1].completed, 1)
        self.assertGreater(len(seen), 4)
        folder = root / "folder"
        folder.mkdir()
        (folder / "a").write_bytes(b"abc")
        seen.clear()
        FileOperationTask("copy", sources=[folder], destination=destination).run(
            progress_details=seen.append
        )
        self.assertIsNone(seen[-1].bytes_total)
        self.assertEqual(seen[-1].bytes_done, 3)

    def test_mid_file_cancellation_preserves_partial_output_and_pending_sources(self):
        from file_operations import FileOperationTask

        source = self.base / "large.bin"
        source.write_bytes(b"x" * (4 * 1024**2))
        pending = self.base / "pending.txt"
        pending.write_text("pending")
        destination = self.base / "out"
        destination.mkdir()
        cancelled = threading.Event()

        def stop(value):
            if value.bytes_done >= 1024**2:
                cancelled.set()

        task = FileOperationTask(
            "copy",
            sources=[source, pending],
            destination=destination,
            cancelled=cancelled,
        )
        changes, errors = task.run(progress_details=stop)
        self.assertEqual(changes, [])
        self.assertTrue(errors)
        self.assertEqual(
            [item.status for item in task.outcomes], ["cancelled", "cancelled"]
        )
        self.assertTrue(source.exists())
        self.assertTrue(pending.exists())
        self.assertFalse((destination / pending.name).exists())
        self.assertTrue(
            0 < (destination / source.name).stat().st_size < source.stat().st_size
        )

    def failed_copy(self, source, destination):
        from file_operations import FileOperationTask

        with patch.object(
            FileOperationTask, "_copy", side_effect=PermissionError("Temporary failure")
        ):
            task = FileOperationTask("copy", sources=[source], destination=destination)
            changes, errors = task.run()
        self.assertFalse(changes)
        self.assertTrue(errors)
        return task.outcomes[0]

    def test_retry_revalidates_changed_source_existing_target_and_parent_identity(self):
        from file_operations import FileOperationTask

        source = self.base / "source.txt"
        source.write_text("source")
        destination = self.base / "out"
        destination.mkdir()
        failed = self.failed_copy(source, destination)
        source.write_text("changed")
        changes, errors = FileOperationTask(
            "copy", sources=[source], destination=destination, retry_items=(failed,)
        ).run()
        self.assertFalse(changes)
        self.assertTrue(errors)
        self.assertFalse((destination / source.name).exists())
        failed = self.failed_copy(source, destination)
        target = destination / source.name
        target.write_text("preserve")
        changes, errors = FileOperationTask(
            "copy", sources=[source], destination=destination, retry_items=(failed,)
        ).run()
        self.assertFalse(changes)
        self.assertTrue(errors)
        self.assertEqual(target.read_text(), "preserve")
        target.unlink()
        destination.rename(self.base / "old_destination")
        destination.mkdir()
        changes, errors = FileOperationTask(
            "copy", sources=[source], destination=destination, retry_items=(failed,)
        ).run()
        self.assertFalse(changes)
        self.assertTrue(errors)
        self.assertFalse((destination / source.name).exists())

    def test_retry_only_failed_items_preserves_history_and_separate_undo_steps(self):
        from file_operations import FileConflictPolicy, FileOperationTask

        root = self.base / "retry"
        root.mkdir()
        a, b = root / "a.txt", root / "b.txt"
        a.write_text("a")
        b.write_text("b")
        destination = root / "out"
        destination.mkdir()
        page = self.window.real_page
        page.set_root(root)
        original = FileOperationTask._copy

        def fail_one(task, path):
            if path == a:
                raise PermissionError("Temporary failure")
            return original(task, path)

        with (
            patch.object(FileOperationTask, "_copy", fail_one),
            patch("ui.real_explorer.show_error"),
        ):
            page._start_file_operation("copy", sources=[a, b], destination=destination)
            wait_for(lambda: not page.operation_is_running)
        failed = [
            item for item in page.operation_results.items if item.status == "failed"
        ]
        self.assertEqual(len(failed), 1)
        self.assertEqual(len(page.undo_stack), 1)
        self.assertTrue(page.retry_failed_items(failed, FileConflictPolicy.STOP))
        wait_for(lambda: not page.operation_is_running)
        self.assertEqual(
            sorted(p.name for p in destination.iterdir()), ["a.txt", "b.txt"]
        )
        self.assertEqual(len(page.undo_stack), 2)
        page.undo_last_operation()
        wait_for(lambda: not page.operation_is_running)
        self.assertFalse((destination / a.name).exists())
        self.assertTrue((destination / b.name).exists())
        page.undo_last_operation()
        wait_for(lambda: not page.operation_is_running)
        self.assertFalse((destination / b.name).exists())
        self.assertEqual(a.read_text(), "a")
        self.assertEqual(b.read_text(), "b")

    def test_retry_is_unavailable_for_transactions_and_read_only_mode(self):
        from file_operations import FileConflictPolicy
        from ui.operation_results import OperationResultsDialog
        from write_policy import policy

        source = self.base / "a"
        source.touch()
        destination = self.base / "out"
        destination.mkdir()
        failed = self.failed_copy(source, destination)
        page = self.window.real_page
        page.set_root(self.base)
        page.operation_results.reset_operation("plan", 1)
        page.operation_results.append_items([failed])
        page.operation_results.finish()
        self.assertFalse(page.retry_failed_items([failed], FileConflictPolicy.RENAME))
        page.operation_results.action = "copy"
        policy.set_read_only(True)
        dialog = OperationResultsDialog(page)
        dialog.table.selectRow(0)
        dialog.refresh()
        self.assertFalse(dialog.retry.isEnabled())
        self.assertFalse(page.retry_failed_items([failed], FileConflictPolicy.RENAME))
        self.assertIsNone(page.operation_thread)
        self.assertFalse((destination / source.name).exists())
        dialog.reject()
        dialog.deleteLater()

    def test_large_selection_is_batched_cancellable_and_keeps_folder_scope(self):
        from PySide6.QtCore import QEvent, Qt, QTimer
        from PySide6.QtGui import QKeyEvent

        root = self.base / "selection"
        (root / "nested").mkdir(parents=True)
        for n in range(2400):
            (root / "nested" / f"file_{n:04}.txt").touch()
        (root / "outside.txt").touch()
        page = self.window.real_page
        page.set_root(root)
        target = root / "nested/file_0000.txt"
        page.file_revealer.start(target)
        wait_for(lambda: page.current_preview_path == target)
        wait_for(lambda: not page.preview_is_running)
        page.file_commands.select_all()
        self.assertTrue(page.file_commands.selection_timer.isActive())
        self.assertFalse(page.mutations_available())
        page.file_commands.eventFilter(
            page.tree,
            QKeyEvent(
                QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier
            ),
        )
        self.assertFalse(page.file_commands.selection_timer.isActive())
        ticks = []
        timer = QTimer()
        timer.setInterval(5)
        timer.timeout.connect(lambda: ticks.append(True))
        timer.start()
        page.file_commands.select_all()
        wait_for(lambda: not page.file_commands.selection_timer.isActive())
        timer.stop()
        self.assertEqual(len(page.selected_paths()), 2400)
        self.assertTrue(
            all(path.parent == target.parent for path in page.selected_paths())
        )
        self.assertGreater(len(ticks), 5)
        page.tree.clearSelection()
        self.assertEqual(page.selected_paths(), [])

    def test_directory_sort_cache_revalidates_names_and_reloads_metadata(self):
        from real.directory_index import is_hidden
        from ui.i18n import set_choice_text

        root = self.base / "sorting"
        root.mkdir()
        (root / "a.txt").write_bytes(b"a")
        (root / "b.png").write_bytes(b"12345")
        (root / "folder").mkdir()
        page = self.window.real_page
        page.set_root(root)
        wait_for(lambda: page.model.root.inventory is not None)
        with patch("real.directory_index.is_hidden", wraps=is_hidden) as hidden:
            page.sort_order.setCurrentIndex(1)
            wait_for(lambda: not page.model.root.fetch_pending)
            self.assertEqual(hidden.call_count, 0)
        (root / "a.txt").write_bytes(b"x" * 20)
        page.sort_field.setCurrentIndex(2)
        wait_for(lambda: not page.model.root.fetch_pending)
        self.assertEqual(
            [e.size for e in page.model.root.inventory if not e.is_directory], [20, 5]
        )
        (root / "new.txt").touch()
        page.sort_field.setCurrentIndex(0)
        wait_for(lambda: not page.model.root.fetch_pending)
        self.assertIn("new.txt", [e.name for e in page.model.root.inventory])
        for column in range(4):
            for order in range(2):
                for group in ("None", "Type"):
                    page.sort_field.setCurrentIndex(column)
                    page.sort_order.setCurrentIndex(order)
                    set_choice_text(page.group_field, group)
                    wait_for(lambda: not page.model.root.fetch_pending)
                    source = page.model.index(0, 0)
                    parent = page.browse_model.mapFromSource(source)
                    visible = [
                        page.browse_model.path_from_index(
                            page.browse_model.index(n, 0, parent)
                        )
                        for n in range(page.browse_model.rowCount(parent))
                    ]
                    self.assertEqual(
                        visible, [entry.path for entry in page.model.root.inventory]
                    )


if __name__ == "__main__":
    unittest.main()
