"""Crisp HiDPI pure-QPainter vector icon engine for SPARTA 3D Model Studio PRO.

Zero external SVG/PNG dependencies (PySide2 / Win7 SP1 / Win10 / Win11 / Linux safe,
no QtSvg DLL required). All icons render anti-aliased at 2x scale and are cached.
"""

from __future__ import annotations

import math
from functools import lru_cache

from sparta_studio.qt_compat import QtCore, QtGui

Qt = QtCore.Qt
QPointF = QtCore.QPointF
QRectF = QtCore.QRectF
QColor = QtGui.QColor
QIcon = QtGui.QIcon
QLinearGradient = QtGui.QLinearGradient
QPainter = QtGui.QPainter
QPainterPath = QtGui.QPainterPath
QPen = QtGui.QPen
QPixmap = QtGui.QPixmap


def _pen(color: str | QColor, width: float = 1.65) -> QPen:
    p = QPen(QColor(color) if isinstance(color, str) else color)
    p.setWidthF(width)
    p.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return p


@lru_cache(maxsize=256)
def get_icon(name: str, color: str = "#DCE6F5", size: int = 18, accent: str = "#F0BA49") -> QIcon:
    """Return a razor-sharp 2x HiDPI vector QIcon drawn on a 24x24 virtual canvas."""
    dpr = 2
    px = QPixmap(size * dpr, size * dpr)
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    scale = (size * dpr) / 24.0
    p.scale(scale, scale)

    c_main = QColor(color)
    c_acc = QColor(accent)
    p.setPen(_pen(c_main, 1.75))
    p.setBrush(Qt.BrushStyle.NoBrush)

    if name == "brand_shield":
        # SPARTA geometric crest: shield + gold inner spear/diamond
        grad = QLinearGradient(2, 2, 22, 22)
        grad.setColorAt(0.0, QColor("#C6282E"))
        grad.setColorAt(1.0, QColor("#E8AA34"))
        shield = QPainterPath()
        shield.moveTo(12, 2.0)
        shield.lineTo(20.5, 5.2)
        shield.lineTo(19.2, 13.8)
        shield.quadTo(17.5, 19.4, 12.0, 22.0)
        shield.quadTo(6.5, 19.4, 4.8, 13.8)
        shield.lineTo(3.5, 5.2)
        shield.closeSubpath()
        p.setBrush(grad)
        p.setPen(_pen("#F8D47C", 1.1))
        p.drawPath(shield)
        # Inner crisp 3D cube/chevron mark
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(_pen("#FFF8E8", 1.7))
        p.drawLine(QPointF(12, 6.2), QPointF(16.6, 8.8))
        p.drawLine(QPointF(12, 6.2), QPointF(7.4, 8.8))
        p.drawLine(QPointF(12, 11.4), QPointF(16.6, 8.8))
        p.drawLine(QPointF(12, 11.4), QPointF(7.4, 8.8))
        p.drawLine(QPointF(12, 11.4), QPointF(12, 17.5))
        p.drawLine(QPointF(7.4, 8.8), QPointF(7.4, 14.5))
        p.drawLine(QPointF(16.6, 8.8), QPointF(16.6, 14.5))
        p.drawLine(QPointF(7.4, 14.5), QPointF(12, 17.5))
        p.drawLine(QPointF(16.6, 14.5), QPointF(12, 17.5))

    elif name == "hub":
        for rx, ry, is_acc in [(3.5, 3.5, True), (13.5, 3.5, False), (3.5, 13.5, False), (13.5, 13.5, False)]:
            p.setPen(_pen(c_acc if is_acc else c_main, 1.75))
            if is_acc:
                f = QColor(c_acc); f.setAlpha(45); p.setBrush(f)
            else:
                p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(rx, ry, 7.0, 7.0), 2.0, 2.0)

    elif name == "open":
        path = QPainterPath()
        path.moveTo(3.0, 6.5)
        path.lineTo(3.0, 18.5)
        path.quadTo(3.0, 19.5, 4.2, 19.5)
        path.lineTo(19.8, 19.5)
        path.quadTo(21.0, 19.5, 21.0, 18.2)
        path.lineTo(21.0, 8.8)
        path.quadTo(21.0, 7.6, 19.8, 7.6)
        path.lineTo(11.6, 7.6)
        path.lineTo(9.4, 5.2)
        path.lineTo(4.2, 5.2)
        path.quadTo(3.0, 5.2, 3.0, 6.5)
        p.drawPath(path)
        p.setPen(_pen(c_acc, 1.65))
        p.drawLine(QPointF(12.0, 16.0), QPointF(12.0, 10.8))
        p.drawLine(QPointF(9.6, 13.0), QPointF(12.0, 10.6))
        p.drawLine(QPointF(14.4, 13.0), QPointF(12.0, 10.6))

    elif name == "save":
        p.drawRoundedRect(QRectF(4.0, 3.5, 16.0, 17.0), 2.2, 2.2)
        p.drawRect(QRectF(7.5, 3.5, 8.5, 5.2))
        p.setPen(_pen(c_acc, 1.65))
        p.drawRoundedRect(QRectF(7.2, 12.6, 9.6, 7.9), 1.2, 1.2)
        p.drawLine(QPointF(9.5, 15.6), QPointF(14.5, 15.6))

    elif name == "undo":
        path = QPainterPath()
        path.moveTo(9.2, 8.2)
        path.lineTo(4.4, 12.0)
        path.lineTo(9.2, 15.8)
        p.drawPath(path)
        arc = QPainterPath()
        arc.moveTo(5.2, 12.0)
        arc.lineTo(14.5, 12.0)
        arc.quadTo(19.5, 12.0, 19.5, 16.0)
        arc.quadTo(19.5, 19.0, 15.5, 19.0)
        p.drawPath(arc)

    elif name == "redo":
        path = QPainterPath()
        path.moveTo(14.8, 8.2)
        path.lineTo(19.6, 12.0)
        path.lineTo(14.8, 15.8)
        p.drawPath(path)
        arc = QPainterPath()
        arc.moveTo(18.8, 12.0)
        arc.lineTo(9.5, 12.0)
        arc.quadTo(4.5, 12.0, 4.5, 16.0)
        arc.quadTo(4.5, 19.0, 8.5, 19.0)
        p.drawPath(arc)

    elif name == "layers":
        # Top glowing cyan/accent diamond + 2 lower stacked sheets
        top = QPainterPath()
        top.moveTo(12.0, 3.2)
        top.lineTo(20.5, 7.8)
        top.lineTo(12.0, 12.4)
        top.lineTo(3.5, 7.8)
        top.closeSubpath()
        fill = QColor(c_acc); fill.setAlpha(55)
        p.setBrush(fill)
        p.setPen(_pen(c_acc, 1.75))
        p.drawPath(top)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(_pen(c_main, 1.7))
        for dy in (4.2, 8.2):
            p.drawLine(QPointF(3.5, 7.8 + dy), QPointF(12.0, 12.4 + dy))
            p.drawLine(QPointF(12.0, 12.4 + dy), QPointF(20.5, 7.8 + dy))

    elif name == "pack":
        # 3D isometric box + '+' accent
        p.drawLine(QPointF(12, 3.2), QPointF(19.5, 7.3))
        p.drawLine(QPointF(12, 3.2), QPointF(4.5, 7.3))
        p.drawLine(QPointF(4.5, 7.3), QPointF(4.5, 16.2))
        p.drawLine(QPointF(4.5, 16.2), QPointF(12, 20.5))
        p.drawLine(QPointF(12, 11.6), QPointF(12, 20.5))
        p.drawLine(QPointF(4.5, 7.3), QPointF(12, 11.6))
        p.drawLine(QPointF(19.5, 7.3), QPointF(12, 11.6))
        p.drawLine(QPointF(19.5, 7.3), QPointF(19.5, 12.2))
        p.setPen(_pen(c_acc, 2.0))
        p.drawLine(QPointF(17.6, 14.4), QPointF(17.6, 20.4))
        p.drawLine(QPointF(14.6, 17.4), QPointF(20.6, 17.4))

    elif name == "kitbash":
        # Stylized character/shield + attached wing/crest accent
        p.drawEllipse(QPointF(12.0, 7.5), 3.3, 3.3)
        body = QPainterPath()
        body.moveTo(6.2, 20.0)
        body.quadTo(6.5, 13.4, 12.0, 13.4)
        body.quadTo(17.5, 13.4, 17.8, 20.0)
        p.drawPath(body)
        p.setPen(_pen(c_acc, 1.8))
        p.drawLine(QPointF(8.6, 4.2), QPointF(12.0, 2.5))
        p.drawLine(QPointF(15.4, 4.2), QPointF(12.0, 2.5))

    elif name == "sprites":
        # Filmstrip / sprite sheet frame with inner spark
        p.drawRoundedRect(QRectF(3.5, 4.5, 17.0, 15.0), 2.2, 2.2)
        p.drawLine(QPointF(7.2, 4.5), QPointF(7.2, 19.5))
        p.drawLine(QPointF(16.8, 4.5), QPointF(16.8, 19.5))
        for y in (8.2, 12.0, 15.8):
            p.drawLine(QPointF(3.5, y), QPointF(7.2, y))
            p.drawLine(QPointF(16.8, y), QPointF(20.5, y))
        p.setPen(_pen(c_acc, 1.75))
        p.drawLine(QPointF(12.0, 8.6), QPointF(12.0, 15.4))
        p.drawLine(QPointF(9.2, 12.0), QPointF(14.8, 12.0))

    elif name == "maps":
        # Folded 3D map with location pin
        path = QPainterPath()
        path.moveTo(3.2, 6.2)
        path.lineTo(9.0, 4.0)
        path.lineTo(15.0, 6.2)
        path.lineTo(20.8, 4.0)
        path.lineTo(20.8, 17.8)
        path.lineTo(15.0, 20.0)
        path.lineTo(9.0, 17.8)
        path.lineTo(3.2, 20.0)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(9.0, 4.0), QPointF(9.0, 17.8))
        p.setPen(_pen(c_acc, 1.8))
        p.drawLine(QPointF(15.0, 6.2), QPointF(15.0, 20.0))

    elif name == "sound":
        # Crisp audio waveform bars
        bars = [(4.5, 10.0, 14.0, False), (8.2, 6.0, 18.0, True), (12.0, 3.8, 20.2, True), (15.8, 7.2, 16.8, True), (19.5, 9.8, 14.2, False)]
        for x, y1, y2, hi in bars:
            p.setPen(_pen(c_acc if hi else c_main, 2.1))
            p.drawLine(QPointF(x, y1), QPointF(x, y2))

    elif name == "auditor":
        # Shield + crisp checkmark
        sh = QPainterPath()
        sh.moveTo(12.0, 3.0)
        sh.lineTo(19.5, 6.0)
        sh.lineTo(18.5, 13.5)
        sh.quadTo(17.0, 18.5, 12.0, 21.0)
        sh.quadTo(7.0, 18.5, 5.5, 13.5)
        sh.lineTo(4.5, 6.0)
        sh.closeSubpath()
        p.drawPath(sh)
        p.setPen(_pen(c_acc, 2.0))
        p.drawLine(QPointF(8.6, 12.2), QPointF(11.1, 14.8))
        p.drawLine(QPointF(11.1, 14.8), QPointF(15.8, 9.4))

    elif name == "pro":
        # 3 modern horizontal sliders
        for y, kx in [(6.5, 9.5), (12.0, 15.5), (17.5, 10.5)]:
            p.setPen(_pen(c_main, 1.65))
            p.drawLine(QPointF(3.5, y), QPointF(20.5, y))
            p.setBrush(QColor("#111722"))
            p.setPen(_pen(c_acc, 1.85))
            p.drawEllipse(QPointF(kx, y), 2.3, 2.3)

    elif name == "simple":
        # Clean 4-point sparkle star
        star = QPainterPath()
        star.moveTo(12, 3.0)
        star.quadTo(12.6, 11.4, 21.0, 12.0)
        star.quadTo(12.6, 12.6, 12.0, 21.0)
        star.quadTo(11.4, 12.6, 3.0, 12.0)
        star.quadTo(11.4, 11.4, 12.0, 3.0)
        fill = QColor(c_acc); fill.setAlpha(55)
        p.setBrush(fill)
        p.setPen(_pen(c_acc, 1.7))
        p.drawPath(star)

    elif name == "spark":
        # Glowing plasma/flame drop
        fl = QPainterPath()
        fl.moveTo(12.0, 3.0)
        fl.cubicTo(17.5, 8.2, 18.8, 12.6, 17.5, 16.8)
        fl.quadTo(15.8, 20.8, 12.0, 20.8)
        fl.quadTo(8.2, 20.8, 6.5, 16.8)
        fl.cubicTo(5.2, 12.6, 6.5, 8.2, 12.0, 3.0)
        fill = QColor(c_acc); fill.setAlpha(65)
        p.setBrush(fill)
        p.setPen(_pen(c_acc, 1.7))
        p.drawPath(fl)

    elif name == "aura":
        p.setPen(_pen(c_acc, 1.65))
        p.drawEllipse(QPointF(12, 12), 8.2, 8.2)
        p.setPen(_pen(c_main, 1.65))
        p.drawEllipse(QPointF(12, 12), 4.2, 4.2)
        p.setBrush(c_acc)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(12, 12), 1.6, 1.6)

    elif name == "mask":
        # Clean visor/mask contour
        mk = QPainterPath()
        mk.moveTo(4.0, 7.5)
        mk.quadTo(12.0, 4.5, 20.0, 7.5)
        mk.lineTo(19.0, 14.5)
        mk.quadTo(16.0, 19.2, 12.0, 19.2)
        mk.quadTo(8.0, 19.2, 5.0, 14.5)
        mk.closeSubpath()
        p.drawPath(mk)
        p.setPen(_pen(c_acc, 1.8))
        p.drawLine(QPointF(7.8, 11.4), QPointF(10.4, 11.4))
        p.drawLine(QPointF(13.6, 11.4), QPointF(16.2, 11.4))

    elif name == "cube":
        p.drawLine(QPointF(12, 3.2), QPointF(19.5, 7.4))
        p.drawLine(QPointF(12, 3.2), QPointF(4.5, 7.4))
        p.drawLine(QPointF(19.5, 7.4), QPointF(19.5, 16.4))
        p.drawLine(QPointF(4.5, 7.4), QPointF(4.5, 16.4))
        p.drawLine(QPointF(4.5, 16.4), QPointF(12, 20.6))
        p.drawLine(QPointF(19.5, 16.4), QPointF(12, 20.6))
        p.setPen(_pen(c_acc, 1.6))
        p.drawLine(QPointF(4.5, 7.4), QPointF(12, 11.7))
        p.drawLine(QPointF(19.5, 7.4), QPointF(12, 11.7))
        p.drawLine(QPointF(12, 11.7), QPointF(12, 20.6))

    elif name == "brush":
        p.drawLine(QPointF(19.2, 4.8), QPointF(11.0, 13.0))
        p.setPen(_pen(c_acc, 1.8))
        tip = QPainterPath()
        tip.moveTo(11.0, 13.0)
        tip.quadTo(6.8, 13.2, 5.5, 16.5)
        tip.quadTo(4.6, 19.2, 4.2, 19.8)
        tip.quadTo(8.5, 19.8, 11.0, 17.5)
        tip.quadTo(12.2, 16.2, 11.0, 13.0)
        fill = QColor(c_acc); fill.setAlpha(60)
        p.setBrush(fill)
        p.drawPath(tip)

    elif name == "target":
        p.drawEllipse(QPointF(12, 12), 7.6, 7.6)
        p.setPen(_pen(c_acc, 1.75))
        p.drawLine(QPointF(12, 2.5), QPointF(12, 7.2))
        p.drawLine(QPointF(12, 16.8), QPointF(12, 21.5))
        p.drawLine(QPointF(2.5, 12), QPointF(7.2, 12))
        p.drawLine(QPointF(16.8, 12), QPointF(21.5, 12))
        p.setBrush(c_acc)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(12, 12), 1.8, 1.8)

    elif name == "camera":
        p.drawRoundedRect(QRectF(3.5, 6.8, 17.0, 12.2), 2.4, 2.4)
        p.drawLine(QPointF(8.0, 6.8), QPointF(9.6, 4.4))
        p.drawLine(QPointF(9.6, 4.4), QPointF(14.4, 4.4))
        p.drawLine(QPointF(14.4, 4.4), QPointF(16.0, 6.8))
        p.setPen(_pen(c_acc, 1.75))
        p.drawEllipse(QPointF(12.0, 12.9), 3.3, 3.3)

    elif name == "moon":
        path = QPainterPath()
        path.moveTo(15.2, 4.4)
        path.arcTo(QRectF(4.4, 4.4, 15.2, 15.2), 62, 232)
        path.cubicTo(11.2, 16.2, 11.2, 7.8, 15.2, 4.4)
        fill = QColor(c_acc); fill.setAlpha(65)
        p.setBrush(fill)
        p.setPen(_pen(c_acc, 1.7))
        p.drawPath(path)

    elif name == "sun":
        p.setPen(_pen(c_acc, 1.75))
        p.drawEllipse(QPointF(12, 12), 4.0, 4.0)
        for deg in range(0, 360, 45):
            rad = math.radians(deg)
            p.drawLine(
                QPointF(12 + math.cos(rad) * 6.4, 12 + math.sin(rad) * 6.4),
                QPointF(12 + math.cos(rad) * 9.0, 12 + math.sin(rad) * 9.0),
            )

    elif name == "search":
        p.drawEllipse(QPointF(10.5, 10.5), 6.2, 6.2)
        p.setPen(_pen(c_acc, 2.0))
        p.drawLine(QPointF(15.2, 15.2), QPointF(20.0, 20.0))

    elif name == "play":
        tri = QPainterPath()
        tri.moveTo(7.2, 5.2)
        tri.lineTo(18.8, 12.0)
        tri.lineTo(7.2, 18.8)
        tri.closeSubpath()
        p.setBrush(c_acc)
        p.setPen(_pen(c_acc, 1.4))
        p.drawPath(tri)

    elif name == "pause":
        p.setBrush(c_acc)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(6.5, 5.2, 3.8, 13.6), 1.2, 1.2)
        p.drawRoundedRect(QRectF(13.7, 5.2, 3.8, 13.6), 1.2, 1.2)

    elif name == "expand":
        for sx, sy in [(4.2, 4.2), (19.8, 4.2), (4.2, 19.8), (19.8, 19.8)]:
            dx = 4.6 if sx < 12 else -4.6
            dy = 4.6 if sy < 12 else -4.6
            p.drawLine(QPointF(sx, sy), QPointF(sx + dx, sy))
            p.drawLine(QPointF(sx, sy), QPointF(sx, sy + dy))

    elif name == "palette":
        p.drawEllipse(QPointF(12, 12), 8.2, 8.2)
        for cx, cy, col in [(8.5, 9.2, "#E84855"), (13.2, 7.6, "#F4C451"), (16.2, 11.4, "#3CCDF2"), (11.2, 15.6, "#3AD47C")]:
            p.setBrush(QColor(col))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(cx, cy), 1.75, 1.75)

    elif name == "text":
        p.setPen(_pen(c_main, 2.0))
        p.drawLine(QPointF(5.2, 6.0), QPointF(18.8, 6.0))
        p.drawLine(QPointF(12.0, 6.0), QPointF(12.0, 18.5))
        p.setPen(_pen(c_acc, 1.8))
        p.drawLine(QPointF(8.2, 19.5), QPointF(15.8, 19.5))

    elif name == "bolt":
        bolt = QPainterPath()
        bolt.moveTo(13.6, 3.0)
        bolt.lineTo(6.0, 13.2)
        bolt.lineTo(11.6, 13.2)
        bolt.lineTo(10.2, 21.0)
        bolt.lineTo(18.0, 10.6)
        bolt.lineTo(12.4, 10.6)
        bolt.closeSubpath()
        fill = QColor(c_acc); fill.setAlpha(60)
        p.setBrush(fill)
        p.setPen(_pen(c_acc, 1.7))
        p.drawPath(bolt)

    elif name == "spray":
        p.drawRoundedRect(QRectF(6.8, 8.8, 8.4, 11.6), 1.8, 1.8)
        p.drawRect(QRectF(9.2, 5.8, 3.6, 3.0))
        p.setPen(_pen(c_acc, 1.9))
        for px_c, py_c in [(16.5, 6.2), (19.0, 4.8), (19.0, 7.6), (17.2, 9.2)]:
            p.drawPoint(QPointF(px_c, py_c))

    elif name == "sky":
        p.drawRoundedRect(QRectF(3.5, 4.5, 17.0, 15.0), 2.2, 2.2)
        p.drawLine(QPointF(4.2, 16.5), QPointF(9.5, 11.2))
        p.drawLine(QPointF(9.5, 11.2), QPointF(13.2, 14.8))
        p.drawLine(QPointF(13.2, 14.8), QPointF(16.2, 12.2))
        p.drawLine(QPointF(16.2, 12.2), QPointF(19.8, 16.5))
        p.setBrush(c_acc); p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(15.5, 8.5), 1.9, 1.9)

    elif name == "code":
        p.drawLine(QPointF(8.6, 7.5), QPointF(4.2, 12.0))
        p.drawLine(QPointF(4.2, 12.0), QPointF(8.6, 16.5))
        p.drawLine(QPointF(15.4, 7.5), QPointF(19.8, 12.0))
        p.drawLine(QPointF(19.8, 12.0), QPointF(15.4, 16.5))
        p.setPen(_pen(c_acc, 1.8))
        p.drawLine(QPointF(13.6, 5.8), QPointF(10.4, 18.2))

    elif name == "doctor":
        p.drawRoundedRect(QRectF(4.0, 4.0, 16.0, 16.0), 3.6, 3.6)
        p.setPen(_pen(c_acc, 2.3))
        p.drawLine(QPointF(12.0, 7.8), QPointF(12.0, 16.2))
        p.drawLine(QPointF(7.8, 12.0), QPointF(16.2, 12.0))

    elif name == "weapon":
        # Minimalist tactical rifle silhouette
        p.drawLine(QPointF(3.5, 13.5), QPointF(20.5, 10.5))
        p.drawLine(QPointF(7.5, 13.0), QPointF(6.5, 17.5))
        p.drawLine(QPointF(12.8, 12.0), QPointF(14.0, 16.8))
        p.setPen(_pen(c_acc, 1.85))
        p.drawLine(QPointF(9.0, 9.5), QPointF(14.8, 8.4))

    elif name == "import3d":
        p.drawRoundedRect(QRectF(4.2, 12.8, 15.6, 7.2), 2.0, 2.0)
        p.setPen(_pen(c_acc, 1.85))
        p.drawLine(QPointF(12.0, 3.8), QPointF(12.0, 14.5))
        p.drawLine(QPointF(8.6, 11.2), QPointF(12.0, 14.6))
        p.drawLine(QPointF(15.4, 11.2), QPointF(12.0, 14.6))

    elif name == "eye":
        ep = QPainterPath()
        ep.moveTo(3.2, 12.0)
        ep.quadTo(12.0, 4.8, 20.8, 12.0)
        ep.quadTo(12.0, 19.2, 3.2, 12.0)
        p.drawPath(ep)
        p.setBrush(c_acc); p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(12.0, 12.0), 2.4, 2.4)

    elif name == "trash":
        p.drawLine(QPointF(4.5, 6.8), QPointF(19.5, 6.8))
        p.drawLine(QPointF(9.2, 6.8), QPointF(10.0, 4.2))
        p.drawLine(QPointF(10.0, 4.2), QPointF(14.0, 4.2))
        p.drawLine(QPointF(14.0, 4.2), QPointF(14.8, 6.8))
        p.drawRoundedRect(QRectF(6.5, 6.8, 11.0, 13.2), 1.8, 1.8)
        p.setPen(_pen(c_acc, 1.6))
        p.drawLine(QPointF(10.2, 10.2), QPointF(10.2, 16.8))
        p.drawLine(QPointF(13.8, 10.2), QPointF(13.8, 16.8))

    elif name == "log":
        p.drawRoundedRect(QRectF(4.0, 4.5, 16.0, 15.0), 2.2, 2.2)
        p.setPen(_pen(c_acc, 1.7))
        p.drawLine(QPointF(7.5, 9.2), QPointF(10.2, 11.8))
        p.drawLine(QPointF(10.2, 11.8), QPointF(7.5, 14.4))
        p.setPen(_pen(c_main, 1.6))
        p.drawLine(QPointF(12.2, 14.4), QPointF(16.8, 14.4))

    elif name == "extract":
        p.drawRoundedRect(QRectF(4.2, 9.5, 15.6, 10.5), 2.0, 2.0)
        p.setPen(_pen(c_acc, 1.85))
        p.drawLine(QPointF(12.0, 14.8), QPointF(12.0, 4.2))
        p.drawLine(QPointF(8.6, 7.6), QPointF(12.0, 4.2))
        p.drawLine(QPointF(15.4, 7.6), QPointF(12.0, 4.2))

    elif name == "eraser":
        p.drawLine(QPointF(13.5, 5.2), QPointF(19.2, 10.9))
        p.drawLine(QPointF(19.2, 10.9), QPointF(11.4, 18.7))
        p.drawLine(QPointF(11.4, 18.7), QPointF(6.5, 18.7))
        p.drawLine(QPointF(6.5, 18.7), QPointF(4.8, 17.0))
        p.drawLine(QPointF(4.8, 17.0), QPointF(13.5, 5.2))
        p.setPen(_pen(c_acc, 1.7))
        p.drawLine(QPointF(9.5, 11.2), QPointF(14.2, 15.9))

    elif name == "image_fit":
        # Image frame + 4 glowing corner fit brackets
        p.drawRoundedRect(QRectF(5.5, 5.5, 13.0, 13.0), 1.8, 1.8)
        p.drawLine(QPointF(6.2, 16.0), QPointF(10.2, 11.8))
        p.drawLine(QPointF(10.2, 11.8), QPointF(13.2, 14.6))
        p.drawLine(QPointF(13.2, 14.6), QPointF(15.2, 12.6))
        p.drawLine(QPointF(15.2, 12.6), QPointF(17.8, 16.0))
        p.setPen(_pen(c_acc, 1.8))
        for cx, cy, dx, dy in [(2.8, 2.8, 3.0, 3.0), (21.2, 2.8, -3.0, 3.0), (2.8, 21.2, 3.0, -3.0), (21.2, 21.2, -3.0, -3.0)]:
            p.drawLine(QPointF(cx, cy), QPointF(cx + dx, cy))
            p.drawLine(QPointF(cx, cy), QPointF(cx, cy + dy))

    elif name == "export_png":
        # Clean box with outward up-right export arrow
        p.drawLine(QPointF(12.0, 4.5), QPointF(5.5, 4.5))
        p.drawLine(QPointF(5.5, 4.5), QPointF(4.2, 5.8))
        p.drawLine(QPointF(4.2, 5.8), QPointF(4.2, 18.5))
        p.drawLine(QPointF(4.2, 18.5), QPointF(5.5, 19.8))
        p.drawLine(QPointF(5.5, 19.8), QPointF(18.2, 19.8))
        p.drawLine(QPointF(18.2, 19.8), QPointF(19.5, 18.5))
        p.drawLine(QPointF(19.5, 18.5), QPointF(19.5, 12.0))
        p.setPen(_pen(c_acc, 1.9))
        p.drawLine(QPointF(11.5, 12.5), QPointF(19.8, 4.2))
        p.drawLine(QPointF(14.5, 4.2), QPointF(19.8, 4.2))
        p.drawLine(QPointF(19.8, 4.2), QPointF(19.8, 9.5))

    elif name == "link":
        # Crisp chain-link icon for live PNG auto-sync
        p.setPen(_pen(c_main, 1.8))
        p.drawRoundedRect(QRectF(3.5, 9.2, 9.5, 5.6), 2.8, 2.8)
        p.setPen(_pen(c_acc, 1.8))
        p.drawRoundedRect(QRectF(11.0, 9.2, 9.5, 5.6), 2.8, 2.8)

    else:
        p.drawEllipse(QPointF(12, 12), 7.0, 7.0)

    p.end()
    px.setDevicePixelRatio(float(dpr))
    return QIcon(px)


