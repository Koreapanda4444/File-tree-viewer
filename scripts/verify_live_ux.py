"""Icon and live-language checks with disposable roots, settings and documents."""

from __future__ import annotations

import gc
import json
import struct
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from string import Formatter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify_enhancements as support
import verify_tree_navigation as tree_support
from PySide6.QtCore import QEvent, QPersistentModelIndex, QSize, QTimer
from PySide6.QtGui import QImage
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from branding import application_icon
from ui.i18n import add_choice, choice_text, set_language, tr

APP, wait_for = support.APP, support.wait_for


class LiveUXChecks(unittest.TestCase):
    close_window = support.WindowChecks.close_window
    root = tree_support.TreeChecks.root
    load = tree_support.TreeChecks.load
    select = tree_support.TreeChecks.select

    def setUp(self):
        tree_support.TreeChecks.setUp(self)
        self.addCleanup(lambda: set_language("en"))

    def cycle(self, repetitions=3):
        for _ in range(repetitions):
            for language in ("ko", "en"):
                self.window.apply_preferences(
                    replace(self.window.preferences, language=language)
                )
                APP.processEvents()
                yield language

    def test_icon_representations_fill_canvas_and_header_supports_dpi(self):
        root = Path(__file__).resolve().parents[1]
        data = (root / "assets/app-icon.ico").read_bytes()
        reserved, kind, count = struct.unpack_from("<HHH", data)
        self.assertEqual((reserved, kind), (0, 1))
        dimensions = set()
        png = QImage(str(root / "assets/app-icon.png"))
        for index in range(count):
            width, height, _, _, planes, bits, length, offset = struct.unpack_from(
                "<BBBBHHII", data, 6 + 16 * index
            )
            size = width or 256
            self.assertEqual(size, height or 256)
            self.assertEqual((planes, bits), (1, 32))
            image = QImage.fromData(data[offset : offset + length], "PNG")
            self.assertEqual(image.size(), QSize(size, size))
            nontransparent = [
                (x, y)
                for y in range(size)
                for x in range(size)
                if image.pixelColor(x, y).alpha() > 32
            ]
            self.assertGreaterEqual(
                max(x for x, _ in nontransparent)
                - min(x for x, _ in nontransparent)
                + 1,
                size * 0.90,
            )
            dimensions.add(size)
            if size == 256:
                self.assertEqual(image, png)
        self.assertTrue({16, 20, 24, 32, 40, 48, 64, 128, 256} <= dimensions)
        icon = application_icon()
        self.assertEqual({s.width() for s in icon.availableSizes()}, dimensions)
        for ratio in (1.0, 1.25, 1.5, 2.0):
            pixmap = icon.pixmap(QSize(48, 48), ratio)
            self.assertFalse(pixmap.isNull())
            self.assertGreaterEqual(pixmap.width() / pixmap.devicePixelRatio(), 48)
        header = self.window.workspace_header
        self.assertEqual(header.icon.size(), QSize(48, 48))
        self.assertFalse(header.icon.pixmap().isNull())

    def test_widget_menu_dialog_headers_and_stable_choices_change_in_place(self):
        dialog = QDialog(self.window)
        dialog.setWindowTitle(tr("Preferences"))
        self.addCleanup(dialog.deleteLater)
        layout = QVBoxLayout(dialog)
        group = QGroupBox(tr("Details"))
        layout.addWidget(group)
        form = QFormLayout(group)
        edit = QLineEdit("Search")
        edit.setPlaceholderText(tr("Name"))
        form.addRow(tr("Name"), edit)
        button = QPushButton(tr("Copy"))
        button.setToolTip(tr("Copy Path"))
        layout.addWidget(button)
        combo = QComboBox()
        add_choice(combo, "Files", "files")
        add_choice(combo, "Folders", "folders")
        combo.setCurrentIndex(1)
        layout.addWidget(combo)
        spy = QSignalSpy(combo.currentTextChanged)
        menu = QMenu(tr("Files"), dialog)
        action = menu.addAction(tr("Copy"))
        menu_action = menu.menuAction()
        table = QTableWidget(1, 1)
        table.setHorizontalHeaderLabels([tr("Name")])
        table.setItem(0, 0, QTableWidgetItem(tr("Status")))
        layout.addWidget(table)
        tree = QTreeWidget()
        tree.setHeaderLabels([tr("Name")])
        item = QTreeWidgetItem(tree, [tr("Folder")])
        layout.addWidget(tree)
        listing = QListWidget()
        listing.addItem(QListWidgetItem(tr("Ready")))
        layout.addWidget(listing)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        layout.addWidget(buttons)
        dialog.show()
        for language in self.cycle():
            self.assertEqual(button.text(), str(tr("Copy")))
            self.assertEqual(button.toolTip(), str(tr("Copy Path")))
            self.assertEqual(dialog.windowTitle(), str(tr("Preferences")))
            self.assertEqual(group.title(), str(tr("Details")))
            self.assertEqual(form.labelForField(edit).text(), str(tr("Name")))
            self.assertEqual(edit.text(), "Search")
            self.assertEqual(edit.placeholderText(), str(tr("Name")))
            self.assertEqual(action.text(), str(tr("Copy")))
            self.assertEqual(menu_action.text(), str(tr("Files")))
            self.assertEqual(table.horizontalHeaderItem(0).text(), str(tr("Name")))
            self.assertEqual(table.item(0, 0).text(), str(tr("Status")))
            self.assertEqual(item.text(0), str(tr("Folder")))
            self.assertEqual(listing.item(0).text(), str(tr("Ready")))
            self.assertEqual(choice_text(combo), "Folders")
            self.assertEqual(combo.currentData(), "folders")
            self.assertEqual(spy.count(), 0)
            close = (
                buttons.button(QDialogButtonBox.StandardButton.Close)
                .text()
                .replace("&", "")
            )
            self.assertIn("닫기" if language == "ko" else "Close", close)
        dialog.reject()

    def test_plain_user_data_and_modified_documents_are_never_translated(self):
        labels = [
            QLabel(value)
            for value in (
                "Search",
                "검색",
                "Ready",
                "Root: {value0}",
                "/Search/검색.txt",
            )
        ]
        edit = QPlainTextEdit()
        edit.setPlainText("Search\n검색\n{value0}")
        edit.document().setModified(True)
        readonly = QPlainTextEdit()
        readonly.setReadOnly(True)
        readonly.setPlainText("Search")
        current = QLabel(tr("Search"))
        current.clear()
        for _ in self.cycle(5):
            self.assertEqual(
                [label.text() for label in labels],
                ["Search", "검색", "Ready", "Root: {value0}", "/Search/검색.txt"],
            )
            self.assertEqual(edit.toPlainText(), "Search\n검색\n{value0}")
            self.assertTrue(edit.document().isModified())
            self.assertEqual(readonly.toPlainText(), "Search")
            self.assertEqual(current.text(), "")
        for widget in (*labels, edit, readonly, current):
            widget.deleteLater()

    def test_real_expansion_selection_unsaved_edit_and_working_undo_survive(self):
        root = self.root("Search")
        page = self.load(root)
        path = root / "src/main.py"
        destination = self.base / "copy"
        destination.mkdir()
        self.assertTrue(page.file_commands.transfer([path], "copy", destination))
        wait_for(lambda: not page.operation_is_running)
        self.select(path)
        model = page.tree.model()
        selection = page.tree.selectionModel()
        expanded = QPersistentModelIndex(page.tree.currentIndex().parent())
        undo = list(page.undo_stack)
        reset = QSignalSpy(page.model.modelReset)
        page.preview.setPlainText("Search\nunsaved 한국어")
        page.preview.document().setModified(True)
        try:
            for _ in self.cycle(5):
                self.assertIs(page.tree.model(), model)
                self.assertIs(page.tree.selectionModel(), selection)
                self.assertTrue(expanded.isValid())
                self.assertTrue(page.tree.isExpanded(expanded))
                self.assertEqual(page.selected_paths(), [path])
                self.assertEqual(page.model.root_path, root)
                self.assertEqual(page.preview.toPlainText(), "Search\nunsaved 한국어")
                self.assertTrue(page.preview.document().isModified())
                self.assertEqual(page.undo_stack, undo)
                self.assertEqual(reset.count(), 0)
                self.assertEqual(page.navigation_tabs.bar.tabText(0), "Search")
        finally:
            page.preview.document().setModified(False)
        page.undo_last_operation()
        wait_for(lambda: not page.operation_is_running)
        self.assertFalse((destination / path.name).exists())
        self.assertTrue(path.exists())

    def test_dual_pane_search_results_tabs_filters_and_hidden_settings_survive(self):
        from real.search_tree import SearchTreeModel

        workspace = self.window.real_workspace
        left = self.load(self.root("left"), workspace.left)
        workspace.set_dual(True)
        right = self.load(self.root("right"), workspace.right)
        workspace.activate(right)
        left.show_hidden.setChecked(True)
        wait_for(lambda: not left.model.root.fetch_pending)
        right.show_hidden.setChecked(False)
        right.search_tree.choice.setCurrentIndex(1)
        right.search_input.setText("main")
        right.start_search()
        wait_for(
            lambda: (
                not right.search_is_running
                and right.search_tree.thread is None
                and isinstance(right.tree.model(), SearchTreeModel)
            )
        )
        path = right.model.root_path / "src/main.py"
        index = right.tree.model().file_index(path)
        right.tree.setCurrentIndex(index)
        wait_for(lambda: not right.preview_is_running)
        model = right.tree.model()
        root = right.model.root
        rows = right.search_results.total_count
        history = tuple(right.history.paths)
        for _ in self.cycle(5):
            self.assertTrue(workspace.dual)
            self.assertIs(self.window.real_page, right)
            self.assertIs(right.tree.model(), model)
            self.assertIs(right.model.root, root)
            self.assertEqual(right.search_results.total_count, rows)
            self.assertEqual(right.search_input.text(), "main")
            self.assertEqual(right.selected_paths(), [path])
            self.assertEqual(tuple(right.history.paths), history)
            self.assertTrue(left.show_hidden.isChecked())
            self.assertFalse(right.show_hidden.isChecked())

    def test_virtual_dirty_content_plan_operations_and_undo_records_survive(self):
        from planning import FilePlan
        from virtual.storage import VirtualNode, VirtualUndoRecord

        virtual = self.window.virtual_page
        node = VirtualNode(
            "Search.txt", False, parent=virtual.model.root, content="Search\n검색"
        )
        virtual.model.root.children.append(node)
        virtual._show_node(node)
        virtual.preview.setPlainText("unsaved Search\n검색")
        virtual.preview.document().setModified(True)
        virtual.workspace_dirty = True
        record = VirtualUndoRecord("create", [node])
        virtual.undo_stack.append(record)
        plan = self.window.plan_page
        plan.plan.add_create_file("Search.txt")
        plan._refresh_plan_list()
        staged = plan.plan
        operation = staged.operations[0]
        spy = QSignalSpy(plan.plan_model.modelReset)
        try:
            for _ in self.cycle(5):
                self.assertIs(virtual.model.root.children[0], node)
                self.assertEqual(node.name, "Search.txt")
                self.assertEqual(node.content, "Search\n검색")
                self.assertEqual(virtual.preview.toPlainText(), "unsaved Search\n검색")
                self.assertTrue(virtual.preview.document().isModified())
                self.assertTrue(virtual.workspace_dirty)
                self.assertIs(virtual.undo_stack[-1], record)
                self.assertIs(plan.plan, staged)
                self.assertIs(plan.plan.operations[0], operation)
                self.assertEqual(operation.target.as_posix(), "Search.txt")
                self.assertEqual(spy.count(), 0)
                self.assertIn(str(tr("Create File")), plan.plan_count.text())
        finally:
            virtual.preview.document().setModified(False)
            virtual.workspace_dirty = False
            plan.plan = FilePlan()

    def test_preferences_preview_cancel_and_saved_setting_apply_without_relaunch(self):
        from ui.preferences import PreferencesDialog

        original = self.window
        dialog = PreferencesDialog(self.window.preferences, self.window)
        dialog.show()
        dialog.language.setCurrentIndex(1)
        APP.processEvents()
        self.assertEqual(self.window.tabs.tabText(0), "실제 파일")
        self.assertEqual(dialog.windowTitle(), "환경설정")
        self.assertNotEqual(self.window.settings.value("preferences/language"), "ko")
        dialog.reject()
        APP.processEvents()
        self.assertEqual(self.window.tabs.tabText(0), "Real File System")

        def accept():
            dialog = self.window.findChild(PreferencesDialog)
            dialog.language.setCurrentIndex(1)
            dialog.accept()

        dialog.deleteLater()
        APP.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QTimer.singleShot(0, accept)
        self.window.edit_preferences()
        self.assertIs(self.window, original)
        self.assertEqual(self.window.settings.value("preferences/language"), "ko")
        self.assertEqual(self.window.preferences.language, "ko")
        self.assertEqual(self.window.tabs.tabText(0), "실제 파일")

    def test_busy_preferences_allow_language_and_preserve_worker(self):
        from ui.preferences import PreferencesDialog

        worker = object()
        self.window.real_page.operation_thread = worker
        try:

            def accept():
                dialog = self.window.findChild(PreferencesDialog)
                try:
                    self.assertFalse(dialog.hidden.isEnabled())
                    self.assertTrue(dialog.language.isEnabled())
                    dialog.language.setCurrentIndex(1)
                finally:
                    dialog.accept()

            QTimer.singleShot(0, accept)
            self.window.edit_preferences()
            self.assertIs(self.window.real_page.operation_thread, worker)
            self.assertEqual(self.window.preferences.language, "ko")
        finally:
            self.window.real_page.operation_thread = None

    def test_quick_look_and_hash_dialogs_retranslate_without_reloading_user_files(self):
        from ui.file_hash import FileHashDialog
        from ui.quick_look import QuickLookDialog

        path = self.base / "Search.txt"
        path.write_text("Search\n검색", encoding="utf-8")
        look = QuickLookDialog(path, self.window)
        look.show()
        wait_for(lambda: look.session.thread is None)
        digest = FileHashDialog([path], self.window)
        digest.show()
        digest.start()
        wait_for(lambda: digest.thread is None)
        result = look.session.result
        hashes = list(digest.results)
        read = QSignalSpy(look.session.ready)
        try:
            for _ in self.cycle():
                self.assertIs(look.session.result, result)
                self.assertEqual(look.text.toPlainText(), "Search\n검색")
                self.assertEqual(
                    look.windowTitle(), str(tr("Quick Look")) + " — " + path.name
                )
                self.assertEqual(look.external.text(), str(tr("Open externally")))
                self.assertEqual(digest.paths[0].text(), str(path))
                self.assertEqual(digest.results, hashes)
                self.assertEqual(read.count(), 0)
        finally:
            look.reject()
            digest.reject()
            wait_for(lambda: look.session.thread is None and digest.thread is None)
            look.deleteLater()
            digest.deleteLater()

    def test_command_ids_favorites_recent_and_selected_command_survive(self):
        from ui.command_palette import CommandPalette, collect_commands

        palette = CommandPalette(self.window)
        palette.show()
        before = {c.key for c in collect_commands(self.window)}
        key = "real.delete"
        palette.favorites = [key]
        palette.recent = [key]
        palette.filter_commands()
        try:
            for _ in self.cycle(5):
                self.assertEqual({c.key for c in collect_commands(self.window)}, before)
                self.assertEqual(palette.favorites, [key])
                self.assertEqual(palette.recent, [key])
                self.assertEqual(palette.selected().key, key)
                self.assertEqual(palette.run_button.text(), str(tr("Run Command")))
        finally:
            palette.reject()
            palette.deleteLater()

    def test_delayed_messages_and_status_timeout_keep_provenance(self):
        message = tr("Root: {value0}", value0="Search/{value0}/검색")
        set_language("ko")
        self.window.real_page.status_changed.emit(message)
        self.assertEqual(
            self.window.statusBar().currentMessage(), "루트: Search/{value0}/검색"
        )
        set_language("en")
        self.assertEqual(
            self.window.statusBar().currentMessage(), "Root: Search/{value0}/검색"
        )
        self.window.statusBar().showMessage(tr("Ready"), 30)
        wait_for(lambda: not self.window.statusBar().currentMessage())
        set_language("ko")
        self.assertEqual(self.window.statusBar().currentMessage(), "")

    def test_open_modal_prompts_and_choice_mappings_survive_language_change(self):
        from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

        def answer():
            dialog = APP.activeModalWidget()
            try:
                set_language("ko")
                self.assertEqual(dialog.windowTitle(), "환경설정")
                self.assertEqual(dialog.text(), "준비됨")
            finally:
                dialog.button(QMessageBox.StandardButton.Yes).click()

        QTimer.singleShot(10, answer)
        result = QMessageBox.question(self.window, tr("Preferences"), tr("Ready"))
        self.assertEqual(result, QMessageBox.StandardButton.Yes)
        set_language("en")
        choices = [tr("Copy"), tr("Move")]

        def choose():
            dialog = APP.activeModalWidget()
            try:
                set_language("ko")
                self.assertEqual(dialog.windowTitle(), "환경설정")
                self.assertEqual(dialog.labelText(), "이름")
                combo = dialog.findChild(QComboBox)
                self.assertEqual(combo.itemText(0), "복사")
                combo.setCurrentIndex(0)
            finally:
                dialog.accept()

        QTimer.singleShot(10, choose)
        selected, accepted = QInputDialog.getItem(
            self.window, tr("Preferences"), tr("Name"), choices, 1, False
        )
        self.assertTrue(accepted)
        self.assertEqual(choices.index(selected), 0)
        set_language("en")

        def cancel_file():
            dialog = APP.activeModalWidget()
            try:
                set_language("ko")
                self.assertEqual(dialog.windowTitle(), "환경설정")
            finally:
                dialog.reject()

        QTimer.singleShot(10, cancel_file)
        self.assertEqual(
            QFileDialog.getOpenFileName(
                self.window,
                tr("Preferences"),
                str(self.base),
                options=QFileDialog.Option.DontUseNativeDialog,
            ),
            ("", ""),
        )

    def test_moved_tabs_deleted_items_and_literal_replacements_are_safe(self):
        tabs = QTabWidget()
        first = QWidget()
        second = QWidget()
        tabs.addTab(first, tr("File"))
        tabs.addTab(second, "Search")
        tabs.tabBar().moveTab(0, 1)
        table = QTableWidget(1, 1)
        table.setItem(0, 0, QTableWidgetItem(tr("Name")))
        table.clear()
        label = QLabel(tr("Ready"))
        label.setText("Search")
        for _ in self.cycle(5):
            self.assertEqual(tabs.tabText(tabs.indexOf(first)), str(tr("File")))
            self.assertEqual(tabs.tabText(tabs.indexOf(second)), "Search")
            self.assertEqual(label.text(), "Search")
        table.deleteLater()
        tabs.deleteLater()
        label.deleteLater()
        APP.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        gc.collect()
        set_language("ko")
        set_language("en")

    def test_catalog_placeholders_and_language_docs_are_consistent(self):
        root = Path(__file__).resolve().parents[1]
        catalog = json.loads(
            (root / "ui/translations/ko.json").read_text(encoding="utf-8")
        )
        formatter = Formatter()
        for source, target in catalog.items():
            fields = lambda value: {
                n for _, n, _, _ in formatter.parse(value) if n is not None
            }
            self.assertEqual(fields(source), fields(target), source)
        for name in (
            "docs/portable.md",
            "docs/ko/portable.md",
            "docs/usage.md",
            "docs/ko/usage.md",
        ):
            text = (root / name).read_text(encoding="utf-8")
            self.assertNotIn("restart required", text.lower())
            self.assertNotIn("언어 변경 후에는 앱을 재시작", text)


if __name__ == "__main__":
    unittest.main()
