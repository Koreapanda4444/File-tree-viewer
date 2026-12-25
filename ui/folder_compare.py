from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import QModelIndex, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTableView,
    QVBoxLayout,
)

from file_hashing import FileHashCache
from file_metadata import format_timestamp
from folder_compare import FolderStatus, compare_folders
from snapshot import SnapshotCancelled
from sync_plan import SyncPlan
from ui.file_compare import FileComparisonDialog
from ui.i18n import add_choice, tr
from ui.result_tree import ComparisonTreeDialog
from ui.snapshot_compare import ComparisonTableModel
from ui.sync import SyncPlanningWorker, SyncReviewDialog
from ui.tasks import CancellableWorker, prepare_worker_thread
from ui.theme import status_color
from ui.widgets import PlainLabel

INVALID_INDEX = QModelIndex()


class FolderComparisonWorker(CancellableWorker):
    progress = Signal(str, int)
    finished = Signal(object, bool, str)

    def __init__(self, left, right, verify, cache):
        super().__init__()
        self.left, self.right, self.verify, self.cache = left, right, verify, cache

    def run(self):
        try:
            result = compare_folders(
                self.left,
                self.right,
                verify_content=self.verify,
                hash_cache=self.cache,
                cancelled=self._cancelled,
                progress=self.progress.emit,
            )
        except SnapshotCancelled:
            self.finished.emit(None, True, "")
        except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
            self.finished.emit(None, False, str(error))
        else:
            self.finished.emit(result, False, "")


class FolderTableModel(ComparisonTableModel):
    headers = (
        "Status",
        "Left path",
        "Left bytes",
        "Left modified",
        "Right path",
        "Right bytes",
        "Right modified",
        "Details",
    )

    def rowCount(self, parent=INVALID_INDEX):
        return 0 if parent.isValid() else self.comparison.count(self.kind)

    def change(self, row):
        if not 0 <= row < self.rowCount():
            return None
        page = row // 256
        if page not in self._cache:
            self._cache[page] = self.comparison.page(
                status=self.kind, offset=page * 256
            )
            while len(self._cache) > 8:
                self._cache.popitem(last=False)
        self._cache.move_to_end(page)
        return self._cache[page][row % 256]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        entry = self.change(index.row())
        if entry is None:
            return None
        left, right = entry.left, entry.right
        if role == Qt.ItemDataRole.DisplayRole:
            return (
                entry.status.value.replace("_", " ").title(),
                entry.path if left else "—",
                left["size"] if left and not left["is_directory"] else "—",
                format_timestamp(left["modified_ns"]) if left else "—",
                entry.path if right else "—",
                right["size"] if right and not right["is_directory"] else "—",
                format_timestamp(right["modified_ns"]) if right else "—",
                entry.details,
            )[index.column()]
        if role == Qt.ItemDataRole.UserRole:
            return entry
        if role == Qt.ItemDataRole.ForegroundRole and index.column() == 0:
            return status_color(entry.status)
        if role == Qt.ItemDataRole.ToolTipRole:
            return entry.details
        return None


