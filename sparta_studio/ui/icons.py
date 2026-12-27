"""Crisp HiDPI pure-QPainter vector icon engine for SPARTA 3D Model Studio PRO.

Zero external SVG/PNG dependencies (PySide2 / Win7 SP1 / Win10 / Win11 / Linux safe,
no QtSvg DLL required). All icons render anti-aliased at 2x scale and are cached.
"""

from __future__ import annotations

import math
from functools import lru_cache

from sparta_studio.qt_compat import QtCore, QtGui
from sparta_studio.theme import map_color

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


# Line icons on the 24x24 canvas. "M x y L x y ... Z" - polyline, "C x y r" - circle, "R x y w h r" - rounded
# rectangle, "Q x1 y1 cx cy x2 y2" - arc, "D x y r" - dot. A leading "*" draws the shape in the accent colour.
_LINE_ICONS: dict[str, str] = {
    "home": "M 4 11 L 12 4 L 20 11; M 6 9.5 L 6 20 L 18 20 L 18 9.5; *M 10 20 L 10 14 L 14 14 L 14 20",
    "export": "M 5 14 L 5 20 L 19 20 L 19 14; *M 12 15 L 12 4; *M 8 8 L 12 4 L 16 8",
    "import": "M 5 14 L 5 20 L 19 20 L 19 14; *M 12 4 L 12 15; *M 8 11 L 12 15 L 16 11",
    "dot": "C 12 12 8; *D 12 12 3",
    "circle_cross": "C 12 12 5.5; *M 12 2.5 L 12 8.5; *M 12 15.5 L 12 21.5; *M 2.5 12 L 8.5 12; *M 15.5 12 L 21.5 12",
    "recent": "C 12 12 8; *M 12 7.5 L 12 12 L 15.5 14",
    "floor": "M 3 17 L 9 7 L 21 7; M 3 17 L 15 17 L 21 7; *M 6 12 L 18 12; *M 9 17 L 15 7",
    "prev": "M 17 6 L 9 12 L 17 18 Z; M 6 6 L 6 18",
    "next": "M 7 6 L 15 12 L 7 18 Z; M 18 6 L 18 18",
    "bones": "M 8 16 L 16 8; *C 6.5 15.5 2; *C 8.5 17.5 2; *C 15.5 6.5 2; *C 17.5 8.5 2",
    "hitbox": "M 4 8 L 4 4 L 8 4; M 16 4 L 20 4 L 20 8; M 20 16 L 20 20 L 16 20; M 8 20 L 4 20 L 4 16; *R 8.5 8.5 7 7 1",
    "pin": "M 12 21 L 12 14; *C 12 9 5; D 12 9 1.6",
    "vertices": "M 6 18 L 12 6 L 18 18 Z; *D 6 18 2.2; *D 12 6 2.2; *D 18 18 2.2",
    "sliders": "M 4 7 L 20 7; M 4 12 L 20 12; M 4 17 L 20 17; *D 9 7 2.4; *D 15 12 2.4; *D 8 17 2.4",
    "command": "R 3 5 18 14 2.5; *M 7 10 L 10 12.5 L 7 15; M 12.5 15.5 L 17 15.5",
    "plus": "*M 12 5 L 12 19; *M 5 12 L 19 12",
    "copy": "R 8 8 12 12 2; *M 16 5 L 6 5 L 5 6 L 5 16",
    "refresh": "Q 5 10 12 1 19 9; M 19 4 L 19 9 L 14 9; *Q 19 14 12 23 5 15; *M 5 20 L 5 15 L 10 15",
    "lock": "R 5 11 14 9 2; *M 8 11 L 8 8 L 9.5 5 L 14.5 5 L 16 8 L 16 11",
    "server": "R 4 4 16 6.5 1.5; R 4 13.5 16 6.5 1.5; *D 8 7.2 1.2; *D 8 16.7 1.2; M 12 7.2 L 17 7.2; M 12 16.7 L 17 16.7",
    "plugin": "R 6 9 12 8 2; *M 9 9 L 9 4; *M 15 9 L 15 4; M 12 17 L 12 21",
    "user": "*C 12 8 3.8; M 5 20 L 6 16 L 9 14.5 L 15 14.5 L 18 16 L 19 20",
    "shirt": "M 8 4 L 4 7 L 6 11 L 8 10 L 8 20 L 16 20 L 16 10 L 18 11 L 20 7 L 16 4; *M 8 4 L 12 7 L 16 4",
    "star": "*M 12 4 L 14.4 9.2 L 20 9.9 L 15.9 13.8 L 17 19.4 L 12 16.6 L 7 19.4 L 8.1 13.8 L 4 9.9 L 9.6 9.2 Z",
    "warning": "M 12 4 L 21 19 L 3 19 Z; *M 12 9.5 L 12 14; *D 12 16.5 1",
    "stop": "*R 7 7 10 10 1.5",
    "close": "M 6 6 L 18 18; M 18 6 L 6 18",
    "check": "*M 5 12.5 L 10 17 L 19 7",
    "merge": "M 5 4 L 5 9 L 12 14 L 19 9 L 19 4; *M 12 14 L 12 20; *M 9 17.5 L 12 20.5 L 15 17.5",
    "poly": "M 12 3 L 20 8 L 20 16 L 12 21 L 4 16 L 4 8 Z; *M 4 8 L 12 12 L 20 8; *M 12 12 L 12 21; *M 4 16 L 12 12 L 20 16",
    "ruler": "M 4 16 L 16 4 L 20 8 L 8 20 Z; *M 8 12 L 10 14; *M 11 9 L 13 11; *M 14 6 L 16 8",
    "film": "R 3 5 18 14 2; M 7 5 L 7 19; M 17 5 L 17 19; *M 10.5 9.5 L 14 12 L 10.5 14.5 Z",
    "image": "R 3 5 18 14 2; *C 8 10 1.6; M 4 17 L 9.5 12.5 L 13 15.5 L 16 12.5 L 20 16.5",
    "file": "M 6 3 L 14 3 L 18 7 L 18 21 L 6 21 Z; *M 9 12 L 15 12; *M 9 16 L 15 16; M 14 3 L 14 7 L 18 7",
    "list": "*D 5 7 1.2; *D 5 12 1.2; *D 5 17 1.2; M 9 7 L 20 7; M 9 12 L 20 12; M 9 17 L 20 17",
    "globe": "C 12 12 8.5; *M 3.5 12 L 20.5 12; *Q 12 3.5 6 12 12 20.5; *Q 12 3.5 18 12 12 20.5",
    "chart": "M 4 4 L 4 20 L 20 20; *M 8 16 L 8 12; *M 12 16 L 12 8; *M 16 16 L 16 10",
    "scissors": "C 7 17 2.5; C 17 17 2.5; *M 8.5 15 L 16 4; *M 15.5 15 L 8 4",
    "tag": "M 4 4 L 12 4 L 20 12 L 12 20 L 4 12 Z; *D 8.5 8.5 1.6",
    "snow": "*M 12 3 L 12 21; *M 4.2 7.5 L 19.8 16.5; *M 19.8 7.5 L 4.2 16.5",
    "panel": "R 3 5 18 14 2; *M 9 5 L 9 19",
    "help": "C 12 12 8.5; *Q 9.5 9.5 12 5.5 14.3 10; *M 14.3 10 L 12 12.3 L 12 13.6; *D 12 16.6 1",
    "minus": "*M 5 12 L 19 12",
    "stand": "M 3 20 L 21 20; C 12 5.5 2.2; M 12 8 L 12 14; M 8.5 10.5 L 15.5 10.5; M 9 19.5 L 12 14 L 15 19.5; *M 19.5 5 L 19.5 16; *M 17.2 13.7 L 19.5 16 L 21.8 13.7",
    "bulb": "Q 9 14.5 4 9 9 5; Q 9 5 12 3 15 5; Q 15 5 20 9 15 14.5; M 9 14.5 L 9 17 L 15 17 L 15 14.5; *M 10 20 L 14 20; *M 12 16 L 12 11; *M 10 9.5 L 12 11 L 14 9.5",
    "split": "R 3 5 18 14 2; *M 12 3 L 12 21; M 6.5 14.5 L 9 9.5; *M 15 14.5 L 17.5 9.5",
    "swatches": "R 4 4 7 7 1.5; *R 13 4 7 7 1.5; *R 4 13 7 7 1.5; R 13 13 7 7 1.5",
    "hud": "R 3 4 18 13 2; *M 6.5 13.5 L 10.5 13.5; *M 15 13.5 L 17.5 13.5; M 12 7 L 12 11; M 10 9 L 14 9; M 9 20 L 15 20",
    "hat": "M 6.5 15 L 8 7 L 16 7 L 17.5 15; *Q 3 15 12 20 21 15; *M 7 12 L 17 12",
    "left": "M 19 12 L 5 12; *M 11 6 L 5 12 L 11 18",
    "right": "M 5 12 L 19 12; *M 13 6 L 19 12 L 13 18",
    "up": "M 12 19 L 12 5; *M 6 11 L 12 5 L 18 11",
    "down": "M 12 5 L 12 19; *M 6 13 L 12 19 L 18 13",
    "more": "*D 5 12 1.8; *D 12 12 1.8; *D 19 12 1.8",
    "eye_off": "Q 3 12 12 4 21 12; Q 3 12 12 20 21 12; *M 5 19 L 19 5",
    "bell": "M 6 17 L 18 17 L 16.5 14.5 L 16.5 10 L 14.5 7 L 9.5 7 L 7.5 10 L 7.5 14.5 Z; *M 10.5 20 L 13.5 20",
}


