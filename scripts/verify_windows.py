from __future__ import annotations

import argparse
import hashlib
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import uuid
import zipfile
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QSettings

from scripts.package_windows import verify_archive


def preferences(path):
    settings = QSettings(str(path), QSettings.Format.IniFormat)
    settings.sync()
    return settings


def rows(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as database:
        if database.execute("PRAGMA quick_check").fetchone() != ("ok",):
            raise AssertionError("History database is damaged")
        return database.execute("SELECT * FROM events ORDER BY id").fetchall()


def startup(executable, cwd, report):
    result = subprocess.run(
        [str(executable), "--verify-startup", "--verification-report", str(report)],
        cwd=cwd,
        check=False,
        timeout=90,
    )
    if result.returncode:
        detail = (
            report.read_text(encoding="utf-8")
            if report.exists()
            else "The executable exited before writing its verification report."
        )
        raise RuntimeError(f"Startup check exited with {result.returncode}:\n{detail}")


def verify_embedded_icons(executable, icon_path):
    # pefile is already installed by the Windows PyInstaller build dependency.
    import pefile

    data = icon_path.read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data)
    if (reserved, kind) != (0, 1):
        raise AssertionError("Invalid runtime ICO")
    expected = {}
    for index in range(count):
        width, height, _, _, _, _, size, offset = struct.unpack_from(
            "<BBBBHHII", data, 6 + index * 16
        )
        expected[width or 256, height or 256] = data[offset : offset + size]
    if not {16, 20, 24, 32, 48, 256}.issubset(width for width, _ in expected):
        raise AssertionError("Small or high-DPI icon sizes are missing")
    with pefile.PE(str(executable), fast_load=True) as binary:
        binary.parse_data_directories(
            directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_RESOURCE"]]
        )
        groups, images = [], {}
        for entry in binary.DIRECTORY_ENTRY_RESOURCE.entries:
            if entry.id not in (3, 14):
                continue
            for item in entry.directory.entries:
                resource = item.directory.entries[0].data.struct
                content = binary.get_data(resource.OffsetToData, resource.Size)
                if entry.id == 3:
                    images[item.id] = content
                else:
                    groups.append(content)
        for group in groups:
            _, _, number = struct.unpack_from("<HHH", group)
            actual = {}
            for index in range(number):
                width, height, _, _, _, _, _, identity = struct.unpack_from(
                    "<BBBBHHIH", group, 6 + index * 14
                )
                actual[width or 256, height or 256] = images.get(identity)
            if actual == expected:
                return
    raise AssertionError("EXE icon resources differ from the runtime ICO")


def verify(directory):
    if (directory / "data").exists():
        raise AssertionError("Distribution contains user data")
    executable = directory / "FileTreeViewer.exe"
    verify_embedded_icons(executable, directory / "_internal/assets/app-icon.ico")
    with executable.open("rb") as stream:
        if stream.read(2) != b"MZ":
            raise AssertionError("Missing Windows executable header")
        stream.seek(0x3C)
        offset = struct.unpack("<I", stream.read(4))[0]
        stream.seek(offset)
        if stream.read(6) != b"PE\0\0\x64\x86":
            raise AssertionError("Executable is not Windows x64")
    with tempfile.TemporaryDirectory(prefix="ftv-windows-") as tmp:
        root = Path(tmp)
        copy = root / "With spaces" / "파일 트리 뷰어"
        shutil.copytree(directory, copy)
        cwd = root / "unrelated"
        cwd.mkdir()
        startup(copy / "FileTreeViewer.exe", cwd, root / "first-startup-error.txt")
        ini = copy / "data/settings/preferences.ini"
        settings = preferences(ini)
        token = uuid.uuid4().hex
        settings.setValue("verification/token", token)
        settings.setValue("preferences/language", "ko")
        settings.setValue("preferences/theme", "Dark")
        settings.sync()
        if settings.status() != QSettings.Status.NoError:
            raise AssertionError("Settings did not save")
        del settings
        # Write a real audit entry in the disposable copy, then verify relocation.
        from operation_history import HistoryStore

        history = copy / "data/history/operation-history.sqlite3"
        HistoryStore(history).append(
            [{"category": "verification", "action": "relocation", "status": "success"}]
        )
        original = rows(history)
        relocated = root / "Relocated program"
        copy.rename(relocated)
        startup(
            relocated / "FileTreeViewer.exe", cwd, root / "relocated-startup-error.txt"
        )
        saved = preferences(relocated / "data/settings/preferences.ini")
        if (
            saved.value("verification/token") != token
            or saved.value("preferences/language") != "ko"
            or saved.value("preferences/theme") != "Dark"
        ):
            raise AssertionError("Settings were lost after relocation")
        del saved
        if rows(relocated / "data/history/operation-history.sqlite3") != original:
            raise AssertionError("History was lost after relocation")
        if (cwd / "data").exists() or (directory / "data").exists():
            raise AssertionError("Verification wrote outside its disposable folder")
    print(
        "PASS: matching multi-size EXE/runtime icons, x64 EXE, live language switching, both languages, Unicode path, unrelated CWD, dual panes, read-only mode, ZIP browse/extraction, Quick Look text/image/hex/PDF, folder totals/structure summary, tree layouts/reveal/expansion, comparison/search hierarchies, virtual-parent write guards, measured transfer bytes, safe failed-file retry and relocated settings/history"
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    if args.source.suffix.lower() != ".zip":
        verify(args.source.resolve())
        return
    checksums = dict(
        reversed(line.split(maxsplit=1))
        for line in (args.source.parent / "SHA256SUMS")
        .read_text(encoding="ascii")
        .splitlines()
        if line.strip()
    )
    with args.source.open("rb") as stream:
        if (
            checksums.get(args.source.name)
            != hashlib.file_digest(stream, "sha256").hexdigest()
        ):
            raise AssertionError("ZIP SHA-256 mismatch")
    verify_archive(args.source)
    with tempfile.TemporaryDirectory(prefix="ftv-unzip-") as tmp:
        with zipfile.ZipFile(args.source) as archive:
            archive.extractall(tmp)
        verify(Path(tmp) / "FileTreeViewer")


if __name__ == "__main__":
    main()
