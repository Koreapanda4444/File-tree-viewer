from __future__ import annotations

import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from version import __version__


def generate_icons():
    """Use one master for Qt's PNG and every Windows icon representation."""
    source = QImage(str(ROOT / "assets" / "app-icon-source.png"))
    if source.isNull() or source.width() != source.height():
        raise ValueError("A square application icon master is required")
    images = []
    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        scaled = source.scaled(
            size,
            size,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not scaled.save(buffer, "PNG"):
            raise RuntimeError("Unable to encode the application icon")
        images.append((size, bytes(data)))
    (ROOT / "assets" / "app-icon.png").write_bytes(images[-1][1])
    offset = 6 + 16 * len(images)
    directory = []
    for size, data in images:
        directory.append(
            struct.pack(
                "<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset
            )
        )
        offset += len(data)
    (ROOT / "assets" / "app-icon.ico").write_bytes(
        struct.pack("<HHH", 0, 1, len(images))
        + b"".join(directory)
        + b"".join(data for _, data in images)
    )


def main():
    generate_icons()
    version = tuple(int(part) for part in __version__.split(".")) + (0,)
    directory = ROOT / "build" / "windows"
    directory.mkdir(parents=True, exist_ok=True)
    metadata = directory / "version.txt"
    fields = {
        "CompanyName": "Koreapanda",
        "FileDescription": "File Tree Viewer",
        "FileVersion": __version__,
        "InternalName": "FileTreeViewer",
        "OriginalFilename": "FileTreeViewer.exe",
        "ProductName": "File Tree Viewer",
        "ProductVersion": __version__,
    }
    strings = ",".join(
        f"StringStruct({key!r}, {value!r})" for key, value in fields.items()
    )
    metadata.write_text(
        f"VSVersionInfo(ffi=FixedFileInfo(filevers={version!r}, prodvers={version!r}, mask=0x3f, flags=0, OS=0x40004, fileType=1, subtype=0, date=(0,0)), kids=[StringFileInfo([StringTable('040904B0', [{strings}])]), VarFileInfo([VarStruct('Translation',[1033,1200])])])",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
