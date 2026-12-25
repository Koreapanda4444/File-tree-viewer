from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QMessageBox

from application_paths import data_directory, prepare_data_directory
from branding import set_windows_application_id
from ui.data_migration import import_previous_data
from ui.window import MainWindow
from version import __version__


def verify_exploration(app, window):
    import tempfile
    import zipfile

    from PySide6.QtGui import QImage, QPainter, QPdfWriter

    from archive import extract_members
    from disk_usage import FolderSizeCache
    from ui.archive_browser import ArchiveDialog
    from ui.folder_size import FolderSizeDialog
    from ui.quick_look import QuickLookDialog

    def wait(condition, stage="worker cleanup"):
        deadline = time.monotonic() + 20
        while not condition() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.002)
        if not condition():
            raise RuntimeError("Exploration verification timed out: " + stage)

    errors, dialogs = [], []
    original_hook = sys.excepthook
    sys.excepthook = lambda kind, value, traceback: errors.append(str(value))
    temporary = tempfile.TemporaryDirectory(prefix="ftv-exploration-")
    try:
        root = Path(temporary.name).resolve()
        (root / "text.txt").write_text("Quick Look 한글", encoding="utf-8")
        (root / "binary.bin").write_bytes(b"\0\1\2")
        image = QImage(80, 40, QImage.Format.Format_RGB32)
        image.fill(0xFF3B7957)
        if not image.save(str(root / "image.png")):
            raise RuntimeError("PNG encoder is missing")
        writer = QPdfWriter(str(root / "document.pdf"))
        painter = QPainter(writer)
        painter.drawText(100, 200, "PDF Quick Look")
        painter.end()
        del painter, writer
        with zipfile.ZipFile(root / "자료.zip", "w") as archive:
            archive.write(root / "text.txt", "folder/text.txt")
            archive.writestr("empty/", "")
        archive = ArchiveDialog(root / "자료.zip", window)
        dialogs.append(archive)
        archive.show()
        wait(lambda: archive.thread is None, "ZIP indexing")
        if archive.archive is None:
            raise RuntimeError(archive.status.text())
        archive.navigate("folder")
        archive.request_preview("folder/text.txt")
        wait(lambda: archive.preview_thread is None, "ZIP preview")
        if archive.preview.toPlainText() != "Quick Look 한글":
            raise RuntimeError("ZIP content preview failed")
        extract_members(archive.archive, [""], root / "extracted")
        if (root / "extracted/folder/text.txt").read_text(
            encoding="utf-8"
        ) != "Quick Look 한글":
            raise RuntimeError("ZIP extraction failed")
        archive.reject()
        for name in ("text.txt", "binary.bin", "image.png", "document.pdf"):
            look = QuickLookDialog(root / name, window)
            dialogs.append(look)
            look.show()
            wait(
                lambda current=look: current.session.thread is None,
                "Quick Look: " + name,
            )
            if look.session.result is None:
                raise RuntimeError(look.status.text())
            if name.endswith((".png", ".pdf")) and look.session.result.image is None:
                raise RuntimeError("Packaged image/PDF decoder is missing")
            look.reject()
        folder = FolderSizeDialog(
            root / "extracted", FolderSizeCache(), window, summary=True
        )
        dialogs.append(folder)
        folder.show()
        wait(lambda: folder.thread is None, "folder structure summary")
        if (
            folder.result is None
            or not folder.result.complete
            or folder.result.files != 1
        ):
            raise RuntimeError("Packaged folder inspection failed")
        folder.reject()
        if folder.result.maximum_folder_depth < 1 or not folder.result.extensions:
            raise RuntimeError("Packaged subtree summary failed")
        verify_final_features(app, window, root, wait, dialogs)
        page = window.real_page
        if not page.set_root(root):
            raise RuntimeError("Tree fixture root failed")
        for mode in ("Tree Focus", "Compact", "Explorer", "Tree Focus"):
            if not page.explorer_layout.set_mode(mode):
                raise RuntimeError("Packaged explorer layout failed")
        page.jump_to_item(str(Path(temporary.name) / "extracted/folder/text.txt"))
        wait(
            lambda: page.current_preview_path == root / "extracted/folder/text.txt",
            "tree path reveal",
        )
        wait(lambda: not page.preview_is_running, "tree selection preview")
        if page.model.root_path != root:
            raise RuntimeError("Path reveal changed the explorer root")
        if not page.tree_navigation.start(2, path=root):
            raise RuntimeError("Packaged bounded tree expansion failed")
        wait(lambda: not page.tree_navigation.running, "bounded tree expansion")
        if not window.real_workspace.set_dual(True):
            raise RuntimeError("Tree dual-pane mode failed")
        if any(
            p.navigation_splitter.widget(0).isHidden()
            for p in window.real_workspace.panes
        ):
            raise RuntimeError("Dual-pane trees disappeared")
        window.real_workspace.right.explorer_layout.set_mode("Tree Focus")
        window.real_workspace.set_dual(False)
        page.set_root(None)
        if errors:
            raise RuntimeError("; ".join(errors))
    finally:
        for dialog in dialogs:
            dialog.reject()
            session = getattr(dialog, "session", None)
            wait(
                lambda d=dialog, s=session: (
                    vars(d).get("thread") is None
                    and vars(d).get("preview_thread") is None
                    and (s is None or s.thread is None)
                )
            )
            dialog.deleteLater()
        app.processEvents()
        sys.excepthook = original_hook
        temporary.cleanup()


