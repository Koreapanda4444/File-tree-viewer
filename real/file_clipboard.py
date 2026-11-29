from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QMimeData, QUrl

from fs_ops import file_signature

FILE_MIME = "application/x-file-tree-viewer-files"
DROP_EFFECT = 'application/x-qt-windows-mime;value="Preferred DropEffect"'
PATH_REFERENCE = "application/x-file-tree-viewer-path-reference"


def path_reference_mime(paths):
    data = QMimeData()
    data.setText("\n".join(map(str, paths)))
    data.setData(PATH_REFERENCE, b"1")
    return data


def file_mime(paths, *, cut=False, entries=None):
    items = (
        entries
        if entries is not None
        else [{"path": str(path), "signature": file_signature(path)} for path in paths]
    )
    payload = {"token": uuid4().hex, "cut": cut, "entries": items}
    data = QMimeData()
    if not items:
        return data
    data.setUrls([QUrl.fromLocalFile(item["path"]) for item in items])
    data.setText("\n".join(item["path"] for item in items))
    data.setData(FILE_MIME, json.dumps(payload).encode("utf-8"))
    data.setData(DROP_EFFECT, (2 if cut else 1).to_bytes(4, "little"))
    data.setData("application/x-kde-cutselection", b"1" if cut else b"0")
    data.setData(
        "x-special/gnome-copied-files",
        (
            ("cut" if cut else "copy")
            + "\n"
            + "\n".join(url.toString() for url in data.urls())
        ).encode("utf-8"),
    )
    return data


def read_file_mime(data):
    if data is None:
        raise ValueError("The clipboard does not contain local files")
    if data.hasFormat(PATH_REFERENCE):
        raise ValueError("The clipboard contains path text only; use Copy to transfer files")
    urls = data.urls() if data.hasUrls() else []
    gnome_cut = False
    if not urls:
        gnome = bytes(data.data("x-special/gnome-copied-files"))
        if gnome:
            if len(gnome) > 8 * 1024**2:
                raise ValueError("Clipboard file information exceeds the limit")
            try:
                lines = gnome.decode("utf-8").splitlines()
            except UnicodeError as error:
                raise ValueError("Invalid clipboard file URLs") from error
            if not lines or lines[0] not in ("copy", "cut"):
                raise ValueError("Invalid clipboard operation")
            gnome_cut = lines[0] == "cut"
            urls = [QUrl(line) for line in lines[1:]]
        elif data.hasText():
            text = data.text()
            if len(text) > 8 * 1024**2:
                raise ValueError("Clipboard paths exceed the limit")
            lines = [line.strip() for line in text.splitlines() if line.strip()]
            paths = [
                line[1:-1] if line.startswith('"') and line.endswith('"') else line
                for line in lines
            ]
            urls = [QUrl.fromLocalFile(path) for path in paths]
    if not urls or len(urls) > 100000 or any(not url.isLocalFile() for url in urls):
        raise ValueError("Only local file URLs can be pasted")
    paths = [Path(url.toLocalFile()) for url in urls]
    if any(
        not path.is_absolute() or "\0" in str(path) or len(str(path)) > 32768
        for path in paths
    ):
        raise ValueError("Clipboard paths must be absolute")
    raw = bytes(data.data(FILE_MIME))
    payload = None
    if raw:
        if len(raw) > 8 * 1024**2:
            raise ValueError("Clipboard file information exceeds the limit")
        try:
            payload = json.loads(raw)
            entries = payload["entries"]
            if not isinstance(entries, list) or [item["path"] for item in entries] != [
                str(path) for path in paths
            ]:
                raise ValueError("Clipboard paths do not match their file information")
            if not isinstance(payload["token"], str) or not isinstance(
                payload["cut"], bool
            ):
                raise TypeError("Invalid clipboard operation")
            for item in entries:
                if (
                    not isinstance(item["signature"], dict)
                    or not item["signature"]
                    or any(type(v) is not int for v in item["signature"].values())
                ):
                    raise ValueError("Invalid clipboard file identity")
        except (KeyError, TypeError, UnicodeError, json.JSONDecodeError) as error:
            raise ValueError("Invalid clipboard file information") from error
    effect = bytes(data.data(DROP_EFFECT))
    cut = (
        payload["cut"]
        if payload
        else (
            (len(effect) == 4 and int.from_bytes(effect, "little") == 2)
            or bytes(data.data("application/x-kde-cutselection")) == b"1"
            or gnome_cut
        )
    )
    return paths, cut, payload


def model_file_mime(model, indexes, *, excluded=None, on_error=None):
    paths = []
    seen = set()
    for index in indexes:
        if index.column() != 0:
            continue
        path = model.path_from_index(index)
        if path is not None and path != excluded and path not in seen:
            seen.add(path)
            paths.append(path)
    try:
        return file_mime(paths)
    except (OSError, ValueError) as error:
        if on_error is not None:
            on_error(str(error))
        return QMimeData()
