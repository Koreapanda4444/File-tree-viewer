"""Disk-backed hierarchy for existing comparison/search results, never a file model."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from collections import OrderedDict
from dataclasses import asdict, dataclass, replace
from pathlib import Path, PurePosixPath, PureWindowsPath

from snapshot_store import check_cancelled


@dataclass(frozen=True, slots=True)
class TreeRecord:
    path: str
    status: str
    before: dict | None
    after: dict | None
    basis: str
    source: str | None = None
    target: str | None = None


def comparison_records(source, kind):
    """Adapt evidence from each engine without inventing content verification."""
    if kind == "plan":
        issues = {}
        for issue in source.issues:
            issues.setdefault(issue.operation_id, []).append(issue.message)
        for change in source.changes:
            status = {
                "copied": "created",
                "created": "created",
                "deleted": "deleted",
                "moved": "moved_candidate",
                "renamed": "renamed_candidate",
            }[change.kind.value]
            notes = issues.get(change.operation_id, [])
            if change.skipped:
                status = "unchanged"
            elif notes:
                status = "conflict"
            old = (
                {"path": str(change.source), "planned": True} if change.source else None
            )
            new = (
                {"path": str(change.target), "planned": True} if change.target else None
            )
            basis = "Plan simulation; no files changed. " + " · ".join(notes)
            path = str(change.target or change.source)
            yield TreeRecord(
                path,
                status,
                old,
                new,
                basis,
                str(change.source or ""),
                str(change.target or ""),
            )
            if (
                change.source
                and change.target
                and change.source != change.target
                and change.kind.value != "copied"
            ):
                yield TreeRecord(
                    str(change.source),
                    status,
                    old,
                    None,
                    basis,
                    str(change.source),
                    str(change.target),
                )
        return
    iterator = source.iter_entries() if kind == "folder" else source.iter_changes()
    try:
        for entry in iterator:
            if kind == "folder":
                status = {
                    "same": "unchanged",
                    "left_only": "deleted",
                    "right_only": "created",
                    "type_conflict": "conflict",
                    "error": "error",
                    "modified": "modified",
                }[entry.status.value]
                basis = entry.details
                if entry.left_digest or entry.right_digest:
                    basis += " · SHA-256: " + json.dumps(
                        [entry.left_digest, entry.right_digest]
                    )
                elif status == "unchanged":
                    basis += " · Matching metadata; contents not verified"
                yield TreeRecord(entry.path, status, entry.left, entry.right, basis)
            else:
                status = entry.kind.value
                if any(
                    value and value.get("error")
                    for value in (entry.before, entry.after)
                ):
                    status = "error"
                basis = "Stored metadata; file contents not hashed. " + entry.details
                yield TreeRecord(
                    entry.target or entry.source,
                    status,
                    entry.before,
                    entry.after,
                    basis,
                    entry.source,
                    entry.target,
                )
                if entry.source and entry.target and entry.source != entry.target:
                    yield TreeRecord(
                        entry.source,
                        status,
                        entry.before,
                        None,
                        basis,
                        entry.source,
                        entry.target,
                    )
    finally:
        iterator.close()


class ResultTreeStore:
    """A temporary index with bounded path cache and paged, read-only view rows."""

    def __init__(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="ftv-result-tree-")
        self.database_path = Path(self.temporary.name) / "tree.sqlite3"
        self.database = sqlite3.connect(self.database_path, check_same_thread=False)
        self.database.executescript(
            "PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA cache_size=-4096;"
            "CREATE TABLE nodes(id INTEGER PRIMARY KEY,parent INTEGER NOT NULL,path TEXT UNIQUE NOT NULL,name TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'context',payload TEXT);"
            "CREATE INDEX siblings ON nodes(parent,name,id);"
            "INSERT INTO nodes VALUES(1,0,'','/','context',NULL);"
        )
        self.paths = OrderedDict({"": 1})
        self.count = 0
        self.closed = False

    def ensure(self, path):
        if path in self.paths:
            self.paths.move_to_end(path)
            return self.paths[path]
        found = self.database.execute(
            "SELECT id FROM nodes WHERE path=?", (path,)
        ).fetchone()
        if found:
            node_id = found[0]
        else:
            value = PurePosixPath(path)
            parent = self.ensure(
                "" if value.parent == PurePosixPath(".") else value.parent.as_posix()
            )
            node_id = self.database.execute(
                "INSERT INTO nodes(parent,path,name) VALUES(?,?,?)",
                (parent, path, value.name),
            ).lastrowid
        self.paths[path] = node_id
        while len(self.paths) > 4096:
            self.paths.popitem(last=False)
        return node_id

    def add(self, record):
        path = PurePosixPath(record.path)
        if (
            path.is_absolute()
            or ".." in path.parts
            or len(path.parts) > 256
            or "\0" in record.path
            or (
                os.name == "nt"
                and (
                    PureWindowsPath(record.path).drive
                    or ".." in PureWindowsPath(record.path).parts
                )
            )
        ):
            raise ValueError("Invalid or excessively deep result path")
        normalized = "" if path == PurePosixPath(".") else path.as_posix()
        node_id = self.ensure(normalized)
        if record.status == "match":
            previous = self.database.execute(
                "SELECT payload FROM nodes WHERE id=?", (node_id,)
            ).fetchone()[0]
            if previous:
                previous = json.loads(previous)
                after = dict(record.after)
                after["match_count"] = previous["after"].get("match_count", 1) + 1
                after["matches"] = (
                    previous["after"].get("matches", []) + after.get("matches", [])
                )[:64]
                record = replace(record, after=after)
        self.database.execute(
            "UPDATE nodes SET status=?,payload=? WHERE id=?",
            (record.status, json.dumps(asdict(record), ensure_ascii=True), node_id),
        )
        self.count += 1

    def build(self, records, *, cancelled=None, progress=None):
        try:
            for number, record in enumerate(records, 1):
                check_cancelled(cancelled)
                self.add(record)
                if number % 512 == 0:
                    self.database.commit()
                    if progress:
                        progress(number)
            self.database.commit()
            self.filter(cancelled=cancelled)
            return self
        except BaseException:
            self.close()
            raise

    def filter(self, statuses=None, query="", *, cancelled=None):
        check_cancelled(cancelled)
        self.database.set_progress_handler(
            lambda: int(cancelled is not None and cancelled.is_set()), 1000
        )
        try:
            self.database.execute("DROP TABLE IF EXISTS visible")
            self.database.execute(
                "CREATE TABLE visible(id INTEGER PRIMARY KEY,parent INTEGER,position INTEGER,results INTEGER)"
            )
            where, params = "payload IS NOT NULL", []
            if statuses is not None:
                statuses = tuple(statuses)
                where += " AND status IN (" + ",".join("?" for _ in statuses) + ")"
                params.extend(statuses)
            if query:
                where += " AND instr(lower(path),lower(?))>0"
                params.append(query)
            self.database.execute(
                "WITH RECURSIVE matches(id,parent,weight) AS (SELECT id,parent,CASE WHEN status='match' THEN COALESCE(json_extract(payload,'$.after.match_count'),1) ELSE 1 END FROM nodes WHERE "
                + where
                + "), "
                "ancestors(id,parent,weight) AS (SELECT id,parent,weight FROM matches UNION ALL SELECT n.id,n.parent,a.weight FROM nodes n JOIN ancestors a ON n.id=a.parent) "
                "INSERT INTO visible(id,parent,position,results) SELECT n.id,n.parent,row_number() OVER(PARTITION BY n.parent ORDER BY n.name,n.id)-1,a.amount FROM nodes n JOIN (SELECT id,SUM(weight) amount FROM ancestors GROUP BY id) a ON a.id=n.id",
                params,
            )
            self.database.execute(
                "CREATE UNIQUE INDEX view_rows ON visible(parent,position)"
            )
            self.database.commit()
        except sqlite3.OperationalError:
            check_cancelled(cancelled)
            raise
        finally:
            self.database.set_progress_handler(None, 0)
        check_cancelled(cancelled)

    def children(self, parent, offset=0, limit=256):
        return self.database.execute(
            "SELECT n.id,n.parent,n.path,n.name,n.status,n.payload,v.position,v.results FROM visible v JOIN nodes n ON n.id=v.id WHERE v.parent=? AND v.position>=? ORDER BY v.position LIMIT ?",
            (parent, offset, limit),
        ).fetchall()

    def node(self, node_id):
        return self.database.execute(
            "SELECT n.id,n.parent,n.path,n.name,n.status,n.payload,v.position,v.results FROM nodes n JOIN visible v ON v.id=n.id WHERE n.id=?",
            (node_id,),
        ).fetchone()

    def child_count(self, parent):
        return self.database.execute(
            "SELECT COUNT(*) FROM visible WHERE parent=?", (parent,)
        ).fetchone()[0]

    def close(self):
        if not self.closed:
            self.closed = True
            self.database.close()
            self.temporary.cleanup()
