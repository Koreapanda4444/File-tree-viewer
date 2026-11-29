"""Explicit desktop open requests, with literal arguments and no shell changes."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QProcess, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QMessageBox

from ui.i18n import tr


def open_external(path, parent=None, *, choose_program=False):
    if path is None:
        return False
    path = Path(path)
    try:
        path.stat()
        if choose_program:
            if not path.is_file():
                raise ValueError(tr("Select a file to open with another application"))
            program, _ = QFileDialog.getOpenFileName(
                parent,
                tr("Choose an application"),
                "",
                "Programs (*.exe)" if os.name == "nt" else "Applications (*)",
            )
            if not program:
                return False
            if not Path(program).is_file():
                raise FileNotFoundError(program)
            accepted, _pid = QProcess.startDetached(program, [str(path)])
        else:
            accepted = QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        if not accepted:
            raise OSError(
                tr(
                    "The desktop could not start an application for this item. Choose an application or check its file association."
                )
            )
    except (OSError, ValueError) as error:
        QMessageBox.warning(parent, tr("Cannot open item"), str(error))
        return False
    return True
