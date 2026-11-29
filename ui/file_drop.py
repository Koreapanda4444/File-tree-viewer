from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QAbstractItemView, QMenu

from fs_ops import require_unchanged
from fs_paths import is_link_stat
from real.file_clipboard import read_file_mime
from ui.i18n import tr
from write_policy import policy, writes_allowed


class FileDropController(QObject):
    def __init__(self, page, commands):
        super().__init__(page)
        self.page, self.commands = page, commands
        self.views = commands.views
        self.targets = tuple((view.viewport(), view) for view in self.views)
        for view in self.views:
            view.setDragEnabled(True)
            view.setAcceptDrops(True)
            view.viewport().setAcceptDrops(True)
            view.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
            view.setDefaultDropAction(Qt.DropAction.CopyAction)
            view.viewport().installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() not in (
            QEvent.Type.DragEnter,
            QEvent.Type.DragMove,
            QEvent.Type.Drop,
        ):
            return super().eventFilter(watched, event)
        view = next(
            (view for viewport, view in self.targets if viewport is watched), None
        )
        if view is None:
            return super().eventFilter(watched, event)
        if (
            policy.read_only
            or self.page.operation_is_running
            or self.page.search_is_running
            or not event.mimeData().hasUrls()
        ):
            event.ignore()
            return True
        if event.type() != QEvent.Type.Drop:
            if event.possibleActions() & Qt.DropAction.CopyAction:
                event.setDropAction(Qt.DropAction.CopyAction)
                event.accept()
            else:
                event.ignore()
                self.page.status_changed.emit(
                    tr(
                        "This drag source requires a source-owned move; use Cut and Paste."
                    )
                )
            return True
        self.drop_files(view, event)
        return True

    def choose_action(self, view, event):
        modifiers = event.modifiers()
        if (
            modifiers & Qt.KeyboardModifier.ControlModifier
            and modifiers & Qt.KeyboardModifier.ShiftModifier
        ):
            return None
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            return (
                "copy" if event.possibleActions() & Qt.DropAction.CopyAction else None
            )
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            return (
                "move" if event.possibleActions() & Qt.DropAction.MoveAction else None
            )
        menu = QMenu(view)
        copy = menu.addAction(tr("Copy Here"))
        move = menu.addAction(tr("Move Here"))
        move.setEnabled(bool(event.possibleActions() & Qt.DropAction.MoveAction))
        menu.addSeparator()
        menu.addAction(tr("Cancel"))
        chosen = menu.exec(view.viewport().mapToGlobal(event.position().toPoint()))
        result = "copy" if chosen is copy else "move" if chosen is move else None
        menu.deleteLater()
        return result

    def destination(self, view, index):
        target = self.page._path_from_index(index)
        if index.isValid() and target is None:
            raise ValueError(
                tr("This entry is a virtual result path, not a drop target")
            )
        if target is not None:
            if target.is_dir():
                if is_link_stat(target.lstat()):
                    raise ValueError(tr("Linked folders cannot be used as drop targets"))
                return target
            return target.parent
        if self.page.search_view_active:
            raise ValueError(
                tr("Choose a real destination folder before dropping files")
            )
        return (
            self.page.current_directory
            if view in (self.page.folder_view, self.page.folder_icons)
            else self.page.model.root_path
        )

    def drop_files(self, view, event):
        event.ignore()
        if not writes_allowed(self.page):
            return
        if not event.possibleActions() & Qt.DropAction.CopyAction:
            return
        try:
            paths, _cut, payload = read_file_mime(event.mimeData())
            if payload:
                for path, item in zip(paths, payload["entries"], strict=True):
                    require_unchanged(path, item["signature"])
            index = view.indexAt(event.position().toPoint())
            destination = self.destination(view, index)
            action = self.choose_action(view, event)
            if action is not None and self.commands.transfer(
                paths, action, destination
            ):
                self.accept_worker_owned_transfer(event)
        except (OSError, ValueError) as error:
            self.page._show_operation_error("Cannot drop files", error)

    @staticmethod
    def accept_worker_owned_transfer(event):
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
