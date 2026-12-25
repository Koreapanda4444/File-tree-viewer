from __future__ import annotations

import time
from collections import Counter

from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QSortFilterProxyModel,
    Qt,
    QTimer,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QInputDialog,
    QProgressBar,
    QPushButton,
    QTableView,
    QVBoxLayout,
)

from ui.i18n import add_choices, choice_text, join_text, tr
from ui.widgets import PlainLabel
from virtual.storage import format_size
from write_policy import policy

INVALID_INDEX = QModelIndex()


def localized_operation_message(message):
    for prefix in (
        "The drive or network location is unavailable. Reconnect it and refresh before retrying. ",
        "The destination has insufficient free space. Partial output was preserved for review. ",
        "The path is invalid or exceeds this system's path limit. Choose a shorter supported path. ",
        "Access denied or file in use. Close applications using it and check permissions. ",
        "Item is missing. Refresh the folder before retrying. ",
        "A conflicting or changed item was preserved. Refresh before retrying. ",
    ):
        if message.startswith(prefix):
            return tr(prefix) + message[len(prefix) :]
    return tr(message)


class OperationResultsModel(QAbstractTableModel):
    headers = ("Status", "Source", "Target", "Details")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items = []
        self.counts = Counter()
        self.failure_counts = Counter()
        self.action = ""
        self.total = 0
        self.started = time.monotonic()
        self.elapsed = None
        self.progress = None

    def reset_operation(self, action, total):
        self.beginResetModel()
        self.items.clear()
        self.counts.clear()
        self.failure_counts.clear()
        self.action, self.total = action, total
        self.started, self.elapsed = time.monotonic(), None
        self.progress = None
        self.endResetModel()

    def append_items(self, items):
        if not items:
            return
        start = len(self.items)
        self.beginInsertRows(QModelIndex(), start, start + len(items) - 1)
        self.items.extend(items)
        self.counts.update(item.status for item in items)
        self.failure_counts.update(item.failure_kind for item in items)
        self.endInsertRows()

    def finish(self):
        self.elapsed = time.monotonic() - self.started

    def summary(self):
        counts = join_text(
            ", ",
            (
                tr("{count:,} {status}", count=self.counts[status], status=tr(status))
                for status in ("success", "failed", "skipped", "cancelled")
            ),
        )
        elapsed = (
            self.elapsed
            if self.elapsed is not None
            else time.monotonic() - self.started
        )
        text = tr(
            "{action}: {done:,}/{total:,} items reviewed · {counts} · {elapsed:.1f}s",
            action=tr(self.action.title()),
            done=len(self.items),
            total=self.total,
            counts=counts,
            elapsed=elapsed,
        )
        if self.failure_counts["conflict"]:
            text += tr(
                " · Conflict failures: {count:,}", count=self.failure_counts["conflict"]
            )
        return text

    def progress_text(self):
        value = self.progress
        if value is None:
            return tr("Waiting for operation measurements")
        duration = max(
            0.001,
            self.elapsed
            if self.elapsed is not None
            else time.monotonic() - self.started,
        )
        rate = value.bytes_done / duration
        total = (
            format_size(value.bytes_total)
            if value.bytes_total is not None
            else tr("total unknown")
        )
        estimated = (
            tr(
                "Estimated remaining: {seconds:.0f}s",
                seconds=max(0, value.bytes_total - value.bytes_done) / rate,
            )
            if value.bytes_total is not None
            and rate > 0
            and value.phase == "Copying bytes"
            else tr("Remaining time unavailable")
        )
        return tr(
            "{phase}\nSource: {source_path}\nTarget: {target_path}\nItems: {done:,}/{total_items:,} · Copied bytes: {bytes} / {total_bytes}\nCurrent file: {current} / {current_total} · {speed}/s · {eta}",
            phase=tr(value.phase),
            source_path=value.source or "—",
            target_path=value.target or "—",
            done=value.completed,
            total_items=value.total,
            bytes=format_size(value.bytes_done),
            total_bytes=total,
            current=format_size(value.current_bytes),
            current_total=format_size(value.current_total)
            if value.current_total is not None
            else tr("unknown"),
            speed=format_size(int(rate)),
            eta=estimated,
        )

    def rowCount(self, parent=INVALID_INDEX):
        return 0 if parent.isValid() else len(self.items)

    def columnCount(self, parent=INVALID_INDEX):
        return len(self.headers)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.items):
            return None
        item = self.items[index.row()]
        if role == Qt.ItemDataRole.UserRole and index.column() == 0:
            return item.status
        if role == int(Qt.ItemDataRole.UserRole) + 1 and index.column() == 0:
            return item.failure_kind
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return (
                tr(item.status)
                + (tr(" (conflict)") if item.failure_kind == "conflict" else ""),
                str(item.source or ""),
                str(item.target or ""),
                localized_operation_message(item.message),
            )[index.column()]
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if (
            role == Qt.ItemDataRole.DisplayRole
            and orientation == Qt.Orientation.Horizontal
            and 0 <= section < len(self.headers)
        ):
            return tr(self.headers[section])
        return None


