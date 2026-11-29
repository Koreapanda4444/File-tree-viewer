"""Paged visualization of comparison evidence; no mutation or drag/drop routes."""

from __future__ import annotations

import json
import sqlite3
from collections import OrderedDict

from PySide6.QtCore import QAbstractItemModel, QModelIndex, Qt, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QSplitter,
    QVBoxLayout,
)

from fs_paths import checked_boundary
from real.file_clipboard import path_reference_mime
from result_tree import ResultTreeStore, comparison_records
from snapshot import SnapshotCancelled
from ui.file_views import HierarchyTree
from ui.i18n import add_choice, tr
from ui.tasks import CancellableWorker, prepare_worker_thread
from ui.theme import status_color
from ui.widgets import PlainLabel

INVALID = QModelIndex()
STATES = (
    "created",
    "deleted",
    "modified",
    "moved_candidate",
    "renamed_candidate",
    "unchanged",
    "conflict",
    "error",
)


def localized_evidence(value):
    for prefix in (
        "Stored metadata; file contents not hashed. ",
        "Plan simulation; no files changed. ",
        "Matching metadata; contents not verified",
    ):
        value = value.replace(prefix, tr(prefix))
    for detail in (
        "Path removed",
        "Path added",
        "Matching metadata",
        "Unique matching filesystem identity and metadata; candidate only",
    ):
        value = value.replace(detail, tr(detail))
    return value