def _draw_line_icon(p: QPainter, spec: str, main: QColor, accent: QColor) -> None:
    for shape in spec.split(";"):
        shape = shape.strip()
        color = main
        if shape.startswith("*"):
            shape, color = shape[1:].strip(), accent
        parts = shape.split()
        kind, nums = parts[0], [float(v) for v in parts[1:] if v not in ("L", "Z")]
        p.setPen(_pen(color, 1.75))
        p.setBrush(Qt.BrushStyle.NoBrush)
        if kind == "M":
            pts = [QPointF(nums[i], nums[i + 1]) for i in range(0, len(nums), 2)]
            if parts[-1] == "Z":
                pts.append(pts[0])
            p.drawPolyline(QtGui.QPolygonF(pts))
        elif kind == "C":
            p.drawEllipse(QPointF(nums[0], nums[1]), nums[2], nums[2])
        elif kind == "D":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.drawEllipse(QPointF(nums[0], nums[1]), nums[2], nums[2])
        elif kind == "R":
            p.drawRoundedRect(QRectF(*nums[:4]), nums[4], nums[4])
        elif kind == "Q":
            path = QPainterPath(QPointF(nums[0], nums[1]))
            path.quadTo(nums[2], nums[3], nums[4], nums[5])
            p.drawPath(path)


