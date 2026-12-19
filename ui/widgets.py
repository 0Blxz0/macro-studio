"""Custom-painted widgets: transport buttons, status pill, stat chips, library rows,
event timeline model, in-game overlay, and the app icon."""
import math
from pathlib import Path
from time import perf_counter

from PySide6.QtCore import QAbstractTableModel, QEvent, QModelIndex, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QBrush, QColor, QCursor, QFont, QFontMetrics, QIcon, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QPolygonF)
from PySide6.QtWidgets import (QAbstractButton, QFrame, QHBoxLayout, QLabel, QStyle,
                               QStyledItemDelegate, QVBoxLayout, QWidget)

from core.hotkeys import key_name

# ---- palette (keep in sync with theme.qss) ----
SURFACE = "#13151a"
SURFACE2 = "#1a1d24"
BORDER = "#23262e"
TEXT = "#eceae4"
MUTED = "#8d8f96"
FAINT = "#5d6069"
GOLD = "#d6b67a"
GOLD_HI = "#ecd3a0"
GOLD_DEEP = "#a8864c"
CRIMSON = "#e5484d"

KIND_COLORS = {"key": GOLD_HI, "btn": "#9ec5ff", "move": FAINT, "raw": FAINT,
               "wheel": "#c6a0f6", "hwheel": "#c6a0f6"}
KIND_LABELS = {"key": "Key", "btn": "Mouse", "move": "Move", "raw": "Move (raw)",
               "wheel": "Wheel", "hwheel": "Wheel ↔"}

ROLE_MACRO = Qt.UserRole


def is_checked(state):
    try:
        return Qt.CheckState(state) == Qt.Checked
    except (TypeError, ValueError):
        return False


def fmt_dur(s):
    return f"{s:.2f}s" if s < 60 else f"{int(s // 60)}m {s % 60:04.1f}s"


def alpha(color, a):
    c = QColor(color)
    c.setAlphaF(a)
    return c


def font(size, weight=QFont.Normal, family="Segoe UI Variable Text", spacing=None):
    f = QFont(family)
    f.setPointSizeF(size)
    f.setWeight(weight)
    if spacing is not None:
        f.setLetterSpacing(QFont.AbsoluteSpacing, spacing)
    return f


def make_app_icon():
    pm = QPixmap(256, 256)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    tile = QPainterPath()
    tile.addRoundedRect(QRectF(8, 8, 240, 240), 60, 60)
    bg = QLinearGradient(0, 0, 0, 256)
    bg.setColorAt(0, QColor("#1c1e24"))
    bg.setColorAt(1, QColor("#08090b"))
    p.fillPath(tile, bg)
    ring = QLinearGradient(0, 0, 256, 256)
    ring.setColorAt(0, QColor(GOLD_HI))
    ring.setColorAt(1, QColor(GOLD_DEEP))
    p.setPen(QPen(QBrush(ring), 7))
    p.drawPath(tile)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(ring))
    p.drawPolygon(QPolygonF([QPointF(100, 76), QPointF(100, 180), QPointF(184, 128)]))
    p.setBrush(QColor(CRIMSON))
    p.drawEllipse(QPointF(188, 68), 20, 20)
    p.end()
    return QIcon(pm)