@lru_cache(maxsize=64)
def make_color_dot_icon(hex_color: str, size: int = 14) -> QIcon:
    """Crisp circular glowing color swatch dot (replaces noisy OS emojis on palette buttons)."""
    dpr = 2
    px = QPixmap(size * dpr, size * dpr)
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    c = QColor(hex_color)
    glow = QColor(c)
    glow.setAlpha(68)
    s = float(size * dpr)
    cx = s * 0.5
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(glow)
    p.drawEllipse(QPointF(cx, cx), s * 0.44, s * 0.44)
    p.setBrush(c)
    p.setPen(QPen(QColor("#FFFFFF" if c.lightness() < 200 else "#18202C"), 1.2))
    p.drawEllipse(QPointF(cx, cx), s * 0.30, s * 0.30)
    p.end()
    px.setDevicePixelRatio(float(dpr))
    return QIcon(px)


def make_brand_badge_pixmap(size: int = 56) -> QPixmap:
    """Large high-resolution SPARTA 3D crest pixmap for the Welcome Hero canvas."""
    return get_icon("brand_shield", "#FFF4D6", size, "#F0BA49").pixmap(size, size)


# Quick-Start Task Key -> (icon_name, accent_color_hex)
QUICK_ACTION_ICONS: dict[str, tuple[str, str]] = {
    "overlay_meshes": ("layers", "#39D2F7"),
    "decal_3d_proj": ("image_fit", "#F0BA49"),
    "animated_glow": ("bolt", "#00F0FF"),
    "weapon_pack": ("weapon", "#FF6B72"),
    "cso_adapter": ("import3d", "#3BD484"),
    "skin_pack": ("pack", "#F2B63D"),
    "skin_kitbash": ("kitbash", "#E56B4E"),
    "team_recolor": ("palette", "#5DA6FF"),
    "decal_logo": ("text", "#F2C14E"),
    "weapon_skins": ("weapon", "#E55966"),
    "port_3d": ("import3d", "#9C7CFF"),
    "optimize": ("bolt", "#F5BE42"),
    "doctor_fairplay": ("doctor", "#3BD484"),
    "sprite_studio": ("sprites", "#3BD484"),
    "crosshair_studio": ("target", "#39D2F7"),
    "spray_creator": ("spray", "#F28B3C"),
    "bsp_studio": ("maps", "#5DA6FF"),
    "bsp_ad_cleaner": ("maps", "#F0BA49"),
    "bsp_batch_ads": ("maps", "#FF8C42"),
    "bsp_entities": ("code", "#39D2F7"),
    "bsp_overview": ("target", "#3BD484"),
    "bsp_spawns_csdm": ("target", "#FF6B72"),
    "fps_profiler": ("bolt", "#F0BA49"),
    "skin_readability": ("eye", "#00E5FF"),
    "hud_icon_editor": ("sprites", "#F0BA49"),
    "motd_builder": ("text", "#5DA6FF"),
    "skybox_studio": ("sky", "#B185FF"),
    "sound_studio": ("sound", "#3BD484"),
    "server_auditor": ("auditor", "#3BD484"),
    "amxx_plugin": ("code", "#F2B63D"),
    "bone_rig_paint": ("kitbash", "#FF8C42"),
    "fastdl_manager": ("auditor", "#39D2F7"),
    "combat_sim": ("target", "#FF6B72"),
    "hats_pack": ("pack", "#F0BA49"),
    "texture_remaster": ("palette", "#B185FF"),
    "anim_donor": ("weapon", "#39D2F7"),
    "presets_updates": ("hub", "#F0BA49"),
    "mcp_server": ("code", "#39D2F7"),
    "hl1_profile": ("doctor", "#F28B3C"),
}
