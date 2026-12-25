from __future__ import annotations

import json
from pathlib import Path
from string import Formatter

from PySide6.QtCore import QLibraryInfo, Qt, QTranslator
from PySide6.QtWidgets import QApplication, QComboBox

SOURCE_ROLE = int(Qt.ItemDataRole.UserRole) + 1000
_language = "en"
_catalog = {}
_reverse_catalog = {}
_qt_translator = None
_initialized = False


class TranslatedText(str):
    """Carry message provenance through Qt setters, never infer it from user text."""

    def __new__(cls, source="", values=None, *, parts=None):
        obj = super().__new__(cls, cls._render(source, values or {}, parts))
        obj.source, obj.values, obj.parts = source, values or {}, parts
        return obj

    @staticmethod
    def _render(source, values, parts):
        if parts is not None:
            return "".join(str(part) for part in parts)
        result = _catalog.get(source, source)
        return (
            result.format(
                **{
                    key: str(value) if isinstance(value, TranslatedText) else value
                    for key, value in values.items()
                }
            )
            if values
            else result
        )

    def __str__(self):
        return self._render(self.source, self.values, self.parts)

    def __add__(self, other):
        return (
            TranslatedText(parts=(self, other))
            if isinstance(other, str)
            else NotImplemented
        )

    def __radd__(self, other):
        return (
            TranslatedText(parts=(other, self))
            if isinstance(other, str)
            else NotImplemented
        )


def join_text(separator, values):
    parts = []
    for value in values:
        if parts:
            parts.append(separator)
        parts.append(value)
    return TranslatedText(parts=tuple(parts))


def file_type_text(value):
    if value.endswith(" File"):
        return tr("{extension} File", extension=value[:-5])
    return tr(value)


def set_language(language):
    global _language, _catalog, _qt_translator, _reverse_catalog, _initialized
    from ui.live_language import install, refresh

    install()
    language = language if language in {"en", "ko"} else "en"
    app = QApplication.instance()
    if (
        _initialized
        and language == _language
        and (app is None or _qt_translator is not None)
    ):
        return
    _language = language if language in {"en", "ko"} else "en"
    _catalog = {}
    if _language == "ko":
        path = Path(__file__).with_name("translations") / "ko.json"
        with path.open(encoding="utf-8") as stream:
            raw = json.load(stream)
        formatter = Formatter()
        for source, translated in raw.items():
            if {
                name for _, name, _, _ in formatter.parse(source) if name is not None
            } == {
                name
                for _, name, _, _ in formatter.parse(translated)
                if name is not None
            }:
                _catalog[source] = translated
    _reverse_catalog = {value: key for key, value in _catalog.items()}
    app = QApplication.instance()
    if app is not None:
        if _qt_translator is not None:
            app.removeTranslator(_qt_translator)
        _qt_translator = QTranslator(app)
        if _language == "ko":
            _qt_translator.load(
                "qt_ko", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
            )
            app.installTranslator(_qt_translator)
    _initialized = True
    refresh()


def tr(source, **values):
    if not isinstance(source, str):
        return source
    if isinstance(source, TranslatedText) and not values:
        return source
    return TranslatedText(source, values)


def source_text(display):
    return _reverse_catalog.get(display, display)


def add_choice(widget, label, *args):
    if isinstance(widget, QComboBox) and isinstance(label, str):
        widget.addItem(tr(label), *args)
        widget.setItemData(widget.count() - 1, label, SOURCE_ROLE)
    else:
        widget.addItem(label, *args)


def add_choices(widget, values):
    for label in values:
        add_choice(widget, label)


def choice_text(widget):
    return widget.currentData(SOURCE_ROLE) or widget.currentText()


def set_choice_text(widget, value):
    index = widget.findData(value, SOURCE_ROLE)
    if index >= 0:
        widget.setCurrentIndex(index)
    else:
        widget.setCurrentText(value)
