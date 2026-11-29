"""Generation-checked search projections; partial results update in background."""

from __future__ import annotations

import sqlite3
from collections import deque
from time import monotonic

from PySide6.QtCore import (
    QItemSelection,
    QItemSelectionModel,
    QObject,
    QPersistentModelIndex,
    QTimer,
    Signal,
)
from PySide6.QtWidgets import QComboBox

from real.search_tree import SearchTreeModel, search_records
from result_tree import ResultTreeStore
from snapshot import SnapshotCancelled
from ui.i18n import add_choices, choice_text, tr
from ui.tasks import CancellableWorker, prepare_worker_thread


class SearchTreeWorker(CancellableWorker):
    finished = Signal(object, str)

    def __init__(self, database_path, root):
        super().__init__()
        self.database_path, self.root = database_path, root

    def run(self):
        try:
            store = ResultTreeStore().build(
                search_records(
                    self.database_path, self.root, cancelled=self._cancelled
                ),
                cancelled=self._cancelled,
            )
        except (
            OSError,
            ValueError,
            RuntimeError,
            sqlite3.Error,
            SnapshotCancelled,
        ) as error:
            self.finished.emit(None, str(error))
        else:
            self.finished.emit(store, "")


class SearchTreeController(QObject):
    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.thread = self.worker = self.store = self.model = None
        self.generation = self.running_generation = 0
        self.revision = self.running_revision = 0
        self.outcome = None
        self.root = None
        self.expanded = set()
        self.selection = []
        self.restoring = False
        self.restore_timer = QTimer(self)
        self.restore_timer.setInterval(5)
        self.restore_timer.timeout.connect(self.restore_step)
        self.choice = QComboBox()
        add_choices(self.choice, ("List results", "Tree results"))
        self.choice.setToolTip(tr("Search results view"))
        page.search_command_row.addWidget(self.choice)
        self.choice.currentIndexChanged.connect(self.switch)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.request)
        page.search_results.modelAboutToBeReset.connect(self.invalidate)
        page.tree.expanded.connect(lambda index: self.track(index, True))
        page.tree.collapsed.connect(lambda index: self.track(index, False))

    @property
    def enabled(self):
        return choice_text(self.choice) == "Tree results"

    def track(self, index, expanded):
        if isinstance(index.model(), SearchTreeModel):
            path = index.model().display_path_from_index(index)
            if path is None:
                return
            if expanded and len(self.expanded) < 512:
                self.expanded.add(path)
            elif not expanded:
                self.expanded.discard(path)

    def capture(self):
        if self.page.search_view_active and not self.restore_timer.isActive():
            self.selection = self.page.selected_paths()[:256]

    def switch(self):
        if self.page.close_requested or not self.page.search_view_active:
            return
        self.capture()
        if self.enabled:
            self.request()
        else:
            self.generation += 1
            self.timer.stop()
            if self.worker:
                self.worker.cancel()
            self.page._set_tree_model(self.page.search_results)
            self.page._configure_search_columns()
            self.page.tree.expand(self.page.search_results.index(0, 0))
            self.page.tree.expand(self.page.search_results.index(1, 0))
            self.restore_selection()

    def invalidate(self):
        self.restore_timer.stop()
        self.generation += 1
        self.timer.stop()
        self.expanded.clear()
        self.selection.clear()
        if self.worker:
            self.worker.cancel()
        if self.page.tree.model() is self.model:
            self.page._set_tree_model(self.page.search_results)
        if self.model:
            self.model.deleteLater()
            self.model = None
        if self.store:
            self.store.close()
            self.store = None

    def updated(self, *, final=False):
        self.revision += 1
        if (
            self.enabled
            and self.page.search_view_active
            and not self.page.close_requested
        ):
            self.timer.start(0 if final else 500)

    def request(self):
        if (
            not self.enabled
            or not self.page.search_view_active
            or self.page.close_requested
            or self.root is None
        ):
            return
        if self.thread is not None:
            return
        self.capture()
        self.running_generation, self.running_revision = self.generation, self.revision
        self.worker = SearchTreeWorker(
            self.page.search_results.database_path, self.root
        )
        self.worker.finished.connect(
            lambda store, error: setattr(self, "outcome", (store, error))
        )
        self.thread = prepare_worker_thread(
            self, self.worker, on_finished=self.finished_task
        )
        self.outcome = None
        self.page.status_changed.emit(tr("Building search result tree…"))
        self.thread.start()

    def task_failed(self, error):
        self.outcome = None, error

    def finished_task(self):
        self.thread = self.worker = None
        store, error = self.outcome or (None, tr("Search result tree failed"))
        page = self.page
        accepted = (
            self.running_generation == self.generation
            and self.enabled
            and page.search_view_active
            and not page.close_requested
        )
        if store is not None and accepted:
            self.capture()
            old_model, old_store = self.model, self.store
            self.store = store
            self.model = SearchTreeModel(store, self.root, page.search_results, page)
            page._set_tree_model(self.model)
            page._configure_search_columns()
            page.tree.expand(self.model.index(0, 0))
            self.restore_selection()
            if old_model:
                old_model.deleteLater()
            if old_store:
                old_store.close()
            page.status_changed.emit(
                tr(
                    "Search tree: {count:,} matches; ancestor paths are read-only context",
                    count=store.count,
                )
            )
        elif store is not None:
            store.close()
        elif accepted:
            page.status_changed.emit(error)
        if (
            not page.close_requested
            and self.enabled
            and page.search_view_active
            and (
                self.running_revision != self.revision
                or self.running_generation != self.generation
            )
        ):
            self.timer.start(0)
        if page.close_requested:
            page._emit_ready_to_close()

    def restore_selection(self):
        model = self.page.tree.model()
        expanded = (
            [
                ("expanded", path)
                for path in sorted(self.expanded, key=lambda p: (len(p.parts), str(p)))[
                    :512
                ]
            ]
            if isinstance(model, SearchTreeModel)
            else []
        )
        self.restore_queue = deque(
            expanded + [("selected", path) for path in self.selection]
        )
        self.restore_model = model
        self.restore_deadline = monotonic() + 10
        self.restore_limit = getattr(model, "published", 0) + 20000
        self.restore_timer.start()

    def user_selected(self, *args):
        if not self.restoring:
            self.restore_timer.stop()

    def restore_step(self):
        model = self.restore_model
        if (
            self.page.close_requested
            or self.page.tree.model() is not model
            or monotonic() > self.restore_deadline
            or getattr(model, "published", 0) >= self.restore_limit
        ):
            self.restore_timer.stop()
            return
        selection = self.page.tree.selectionModel()
        batch = QItemSelection()
        first = None
        end = monotonic() + 0.006
        while self.restore_queue and monotonic() < end:
            kind, path = self.restore_queue[0]
            index, pending = (
                model.step_to_path(path, matched=kind == "selected")
                if isinstance(model, SearchTreeModel)
                else (model.result_index(path), False)
            )
            if pending:
                break
            self.restore_queue.popleft()
            if not index.isValid():
                continue
            if kind == "expanded":
                self.page.tree.expand(index)
            else:
                batch.select(index, index)
                if first is None:
                    first = index
        self.restoring = True
        try:
            if batch:
                selection.select(
                    batch,
                    QItemSelectionModel.SelectionFlag.Select
                    | QItemSelectionModel.SelectionFlag.Rows,
                )
            if first is not None and not selection.currentIndex().isValid():
                selection.setCurrentIndex(
                    first, QItemSelectionModel.SelectionFlag.NoUpdate
                )
                self.page.preview_index = QPersistentModelIndex(first)
                self.page.tree.scrollTo(first)
        finally:
            self.restoring = False
        if not self.restore_queue:
            self.restore_timer.stop()

    def stop(self):
        self.restore_timer.stop()
        self.generation += 1
        self.timer.stop()
        if self.worker:
            self.worker.cancel()
        return self.thread is None

    def close(self):
        self.stop()
        if self.page.tree.model() is self.model:
            self.page.tree.setModel(None)
            self.page.folder_view.setModel(None)
            self.page.folder_icons.setModel(None)
        if self.store:
            self.store.close()
            self.store = None