class FolderComparisonDialog(QDialog):
    filesystem_changed = Signal(object)
    sync_requested = Signal(object)
    ready_to_close = Signal()
    status_changed = Signal(object)

    def __init__(self, initial=None, parent=None, *, stage_sync=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Side-by-side Folder Comparison"))
        self.resize(1250, 800)
        self.thread = self.worker = self.outcome = self.comparison = None
        self.close_requested = False
        self.sync_review = None
        self.stage_sync = stage_sync
        self.stale = False
        self.hash_cache = FileHashCache()
        layout = QVBoxLayout(self)
        self.path_inputs = []
        roots = QHBoxLayout()
        for side in ("Left", "Right"):
            column = QVBoxLayout()
            column.addWidget(PlainLabel(side + " folder"))
            row = QHBoxLayout()
            edit = QLineEdit(str(initial or "") if side == "Left" else "")
            edit.setPlaceholderText(tr("Choose a folder, including another drive"))
            self.path_inputs.append(edit)
            browse = QPushButton(tr("Browse…"))
            browse.clicked.connect(lambda checked=False, field=edit: self.browse(field))
            row.addWidget(edit, 1)
            row.addWidget(browse)
            column.addLayout(row)
            roots.addLayout(column, 1)
        layout.addLayout(roots)
        controls = QHBoxLayout()
        self.verify = QCheckBox(tr("Verify all file contents with SHA-256"))
        self.start_button = QPushButton(tr("Compare"))
        self.cancel_button = QPushButton(tr("Cancel"))
        self.cancel_button.setEnabled(False)
        self.start_button.clicked.connect(self.start_compare)
        self.cancel_button.clicked.connect(self.cancel)
        self.filter = QComboBox()
        add_choice(self.filter, "All items", None)
        for status in FolderStatus:
            self.filter.addItem(status.value.replace("_", " ").title(), status)
        self.filter.currentIndexChanged.connect(self.filter_changed)
        for widget in (self.verify, self.start_button, self.cancel_button, self.filter):
            controls.addWidget(widget)
        layout.addLayout(controls)
        self.summary = PlainLabel(
            tr(
                "Compare metadata, or enable SHA-256 to verify file contents. Links are shown for review."
            )
        )
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.status_changed.connect(self.summary.setText)
        self.bar = QProgressBar()
        self.bar.hide()
        layout.addWidget(self.bar)
        splitter = QSplitter(Qt.Orientation.Vertical)
        self.table = QTableView()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        splitter.addWidget(self.table)
        splitter.addWidget(self.details)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter, 1)
        row = QHBoxLayout()
        self.compare_files_button = QPushButton(tr("Compare Selected Files…"))
        self.compare_files_button.setEnabled(False)
        self.compare_files_button.clicked.connect(self.compare_files)
        row.addWidget(self.compare_files_button)
        self.extra_controls = row
        self.tree_button = QPushButton(tr("Tree comparison…"))
        self.tree_button.setEnabled(False)
        self.tree_button.clicked.connect(self.show_tree)
        row.addWidget(self.tree_button)
        self.delete_extra = QCheckBox(tr("Delete destination-only items"))
        self.sync_buttons = []
        row.addWidget(self.delete_extra)
        for side, title in ((0, "Plan Left → Right"), (1, "Plan Right → Left")):
            button = QPushButton(tr(title))
            button.setEnabled(False)
            button.clicked.connect(
                lambda checked=False, source=side: self.start_sync_plan(source)
            )
            self.sync_buttons.append(button)
            row.addWidget(button)
        row.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        row.addWidget(buttons)
        layout.addLayout(row)
        sync_row = QHBoxLayout()
        self.sync_policy = QComboBox()
        for label, policy in (
            ("Block conflicts", "block"),
            ("Prefer Left", "left"),
            ("Prefer Right", "right"),
        ):
            add_choice(self.sync_policy, label, policy)
        self.initialize_sync = QCheckBox(
            tr("Initialize: copy one-sided items; never infer deletions")
        )
        self.bidirectional_button = QPushButton(tr("Plan Bidirectional…"))
        self.bidirectional_button.setEnabled(False)
        self.bidirectional_button.clicked.connect(lambda: self.start_sync_plan(None))
        self.sync_buttons.append(self.bidirectional_button)
        for widget in (
            self.sync_policy,
            self.initialize_sync,
            self.bidirectional_button,
        ):
            sync_row.addWidget(widget)
        layout.addLayout(sync_row)

    def browse(self, field):
        if self.thread is not None:
            return
        selected = QFileDialog.getExistingDirectory(
            self, tr("Compare Folder"), field.text()
        )
        if selected:
            field.setText(selected)

    def show_tree(self):
        if self.thread is None and self.comparison is not None:
            dialog = ComparisonTreeDialog(self.comparison, "folder", self)
            dialog.exec()
            dialog.deleteLater()

    def set_running(self, running):
        self.tree_button.setEnabled(not running and self.comparison is not None)
        for widget in (*self.path_inputs, self.start_button, self.verify, self.filter):
            widget.setEnabled(not running)
        self.cancel_button.setEnabled(running)
        self.table.setEnabled(not running)
        self.bar.setVisible(running)
        self.bar.setRange(0, 0)
        self.compare_files_button.setEnabled(False)
        for button in self.sync_buttons:
            button.setEnabled(not running and self.comparison is not None)
        self.delete_extra.setEnabled(not running)

    def start_compare(self):
        if self.thread is not None:
            return
        if not all(edit.text().strip() for edit in self.path_inputs):
            self.summary.setText(tr("Choose both folder roots"))
            return
        self.worker = FolderComparisonWorker(
            *(Path(edit.text()).expanduser().absolute() for edit in self.path_inputs),
            self.verify.isChecked(),
            self.hash_cache,
        )
        self.worker.progress.connect(
            lambda message, count: self.summary.setText(
                tr("{value0}: {value1:,}", value0=message, value1=count)
            )
        )
        self.worker.finished.connect(self.receive)
        self.thread = prepare_worker_thread(
            self, self.worker, on_finished=self.comparison_thread_finished
        )
        self.outcome = None
        self.set_running(True)
        self.summary.setText(tr("Scanning both folders…"))
        self.thread.start()

    def receive(self, result, cancelled, error):
        self.outcome = (result, cancelled, error)

    def comparison_thread_finished(self):
        self.thread = self.worker = None
        self.set_running(False)
        result, cancelled, error = self.outcome or (
            None,
            False,
            "Comparison stopped unexpectedly",
        )
        if self.close_requested:
            if result is not None:
                result.close()
            self.done(QDialog.DialogCode.Rejected)
            return
        if isinstance(result, SyncPlan):
            if self.stage_sync is not None:
                if self.stage_sync(result):
                    self.sync_requested.emit(result)
                    self.accept()
                else:
                    result.close()
                    self.summary.setText(
                        tr(
                            "Synchronization was not staged. Keep the current plan or discard it before trying again."
                        )
                    )
                return
            try:
                self.sync_requested.emit(result)
                dialog = SyncReviewDialog(result, self)
                self.sync_review = dialog
                dialog.filesystem_changed.connect(self.filesystem_changed)
                dialog.ready_to_close.connect(self.review_closed)
                dialog.exec()
                self.sync_review = None
                if dialog.application_result is not None:
                    self.stale = True
                    for button in self.sync_buttons:
                        button.setEnabled(False)
                    self.summary.setText(
                        tr(
                            "Synchronization changed the folders. Run Compare again before creating another plan."
                        )
                    )
                dialog.deleteLater()
            finally:
                result.close()
            return
        if result is None:
            self.summary.setText(
                error or ("Comparison cancelled" if cancelled else "Comparison failed")
            )
            return
        previous = self.comparison
        self.comparison = result
        old_model = self.table.model()
        self.table.setModel(FolderTableModel(result, self))
        self.table.selectionModel().currentChanged.connect(self.selected)
        self.table.setColumnWidth(1, 220)
        self.table.setColumnWidth(4, 220)
        if old_model is not None:
            old_model.deleteLater()
        if previous is not None:
            previous.close()
        self.stale = False
        self.tree_button.setEnabled(True)
        self.filter_changed()
        for button in self.sync_buttons:
            button.setEnabled(True)

    def start_sync_plan(self, source_side):
        if self.thread is not None or self.comparison is None or self.stale:
            return
        self.worker = SyncPlanningWorker(
            self.comparison,
            source_side,
            self.delete_extra.isChecked(),
            conflict_policy=self.sync_policy.currentData(),
            initialize=self.initialize_sync.isChecked(),
        )
        self.worker.progress.connect(
            lambda message, count: self.summary.setText(
                tr("{value0}: {value1:,}", value0=message, value1=count)
            )
        )
        self.worker.finished.connect(self.receive)
        self.thread = prepare_worker_thread(
            self, self.worker, on_finished=self.comparison_thread_finished
        )
        self.outcome = None
        self.set_running(True)
        self.thread.start()

    def filter_changed(self):
        if self.comparison is None:
            return
        self.table.model().set_kind(self.filter.currentData())
        self.details.clear()
        self.compare_files_button.setEnabled(False)
        summary = ", ".join(
            f"{status.value.replace('_', ' ')}: {count:,}"
            for status, count in self.comparison.counts.items()
        )
        self.summary.setText(
            tr(
                "{value0} comparison — {value1}; scan errors: {value2:,}",
                value0="SHA-256" if self.comparison.hash_verified else "Metadata",
                value1=summary,
                value2=self.comparison.error_count,
            )
        )

    def selected(self, current, previous=INVALID_INDEX):
        entry = self.table.model().change(current.row()) if current.isValid() else None
        self.details.setPlainText(
            json.dumps(asdict(entry), ensure_ascii=False, default=str, indent=2)
            if entry
            else ""
        )
        valid = (
            entry
            and entry.left
            and entry.right
            and not entry.left["is_directory"]
            and not entry.right["is_directory"]
            and entry.status is not FolderStatus.ERROR
        )
        self.compare_files_button.setEnabled(bool(valid) and self.thread is None)

    def compare_files(self):
        current = self.table.currentIndex()
        entry = self.table.model().change(current.row()) if current.isValid() else None
        if entry and self.compare_files_button.isEnabled():
            dialog = FileComparisonDialog(
                self.comparison.left_root / entry.path,
                self.comparison.right_root / entry.path,
                self,
            )
            dialog.exec()
            dialog.deleteLater()

    def cancel(self):
        if self.worker is not None:
            self.worker.cancel()
            self.summary.setText(tr("Cancelling comparison…"))

    def review_closed(self):
        self.sync_review = None
        if self.close_requested:
            self.done(QDialog.DialogCode.Rejected)

    @property
    def is_busy(self):
        return self.thread is not None or self.sync_review is not None

    def done(self, result):
        if self.sync_review is not None:
            self.close_requested = True
            self.sync_review.reject()
            return
        if self.thread is not None:
            self.close_requested = True
            self.cancel()
            return
        if self.comparison is not None:
            old_model = self.table.model()
            self.table.setModel(None)
            if old_model is not None:
                old_model.deleteLater()
            self.comparison.close()
            self.comparison = None
        super().done(result)
        self.ready_to_close.emit()

    def closeEvent(self, event):
        if self.is_busy:
            self.close_requested = True
            self.done(QDialog.DialogCode.Rejected)
            event.ignore()
        else:
            self.done(QDialog.DialogCode.Rejected)
            event.accept()
