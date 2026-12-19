import os
import sys
from datetime import datetime
from pathlib import Path
from time import perf_counter

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox,
                               QDoubleSpinBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
                               QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMainWindow, QMenu, QMessageBox, QProgressBar, QPushButton, QScrollArea, QSpinBox,
                               QStyledItemDelegate, QSystemTrayIcon, QTableView, QTabWidget,
                               QVBoxLayout, QWidget)

from core import winapi, windows
from core.hotkeys import ACTION_LABELS, ACTIONS
from core.chain import ALLOWED, DEFAULT_STEPS, apply_step, detect_template
from core.macro import Macro, events_from_raw
from ui.widgets import (CRIMSON, GOLD, ROLE_MACRO, EventTableModel, MacroDelegate, Overlay, StatChip,
                        StatusPill, TransportButton, fmt_dur, make_app_icon)

SPEEDS = [("0.25×", 0.25), ("0.5×", 0.5), ("1×  (exact)", 1.0), ("1.5×", 1.5), ("2×", 2.0),
          ("3×", 3.0), ("5×", 5.0), ("10×", 10.0), ("Instant", 0.0)]


class Bridge(QObject):
    """Carries hook-thread callbacks onto the UI thread (queued signals)."""
    hotkey = Signal(str)
    captured = Signal(object)


class WindowCombo(QComboBox):
    """Refreshes its list of open windows every time it is opened."""
    aboutToShow = Signal()

    def showPopup(self):
        self.aboutToShow.emit()
        super().showPopup()


class DelayDelegate(QStyledItemDelegate):
    def createEditor(self, parent, option, index):
        ed = QDoubleSpinBox(parent)
        ed.setRange(0, 3_600_000)
        ed.setDecimals(2)
        ed.setSuffix(" ms")
        return ed


def _label(text, name=None):
    lbl = QLabel(text)
    if name:
        lbl.setObjectName(name)
    return lbl


def _button(text, name=None, slot=None):
    b = QPushButton(text)
    if name:
        b.setObjectName(name)
    b.setCursor(Qt.PointingHandCursor)
    if slot:
        b.clicked.connect(slot)
    return b


def _pretty_date(iso):
    try:
        return datetime.fromisoformat(iso).strftime("%b %d, %Y  ·  %H:%M")
    except ValueError:
        return iso