class ResultTreeModel(QAbstractItemModel):
    headers = ("Name", "Status", "Matching locations", "Evidence")

    def __init__(self, store, parent=None):
        super().__init__(parent)
        self.store = store
        self.loaded = {0: min(256, store.child_count(0))}
        self.published = sum(self.loaded.values())
        self.nodes = OrderedDict()
        self.pages = OrderedDict()
        self.counts = OrderedDict()
        self.payloads = OrderedDict()

    def node(self, node_id):
        if self.store.closed:
            return None
        if node_id not in self.nodes:
            self.nodes[node_id] = self.store.node(node_id)
            while len(self.nodes) > 4096:
                self.nodes.popitem(last=False)
        else:
            self.nodes.move_to_end(node_id)
        return self.nodes[node_id]

    def child_count(self, node_id):
        if self.store.closed:
            return 0
        if node_id not in self.counts:
            self.counts[node_id] = self.store.child_count(node_id)
            while len(self.counts) > 4096:
                self.counts.popitem(last=False)
        else:
            self.counts.move_to_end(node_id)
        return self.counts[node_id]

    def evidence(self, node_id):
        if node_id not in self.payloads:
            record = self.node(node_id)
            self.payloads[node_id] = (
                json.loads(record[5]) if record and record[5] else None
            )
            while len(self.payloads) > 4096:
                self.payloads.popitem(last=False)
        else:
            self.payloads.move_to_end(node_id)
        return self.payloads[node_id]

    def rowCount(self, parent=INVALID):
        return (
            0
            if self.store.closed or parent.column() > 0
            else self.loaded.get(parent.internalId() if parent.isValid() else 0, 0)
        )

    def columnCount(self, parent=INVALID):
        return len(self.headers)

    def hasChildren(self, parent=INVALID):
        return (
            parent.column() <= 0
            and self.child_count(parent.internalId() if parent.isValid() else 0) > 0
        )

    def canFetchMore(self, parent):
        key = parent.internalId() if parent.isValid() else 0
        return parent.column() <= 0 and self.loaded.get(key, 0) < self.child_count(key)

    def fetchMore(self, parent):
        if not self.canFetchMore(parent):
            return
        key = parent.internalId() if parent.isValid() else 0
        first = self.loaded.get(key, 0)
        last = min(first + 256, self.child_count(key))
        self.beginInsertRows(parent, first, last - 1)
        self.loaded[key] = last
        self.published += last - first
        self.endInsertRows()

    def index(self, row, column, parent=INVALID):
        if not 0 <= row < self.rowCount(parent) or not 0 <= column < len(self.headers):
            return INVALID
        key = (parent.internalId() if parent.isValid() else 0, row // 256)
        if key not in self.pages:
            self.pages[key] = self.store.children(key[0], key[1] * 256)
            while len(self.pages) > 16:
                self.pages.popitem(last=False)
        else:
            self.pages.move_to_end(key)
        record = self.pages[key][row % 256]
        return self.createIndex(row, column, record[0])

    def parent(self, index):
        if not index.isValid():
            return INVALID
        record = self.node(index.internalId())
        parent = self.node(record[1]) if record and record[1] else None
        return self.createIndex(parent[6], 0, parent[0]) if parent else INVALID

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        record = self.node(index.internalId())
        if record is None:
            return None
        payload = self.evidence(record[0])
        if role == Qt.ItemDataRole.DisplayRole:
            return (
                record[3],
                tr(record[4]),
                f"{record[7]:,}",
                localized_evidence(payload["basis"])
                if payload
                else tr("Ancestor path; comparison context only"),
            )[index.column()]
        if role == Qt.ItemDataRole.ToolTipRole:
            return record[2] + (
                "\n" + localized_evidence(payload["basis"]) if payload else ""
            )
        if role == Qt.ItemDataRole.ForegroundRole and index.column() == 1:
            return status_color(
                "failed"
                if record[4] == "deleted"
                else "modified"
                if record[4].endswith("_candidate")
                else record[4]
            )
        if role == Qt.ItemDataRole.FontRole and payload and record[4] != "unchanged":
            font = QFont()
            font.setBold(True)
            return font
        if role == Qt.ItemDataRole.UserRole:
            return payload
        return None

    def flags(self, index):
        return (
            Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
            if index.isValid()
            else Qt.ItemFlag.NoItemFlags
        )

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if (
            orientation == Qt.Orientation.Horizontal
            and role == Qt.ItemDataRole.DisplayRole
            and 0 <= section < len(self.headers)
        ):
            return tr(self.headers[section])
        return None


class ComparisonTreeWorker(CancellableWorker):
    progress = Signal(int)
    finished = Signal(object, str)

    def __init__(self, source, kind, statuses, query, store=None):
        super().__init__()
        self.source, self.kind = source, kind
        self.statuses, self.query, self.store = statuses, query, store

    def run(self):
        store = self.store
        try:
            if store is None:
                store = ResultTreeStore().build(
                    comparison_records(self.source, self.kind),
                    cancelled=self._cancelled,
                    progress=self.progress.emit,
                )
            store.filter(self.statuses, self.query, cancelled=self._cancelled)
        except (
            SnapshotCancelled,
            OSError,
            RuntimeError,
            ValueError,
            sqlite3.Error,
        ) as error:
            if store is not None and self.store is None:
                store.close()
            self.finished.emit(None, str(error))
        else:
            self.finished.emit(store, "")


class ComparisonTreeDialog(QDialog):
    ready_to_close = Signal()

    def __init__(self, source, kind, parent=None):
        super().__init__(parent)
        self.source, self.kind = source, kind
        self.store = self.thread = self.worker = self.outcome = None
        self.closing = False
        self.setWindowTitle(tr("Tree Structure Comparison"))
        self.resize(1120, 760)
        layout = QVBoxLayout(self)
        note = PlainLabel(
            tr(
                "Read-only comparison evidence. Deleted entries and ancestor paths are virtual. Metadata matches do not prove equal contents; moves and renames remain candidates."
            )
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        controls = QHBoxLayout()
        self.status = QComboBox()
        add_choice(self.status, "All items", None)
        for state in STATES:
            add_choice(self.status, state, state)
        self.changed = QCheckBox(tr("Changed items only"))
        self.changed.setChecked(True)
        self.query = QLineEdit()
        self.query.setPlaceholderText(tr("Filter comparison paths…"))
        controls.addWidget(self.status)
        controls.addWidget(self.changed)
        controls.addWidget(self.query, 1)
        layout.addLayout(controls)
        self.tree = HierarchyTree()
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.tree)
        split.addWidget(self.details)
        split.setSizes([460, 160])
        layout.addWidget(split, 1)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        layout.addWidget(self.bar)
        self.message = PlainLabel()
        layout.addWidget(self.message)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.cancel = buttons.addButton(
            tr("Cancel"), QDialogButtonBox.ButtonRole.ActionRole
        )
        self.cancel.clicked.connect(
            lambda: self.worker.cancel() if self.worker else None
        )
        self.copy = buttons.addButton(
            tr("Copy Path"), QDialogButtonBox.ButtonRole.ActionRole
        )
        self.copy.clicked.connect(self.copy_path)
        self.reveal = buttons.addButton(
            tr("Reveal current item"), QDialogButtonBox.ButtonRole.ActionRole
        )
        self.reveal.clicked.connect(self.reveal_current)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self.start)
        self.query.textChanged.connect(lambda *_: self.timer.start())
        self.status.currentIndexChanged.connect(lambda *_: self.timer.start())
        self.changed.toggled.connect(lambda *_: self.timer.start())
        self.start()
        owner = self.parentWidget()
        while owner is not None and not hasattr(owner, "finish_auxiliary_close"):
            owner = owner.parentWidget()
        if owner is not None:
            self.ready_to_close.connect(owner.finish_auxiliary_close)

    def start(self):
        if self.closing or self.thread is not None:
            return
        old = self.tree.model()
        self.tree.setModel(None)
        if old is not None:
            old.deleteLater()
        self.details.clear()
        self.copy.setEnabled(False)
        self.reveal.setEnabled(False)
        statuses = (
            [self.status.currentData()]
            if self.status.currentData()
            else [state for state in STATES if state != "unchanged"]
            if self.changed.isChecked()
            else None
        )
        self.worker = ComparisonTreeWorker(
            self.source, self.kind, statuses, self.query.text().strip(), self.store
        )
        self.worker.progress.connect(
            lambda n: self.message.setText(
                tr("Indexing comparison: {count:,} locations", count=n)
            )
        )
        self.worker.finished.connect(
            lambda store, error: setattr(self, "outcome", (store, error))
        )
        self.thread = prepare_worker_thread(
            self, self.worker, on_finished=self.finished_task
        )
        self.outcome = None
        for control in (self.status, self.changed, self.query):
            control.setEnabled(False)
        self.cancel.setEnabled(True)
        self.bar.show()
        self.thread.start()

    def task_failed(self, error):
        self.outcome = None, error

    def finished_task(self):
        self.thread = self.worker = None
        store, error = self.outcome or (None, tr("Comparison tree failed"))
        self.bar.hide()
        self.cancel.setEnabled(False)
        for control in (self.status, self.changed, self.query):
            control.setEnabled(True)
        if store is not None:
            self.store = store
            model = ResultTreeModel(store, self)
            self.tree.setModel(model)
            self.tree.setColumnWidth(0, 330)
            self.tree.setColumnWidth(1, 150)
            self.tree.setColumnWidth(2, 130)
            self.tree.header().setStretchLastSection(True)
            self.tree.selectionModel().currentChanged.connect(self.selected)
            self.tree.expand(model.index(0, 0))
            self.message.setText(
                tr(
                    "{count:,} comparison locations; expand folders to load more",
                    count=store.count,
                )
            )
        else:
            self.message.setText(error)
        if self.closing:
            self.done(QDialog.DialogCode.Rejected)

    def selected(self, current, previous=INVALID):
        record = (
            self.tree.model().node(current.internalId()) if current.isValid() else None
        )
        self.details.setPlainText(
            json.dumps(json.loads(record[5]), ensure_ascii=False, indent=2)
            if record and record[5]
            else tr("Ancestor path; comparison context only")
        )
        self.copy.setEnabled(record is not None)
        payload = json.loads(record[5]) if record and record[5] else None
        self.reveal.setEnabled(
            bool(payload and payload["after"] and self.kind != "plan")
        )

    def copy_path(self):
        index = self.tree.currentIndex()
        if index.isValid():
            QApplication.clipboard().setMimeData(
                path_reference_mime([self.tree.model().node(index.internalId())[2]])
            )

    def reveal_current(self):
        index = self.tree.currentIndex()
        if not self.reveal.isEnabled() or not index.isValid():
            return
        record = self.tree.model().node(index.internalId())
        root = getattr(
            self.source, "right_root", getattr(self.source, "after_root", None)
        )
        path = root / record[2] if root is not None else None
        try:
            if path is None:
                raise ValueError("No current path")
            checked_boundary(root, path, allow_leaf_link=False)
            path.stat()
        except (OSError, ValueError):
            self.message.setText(
                tr("Current item is unavailable; comparison evidence is unchanged")
            )
            return
        owner = self.parentWidget()
        while owner is not None and not hasattr(owner, "real_page"):
            owner = owner.parentWidget()
        if owner is not None:
            owner.tabs.setCurrentWidget(owner.real_workspace)
            owner.real_page.jump_to_item(str(path))
            self.accept()

    def done(self, result):
        self.timer.stop()
        if self.thread is not None:
            self.closing = True
            self.worker.cancel()
            return
        self.tree.setModel(None)
        if self.store is not None:
            self.store.close()
            self.store = None
        super().done(result)
        self.ready_to_close.emit()

    def closeEvent(self, event):
        if self.thread is not None:
            self.reject()
            event.ignore()
        else:
            super().closeEvent(event)
