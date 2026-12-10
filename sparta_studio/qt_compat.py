"""Unified Qt 5 (PySide2 — Windows 7/8/8.1/10/11) and Qt 6 (PySide6 — Windows 10/11) compatibility layer."""

from __future__ import annotations

try:
    from PySide6 import QtCore, QtGui, QtOpenGLWidgets, QtWidgets
    from PySide6.QtGui import QAction
    from PySide6.QtOpenGLWidgets import QOpenGLWidget
    QT_API = "PySide6"
    IS_QT6 = True
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore[no-redef]
    from PySide2.QtWidgets import QAction, QOpenGLWidget  # type: ignore[no-redef]
    QtOpenGLWidgets = QtWidgets  # type: ignore[assignment]
    QT_API = "PySide2"
    IS_QT6 = False

    # Expose Qt 6 .exec() alias on Qt 5 classes that only define .exec_()
    for _cls in (
        QtWidgets.QApplication,
        QtWidgets.QDialog,
        QtWidgets.QMenu,
        QtWidgets.QMessageBox,
        QtWidgets.QFileDialog,
        QtWidgets.QColorDialog,
        QtWidgets.QInputDialog,
        QtWidgets.QProgressDialog,
        QtCore.QEventLoop,
    ):
        if not hasattr(_cls, "exec") and hasattr(_cls, "exec_"):
            _cls.exec = _cls.exec_  # type: ignore[attr-defined]


def qt_event_pos(event):
    """Return cursor QPointF for QMouseEvent across Qt 6 (.position()) and Qt 5 (.localPos())."""
    if hasattr(event, "position"):
        return event.position()
    return event.localPos()


__all__ = [
    "IS_QT6",
    "QAction",
    "QOpenGLWidget",
    "QT_API",
    "QtCore",
    "QtGui",
    "QtOpenGLWidgets",
    "QtWidgets",
    "qt_event_pos",
]