class MainWindow(QMainWindow):
    def __init__(self, hub, player, library, settings):
        super().__init__()
        self.hub, self.player, self.library, self.settings = hub, player, library, settings
        self.macros = library.load_all()
        self.current = None
        self._capture_action = None
        self._loading = False
        self._state = None
        self._chain_playing = None

        self.bridge = Bridge()
        hub.on_hotkey = self.bridge.hotkey.emit
        hub.on_capture = self.bridge.captured.emit
        self.bridge.hotkey.connect(self._on_hotkey)
        self.bridge.captured.connect(self._on_captured)

        self.overlay = Overlay()
        self.setWindowTitle("Macro Studio")
        self.setWindowIcon(make_app_icon())
        self.resize(1260, 840)
        self.setMinimumSize(1040, 720)
        self._build()
        self._build_tray()
        self._refresh_hotkey_labels()
        self._refresh_list(select=settings.get("last_macro"))
        self._apply_on_top(settings["on_top"])

        self.timer = QTimer(self, interval=33, timeout=self._tick)
        self.timer.start()
        self.list.setFocus()
        winapi.set_dark_titlebar(int(self.winId()))

    # ------------------------------------------------------------------ layout
    def _build(self):
        root = QWidget()
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        h.addWidget(self._build_sidebar())
        h.addWidget(self._build_main(), 1)
        self.setCentralWidget(root)

    def _build_sidebar(self):
        side = QFrame(objectName="sidebar")
        side.setFixedWidth(290)
        v = QVBoxLayout(side)
        v.setContentsMargins(20, 26, 20, 20)
        v.setSpacing(12)

        brand = QHBoxLayout()
        brand.setSpacing(12)
        logo = QLabel()
        logo.setPixmap(make_app_icon().pixmap(38, 38))
        brand.addWidget(logo)
        names = QVBoxLayout()
        names.setSpacing(1)
        names.addWidget(_label("Macro Studio", "brand"))
        names.addWidget(_label("RECORD · REPLAY · REPEAT", "brandSub"))
        brand.addLayout(names, 1)
        v.addLayout(brand)
        v.addSpacing(14)

        self.search = QLineEdit(objectName="search", placeholderText="Search macros")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_filter)
        v.addWidget(self.search)

        sec = QHBoxLayout()
        sec.addWidget(_label("LIBRARY", "section"))
        sec.addStretch(1)
        self.count = _label("", "count")
        sec.addWidget(self.count)
        v.addSpacing(4)
        v.addLayout(sec)

        self.list = QListWidget(objectName="macroList")
        self.list.setItemDelegate(MacroDelegate(self.list))
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.currentItemChanged.connect(lambda cur, _prev: self._on_current(cur))
        self.list.itemChanged.connect(lambda _item: self._on_checks_changed())
        self.list.itemDoubleClicked.connect(lambda _: self._rename())
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._list_menu)
        QShortcut(QKeySequence.Delete, self.list, activated=self._delete, context=Qt.WidgetShortcut)
        v.addWidget(self.list, 1)
        v.addWidget(_label("Tick the circles to select several", "hint"))

        # appears once any macro is ticked
        self.sel_bar = QFrame(objectName="selBar")
        sb = QHBoxLayout(self.sel_bar)
        sb.setContentsMargins(14, 8, 8, 8)
        sb.setSpacing(6)
        self.sel_text = _label("", "selText")
        sb.addWidget(self.sel_text, 1)
        self.sel_delete = _button("Delete", "danger", self._delete)
        sb.addWidget(self.sel_delete)
        sb.addWidget(_button("Clear", "ghost", self._clear_checks))
        self.sel_bar.hide()
        v.addWidget(self.sel_bar)

        grid = QGridLayout()
        grid.setSpacing(6)
        self.select_all_btn = _button("Tick all", "ghost", self._toggle_all)
        for i, (text, slot) in enumerate((("Rename", self._rename), ("Duplicate", self._duplicate),
                                          ("Delete", self._delete), ("Import…", self._import),
                                          ("Export…", self._export))):
            grid.addWidget(_button(text, "ghost", slot), i // 3, i % 3)
        grid.addWidget(self.select_all_btn, 1, 2)
        v.addLayout(grid)
        return side

    def _build_main(self):
        main = QFrame(objectName="main")
        v = QVBoxLayout(main)
        v.setContentsMargins(36, 30, 36, 28)
        v.setSpacing(18)

        if not winapi.IsUserAnAdmin():
            banner = QFrame(objectName="banner")
            bl = QHBoxLayout(banner)
            bl.setContentsMargins(16, 9, 9, 9)
            msg = _label("Running without administrator rights. Games that run as admin will ignore "
                         "playback and hotkeys.", "bannerText")
            msg.setWordWrap(True)
            bl.addWidget(msg, 1)
            bl.addWidget(_button("Restart as admin", "bannerBtn", self._restart_admin))
            v.addWidget(banner)

        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(_label("MACRO", "eyebrow"))
        self.title = _label("", "title")
        self.meta = _label("", "meta")
        titles.addWidget(self.title)
        titles.addWidget(self.meta)
        head.addLayout(titles, 1)
        self.toast = _label("", "toast")
        head.addWidget(self.toast, 0, Qt.AlignTop)
        head.addSpacing(12)
        self.pill = StatusPill()
        head.addWidget(self.pill, 0, Qt.AlignTop)
        v.addLayout(head)

        chips = QHBoxLayout()
        chips.setSpacing(12)
        self.chips = {k: StatChip(k.upper()) for k in ("duration", "events", "key presses", "clicks")}
        for c in self.chips.values():
            chips.addWidget(c, 1)
        v.addLayout(chips)

        tr = QHBoxLayout()
        tr.setSpacing(12)
        self.rec_btn = TransportButton("record")
        self.play_btn = TransportButton("play")
        self.stop_btn = TransportButton("stop")
        self.rec_btn.clicked.connect(lambda: self._toggle_record("ui"))
        self.play_btn.clicked.connect(self._play)
        self.stop_btn.clicked.connect(lambda: self._stop("ui"))
        for b in (self.rec_btn, self.play_btn, self.stop_btn):
            tr.addWidget(b, 1)
        v.addLayout(tr)

        self.progress = QProgressBar(objectName="progress", textVisible=False)
        self.progress.setRange(0, 1000)
        self.progress.setFixedHeight(4)
        v.addWidget(self.progress)

        v.addWidget(self._build_playback_card())

        self.tabs = QTabWidget(objectName="tabs")
        self.tabs.addTab(self._build_timeline_tab(), "Timeline")
        self.tabs.addTab(self._scrolled(self._build_chain_tab()), "Chain")
        self.tabs.addTab(self._scrolled(self._build_hotkeys_tab()), "Hotkeys")
        self.tabs.addTab(self._scrolled(self._build_options_tab()), "Options")
        v.addWidget(self.tabs, 1)
        return main

    def _build_playback_card(self):
        card = QFrame(objectName="card")
        g = QGridLayout(card)
        g.setContentsMargins(22, 16, 22, 18)
        g.setHorizontalSpacing(20)
        g.setVerticalSpacing(8)

        self.speed = QComboBox()
        for text, _ in SPEEDS:
            self.speed.addItem(text)
        self.loops = QSpinBox()
        self.loops.setRange(0, 99999)
        self.loops.setSpecialValueText("∞  Infinite")
        self.delay = QSpinBox()
        self.delay.setRange(0, 3_600_000)
        self.delay.setSingleStep(100)
        self.delay.setSuffix(" ms")
        for w in (self.speed, self.loops, self.delay):
            w.setMinimumWidth(140)

        seg = QFrame(objectName="segment")
        sl = QHBoxLayout(seg)
        sl.setContentsMargins(3, 3, 3, 3)
        sl.setSpacing(3)
        self.mode_game = _button("Game  ·  relative", "seg")
        self.mode_desk = _button("Desktop  ·  absolute", "seg")
        self.mode_group = QButtonGroup(self)
        for b in (self.mode_game, self.mode_desk):
            b.setCheckable(True)
            self.mode_group.addButton(b)
            sl.addWidget(b, 1)
        self.mode_game.setToolTip("Replays raw mouse deltas: what games use for camera / aim.")
        self.mode_desk.setToolTip("Replays exact cursor positions on screen: for desktop apps and menus.")

        for col, (text, w) in enumerate((("SPEED", self.speed), ("LOOPS", self.loops),
                                         ("DELAY BETWEEN LOOPS", self.delay), ("MOUSE MODE", seg))):
            g.addWidget(_label(text, "fieldLabel"), 0, col)
            g.addWidget(w, 1, col)
        g.setColumnStretch(3, 1)

        self.target = WindowCombo()
        self.target.aboutToShow.connect(lambda: self._populate_targets(self.target.currentData()))
        self.target.currentIndexChanged.connect(self._controls_changed)
        self.target_hint = _label("Plays into this window while it sits behind your other windows, so your own "
                                  "mouse and keyboard stay free. Keys and clicks only (no camera movement), some "
                                  "games ignore it, and the game must not be minimized.", "hint")
        self.target_hint.setWordWrap(True)
        # long window titles must not stretch the columns above
        self.target.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.target.setMinimumContentsLength(24)
        g.setRowMinimumHeight(2, 8)
        g.addWidget(_label("SEND INPUT TO", "fieldLabel"), 3, 0, 1, 4)
        g.addWidget(self.target, 4, 0, 1, 4)
        g.addWidget(self.target_hint, 5, 0, 1, 4)

        self.speed.currentIndexChanged.connect(self._controls_changed)
        self.loops.valueChanged.connect(self._controls_changed)
        self.delay.valueChanged.connect(self._controls_changed)
        self.mode_group.buttonClicked.connect(self._controls_changed)
        return card

    def _build_timeline_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 14, 0, 0)
        v.setSpacing(10)
        bar = QHBoxLayout()
        self.show_moves = QCheckBox("Show mouse movement")
        self.show_moves.toggled.connect(lambda on: self.model.set_show_moves(on))
        bar.addWidget(self.show_moves)
        bar.addStretch(1)
        bar.addWidget(_label("Double-click a Δ value to change a delay  ·  Shift / Ctrl-click to select many", "hint"))
        bar.addSpacing(12)
        self.del_events_btn = _button("Delete selected", "ghost", self._delete_events)
        bar.addWidget(self.del_events_btn)
        v.addLayout(bar)

        self.model = EventTableModel()
        self.model.edited.connect(self._events_edited)
        self.table = QTableView(objectName="timeline")
        self.table.setModel(self.model)
        self.table.setItemDelegateForColumn(2, DelayDelegate(self.table))
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        hh = self.table.horizontalHeader()
        hh.setStretchLastSection(True)
        hh.setHighlightSections(False)
        hh.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        for col, width in enumerate((70, 120, 130, 140)):
            self.table.setColumnWidth(col, width)
        self.table.selectionModel().selectionChanged.connect(self._update_event_selection)
        QShortcut(QKeySequence.Delete, self.table, activated=self._delete_events, context=Qt.WidgetShortcut)
        v.addWidget(self.table, 1)
        return w

    @staticmethod
    def _scrolled(widget):
        """Tab content scrolls instead of being squeezed when the window is short."""
        area = QScrollArea(objectName="tabScroll")
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        widget.setObjectName("tabBody")
        area.setWidget(widget)
        return area

    def _build_chain_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 18, 4, 4)
        v.setSpacing(14)
        self.chain_enable = QCheckBox("Run this macro as a chain: every step types a different character")
        self.chain_enable.toggled.connect(self._chain_toggle)
        v.addWidget(self.chain_enable)

        self.chain_body = QWidget()
        b = QVBoxLayout(self.chain_body)
        b.setContentsMargins(0, 0, 0, 0)
        b.setSpacing(12)
        fields = QGridLayout()
        fields.setHorizontalSpacing(18)
        fields.setVerticalSpacing(6)
        self.chain_template = QLineEdit(maxLength=1)
        self.chain_template.setFixedWidth(70)
        self.chain_steps = QLineEdit()
        for ed in (self.chain_template, self.chain_steps):
            ed.editingFinished.connect(self._chain_edited)
        fields.addWidget(_label("REPLACE TYPED", "fieldLabel"), 0, 0)
        fields.addWidget(self.chain_template, 1, 0)
        fields.addWidget(_label("STEPS  (ONE CHARACTER PER STEP, IN ORDER)", "fieldLabel"), 0, 1)
        fields.addWidget(self.chain_steps, 1, 1)
        fields.setColumnStretch(1, 1)
        b.addLayout(fields)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.chain_status = _label("", "chainStatus")
        row.addWidget(self.chain_status, 1)
        row.addWidget(_button("Back one", "ghost", lambda: self._set_chain_pos(self.current.chain["pos"] - 1)))
        row.addWidget(_button("Reset to start", "ghost", lambda: self._set_chain_pos(0)))
        row.addWidget(_button("Run next step", "accentBtn", self._chain_next))
        b.addLayout(row)

        grid_box = QWidget()
        self.chain_grid = QGridLayout(grid_box)
        self.chain_grid.setContentsMargins(0, 0, 0, 0)
        self.chain_grid.setSpacing(6)
        self.chain_grid.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        b.addWidget(grid_box)
        self.chain_hint = _label("", "hint")
        self.chain_hint.setWordWrap(True)
        b.addWidget(self.chain_hint)
        v.addWidget(self.chain_body)
        v.addStretch(1)
        return w

    def _build_hotkeys_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 20, 4, 4)
        v.setSpacing(16)
        info = _label("Hotkeys work everywhere, even while a game has focus, and are never recorded. "
                      "Click a binding, then press a key or combo (Ctrl / Alt / Shift / Win + key), "
                      "or Mouse 4 / Mouse 5 / Middle. Esc cancels.", "hint")
        info.setWordWrap(True)
        v.addWidget(info)
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(12)
        self.hk_buttons = {}
        for row, action in enumerate(ACTIONS):
            grid.addWidget(_label(ACTION_LABELS[action], "hkLabel"), row, 0)
            b = _button("", "hotkeyBtn", lambda _=False, a=action: self._begin_capture(a))
            b.setMinimumWidth(240)
            self.hk_buttons[action] = b
            grid.addWidget(b, row, 1)
            grid.addWidget(_button("Clear", "ghost", lambda _=False, a=action: self._set_hotkey(a, None)), row, 2)
        grid.setColumnStretch(3, 1)
        v.addLayout(grid)
        v.addStretch(1)
        return w

    def _build_options_tab(self):
        w = QWidget()
        outer = QHBoxLayout(w)
        outer.setContentsMargins(4, 20, 4, 4)
        outer.setSpacing(28)
        v = QVBoxLayout()
        v.setSpacing(14)
        outer.addLayout(v, 1)
        opts = (("record_moves", "Record mouse movement", None),
                ("overlay", "Show a recording / playback badge on top of games", None),
                ("on_top", "Keep this window on top", self._apply_on_top),
                ("tray", "Minimize to the system tray", None))
        for key, text, extra in opts:
            cb = QCheckBox(text)
            cb.setChecked(bool(self.settings[key]))
            cb.toggled.connect(lambda on, k=key, f=extra: self._set_option(k, on, f))
            v.addWidget(cb)
        v.addSpacing(4)
        row = QHBoxLayout()
        row.addWidget(_button("Open macros folder", "ghost", lambda: os.startfile(self.library.folder)))
        row.addStretch(1)
        v.addLayout(row)
        v.addStretch(1)
        tips = _label(
            "<span style='color:#d6b67a; font-weight:600; letter-spacing:1px'>TIPS</span><br><br>"
            "Use <b>Game</b> mouse mode for camera / aim movement and <b>Desktop</b> mode for clicking "
            "things on screen.<br>"
            "Start and stop with hotkeys while the game is focused, so the game window keeps focus.<br>"
            "If a game runs as administrator, Macro Studio must too.<br>"
            "Online games with anti-cheat (Vanguard, EasyAntiCheat, BattlEye…) can detect injected "
            "input. Macros there can get an account banned.", "tips")
        tips.setWordWrap(True)
        tips.setTextFormat(Qt.RichText)
        tips.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        tips.setMaximumWidth(460)
        outer.addWidget(tips, 1, Qt.AlignTop)
        return w

    def _build_tray(self):
        self.tray = QSystemTrayIcon(make_app_icon(), self)
        self.tray.setToolTip("Macro Studio")
        menu = QMenu()
        menu.addAction(QAction("Show", self, triggered=self._show_from_tray))
        menu.addSeparator()
        menu.addAction(QAction("Quit", self, triggered=QApplication.quit))
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: self._show_from_tray() if reason == QSystemTrayIcon.Trigger else None)
        self.tray.show()

    # ----------------------------------------------------------------- library
    def _refresh_list(self, select=None):
        self.list.blockSignals(True)
        self.list.clear()
        target = None
        for m in self.macros:
            item = QListWidgetItem(m.name)
            item.setData(ROLE_MACRO, m)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked)
            self.list.addItem(item)
            if m is select or (isinstance(select, str) and m.path and m.path.name == select):
                target = item
        if target is None and self.list.count():
            target = self.list.item(self.list.count() - 1)
        self.list.setCurrentItem(target)
        self.list.blockSignals(False)
        self._apply_filter()
        self._on_current(target)
        self._on_checks_changed()

    def _items(self, visible_only=True):
        items = (self.list.item(i) for i in range(self.list.count()))
        return [it for it in items if not (visible_only and it.isHidden())]

    def _apply_filter(self, *_):
        q = self.search.text().strip().lower()
        self.list.blockSignals(True)
        for item in self._items(visible_only=False):
            hide = bool(q) and q not in item.data(ROLE_MACRO).name.lower()
            item.setHidden(hide)
            if hide:  # never act on macros you can't see
                item.setCheckState(Qt.Unchecked)
        self.list.blockSignals(False)
        total, shown = len(self.macros), len(self._items())
        self.count.setText(f"{shown} of {total}" if q else f"{total}")
        self._on_checks_changed()

    def _checked_items(self):
        return [it for it in self._items() if it.checkState() == Qt.Checked]

    def _selected_macros(self):
        """Ticked macros, or the open one when nothing is ticked."""
        ticked = [it.data(ROLE_MACRO) for it in self._checked_items()]
        return ticked or ([self.current] if self.current else [])

    def _on_checks_changed(self):
        n, total = len(self._checked_items()), len(self._items())
        self.sel_bar.setVisible(n > 0)
        self.sel_text.setText(f"{n} selected")
        self.sel_delete.setText(f"Delete {n}")
        self.select_all_btn.setText("Untick all" if total and n == total else "Tick all")
        self.list.viewport().update()

    def _set_all_checks(self, state):
        self.list.blockSignals(True)
        for it in self._items():
            it.setCheckState(state)
        self.list.blockSignals(False)
        self._on_checks_changed()

    def _clear_checks(self):
        self._set_all_checks(Qt.Unchecked)

    def _toggle_all(self):
        items = self._items()
        all_on = items and all(it.checkState() == Qt.Checked for it in items)
        self._set_all_checks(Qt.Unchecked if all_on else Qt.Checked)

    def _list_menu(self, pos):
        item = self.list.itemAt(pos)
        if not item:
            return
        if item.checkState() != Qt.Checked:  # right-clicking an unticked row acts on that row only
            self._clear_checks()
            self.list.setCurrentItem(item)
        n = len(self._selected_macros())
        menu = QMenu(self)
        if n == 1:
            menu.addAction("Rename", self._rename)
            menu.addAction("Duplicate", self._duplicate)
            menu.addAction("Export…", self._export)
            menu.addSeparator()
        menu.addAction(f"Delete {n} macros" if n > 1 else "Delete", self._delete)
        menu.exec(self.list.viewport().mapToGlobal(pos))

    def _on_current(self, item):
        self.current = item.data(ROLE_MACRO) if item else None
        self._load_controls()
        self.model.set_events(self.current.events if self.current else [])
        self._update_header()
        self._update_event_selection()
        self._refresh_chain()
        if self.current and self.current.path:
            self.settings["last_macro"] = self.current.path.name
            self.settings.save()

    def _update_header(self):
        m = self.current
        if not m:
            self.title.setText("No macro yet")
            self.meta.setText("Press Record, or your record hotkey, to capture your first macro.")
            for c in self.chips.values():
                c.set_value("—")
            return
        keys, clicks = m.stats()
        self.title.setText(m.name)
        self.meta.setText(f"Recorded {_pretty_date(m.created)}")
        self.chips["duration"].set_value(fmt_dur(m.duration))
        self.chips["events"].set_value(f"{len(m.events):,}")
        self.chips["key presses"].set_value(f"{keys:,}")
        self.chips["clicks"].set_value(f"{clicks:,}")
        self.list.viewport().update()

    def _load_controls(self):
        m = self.current
        self._loading = True
        for w in (self.speed, self.loops, self.delay, self.mode_game, self.mode_desk, self.target):
            w.setEnabled(m is not None)
        self._populate_targets(m.target if m else None)
        if m:
            idx = next((i for i, (_, s) in enumerate(SPEEDS) if s == m.speed), 2)
            self.speed.setCurrentIndex(idx)
            self.loops.setValue(m.loops)
            self.delay.setValue(m.loop_delay_ms)
            (self.mode_desk if m.mouse_mode == "absolute" else self.mode_game).setChecked(True)
            for sb in (self.loops, self.delay):
                sb.lineEdit().deselect()
        self._loading = False

    def _controls_changed(self, *_):
        m = self.current
        if self._loading or not m:
            return
        m.speed = SPEEDS[self.speed.currentIndex()][1]
        m.loops = self.loops.value()
        m.loop_delay_ms = self.delay.value()
        m.mouse_mode = "absolute" if self.mode_desk.isChecked() else "relative"
        m.target = self.target.currentData()
        self.target_hint.setVisible(bool(m.target))
        self.library.save(m)
        self.list.viewport().update()

    def _populate_targets(self, selected):
        same = lambda a, b: bool(a and b) and a.get("exe") == b.get("exe") and a.get("title") == b.get("title")
        self.target.blockSignals(True)
        self.target.clear()
        self.target.addItem("Active window  ·  normal input (works with every game)", None)
        index, seen = 0, set()
        for x in windows.list_windows():
            t = {"exe": x["exe"], "title": x["title"]}
            if (t["exe"], t["title"]) in seen:
                continue
            seen.add((t["exe"], t["title"]))
            self.target.addItem(f"Background  ·  {windows.label(t)}", t)
            if same(t, selected):
                index = self.target.count() - 1
        if selected and not index:
            self.target.addItem(f"Background  ·  {windows.label(selected)}   (not open)", selected)
            index = self.target.count() - 1
        self.target.setCurrentIndex(index)
        self.target.blockSignals(False)
        self.target_hint.setVisible(bool(selected))

    def _events_edited(self):
        if self.current:
            self.library.save(self.current)
            self._update_header()

    def _update_event_selection(self, *_):
        n = len(self.table.selectionModel().selectedRows())
        self.del_events_btn.setText(f"Delete {n} events" if n > 1 else "Delete selected")
        self.del_events_btn.setEnabled(n > 0)

    def _delete_events(self):
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        if rows:
            self.model.delete_rows(rows)
            self._update_event_selection()

    def _next_name(self):
        nums = [int(m.name.split()[-1]) for m in self.macros
                if m.name.startswith("Recording ") and m.name.split()[-1].isdigit()]
        return f"Recording {max(nums, default=0) + 1}"

    def _rename(self):
        m = self.current
        if not m:
            return
        name, ok = QInputDialog.getText(self, "Rename macro", "Name:", text=m.name)
        if ok and name.strip():
            self.library.rename(m, name.strip())
            self._refresh_list(select=m)

    def _duplicate(self):
        if self.current:
            m = self.current.copy(f"{self.current.name} copy")
            self.library.save(m)
            self.macros.append(m)
            self._refresh_list(select=m)

    def _delete(self):
        doomed = self._selected_macros()
        if not doomed:
            return
        if self.player.playing:
            self.player.stop()
        text = (f"Delete “{doomed[0].name}”?" if len(doomed) == 1
                else f"Delete these {len(doomed)} macros?\n\n" + "\n".join(f"•  {m.name}" for m in doomed[:12])
                + ("\n…" if len(doomed) > 12 else ""))
        if QMessageBox.question(self, "Delete", text + "\n\nThis can't be undone.") != QMessageBox.Yes:
            return
        for m in doomed:
            self.library.delete(m)
            self.macros.remove(m)
        self._refresh_list()
        self._flash(f"Deleted {len(doomed)} macro{'s' if len(doomed) > 1 else ''}")

    def _import(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Import macros", "", "Macro (*.json)")
        last = None
        for path in paths:
            try:
                last = self.library.import_file(path)
                self.macros.append(last)
            except Exception as exc:
                QMessageBox.warning(self, "Import failed", f"{Path(path).name}: {exc}")
        if last:
            self._refresh_list(select=last)

    def _export(self):
        sel = self._selected_macros()
        if not sel:
            return
        if len(sel) == 1:
            path, _ = QFileDialog.getSaveFileName(self, "Export macro", f"{sel[0].name}.json", "Macro (*.json)")
            if path:
                self.library.export_file(sel[0], path)
                self._flash("Exported")
            return
        folder = QFileDialog.getExistingDirectory(self, f"Export {len(sel)} macros to…")
        if folder:
            for m in sel:
                self.library.export_file(m, Path(folder) / f"{m.path.stem if m.path else m.name}.json")
            self._flash(f"Exported {len(sel)} macros")

    # --------------------------------------------------------------- transport
    def _toggle_record(self, source):
        if self.player.playing:
            self._flash("Stop playback first")
        elif self.hub.recording:
            self._stop_record(source)
        else:
            self.hub.start_recording(bool(self.settings["record_moves"]))

    def _stop_record(self, source):
        raw = self.hub.stop_recording()
        events = events_from_raw(raw, trim_ui_click=(source == "ui"))
        if not events:
            self._flash("Nothing was recorded")
            return
        m = Macro(name=self._next_name(), events=events)
        self.library.save(m)
        self.macros.append(m)
        self.search.clear()
        self._refresh_list(select=m)
        self._flash(f"Saved “{m.name}”")

    def _play(self):
        if self.hub.recording:
            self._flash("Stop recording first")
            return
        if self.player.playing:
            self.player.stop()
            return
        m = self.current
        if not m or not m.events:
            self._flash("Select a macro first")
            return
        self._start(m, m.events, m.loops, m.loop_delay_ms)

    def _start(self, m, events, loops, loop_delay_ms):
        """Play `events` with macro m's settings. Returns True if playback started."""
        hwnd = None
        if m.target:
            hwnd = windows.find_window(m.target)
            if not hwnd:
                self._flash(f"Open “{m.target['title']}” first")
                return False
            if winapi.IsIconic(hwnd):
                self._flash("Game is minimized: restore it (it can stay behind other windows)")
        if not self.player.play(events, m.speed, loops, loop_delay_ms, m.mouse_mode, target_hwnd=hwnd):
            self._flash("Nothing to play in this mode (camera movement can't run in the background)"
                        if hwnd else "Nothing to play in this mouse mode")
            return False
        return True

    # ------------------------------------------------------------------- chain
    def _chain_macro(self):
        """The macro the chain hotkey drives: the last one used as a chain."""
        name = self.settings.get("chain_macro")
        for m in self.macros:
            if m.chain and m.path and m.path.name == name:
                return m
        if self.current and self.current.chain:
            return self.current
        return next((m for m in self.macros if m.chain), None)

    def _chain_next(self):
        m = self._chain_macro()
        if not m:
            self._flash("No chain yet: turn one on in a macro's Chain tab")
            return
        if self.hub.recording or self.player.playing:
            self._flash("Busy: stop the current recording or playback first")
            return
        steps, pos = m.chain["steps"], m.chain.get("pos", 0)
        if pos >= len(steps):
            self._flash(f"“{m.name}” chain is finished. Press Reset in the Chain tab to start over")
            return
        ch = steps[pos]
        if not self._start(m, apply_step(m.events, m.chain["template"], ch), 1, 0):
            return
        m.chain["pos"] = pos + 1
        self.library.save(m)
        self.settings["chain_macro"] = m.path.name
        self.settings.save()
        self._chain_playing = f"step {pos + 1}/{len(steps)}  “{ch}”"
        self._refresh_chain()
        self.list.viewport().update()

    def _set_chain_pos(self, pos):
        m = self.current
        if m and m.chain:
            m.chain["pos"] = max(0, min(pos, len(m.chain["steps"])))
            self.library.save(m)
            self.settings["chain_macro"] = m.path.name
            self.settings.save()
            self._refresh_chain()
            self.list.viewport().update()

    def _chain_toggle(self, on):
        m = self.current
        if self._loading or not m or bool(m.chain) == on:
            return
        m.chain = {"template": detect_template(m.events) or "A", "steps": DEFAULT_STEPS, "pos": 0} if on else None
        self.library.save(m)
        if on:
            self.settings["chain_macro"] = m.path.name
            self.settings.save()
        self._refresh_chain()
        self.list.viewport().update()

    def _chain_edited(self):
        m = self.current
        if self._loading or not m or not m.chain:
            return
        tpl = self.chain_template.text().strip()
        steps = "".join(c for c in self.chain_steps.text() if c in ALLOWED)
        if len(tpl) != 1 or tpl not in ALLOWED:
            self._flash("The replaced character must be one letter or digit")
        elif not steps:
            self._flash("Add at least one step character")
        else:
            m.chain["template"], m.chain["steps"] = tpl, steps
            m.chain["pos"] = min(m.chain.get("pos", 0), len(steps))
            self.library.save(m)
        self._refresh_chain()

    def _refresh_chain(self):
        m = self.current
        chain = m.chain if m else None
        self._loading = True
        self.chain_enable.setEnabled(m is not None)
        self.chain_enable.setChecked(bool(chain))
        self.chain_body.setVisible(bool(chain))
        if chain:
            steps, pos = chain["steps"], chain.get("pos", 0)
            self.chain_template.setText(chain["template"])
            self.chain_steps.setText(steps)
            if pos < len(steps):
                self.chain_status.setText(f"Next  “{steps[pos]}”   ·   step {pos + 1} of {len(steps)}")
            else:
                self.chain_status.setText(f"Finished all {len(steps)} steps   ·   press Reset to start over")
            key = self.hub.hotkeys.label("chain")
            driven = self._chain_macro()
            note = "" if driven is m else f"  (right now {key} runs “{driven.name}”: run or reset a step here to switch)"
            self.chain_hint.setText(
                f"Press {key} from anywhere to run the next step (change it in Hotkeys). Each step types its "
                f"character wherever the recording typed “{chain['template']}”. Shortcuts like Ctrl+1 are never "
                f"changed.{note}")
            while self.chain_grid.count():
                self.chain_grid.takeAt(0).widget().deleteLater()
            for i, ch in enumerate(steps):
                b = QPushButton(ch, objectName="chipNext" if i == pos else "chipDone" if i < pos else "chipTodo")
                b.setFixedSize(38, 38)
                b.setCursor(Qt.PointingHandCursor)
                b.setToolTip(f"Step {i + 1}: make this the next step")
                b.clicked.connect(lambda _=False, i=i: self._set_chain_pos(i))
                self.chain_grid.addWidget(b, i // 18, i % 18)
        self._loading = False

    def _stop(self, source):
        if self.hub.recording:
            self._stop_record(source)
        elif self.player.playing:
            self.player.stop()

    def _on_hotkey(self, action):
        if action == "record":
            self._toggle_record("hotkey")
        elif action == "play":
            self._play()
        elif action == "stop":
            self._stop("hotkey")
        elif action == "chain":
            self._chain_next()

    # ------------------------------------------------------------------ hotkeys
    def _begin_capture(self, action):
        self._capture_action = action
        self._refresh_hotkey_labels()
        self.hub.begin_capture()

    def _on_captured(self, hotkey):
        action, self._capture_action = self._capture_action, None
        if action and hotkey:
            self._set_hotkey(action, hotkey)
        else:
            self._refresh_hotkey_labels()

    def _set_hotkey(self, action, hotkey):
        self.hub.hotkeys.bind(action, hotkey)
        self.settings["hotkeys"] = self.hub.hotkeys.to_json()
        self.settings.save()
        self._refresh_hotkey_labels()
        self._refresh_chain()

    def _refresh_hotkey_labels(self):
        hk = self.hub.hotkeys
        for action, b in self.hk_buttons.items():
            capturing = action == self._capture_action
            b.setText("Press a key…" if capturing else hk.label(action))
            b.setProperty("capturing", capturing)
            b.style().unpolish(b)
            b.style().polish(b)
        self._state = None  # force transport labels to refresh

    # ----------------------------------------------------------------- options
    def _set_option(self, key, on, extra=None):
        self.settings[key] = on
        self.settings.save()
        if extra:
            extra(on)

    def _apply_on_top(self, on):
        self.setWindowFlag(Qt.WindowStaysOnTopHint, bool(on))
        if self.isVisible() or on:
            self.show()
            winapi.set_dark_titlebar(int(self.winId()))

    def _restart_admin(self):
        exe, cwd = sys.executable, str(Path(sys.argv[0]).resolve().parent)
        if getattr(sys, "frozen", False):
            params = ""
        else:
            pyw = Path(exe).with_name("pythonw.exe")
            exe = str(pyw) if pyw.exists() else exe
            params = f'"{Path(sys.argv[0]).resolve()}"'
        r = winapi.ShellExecuteW(None, "runas", exe, params, cwd, 1)
        if (r or 0) > 32:
            QApplication.quit()

    # ------------------------------------------------------------------- ticks
    def _flash(self, text):
        self.toast.setText(text)
        QTimer.singleShot(2600, lambda: self.toast.text() == text and self.toast.setText(""))

    def _tick(self):
        hk = self.hub.hotkeys
        if self.hub.recording:
            state = "rec"
            el = perf_counter() - self.hub.t0
            self.pill.set_state(state, f"Recording   {el:.1f}s")
            self.rec_btn.update()  # pulse
            if self.settings["overlay"]:
                self.overlay.show_text(f"REC   {el:.1f}s     {hk.label('record')} to stop", CRIMSON)
        elif self.player.playing:
            state = "play"
            loops = self.player.loops
            loop_txt = "" if loops == 1 else f"   ·   loop {self.player.loop}/{loops or '∞'}"
            if self._chain_playing:
                loop_txt = f"   ·   {self._chain_playing}"
            pct = int(self.player.progress * 100)
            self.pill.set_state(state, f"Playing   {pct}%{loop_txt}")
            self.progress.setValue(int(self.player.progress * 1000))
            if self.settings["overlay"]:
                self.overlay.show_text(f"PLAY   {pct}%{loop_txt}     {hk.label('stop')} to stop", GOLD)
        else:
            state = "idle"
            self.pill.set_state(state, "Ready")
            if self.overlay.isVisible():
                self.overlay.hide()

        if state != self._state:
            if self._state == "play" and self.player.error:
                self._flash(self.player.error)
            if state != "play":
                self._chain_playing = None
            self._state = state
            if state != "play":
                self.progress.setValue(0)
            rec = state == "rec"
            self.rec_btn.set_content("Stop recording" if rec else "Record", hk.label("record"),
                                     "square" if rec else "circle", active=rec)
            self.play_btn.set_content("Stop playback" if state == "play" else "Play", hk.label("play"),
                                      "square" if state == "play" else "triangle")
            self.stop_btn.set_content("Stop", hk.label("stop"), "square")
            self.rec_btn.setEnabled(state != "play")
            self.play_btn.setEnabled(state != "rec")

    # ------------------------------------------------------------------ window
    def _show_from_tray(self):
        self.showNormal()
        self.activateWindow()

    def changeEvent(self, event):
        if (event.type() == QEvent.WindowStateChange and self.isMinimized()
                and self.settings["tray"]):
            QTimer.singleShot(0, self.hide)
        super().changeEvent(event)

    def closeEvent(self, event):
        self.player.stop()
        if self.hub.recording:
            self._stop_record("ui")
        self.overlay.close()
        self.tray.hide()
        event.accept()
        QApplication.quit()