_ICON_SPECS: dict[int, tuple[str, str, int, str]] = {}


def get_icon(name: str, color: str = "text2", size: int = 18, accent: str = "gold") -> QIcon:
    """Vector icon tinted for the active theme. ``color``/``accent`` are palette tokens or literal colours."""
    icon = _render_icon(name, map_color(color), size, map_color(accent))
    if len(_ICON_SPECS) > 4096:
        _ICON_SPECS.clear()
    _ICON_SPECS[icon.cacheKey()] = (name, color, size, accent)
    return icon


def retint_icon(icon: QIcon) -> QIcon | None:
    """Same icon in the colours of the current theme, None if it was not made by :func:`get_icon`."""
    spec = None if icon.isNull() else _ICON_SPECS.get(icon.cacheKey())
    return get_icon(*spec) if spec else None


def tint_for_primary(icon: QIcon) -> QIcon:
    """Dark variant of a studio icon for buttons filled with the primary colour."""
    spec = None if icon.isNull() else _ICON_SPECS.get(icon.cacheKey())
    return get_icon(spec[0], "on_primary", spec[2], "on_primary") if spec else icon


@lru_cache(maxsize=1024)
def _render_icon(name: str, color: str, size: int, accent: str) -> QIcon:
    """Draw a razor-sharp 2x HiDPI vector icon on a 24x24 virtual canvas."""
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
        body = QtGui.QPolygonF([QPointF(x, y) for x, y in (
            (2.5, 9.0), (6.5, 9.0), (8.0, 8.0), (16.5, 8.0), (16.5, 9.3), (21.5, 9.3), (21.5, 10.7), (16.5, 10.7), (15.0, 12.0),
            (9.8, 12.0), (8.6, 16.5), (6.2, 16.5), (7.2, 12.0), (2.5, 13.5),
        )])
        p.drawPolygon(body)
        p.setPen(_pen(c_acc, 1.85))
        p.drawLine(QPointF(12.6, 12.2), QPointF(14.0, 17.2))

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

    elif name in _LINE_ICONS:
        _draw_line_icon(p, _LINE_ICONS[name], c_main, c_acc)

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


def make_swatch_icon(hex_color: str, size: int = 16, gap: int = 4) -> QIcon:
    """Rounded colour sample with a thin outline that stays visible on both themes; ``gap`` separates it from the caption."""
    dpr = 2
    px = QPixmap((size + gap) * dpr, size * dpr)
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(dpr, dpr)
    p.setPen(QPen(QColor(map_color("text3")), 1.0))
    p.setBrush(QColor(hex_color))
    p.drawRoundedRect(QRectF(0.5, 0.5, size - 1.0, size - 1.0), 3.5, 3.5)
    p.end()
    px.setDevicePixelRatio(float(dpr))
    return QIcon(px)


def make_brand_badge_pixmap(size: int = 56) -> QPixmap:
    """Large high-resolution SPARTA 3D crest pixmap for the Welcome Hero canvas."""
    return get_icon("brand_shield", "#FFF4D6", size, "#F0BA49").pixmap(size, size)
