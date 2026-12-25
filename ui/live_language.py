"""Refresh explicitly translated Qt text without rebuilding widgets or models.

Only TranslatedText values are registered. Plain strings (paths, document contents,
user names and search input) never become translation keys by matching a catalog.
The adapters cover the Qt text APIs used by the hand-built UI. Weak registrations
and current-value checks also protect deleted widgets and text changed by Qt/users.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import wraps
from time import monotonic
from weakref import WeakKeyDictionary, WeakMethod, ref

from PySide6 import QtCore, QtGui, QtWidgets
from shiboken6 import isValid

_bindings = {}
_callbacks = WeakKeyDictionary()
_installed = False
_updating = False


def _render(value):
    from ui.i18n import TranslatedText

    if isinstance(value, TranslatedText):
        return str(value)
    if isinstance(value, (list, tuple)):
        return type(value)(_render(item) for item in value)
    return value


def on_language_changed(owner, callback):
    _callbacks[owner] = WeakMethod(callback)


def _item_owner(item):
    for cls, method in (
        (QtWidgets.QTableWidgetItem, "tableWidget"),
        (QtWidgets.QListWidgetItem, "listWidget"),
        (QtWidgets.QTreeWidgetItem, "treeWidget"),
        (QtGui.QStandardItem, "model"),
    ):
        if isinstance(item, cls):
            return getattr(item, method)()
    return None


def _retain_item(item):
    if id(item) not in _bindings:
        return
    owner = _item_owner(item)
    if owner is not None:
        if not hasattr(owner, "_ftv_translated_items"):
            owner._ftv_translated_items = {}
        owner._ftv_translated_items[id(item)] = item


def _item_container(cls, method, *, prune=False):
    original = getattr(cls, method)

    @wraps(original)
    def call(obj, *args, **kwargs):
        result = original(obj, *args, **kwargs)
        if prune:
            items = getattr(obj, "_ftv_translated_items", {})
            for identity, item in list(items.items()):
                if not isValid(item) or _item_owner(item) is not obj:
                    items.pop(identity, None)
        for value in args:
            if isinstance(
                value,
                (
                    QtWidgets.QTableWidgetItem,
                    QtWidgets.QListWidgetItem,
                    QtWidgets.QTreeWidgetItem,
                    QtGui.QStandardItem,
                ),
            ):
                _retain_item(value)
        return result

    setattr(cls, method, call)


@dataclass
class Binding:
    setter: object
    getter: str
    parameters: tuple
    source: object
    last: str
    anchor: object = None
    deadline: float | None = None


def _bind(obj, setter, getter, parameters, value):
    from ui.i18n import TranslatedText

    anchor = None
    key_parameters = parameters
    if isinstance(obj, QtWidgets.QTabWidget) and getter in ("tabText", "tabToolTip"):
        child = obj.widget(parameters[0])
        if child is None:
            return
        anchor = ref(child)
        key_parameters = (id(child),)
    key = (getter, key_parameters)
    identity = id(obj)
    entry = _bindings.get(identity)
    if entry is None and not isinstance(value, TranslatedText):
        return
    if entry is None:
        values = {}

        def removed(reference):
            current = _bindings.get(identity)
            if current is not None and current[0] is reference:
                _bindings.pop(identity, None)

        _bindings[identity] = ref(obj, removed), values
        obj._ftv_translated_text = values
    else:
        values = entry[1]
    if isinstance(value, TranslatedText):
        values[key] = Binding(setter, getter, parameters, value, str(value), anchor)
        _retain_item(obj)
    else:
        values.pop(key, None)
    if not values:
        _bindings.pop(identity, None)


def _setter(cls, name, getter, parameter_count=0):
    original = getattr(cls, name)

    @wraps(original)
    def call(obj, *args, **kwargs):
        result = original(
            obj,
            *map(_render, args),
            **{key: _render(value) for key, value in kwargs.items()},
        )
        if (
            not _updating
            and len(args) > parameter_count
            and (
                not isinstance(obj, (QtWidgets.QPlainTextEdit, QtWidgets.QTextEdit))
                or obj.isReadOnly()
            )
        ):
            _bind(
                obj,
                original,
                getter,
                tuple(args[:parameter_count]),
                args[parameter_count],
            )
        return result

    setattr(cls, name, call)


def _status_bar():
    original = QtWidgets.QStatusBar.showMessage

    @wraps(original)
    def show(obj, message, timeout=0):
        result = original(obj, _render(message), timeout)
        if not _updating:
            _bind(obj, original, "currentMessage", (), message)
            entry = _bindings.get(id(obj))
            if entry and (binding := entry[1].get(("currentMessage", ()))):
                binding.deadline = monotonic() + timeout / 1000 if timeout else None
        return result

    QtWidgets.QStatusBar.showMessage = show


def _constructor(cls, setter):
    original = cls.__init__

    @wraps(original)
    def construct(obj, *args, **kwargs):
        from ui.i18n import TranslatedText

        original(
            obj,
            *map(_render, args),
            **{key: _render(value) for key, value in kwargs.items()},
        )
        for arg in (*args, kwargs.get("text"), kwargs.get("title")):
            if isinstance(arg, TranslatedText):
                getattr(obj, setter)(arg)
                break
        for name in (
            "windowTitle",
            "toolTip",
            "statusTip",
            "whatsThis",
            "accessibleName",
        ):
            if isinstance(kwargs.get(name), TranslatedText):
                getattr(obj, "set" + name[0].upper() + name[1:])(kwargs[name])

    cls.__init__ = construct


def _menu(cls, method):
    original = getattr(cls, method)

    @wraps(original)
    def add(obj, *args, **kwargs):
        from ui.i18n import TranslatedText

        result = original(obj, *args, **kwargs)
        title = next((v for v in args if isinstance(v, TranslatedText)), None)
        if title is not None:
            if isinstance(result, QtWidgets.QMenu):
                result.setTitle(title)
            elif isinstance(result, QtGui.QAction):
                result.setText(title)
        return result

    setattr(cls, method, add)


def _tab_methods():
    from ui.i18n import TranslatedText

    for name in ("addTab", "insertTab"):
        original = getattr(QtWidgets.QTabWidget, name)

        def add(obj, *args, _original=original, **kwargs):
            index = _original(obj, *args, **kwargs)
            text = next((v for v in args if isinstance(v, TranslatedText)), None)
            if text is not None:
                obj.setTabText(index, text)
            return index

        setattr(QtWidgets.QTabWidget, name, add)


def _form_method(name, offset):
    original = getattr(QtWidgets.QFormLayout, name)

    @wraps(original)
    def add(obj, *args):
        from ui.i18n import TranslatedText

        result = original(obj, *args)
        if len(args) > offset + 1 and isinstance(args[offset], TranslatedText):
            label = obj.labelForField(args[offset + 1])
            if isinstance(label, QtWidgets.QLabel):
                label.setText(args[offset])
        return result

    setattr(QtWidgets.QFormLayout, name, add)


def _headers(cls, method, item_method, item_setter):
    original = getattr(cls, method)

    @wraps(original)
    def set_headers(obj, labels):
        from ui.i18n import TranslatedText

        labels = tuple(labels)
        result = original(obj, labels)
        for column, value in enumerate(labels):
            if isinstance(value, TranslatedText):
                item = (
                    getattr(obj, item_method)(column)
                    if item_method != "headerItem"
                    else obj.headerItem()
                )
                if item is not None:
                    getattr(item, item_setter)(
                        column, value
                    ) if item_method == "headerItem" else getattr(item, item_setter)(
                        value
                    )
        return result

    setattr(cls, method, set_headers)


def _tree_item_constructor():
    original = QtWidgets.QTreeWidgetItem.__init__

    @wraps(original)
    def construct(obj, *args, **kwargs):
        from ui.i18n import TranslatedText

        original(obj, *args, **kwargs)
        for arg in args:
            if isinstance(arg, (tuple, list)):
                for column, value in enumerate(arg):
                    if isinstance(value, TranslatedText):
                        obj.setText(column, value)

    QtWidgets.QTreeWidgetItem.__init__ = construct


class _ModalText(QtCore.QObject):
    def __init__(self, kind, title, message, items):
        super().__init__()
        self.kind, self.title, self.message, self.items = kind, title, message, items
        self.bound = False
        self.dialog = None

    def eventFilter(self, watched, event):
        if (
            event.type() == QtCore.QEvent.Type.Show
            and isinstance(watched, self.kind)
            and not self.bound
        ):
            self.bound = True
            self.dialog = watched
            watched.setWindowTitle(self.title)
            if isinstance(watched, QtWidgets.QMessageBox):
                watched.setText(self.message)
            elif isinstance(watched, QtWidgets.QInputDialog):
                watched.setLabelText(self.message)
                if self.items is not None:
                    combo = watched.findChild(QtWidgets.QComboBox)
                    if combo is not None:
                        for index, value in enumerate(self.items):
                            combo.setItemText(index, value)
        return False


def _modal(kind, name):
    original = getattr(kind, name)

    @wraps(original)
    def show(*args, **kwargs):
        title = (
            args[1]
            if len(args) > 1
            else kwargs.get("caption" if kind is QtWidgets.QFileDialog else "title", "")
        )
        message = (
            args[2]
            if len(args) > 2
            else kwargs.get("text" if kind is QtWidgets.QMessageBox else "label", "")
        )
        items = (
            (args[3] if len(args) > 3 else kwargs.get("items"))
            if name == "getItem"
            else None
        )
        observer = _ModalText(kind, title, message, items)
        app = QtWidgets.QApplication.instance()
        app.installEventFilter(observer)
        try:
            result = original(
                *map(_render, args),
                **{key: _render(value) for key, value in kwargs.items()},
            )
            if items is not None:
                selected, accepted = result
                # Return the original opt-in label so index/policy mappings stay
                # stable even when language changes inside the modal event loop.
                selected = next(
                    (item for item in items if _render(item) == selected), selected
                )
                result = selected, accepted
            return result
        finally:
            app.removeEventFilter(observer)

    setattr(kind, name, staticmethod(show))


def install():
    global _installed
    if _installed:
        return
    _installed = True
    # Text inputs are intentionally excluded; only their UI placeholders are bound.
    for cls, setter, getter, count in (
        (QtWidgets.QWidget, "setWindowTitle", "windowTitle", 0),
        (QtWidgets.QWidget, "setToolTip", "toolTip", 0),
        (QtWidgets.QWidget, "setStatusTip", "statusTip", 0),
        (QtWidgets.QWidget, "setWhatsThis", "whatsThis", 0),
        (QtWidgets.QWidget, "setAccessibleName", "accessibleName", 0),
        (QtWidgets.QLabel, "setText", "text", 0),
        (QtWidgets.QAbstractButton, "setText", "text", 0),
        (QtWidgets.QGroupBox, "setTitle", "title", 0),
        (QtWidgets.QLineEdit, "setPlaceholderText", "placeholderText", 0),
        (QtWidgets.QComboBox, "setItemText", "itemText", 1),
        (QtWidgets.QInputDialog, "setLabelText", "labelText", 0),
        (QtWidgets.QPlainTextEdit, "setPlaceholderText", "placeholderText", 0),
        (QtWidgets.QPlainTextEdit, "setPlainText", "toPlainText", 0),
        (QtWidgets.QTextEdit, "setPlainText", "toPlainText", 0),
        (QtWidgets.QMenu, "setTitle", "title", 0),
        (QtGui.QAction, "setText", "text", 0),
        (QtGui.QAction, "setToolTip", "toolTip", 0),
        (QtGui.QAction, "setStatusTip", "statusTip", 0),
        (QtWidgets.QTabWidget, "setTabText", "tabText", 1),
        (QtWidgets.QTabWidget, "setTabToolTip", "tabToolTip", 1),
        (QtWidgets.QMessageBox, "setText", "text", 0),
        (QtWidgets.QMessageBox, "setWindowTitle", "windowTitle", 0),
        (QtWidgets.QMessageBox, "setInformativeText", "informativeText", 0),
        (QtWidgets.QMessageBox, "setDetailedText", "detailedText", 0),
        (QtWidgets.QListWidgetItem, "setText", "text", 0),
        (QtWidgets.QTableWidgetItem, "setText", "text", 0),
        (QtWidgets.QTreeWidgetItem, "setText", "text", 1),
        (QtGui.QStandardItem, "setText", "text", 0),
    ):
        _setter(cls, setter, getter, count)
    for cls, setter in (
        (QtWidgets.QLabel, "setText"),
        (QtWidgets.QPushButton, "setText"),
        (QtWidgets.QCheckBox, "setText"),
        (QtWidgets.QRadioButton, "setText"),
        (QtWidgets.QGroupBox, "setTitle"),
        (QtWidgets.QMenu, "setTitle"),
        (QtGui.QAction, "setText"),
        (QtWidgets.QListWidgetItem, "setText"),
        (QtWidgets.QTableWidgetItem, "setText"),
        (QtGui.QStandardItem, "setText"),
    ):
        _constructor(cls, setter)
    for cls in (QtWidgets.QMenu, QtWidgets.QMenuBar):
        _menu(cls, "addMenu")
        _menu(cls, "addAction")
    _tab_methods()
    _form_method("addRow", 0)
    _form_method("insertRow", 1)
    _headers(
        QtWidgets.QTableWidget,
        "setHorizontalHeaderLabels",
        "horizontalHeaderItem",
        "setText",
    )
    _headers(QtWidgets.QTreeWidget, "setHeaderLabels", "headerItem", "setText")
    _headers(
        QtGui.QStandardItemModel,
        "setHorizontalHeaderLabels",
        "horizontalHeaderItem",
        "setText",
    )
    _tree_item_constructor()
    _status_bar()
    for name in ("question", "information", "warning", "critical", "about"):
        _modal(QtWidgets.QMessageBox, name)
    for name in ("getText", "getMultiLineText", "getItem", "getInt", "getDouble"):
        _modal(QtWidgets.QInputDialog, name)
    for name in (
        "getOpenFileName",
        "getOpenFileNames",
        "getSaveFileName",
        "getExistingDirectory",
    ):
        _modal(QtWidgets.QFileDialog, name)
    for cls, methods in (
        (
            QtWidgets.QTableWidget,
            ("setItem", "setHorizontalHeaderItem", "setVerticalHeaderItem"),
        ),
        (QtWidgets.QListWidget, ("addItem", "insertItem")),
        (
            QtWidgets.QTreeWidget,
            ("addTopLevelItem", "insertTopLevelItem", "setHeaderItem"),
        ),
        (
            QtGui.QStandardItemModel,
            ("setItem", "setHorizontalHeaderItem", "setVerticalHeaderItem"),
        ),
    ):
        for method in methods:
            _item_container(cls, method)
    for cls, methods in (
        (
            QtWidgets.QTableWidget,
            ("clear", "clearContents", "setRowCount", "setColumnCount"),
        ),
        (QtWidgets.QListWidget, ("clear",)),
        (QtWidgets.QTreeWidget, ("clear",)),
        (QtGui.QStandardItemModel, ("clear", "setRowCount", "setColumnCount")),
    ):
        for method in methods:
            _item_container(cls, method, prune=True)


def refresh():
    from ui.i18n import SOURCE_ROLE, tr

    global _updating
    app = QtWidgets.QApplication.instance()
    if app is None:
        return
    _updating = True
    try:
        for identity, (reference, values) in list(_bindings.items()):
            obj = reference()
            if obj is None or not isValid(obj):
                _bindings.pop(identity, None)
                continue
            owner = obj if isinstance(obj, QtCore.QObject) else None
            if isinstance(obj, QtWidgets.QTableWidgetItem):
                owner = obj.tableWidget()
            elif isinstance(obj, QtWidgets.QListWidgetItem):
                owner = obj.listWidget()
            elif isinstance(obj, QtWidgets.QTreeWidgetItem):
                owner = obj.treeWidget()
            blocker = QtCore.QSignalBlocker(owner) if owner else None
            try:
                for key, binding in list(values.items()):
                    parameters = binding.parameters
                    if binding.anchor is not None:
                        child = binding.anchor()
                        index = (
                            obj.indexOf(child)
                            if child is not None and isValid(child)
                            else -1
                        )
                        if index < 0:
                            values.pop(key, None)
                            continue
                        parameters = (index,)
                    if getattr(obj, binding.getter)(*parameters) != binding.last:
                        values.pop(key, None)
                        continue
                    if (
                        isinstance(obj, (QtWidgets.QPlainTextEdit, QtWidgets.QTextEdit))
                        and not obj.isReadOnly()
                    ):
                        values.pop(key, None)
                        continue
                    text = str(binding.source)
                    if binding.getter == "currentMessage":
                        if (
                            binding.deadline is not None
                            and binding.deadline <= monotonic()
                        ):
                            values.pop(key, None)
                            continue
                        timeout = (
                            max(1, int((binding.deadline - monotonic()) * 1000))
                            if binding.deadline
                            else 0
                        )
                        binding.setter(obj, text, timeout)
                    else:
                        binding.setter(obj, *parameters, text)
                    binding.last = text
            finally:
                del blocker
        for widget in app.allWidgets():
            widget.update()
            if isinstance(widget, QtWidgets.QComboBox):
                blocker = QtCore.QSignalBlocker(widget)
                try:
                    for index in range(widget.count()):
                        source = widget.itemData(index, SOURCE_ROLE)
                        if source is not None:
                            widget.setItemText(index, tr(source))
                finally:
                    del blocker
            if isinstance(widget, QtWidgets.QAbstractItemView) and widget.model():
                model = widget.model()
                header = (
                    widget.header()
                    if isinstance(widget, QtWidgets.QTreeView)
                    else widget.horizontalHeader()
                    if isinstance(widget, QtWidgets.QTableView)
                    else None
                )
                if header is not None and header.count():
                    model.headerDataChanged.emit(
                        QtCore.Qt.Orientation.Horizontal, 0, header.count() - 1
                    )
                widget.viewport().update()
        for obj, reference in list(_callbacks.items()):
            callback = reference()
            if isValid(obj) and callback:
                callback()
    finally:
        _updating = False
