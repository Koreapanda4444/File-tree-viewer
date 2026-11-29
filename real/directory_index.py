from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Signal

from fs_ops import file_signature
from fs_paths import is_hidden, is_reparse_point


@dataclass(frozen=True, slots=True)
class DirectoryFilter:
    name: str = ""
    extensions: tuple[str, ...] = ()
    kind: str = "all"

    @property
    def active(self):
        return bool(self.name or self.extensions or self.kind != "all")

    def accepts(self, entry):
        return (
            self.name.casefold() in entry.name.casefold()
            and (self.kind == "all" or entry.is_directory == (self.kind == "folders"))
            and (
                not self.extensions
                or (
                    not entry.is_directory
                    and any(
                        entry.name.casefold().endswith(ext) for ext in self.extensions
                    )
                )
            )
        )


@dataclass(frozen=True, slots=True)
class DirectoryListing:
    inventory: tuple
    visible: tuple
    signature: dict | None = None
    scanned_at: float = 0
    options: tuple | None = None


@dataclass(slots=True)
class DirectoryEntry:
    path: Path
    name: str
    is_directory: bool
    is_link: bool
    size: int | None = None
    modified: float | None = None
    details_loaded: bool = False


def entry_group(entry, grouping):
    if grouping == "None":
        return ""
    if grouping == "Type":
        return (
            "Folders"
            if entry.is_directory
            else entry.path.suffix.casefold() or "No extension"
        )
    if grouping == "Date":
        try:
            return (
                datetime.fromtimestamp(entry.modified).astimezone().strftime("%Y-%m")
                if entry.modified is not None
                else "Unknown date"
            )
        except (ValueError, OverflowError, OSError):
            return "Unknown date"
    if entry.is_directory:
        return "Folders"
    size = entry.size
    return (
        "Unknown size"
        if size is None
        else "Empty"
        if size == 0
        else "Small (<1 MiB)"
        if size < 1024**2
        else "Medium (<100 MiB)"
        if size < 100 * 1024**2
        else "Large (>=100 MiB)"
    )


def entry_key(entry, column):
    name = (entry.name.casefold(), entry.name)
    if column == 1:
        return ("" if entry.is_directory else entry.path.suffix.casefold(), name)
    if column in (2, 3):
        value = entry.size if column == 2 else entry.modified
        return (value if value is not None else -1, name)
    return name


class IndexSignals(QObject):
    finished = Signal(object, int, object, str)


class DirectoryIndexJob(QRunnable):
    def __init__(self, node, generation, hidden, options, local_filter=None):
        super().__init__()
        self.node, self.generation = node, generation
        self.hidden, self.options = hidden, options
        self.local_filter = local_filter or DirectoryFilter()
        self.cancelled = threading.Event()
        self.signals = IndexSignals()

    def run(self):
        entries, error = [], ""
        signature, scanned_at = None, 0
        column, descending, grouping, folders_first = self.options
        details_needed = column in (2, 3) or grouping in ("Date", "Size")
        try:
            cached = getattr(self.node, "inventory", None)
            signature = file_signature(self.node.path)
            if (
                details_needed
                or signature != getattr(self.node, "inventory_signature", None)
                or time.monotonic() - getattr(self.node, "inventory_at", 0) > 2
            ):
                cached = None
            with os.scandir(self.node.path) as iterator:
                for item in () if cached is not None else iterator:
                    if self.cancelled.is_set():
                        return
                    if not self.hidden and is_hidden(item):
                        continue
                    try:
                        link = is_reparse_point(item)
                        entry = DirectoryEntry(
                            Path(item.path),
                            item.name,
                            item.is_dir(follow_symlinks=False) and not link,
                            link,
                        )
                        if details_needed:
                            try:
                                details = item.stat(follow_symlinks=False)
                                entry.size = (
                                    None if entry.is_directory else details.st_size
                                )
                                entry.modified = details.st_mtime
                            except OSError:
                                pass
                            entry.details_loaded = True
                        entries.append(entry)
                    except OSError:
                        continue
            if cached is not None:
                entries = list(cached)
                scanned_at = self.node.inventory_at
            else:
                scanned_at = time.monotonic()
            if (
                cached is None
                or getattr(self.node, "inventory_options", None) != self.options
            ):
                entries.sort(
                    key=lambda item: (
                        entry_group(item, grouping),
                        entry_key(item, column),
                    ),
                    reverse=descending,
                )
                if folders_first:
                    entries.sort(key=lambda item: not item.is_directory)
            if file_signature(self.node.path) != signature:
                signature = None
        except OSError as exception:
            error = str(exception)
        finally:
            self.signals.finished.emit(
                self.node,
                self.generation,
                None
                if self.cancelled.is_set()
                else DirectoryListing(
                    tuple(entries),
                    tuple(
                        entry for entry in entries if self.local_filter.accepts(entry)
                    )
                    if self.local_filter.active
                    else tuple(entries),
                    signature,
                    scanned_at,
                    self.options,
                ),
                error,
            )