def verify_final_features(app, window, root, wait, dialogs):
    from file_operations import FileConflictPolicy, FileOperationTask
    from real.search_tree import SearchTreeModel
    from snapshot import build_snapshot
    from snapshot_compare import compare_snapshots
    from ui.result_tree import ComparisonTreeDialog
    from write_policy import ReadOnlyError

    before = build_snapshot(root / "extracted")
    after = comparison = None
    try:
        (root / "extracted/added.txt").write_text("comparison", encoding="utf-8")
        after = build_snapshot(root / "extracted")
        comparison = compare_snapshots(before, after, include_unchanged=True)
        dialog = ComparisonTreeDialog(comparison, "snapshot", window)
        dialogs.append(dialog)
        dialog.show()
        wait(lambda: dialog.thread is None, "comparison hierarchy")
        row = (
            dialog.store.database.execute(
                "SELECT status FROM nodes WHERE path='added.txt'"
            ).fetchone()
            if dialog.store
            else None
        )
        if row != ("created",):
            raise RuntimeError("Packaged comparison tree failed")
        dialog.reject()
    finally:
        if comparison is not None:
            comparison.close()
        if after is not None:
            after.close()
        before.close()
    destination = root / "verification-copy"
    destination.mkdir()
    source = root / "text.txt"
    target = destination / source.name
    target.write_text("conflict", encoding="utf-8")
    failed = FileOperationTask(
        "copy",
        sources=[source],
        destination=destination,
        conflict_policy=FileConflictPolicy.STOP,
    )
    changes, errors = failed.run()
    if changes or not errors or not failed.outcomes[0].source_signature:
        raise RuntimeError("Packaged retry evidence failed")
    target.unlink()
    progress = []
    retry = FileOperationTask(
        "copy",
        sources=[source],
        destination=destination,
        retry_items=(failed.outcomes[0],),
    )
    changes, errors = retry.run(progress_details=progress.append)
    if errors or len(changes) != 1 or progress[-1].bytes_done != source.stat().st_size:
        raise RuntimeError("Packaged transfer progress/retry failed")
    protected = root / "verification-read-only"
    protected.mkdir()
    if not window.set_read_only(True):
        raise RuntimeError("Packaged read-only transition failed")
    try:
        try:
            FileOperationTask("copy", sources=[source], destination=protected).run()
        except ReadOnlyError:
            pass
        else:
            raise RuntimeError("Packaged read-only transfer was not blocked")
    finally:
        window.set_read_only(False)
    page = window.real_page
    page.set_root(root)
    page.search_tree.choice.setCurrentIndex(1)
    page.search_input.setText("text")
    page.start_search()
    wait(
        lambda: (
            not page.search_is_running
            and page.search_tree.thread is None
            and isinstance(page.tree.model(), SearchTreeModel)
        ),
        "hierarchical search",
    )
    model = page.tree.model()
    index = model.file_index(source)
    if not index.isValid() or model.path_from_index(model.parent(index)) is not None:
        raise RuntimeError("Packaged search hierarchy path safety failed")
    page.tree.setCurrentIndex(model.parent(index))
    if not page.has_virtual_selection or page.new_file_button.isEnabled():
        raise RuntimeError("Packaged virtual-parent write guard failed")
    from dataclasses import replace

    from ui.i18n import tr

    original_language = window.preferences.language
    selection = page.tree.selectionModel()
    root_node = page.model.root
    virtual_root = window.virtual_page.model.root
    plan = window.plan_page.plan
    try:
        for language in ("ko", "en", "ko", "en"):
            window.apply_preferences(replace(window.preferences, language=language))
            app.processEvents()
            if (
                page.tree.model() is not model
                or page.tree.selectionModel() is not selection
                or page.model.root is not root_node
                or window.virtual_page.model.root is not virtual_root
                or window.plan_page.plan is not plan
                or page.new_file_button.text() != str(tr("New File"))
                or not page.has_virtual_selection
            ):
                raise RuntimeError("Packaged live language/state preservation failed")
    finally:
        window.apply_preferences(
            replace(window.preferences, language=original_language)
        )
    if (
        window.workspace_header.icon.width() != 48
        or window.workspace_header.icon.pixmap().isNull()
    ):
        raise RuntimeError("Packaged header icon failed")
    page.clear_search()
    app.processEvents()