def write_style_assets(folder):
    """Paint the small images the stylesheet references (chevron, checkmark)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)

    def save(name, size, draw):
        for scale, suffix in ((1, ""), (2, "@2x")):
            pm = QPixmap(size * scale, size * scale)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing)
            p.scale(scale, scale)
            draw(p)
            p.end()
            pm.save(str(folder / f"{name}{suffix}.png"))

    def chevron(p):
        p.setPen(QPen(QColor(MUTED), 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPolyline(QPolygonF([QPointF(3, 4.5), QPointF(6, 7.5), QPointF(9, 4.5)]))

    def check(p):
        p.setPen(QPen(QColor("#1a1408"), 1.9, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPolyline(QPolygonF([QPointF(3.6, 7.3), QPointF(5.9, 9.6), QPointF(10.6, 4.6)]))

    save("chevron", 12, chevron)
    save("check", 14, check)
    return folder


# ---------------------------------------------------------------- transport
class TransportButton(QAbstractButton):
    """Large pill button: glyph + label on the left, hotkey keycap on the right."""

    def __init__(self, variant):
        super().__init__()
        self.variant = variant  # record | play | stop
        self.label, self.hotkey, self.glyph, self.active = "", "", "circle", False
        self._hover = False
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(66)

    def set_content(self, label, hotkey, glyph, active=False):
        self.label, self.hotkey, self.glyph, self.active = label, hotkey, glyph, active
        self.update()

    def sizeHint(self):
        return QSize(220, 66)

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, 16, 16)
        enabled, v = self.isEnabled(), self.variant
        border = None

        if not enabled:
            p.fillPath(path, QColor(SURFACE))
            border, fg = QColor(BORDER), QColor(FAINT)
        elif v == "play":
            g = QLinearGradient(r.topLeft(), r.bottomRight())
            g.setColorAt(0, QColor(GOLD_HI))
            g.setColorAt(0.55, QColor(GOLD))
            g.setColorAt(1, QColor(GOLD_DEEP))
            p.fillPath(path, g)
            fg = QColor("#1a1408")
        elif v == "record" and not self.active:
            g = QLinearGradient(r.topLeft(), r.bottomRight())
            g.setColorAt(0, QColor("#f06a6e"))
            g.setColorAt(1, QColor("#c3343a"))
            p.fillPath(path, g)
            fg = QColor("#ffffff")
        elif v == "record":
            p.fillPath(path, alpha(CRIMSON, 0.12))
            border, fg = alpha(CRIMSON, 0.75), QColor("#ff9a9d")
        else:
            p.fillPath(path, QColor(SURFACE2))
            border, fg = QColor("#3a3e48" if self._hover else BORDER), QColor(TEXT)

        if enabled and v != "stop":
            sheen = QLinearGradient(r.topLeft(), r.bottomLeft())  # soft top highlight
            sheen.setColorAt(0, QColor(255, 255, 255, 34))
            sheen.setColorAt(0.5, QColor(255, 255, 255, 0))
            p.fillPath(path, sheen)
        if enabled and self._hover and v != "stop":
            p.fillPath(path, QColor(255, 255, 255, 18))
        if self.isDown():
            p.fillPath(path, QColor(0, 0, 0, 40))
        if border:
            p.setPen(QPen(border, 1))
            p.drawPath(path)

        # glyph
        cx, cy = r.left() + 30, r.center().y()
        p.setPen(Qt.NoPen)
        p.setBrush(fg)
        if self.glyph == "circle":
            p.drawEllipse(QPointF(cx, cy), 6.5, 6.5)
        elif self.glyph == "square":
            if self.active:
                pulse = 0.5 + 0.5 * math.sin(perf_counter() * 5)
                p.setPen(QPen(alpha(CRIMSON, 0.25 + 0.5 * pulse), 2))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(QPointF(cx, cy), 12, 12)
                p.setPen(Qt.NoPen)
                p.setBrush(fg)
            p.drawRoundedRect(QRectF(cx - 5.5, cy - 5.5, 11, 11), 2.5, 2.5)
        else:  # play triangle
            p.drawPolygon(QPolygonF([QPointF(cx - 5, cy - 7), QPointF(cx - 5, cy + 7), QPointF(cx + 7, cy)]))

        # keycap
        right = r.right() - 16
        if self.hotkey:
            p.setFont(font(8.5, QFont.Bold, "Cascadia Mono"))
            fm = QFontMetrics(p.font())
            kw = fm.horizontalAdvance(self.hotkey) + 18
            cap = QRectF(right - kw, cy - 12, kw, 24)
            p.setPen(QPen(alpha(fg, 0.28), 1))
            p.setBrush(alpha(fg, 0.10))
            p.drawRoundedRect(cap, 7, 7)
            p.setPen(alpha(fg, 0.85))
            p.drawText(cap, Qt.AlignCenter, self.hotkey)
            right = cap.left() - 10

        p.setPen(fg)
        p.setFont(font(11.5, QFont.DemiBold))
        text_rect = QRectF(cx + 20, r.top(), right - cx - 20, r.height())
        p.drawText(text_rect, Qt.AlignVCenter | Qt.AlignLeft,
                   QFontMetrics(p.font()).elidedText(self.label, Qt.ElideRight, int(text_rect.width())))


class StatusPill(QWidget):
    STYLES = {"idle": (SURFACE2, BORDER, FAINT, MUTED),
              "rec": (alpha(CRIMSON, 0.12), alpha(CRIMSON, 0.55), CRIMSON, "#ff9a9d"),
              "play": (alpha(GOLD, 0.12), alpha(GOLD, 0.55), GOLD, GOLD_HI)}

    def __init__(self):
        super().__init__()
        self.state, self.text = "idle", "Ready"
        self._font = font(9.5, QFont.DemiBold)
        self.setFixedHeight(34)

    def set_state(self, state, text):
        if (state, text) != (self.state, self.text):
            resize = len(text) != len(self.text)
            self.state, self.text = state, text
            if resize:
                self.updateGeometry()
        self.update()

    def sizeHint(self):
        return QSize(QFontMetrics(self._font).horizontalAdvance(self.text) + 50, 34)

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, _):
        bg, border, dot, fg = self.STYLES[self.state]
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(border), 1))
        p.setBrush(QColor(bg))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        a = 1.0 if self.state == "idle" else 0.45 + 0.55 * (0.5 + 0.5 * math.sin(perf_counter() * 5))
        p.setPen(Qt.NoPen)
        p.setBrush(alpha(dot, a))
        p.drawEllipse(QPointF(r.left() + 18, r.center().y()), 4, 4)
        p.setPen(QColor(fg))
        p.setFont(self._font)
        p.drawText(r.adjusted(30, 0, -14, 0), Qt.AlignVCenter | Qt.AlignLeft, self.text)


class StatChip(QFrame):
    def __init__(self, label):
        super().__init__(objectName="chip")
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 12)
        v.setSpacing(3)
        cap = QLabel(label, objectName="chipLabel")
        self.value = QLabel("—", objectName="chipValue")
        v.addWidget(cap)
        v.addWidget(self.value)

    def set_value(self, text):
        self.value.setText(text)


# ---------------------------------------------------------------- library rows
class MacroDelegate(QStyledItemDelegate):
    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self._name_font = font(10, QFont.DemiBold)
        self._sub_font = font(8.5)
        self._init_font = font(12, QFont.DemiBold, "Segoe UI Variable Display")

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), 64)

    @staticmethod
    def check_rect(rect):
        r = QRectF(rect).adjusted(0, 3, -2, -3)
        return QRectF(r.right() - 32, r.center().y() - 9, 18, 18)

    def editorEvent(self, event, model, option, index):
        """Clicking the circle ticks/unticks the macro without changing which one is open."""
        if event.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick) \
                and event.button() == Qt.LeftButton \
                and self.check_rect(option.rect).adjusted(-8, -8, 8, 8).contains(event.position()):
            if event.type() == QEvent.MouseButtonRelease:
                new = Qt.Unchecked if is_checked(index.data(Qt.CheckStateRole)) else Qt.Checked
                model.setData(index, new, Qt.CheckStateRole)
            return True
        return super().editorEvent(event, model, option, index)

    def paint(self, p, option, index):
        m = index.data(ROLE_MACRO)
        if m is None:
            return
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(option.rect).adjusted(0, 3, -2, -3)
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        current = self.view.currentIndex() == index

        if selected:
            p.setPen(QPen(QColor("#2e323c"), 1))
            p.setBrush(QColor(SURFACE2))
            p.drawRoundedRect(r, 12, 12)
        elif hover:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#15171c"))
            p.drawRoundedRect(r, 12, 12)
        if selected and current:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(GOLD))
            p.drawRoundedRect(QRectF(r.left() + 1, r.top() + 16, 3, r.height() - 32), 1.5, 1.5)

        tile = QRectF(r.left() + 14, r.center().y() - 18, 36, 36)
        p.setPen(QPen(alpha(GOLD, 0.35 if selected else 0.18), 1))
        p.setBrush(alpha(GOLD, 0.10 if selected else 0.05))
        p.drawRoundedRect(tile, 10, 10)
        p.setPen(QColor(GOLD_HI if selected else GOLD))
        p.setFont(self._init_font)
        p.drawText(tile, Qt.AlignCenter, (m.name.strip()[:1] or "M").upper())

        box = self.check_rect(option.rect)
        c = box.center()
        if is_checked(index.data(Qt.CheckStateRole)):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(GOLD))
            p.drawEllipse(c, 9, 9)
            p.setPen(QPen(QColor("#1a1408"), 1.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPolyline(QPolygonF([c + QPointF(-3.8, 0.2), c + QPointF(-1.1, 2.9), c + QPointF(3.9, -2.6)]))
        else:
            hot = box.adjusted(-6, -6, 6, 6).contains(QPointF(self.view.viewport().mapFromGlobal(QCursor.pos())))
            p.setPen(QPen(QColor(GOLD) if hot else alpha(MUTED, 0.45 if (selected or hover) else 0.25), 1.4))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(c, 8.5, 8.5)
        right = box.left() - 10

        tx = tile.right() + 12
        width = int(right - tx)
        p.setFont(self._name_font)
        p.setPen(QColor(TEXT if selected else "#d4d3ce"))
        p.drawText(QRectF(tx, r.top() + 12, width, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(self._name_font).elidedText(m.name, Qt.ElideRight, width))
        p.setFont(self._sub_font)
        p.setPen(QColor(MUTED if selected else FAINT))
        mode = "Game" if m.mouse_mode == "relative" else "Desktop"
        if m.chain:
            mode = f"Chain {min(m.chain.get('pos', 0), len(m.chain['steps']))}/{len(m.chain['steps'])}"
        p.drawText(QRectF(tx, r.top() + 32, width, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   f"{fmt_dur(m.duration)}  ·  {len(m.events):,} events  ·  {mode}")
        p.restore()


# ---------------------------------------------------------------- timeline
def describe(e):
    if e.kind == "key":
        return key_name(e.vk, e.scan, e.ext)
    if e.kind == "btn":
        return f"{e.button} button   ({e.x}, {e.y})"
    if e.kind == "move":
        return f"({e.x}, {e.y})"
    if e.kind == "raw":
        return f"dx {e.dx:+d}   dy {e.dy:+d}"
    return f"{e.delta:+d}"


class EventTableModel(QAbstractTableModel):
    HEADERS = ["#", "TIME", "Δ PREV (MS)", "EVENT", "DETAILS"]
    edited = Signal()

    def __init__(self):
        super().__init__()
        self.events = []
        self.rows = []
        self.show_moves = False

    def set_events(self, events):
        self.beginResetModel()
        self.events = events if events is not None else []
        self._refilter()
        self.endResetModel()

    def set_show_moves(self, on):
        self.show_moves = on
        self.set_events(self.events)

    def _refilter(self):
        if self.show_moves:
            self.rows = list(range(len(self.events)))
        else:
            self.rows = [i for i, e in enumerate(self.events) if e.kind not in ("move", "raw")]

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return self.HEADERS[section]
        return None

    def _delta_ms(self, i):
        prev = self.events[i - 1].t if i else 0.0
        return (self.events[i].t - prev) * 1000

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        i = self.rows[index.row()]
        e, col = self.events[i], index.column()
        if role == Qt.DisplayRole:
            if col == 0:
                return str(i + 1)
            if col == 1:
                return f"{e.t:.3f} s"
            if col == 2:
                return f"{self._delta_ms(i):.2f}"
            if col == 3:
                arrow = ("  ↓" if e.down else "  ↑") if e.kind in ("key", "btn") else ""
                return KIND_LABELS[e.kind] + arrow
            return describe(e)
        if role == Qt.EditRole and col == 2:
            return round(self._delta_ms(i), 3)
        if role == Qt.ForegroundRole:
            if col == 3:
                return QColor(KIND_COLORS[e.kind])
            if col == 0:
                return QColor(FAINT)
        return None

    def flags(self, index):
        f = super().flags(index)
        return f | Qt.ItemIsEditable if index.column() == 2 else f

    def setData(self, index, value, role=Qt.EditRole):
        if role != Qt.EditRole or index.column() != 2:
            return False
        try:
            new_ms = max(0.0, float(value))
        except (TypeError, ValueError):
            return False
        i = self.rows[index.row()]
        shift = (new_ms - self._delta_ms(i)) / 1000
        if shift:
            for e in self.events[i:]:  # shift this event and everything after it
                e.t += shift
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, 2))
            self.edited.emit()
        return True

    def delete_rows(self, rows):
        doomed = {self.rows[r] for r in rows}
        if not doomed:
            return
        self.events[:] = [e for i, e in enumerate(self.events) if i not in doomed]
        self.set_events(self.events)
        self.edited.emit()


# ---------------------------------------------------------------- overlay
class Overlay(QWidget):
    """Small click-through always-on-top badge shown while recording/playing."""

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(34, 9, 18, 9)
        self.label = QLabel()
        self.label.setObjectName("overlayText")
        lay.addWidget(self.label)
        self._color = QColor(CRIMSON)

    def show_text(self, text, color):
        self._color = QColor(color)
        if self.label.text() != text:
            self.label.setText(text)
            self.adjustSize()
        screen = self.screen().availableGeometry() if self.screen() else None
        if screen:
            self.move(screen.center().x() - self.width() // 2, screen.top() + 16)
        if not self.isVisible():
            self.show()
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(alpha(self._color, 0.6), 1))
        p.setBrush(QColor(12, 13, 16, 225))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        a = 0.45 + 0.55 * (0.5 + 0.5 * math.sin(perf_counter() * 5))
        p.setPen(Qt.NoPen)
        p.setBrush(alpha(self._color, a))
        p.drawEllipse(QPointF(r.left() + 18, r.center().y()), 4.5, 4.5)