class OperationResultsDialog(QDialog):
    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.setWindowTitle(tr("File Operation Results"))
        self.resize(1100, 650)
        layout = QVBoxLayout(self)
        self.summary = PlainLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.progress = PlainLabel()
        self.progress.setWordWrap(True)
        layout.addWidget(self.progress)
        self.bar = QProgressBar()
        layout.addWidget(self.bar)
        note = PlainLabel(
            tr(
                "Cancellation is checked between copy chunks and items; a blocked system call may delay it. Completed copies and moves can be undone. Partial copies are preserved for review."
            )
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.note = note
        row = QHBoxLayout()
        self.filter = QComboBox()
        add_choices(
            self.filter,
            ("All", "success", "failed", "skipped", "cancelled", "conflict"),
        )
        row.addWidget(self.filter)
        self.cancel = QPushButton(tr("Cancel"))
        self.cancel.clicked.connect(self.cancel_operation)
        row.addWidget(self.cancel)
        row.addStretch(1)
        layout.addLayout(row)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(page.operation_results)
        self.proxy.setFilterKeyColumn(0)
        self.proxy.setFilterRole(Qt.ItemDataRole.UserRole)
        self.filter.currentIndexChanged.connect(self.apply_filter)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        for column, width in enumerate((100, 300, 300)):
            self.table.setColumnWidth(column, width)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.retry = buttons.addButton(
            tr("Retry selected failures…"), QDialogButtonBox.ButtonRole.ActionRole
        )
        self.retry.clicked.connect(self.retry_selected)
        for title, side in (("Reveal source", "source"), ("Reveal target", "target")):
            button = buttons.addButton(
                tr(title), QDialogButtonBox.ButtonRole.ActionRole
            )
            button.clicked.connect(
                lambda checked=False, key=side: self.reveal_selected(key)
            )
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.timer = QTimer(self)
        self.timer.setInterval(200)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.cancelling = False
        self.refresh()

    def refresh(self):
        self.summary.setText(self.page.operation_results.summary())
        self.progress.setText(self.page.operation_results.progress_text())
        value = self.page.operation_results.progress
        done, total = (
            (value.bytes_done, value.bytes_total)
            if value and value.bytes_total is not None
            else (value.completed, value.total)
            if value
            else (0, 0)
        )
        self.bar.setRange(0, 1000 if total else 0)
        if total:
            self.bar.setValue(min(1000, int(done / total * 1000)))
        self.cancel.setEnabled(self.page.operation_is_running and not self.cancelling)
        rows = self.selected_items()
        self.retry.setEnabled(
            not self.page.operation_is_running
            and not policy.read_only
            and 0 < len(rows) <= 128
            and all(
                item.status == "failed"
                and item.retry_action in {"copy", "move"}
                and item.source_signature
                and item.parent_identity
                for item in rows
            )
        )

    def apply_filter(self):
        value = choice_text(self.filter)
        self.proxy.setFilterRole(
            int(Qt.ItemDataRole.UserRole) + (1 if value == "conflict" else 0)
        )
        self.proxy.setFilterFixedString("" if value == "All" else value)

    def selected_items(self):
        return [
            self.page.operation_results.items[self.proxy.mapToSource(index).row()]
            for index in self.table.selectionModel().selectedRows(0)
        ]

    def retry_selected(self):
        from file_operations import FileConflictPolicy

        rows = self.selected_items()
        if not rows or self.page.operation_is_running:
            return
        labels = [tr("Rename conflicts"), tr("Skip conflicts"), tr("Stop on conflict")]
        value, accepted = QInputDialog.getItem(
            self,
            tr("Retry failed transfers"),
            tr(
                "Recheck conflict policy. Changed sources and existing retry targets are blocked."
            ),
            labels,
            0,
            False,
        )
        if accepted:
            policy = (
                FileConflictPolicy.RENAME,
                FileConflictPolicy.SKIP,
                FileConflictPolicy.STOP,
            )[labels.index(value)]
            if not self.page.retry_failed_items(rows, policy):
                self.note.setText(
                    tr(
                        "Retry supports up to 128 failed regular-file copies or moves to one destination. Review partial output and use the original workflow for other operations."
                    )
                )
            self.cancelling = False

    def reveal_selected(self, side):
        rows = self.selected_items()
        if len(rows) != 1 or self.page.operation_is_running:
            return
        path = getattr(rows[0], side)
        if path is not None and path.exists():
            self.page.jump_to_item(str(path))
        else:
            self.note.setText(tr("The selected result location is no longer available"))

    def cancel_operation(self):
        worker = self.page.operation_worker
        if worker is not None:
            worker.cancel()
            self.cancelling = True
            self.cancel.setText(tr("Cancellation requested…"))
            self.page.status_changed.emit(
                tr(
                    "Finishing the current item safely; remaining items will be cancelled"
                )
            )
            self.refresh()
