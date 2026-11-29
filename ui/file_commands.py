from __future__ import annotations

from PySide6.QtCore import (
    QEvent,
    QItemSelection,
    QItemSelectionModel,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    Qt,
    QTimer,
)
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QAbstractItemView, QApplication, QMenu

from fs_ops import require_unchanged
from fs_paths import normalized_path
from real.file_clipboard import file_mime, path_reference_mime, read_file_mime
from ui.external_open import open_external
from ui.i18n import tr
from write_policy import policy, writes_allowed


class FileCommands(QObject):
    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.pending_cut_token = None
        self.actions = {}
        self.has_files = False
        self.disposed = False
        self.selection_timer = QTimer(self)
        self.selection_view = None
        self.selection_timer.setInterval(5)
        self.selection_timer.timeout.connect(self.continue_select_all)
        page.model.modelAboutToBeReset.connect(self.stop)
        for name, shortcut, callback in (
            ("Copy", "Ctrl+C", lambda: self.copy(False)),
            ("Cut", "Ctrl+X", lambda: self.copy(True)),
            ("Paste", "Ctrl+V", self.paste),
        ):
            self.bind(name, shortcut, callback)
        for name, shortcut, callback in (
            ("Rename", "F2", lambda: page.rename_selected()),
            ("Delete", "Delete", lambda: page.delete_selected()),
            ("Select All", "Ctrl+A", self.select_all),
            ("Search", "Ctrl+F", self.focus_search),
            ("Refresh", "F5", lambda: page.refresh_root()),
            ("Undo", "Ctrl+Z", lambda: page.undo_last_operation()),
            ("Open", "Return", self.open_selected),
        ):
            self.bind(
                name,
                shortcut,
                lambda checked=False, command=callback: self.dispatch(command),
            )
        self.bind("Quick Look", "", page.quick_look_requested.emit)
        QApplication.clipboard().dataChanged.connect(self.clipboard_changed)
        page.transfer_completed.connect(self.completed)
        self.clipboard_changed()
        for view in self.views:
            view.installEventFilter(self)
            view.viewport().installEventFilter(self)
            view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            view.customContextMenuRequested.connect(
                lambda point, target=view: self.show_context(target, point)
            )

    def eventFilter(self, watched, event):
        if self.selection_timer.isActive() and (
            event.type() == QEvent.Type.MouseButtonPress
            or (
                event.type() == QEvent.Type.KeyPress
                and event.key()
                in (
                    Qt.Key.Key_Escape,
                    Qt.Key.Key_Up,
                    Qt.Key.Key_Down,
                    Qt.Key.Key_Left,
                    Qt.Key.Key_Right,
                )
            )
        ):
            self.stop()
            self.page.status_changed.emit(
                tr("Selection cancelled; selected items are preserved")
            )
            if (
                event.type() == QEvent.Type.KeyPress
                and event.key() == Qt.Key.Key_Escape
            ):
                return True
        if (
            event.type() == QEvent.Type.KeyPress
            and event.key() == Qt.Key.Key_Space
            and not event.modifiers()
        ):
            view = next((v for v in self.views if watched in (v, v.viewport())), None)
            if (
                view is not None
                and view.state() != QAbstractItemView.State.EditingState
            ):
                if not event.isAutoRepeat():
                    self.actions["Quick Look"].trigger()
                return True
        return False

    @property
    def views(self):
        return self.page.tree, self.page.folder_view, self.page.folder_icons

    def bind(self, name, shortcut, callback):
        action = QAction(tr(name), self)
        action.setShortcut(shortcut)
        action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        action.triggered.connect(callback)
        for view in self.views:
            view.addAction(action)
        self.actions[name] = action
        return action

    def copy(self, cut=False):
        if cut and not writes_allowed(self.page):
            return
        if self.page.operation_is_running or self.page.search_is_running:
            return
        paths = self.page._operable_selected_paths()
        if not paths:
            return
        try:
            data = file_mime(paths, cut=cut)
        except (OSError, ValueError) as error:
            self.page._show_operation_error("Cannot copy file references", error)
            return
        QApplication.clipboard().setMimeData(data)
        self.page.status_changed.emit(
            tr(
                "{value0} {value1:,} file reference(s); paste to transfer",
                value0="Cut" if cut else "Copied",
                value1=len(paths),
            )
        )

    def paste(self, destination=None):
        if not writes_allowed(self.page):
            return
        if self.page.has_virtual_selection:
            self.page.mutations_available()
            return
        if isinstance(destination, bool):
            destination = None
        try:
            paths, cut, payload = read_file_mime(QApplication.clipboard().mimeData())
            if payload:
                for path, item in zip(paths, payload["entries"], strict=True):
                    require_unchanged(path, item["signature"])
        except (OSError, ValueError) as error:
            self.page._show_operation_error("Cannot paste files", error)
            return
        target = destination or self.page.current_directory
        token = payload["token"] if payload and cut else None
        self.transfer(
            paths,
            "move" if cut else "copy",
            target,
            cut_token=token,
            external_cut=tuple(map(str, paths)) if cut and payload is None else None,
        )

    def transfer(
        self, paths, action, destination, *, cut_token=None, external_cut=None
    ):
        page = self.page
        if not writes_allowed(page):
            return False
        if (
            action not in ("copy", "move")
            or destination is None
            or page.operation_is_running
            or page.search_is_running
        ):
            return False
        workspace = getattr(page, "workspace", None)
        if workspace is not None:
            try:
                if not workspace.validate_transfer(paths, destination):
                    return False
            except (OSError, ValueError) as error:
                page._show_operation_error(tr("Cannot transfer files"), error)
                return False
        if not page._confirm_editor_transition():
            return False
        self.pending_cut_token = cut_token
        self.pending_external_cut = external_cut
        started = page._start_file_operation(
            action, sources=paths, destination=destination
        )
        if not started:
            self.pending_cut_token = self.pending_external_cut = None
        return started

    def completed(self, action, changes):
        token, self.pending_cut_token = self.pending_cut_token, None
        external = getattr(self, "pending_external_cut", None)
        self.pending_external_cut = None
        if action != "move" or not (token or external) or not changes:
            return
        try:
            _paths, cut, payload = read_file_mime(QApplication.clipboard().mimeData())
        except ValueError:
            return
        if not cut:
            return
        if external:
            if payload is not None or tuple(map(str, _paths)) != external:
                return
            moved = {normalized_path(c.source) for c in changes if c.source}
            remaining = [path for path in _paths if normalized_path(path) not in moved]
            if remaining:
                try:
                    QApplication.clipboard().setMimeData(file_mime(remaining, cut=True))
                except OSError:
                    return
            else:
                QApplication.clipboard().clear()
            return
        if payload is None or payload["token"] != token:
            return
        moved = {
            normalized_path(change.source)
            for change in changes
            if change.source is not None
        }
        remaining = [
            item
            for item in payload["entries"]
            if normalized_path(item["path"]) not in moved
        ]
        if remaining:
            QApplication.clipboard().setMimeData(
                file_mime([], cut=True, entries=remaining)
            )
        else:
            QApplication.clipboard().clear()

    def track_clipboard_move(self, paths):
        self.pending_cut_token = self.pending_external_cut = None
        try:
            current, cut, payload = read_file_mime(QApplication.clipboard().mimeData())
        except ValueError:
            return
        if cut and {normalized_path(path) for path in paths} <= {
            normalized_path(path) for path in current
        }:
            self.pending_cut_token = payload["token"] if payload else None
            self.pending_external_cut = (
                tuple(map(str, current)) if payload is None else None
            )

    def clipboard_changed(self):
        try:
            paths, cut, _payload = read_file_mime(QApplication.clipboard().mimeData())
        except ValueError:
            paths, cut = [], False
        self.page.browse_model.cut_paths = (
            {normalized_path(path) for path in paths} if cut else set()
        )
        for view in self.views:
            view.viewport().update()
        self.has_files = bool(paths)
        self.update_actions()

    def open_selected(self):
        paths = self.page.selected_paths()
        if (
            len(paths) != 1
            or self.page.operation_is_running
            or self.page.search_is_running
        ):
            return
        path = paths[0]
        if path.is_dir() and not path.is_symlink():
            self.page.open_folder_index(self.page.tree.currentIndex())
        elif self.page._confirm_editor_transition():
            if path != self.page.current_preview_path:
                self.page._show_path(path)
            self.page.open_current_external()

    def copy_paths(self):
        paths = self.page.selected_paths()
        if not paths:
            model = self.page.tree.model()
            display_path = getattr(model, "display_path_from_index", None)
            path = display_path(self.page.tree.currentIndex()) if display_path else None
            paths = [path] if path else []
        if paths:
            QApplication.clipboard().setMimeData(path_reference_mime(paths))
            self.page.status_changed.emit(
                tr("Copied {value0:,} path(s)", value0=len(paths))
            )

    def open_with(self):
        paths = self.page.selected_paths()
        if (
            len(paths) == 1
            and not self.page.operation_is_running
            and not self.page.search_is_running
            and self.page._confirm_editor_transition()
        ):
            open_external(paths[0], self.page, choose_program=True)

    def inspect_selected(self):
        paths = self.page.selected_paths()
        if len(paths) == 1:
            self.page._update_details(paths[0])
            self.page.show_file_metadata()

    def show_context(self, view, point):
        index = view.indexAt(point)
        if index.isValid():
            if not view.selectionModel().isSelected(index):
                view.setCurrentIndex(index)
        else:
            view.selectionModel().clearSelection()
            view.setCurrentIndex(QModelIndex())
        if index.isValid() and not view.selectionModel().isSelected(index):
            return
        if not index.isValid() and view.currentIndex().isValid():
            return
        menu = self.build_menu()
        menu.exec(view.viewport().mapToGlobal(point))
        menu.deleteLater()

    def build_menu(self):
        page = self.page
        paths = page.selected_paths()
        mutable = page._operable_selected_paths()
        busy = (
            page.operation_is_running
            or page.search_is_running
            or page.has_virtual_selection
        )
        ready = not busy and page.model.root_path is not None
        menu = QMenu(page)

        def add(name, callback, enabled, *, mutation=False):
            action = menu.addAction(tr(name))
            action.setEnabled(enabled and not (mutation and policy.read_only))
            action.triggered.connect(callback)
            return action

        add("Open", self.open_selected, ready and len(paths) == 1)
        add(
            "Open With…",
            self.open_with,
            not busy and len(paths) == 1 and paths[0].is_file(),
        )
        add(
            "Quick Look",
            page.quick_look_requested.emit,
            self.actions["Quick Look"].isEnabled(),
        )
        add("Inspect Metadata", self.inspect_selected, not busy and len(paths) == 1)
        add(
            "Copy Path",
            self.copy_paths,
            bool(paths)
            or (page.search_view_active and page.tree.currentIndex().isValid()),
        )
        add(
            "Reveal selection in tree",
            page.reveal_in_tree,
            not busy and len(paths) == 1,
        )
        if len(paths) == 1 and paths[0].suffix.lower() == ".zip":
            add("Browse ZIP…", lambda: page.archive_requested.emit(paths[0]), not busy)
        add("File Hash — SHA-256…", page.hash_requested.emit, not busy and bool(paths))
        add(
            "Calculate folder size…",
            page.folder_size_requested.emit,
            not busy
            and len(paths) == 1
            and paths[0].is_dir()
            and not paths[0].is_symlink(),
        )
        add(
            "Show structure summary…",
            page.structure_requested.emit,
            not busy and page.model.root_path is not None,
        )
        navigation = menu.addMenu(tr("Tree navigation"))
        page.tree_navigation.add_actions(navigation)
        menu.addSeparator()
        add("Copy", lambda: self.copy(False), ready and bool(mutable))
        add("Cut", lambda: self.copy(True), ready and bool(mutable), mutation=True)
        target = (
            paths[0]
            if len(paths) == 1 and paths[0].is_dir() and not paths[0].is_symlink()
            else page.current_directory
        )
        add(
            "Paste Into Folder" if target != page.current_directory else "Paste",
            lambda: self.paste(target),
            ready and self.actions["Paste"].isEnabled(),
            mutation=True,
        )
        add(
            "Copy To…",
            lambda: page.transfer_selected("copy"),
            ready and bool(mutable),
            mutation=True,
        )
        add(
            "Move To…",
            lambda: page.transfer_selected("move"),
            ready and bool(mutable),
            mutation=True,
        )
        add("Rename", page.rename_selected, ready and len(mutable) == 1, mutation=True)
        add("Delete", page.delete_selected, ready and bool(mutable), mutation=True)
        staged = menu.addMenu(tr("Add to Plan"))
        for operation in ("copy", "move", "rename", "delete"):
            action = staged.addAction(tr(operation.title()) + "…")
            action.setEnabled(
                ready and bool(mutable) and (operation != "rename" or len(mutable) == 1)
            )
            action.triggered.connect(
                lambda checked=False, a=operation: page.stage_requested.emit(a)
            )
        menu.addSeparator()
        add("New File", page.create_new_file, ready, mutation=True)
        add("New Folder", page.create_new_folder, ready, mutation=True)
        add("Refresh", page.refresh_root, ready)
        return menu

    def dispatch(self, callback):
        if (
            not self.page.operation_is_running
            and not self.page.search_is_running
            and not self.page.close_requested
        ):
            callback()

    def update_actions(self):
        page = self.page
        ready = (
            not page.operation_is_running
            and not page.search_is_running
            and not page.close_requested
            and not page.has_virtual_selection
            and not self.selection_timer.isActive()
        )
        selected = page._operable_selected_paths()
        states = {
            "Copy": ready and bool(selected),
            "Cut": ready and bool(selected),
            "Paste": ready and page.model.root_path is not None and self.has_files,
            "Rename": ready and len(selected) == 1,
            "Delete": ready and bool(selected),
            "Select All": ready and page.model.root_path is not None,
            "Search": ready and page.model.root_path is not None,
            "Refresh": ready and page.model.root_path is not None,
            "Undo": ready and bool(page.undo_stack),
            "Open": ready and len(page.selected_paths()) == 1,
            "Quick Look": ready
            and len(page.selected_paths()) == 1
            and page.selected_paths()[0].is_file(),
        }
        for name, enabled in states.items():
            self.actions[name].setEnabled(
                enabled
                and not (
                    policy.read_only
                    and name in ("Cut", "Paste", "Rename", "Delete", "Undo")
                )
            )

    def focus_search(self):
        self.page.search_input.setFocus()
        self.page.search_input.selectAll()

    def select_all(self):
        if not self.page._confirm_editor_transition():
            return
        self.page.tree_navigation.cancel()
        self.page.file_revealer.stop()
        self.page.explorer_state.stop()
        self.stop()
        if self.page.model.root_path is not None:
            self.page.status_changed.emit(
                tr("Loading the current folder before selecting all items…")
            )
            self.selection_timer.start()
            self.page.update_action_buttons()

    def continue_select_all(self):
        page = self.page
        if page.close_requested or page.operation_is_running:
            self.stop()
            return
        if self.selection_view is not None:
            self.select_batch()
            return
        if page.search_view_active:
            self.begin_selection(page.tree)
            return
        root = (
            page.model.index_for_path(page.current_directory)
            if page.current_directory is not None
            else page.model.index(0, 0)
        )
        node = page.model.node_from_index(root)
        if node is None:
            self.stop()
        elif page.model.canFetchMore(root):
            page.model.fetchMore(root)
        elif not node.fetch_pending:
            if page.explorer_layout.widgets[1].isHidden():
                self.begin_selection(page.tree)
            else:
                self.begin_selection(page.folder_panel.active_view)

    def begin_selection(self, view):
        self.selection_view = view
        self.selection_model = view.model()
        self.selection_parent = QPersistentModelIndex(view.rootIndex())
        self.selection_row = 0
        self.selection_cursor = QPersistentModelIndex(
            self.selection_model.index(0, 0, view.rootIndex())
        )
        view.selectionModel().clearSelection()
        self.select_batch()

    def select_batch(self):
        view, model = self.selection_view, self.selection_model
        if view.model() is not model:
            self.stop()
            return
        batch = QItemSelection()
        if view is self.page.tree:
            cursor = QModelIndex(self.selection_cursor)
            for _ in range(128):
                if not cursor.isValid():
                    break
                if self.page._path_from_index(cursor) is not None:
                    batch.select(cursor, cursor)
                cursor = view.indexBelow(cursor)
            self.selection_cursor = QPersistentModelIndex(cursor)
            finished = not cursor.isValid()
        else:
            parent = QModelIndex(self.selection_parent)
            last = min(model.rowCount(parent), self.selection_row + 128)
            if last > self.selection_row:
                batch.select(
                    model.index(self.selection_row, 0, parent),
                    model.index(last - 1, model.columnCount(parent) - 1, parent),
                )
            self.selection_row = last
            finished = last >= model.rowCount(parent)
        view.selectionModel().select(
            batch,
            QItemSelectionModel.SelectionFlag.Select
            | QItemSelectionModel.SelectionFlag.Rows,
        )
        if finished:
            self.stop()
            self.page.status_changed.emit(
                tr(
                    "Selected {value0:,} item(s)",
                    value0=len(self.page.selected_paths()),
                )
            )
        else:
            self.page.status_changed.emit(
                tr(
                    "Selecting items… {count:,} selected; Esc cancels",
                    count=len(self.page.selected_paths()),
                )
            )

    def stop(self):
        active = self.selection_timer.isActive()
        self.selection_timer.stop()
        self.selection_view = None
        if active:
            self.page.update_action_buttons()

    def dispose(self):
        self.stop()
        if not self.disposed:
            QApplication.clipboard().dataChanged.disconnect(self.clipboard_changed)
            self.disposed = True
