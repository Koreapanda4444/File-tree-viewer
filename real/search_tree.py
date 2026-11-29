"""Hierarchy projection of the existing SQLite search output, without another scan."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtGui import QFont

from real.file_clipboard import model_file_mime
from real.icons import FileIconCache
from result_tree import TreeRecord
from snapshot_store import check_cancelled
from ui.i18n import tr
from ui.result_tree import ResultTreeModel
from write_policy import policy


def search_records(database_path, root, *, cancelled=None):
    with closing(
        sqlite3.connect(Path(database_path).as_uri() + "?mode=ro", uri=True)
    ) as database:
        database.execute("BEGIN")
        for category, name, path, line, column, snippet in database.execute(
            "SELECT category,name,path,line,column_number,snippet FROM results ORDER BY category,position"
        ):
            check_cancelled(cancelled)
            relative = Path(path).relative_to(root).as_posix()
            after = {
                "path": path,
                "is_directory": category == 0,
                "match_count": 1,
                "matches": [{"line": line, "column": column, "snippet": snippet}],
            }
            yield TreeRecord(
                relative,
                "match",
                None,
                after,
                "Search match; ancestor paths are context only",
            )


class SearchTreeModel(ResultTreeModel):
    headers = ("Name", "Path", "Type", "Line:Column", "Matching Text")

    def __init__(self, store, root, source, parent=None):
        super().__init__(store, parent)
        self.root, self.source = root, source
        self.icons = FileIconCache()

    def payload(self, index):
        value = super().data(index, Qt.ItemDataRole.UserRole)
        return value["after"] if value and value["status"] == "match" else None

    def path_from_index(self, index):
        payload = self.payload(index)
        return Path(payload["path"]) if payload else None

    def display_path_from_index(self, index):
        record = self.node(index.internalId()) if index.isValid() else None
        return self.root / record[2] if record else None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        record = self.node(index.internalId())
        if record is None:
            return None
        payload = self.payload(index)
        path = self.root / record[2]
        if role == Qt.ItemDataRole.DisplayRole:
            name = path.name or str(path)
            if not payload or payload["is_directory"]:
                name += tr(" ({count:,} matches)", count=record[7])
            match = payload["matches"][0] if payload and payload["matches"] else None
            return (
                name,
                str(path),
                tr("Folder" if payload["is_directory"] else "File")
                if payload
                else tr("Ancestor path"),
                f"{match['line']}:{match['column']}" if match and match["line"] else "",
                match["snippet"] if match else "",
            )[index.column()]
        if role == Qt.ItemDataRole.ToolTipRole:
            return (
                str(path)
                + "\n"
                + tr("Search match" if payload else "Ancestor path; not a matched item")
            )
        if role == Qt.ItemDataRole.FontRole and payload:
            font = QFont()
            font.setBold(True)
            return font
        if role == Qt.ItemDataRole.DecorationRole and index.column() == 0:
            return self.icons.icon(
                path, is_directory=not payload or payload["is_directory"]
            )
        if role == Qt.ItemDataRole.UserRole:
            return str(path) if payload else None
        return None

    def flags(self, index):
        flags = super().flags(index)
        return (
            flags | Qt.ItemFlag.ItemIsDragEnabled
            if index.isValid() and self.payload(index)
            else flags
        )

    def mimeTypes(self):
        return ["text/uri-list"]

    def supportedDragActions(self):
        if policy.read_only:
            return Qt.DropAction.CopyAction
        return Qt.DropAction.CopyAction | Qt.DropAction.MoveAction

    def mimeData(self, indexes):
        return model_file_mime(self, indexes)

    def file_index(self, path):
        return self.index_for_path(path, matched=True)

    result_index = file_index

    def index_for_path(self, path, *, matched=False):
        chain = self.path_chain(path, matched=matched)
        if (
            sum(max(0, item[6] + 1 - self.loaded.get(item[1], 0)) for item in chain)
            > 4096
        ):
            return QModelIndex()
        parent = QModelIndex()
        for item in reversed(chain):
            while self.rowCount(parent) <= item[6] and self.canFetchMore(parent):
                self.fetchMore(parent)
            parent = self.index(item[6], 0, parent)
        return parent

    def path_chain(self, path, *, matched=False):
        try:
            relative = Path(path).relative_to(self.root).as_posix()
        except ValueError:
            return []
        relative = "" if relative == "." else relative
        row = self.store.database.execute(
            "SELECT id FROM nodes WHERE path=?"
            + (" AND status='match'" if matched else ""),
            (relative,),
        ).fetchone()
        if not row:
            return []
        chain, current = [], self.node(row[0])
        while current and len(chain) <= 256:
            chain.append(current)
            current = self.node(current[1]) if current[1] else None
        return chain

    def step_to_path(self, path, *, matched=False):
        chain = self.path_chain(path, matched=matched)
        parent = QModelIndex()
        for item in reversed(chain):
            if self.rowCount(parent) <= item[6] and self.canFetchMore(parent):
                self.fetchMore(parent)
                return QModelIndex(), True
            parent = self.index(item[6], 0, parent)
        return parent, False

    def file_neighbor(self, path, direction, current):
        return self.source.file_neighbor(path, direction, self.source.file_index(path))