def main() -> int:
    parser = argparse.ArgumentParser(description="File Tree Viewer desktop application")
    parser.add_argument(
        "--verify-startup",
        action="store_true",
        help="run the isolated packaging startup check",
    )
    parser.add_argument("--verification-report", type=Path, help=argparse.SUPPRESS)
    options, qt_arguments = parser.parse_known_args()
    if options.verify_startup:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    set_windows_application_id()
    app = QApplication([sys.argv[0], *qt_arguments])
    app.setApplicationVersion(__version__)
    app.setApplicationName("FileTreeViewer")
    app.setOrganizationName("FileTreeViewer")
    try:
        prepare_data_directory()
    except OSError as error:
        QMessageBox.critical(
            None,
            "Portable data folder is not writable",
            f"File Tree Viewer could not write to:\n{data_directory()}\n\nMove the entire program folder to a writable location, then try again.\n\n{error}",
        )
        return 1
    if not options.verify_startup:
        import_previous_data(startup=True)
    window = MainWindow()
    window.show()
    if options.verify_startup:
        try:
            if window.windowIcon().isNull():
                raise RuntimeError("Application icon is missing")
            app.processEvents()
            for index in range(window.tabs.count()):
                window.tabs.setCurrentIndex(index)
                app.processEvents()
            window.tabs.setCurrentIndex(0)
            if not window.real_workspace.set_dual(True):
                raise RuntimeError("Dual pane initialization failed")
            window.real_workspace.focus_other()
            if not window.set_read_only(True) or not window.set_read_only(False):
                raise RuntimeError("Read-only mode transition failed")
            window.real_workspace.set_dual(False)
            verify_exploration(app, window)
            window.close()
            deadline = time.monotonic() + 30
            while window.isVisible() and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.005)
            if window.isVisible():
                raise RuntimeError("Application shutdown timed out")
            return 0
        except (OSError, RuntimeError, ValueError, TypeError, AttributeError) as error:
            if options.verification_report is not None:
                import traceback

                options.verification_report.write_text(
                    traceback.format_exc(), encoding="utf-8"
                )
            if sys.stderr is not None:
                print(str(error), file=sys.stderr)
            return 1
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
