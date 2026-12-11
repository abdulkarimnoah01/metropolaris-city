
# ---- 1.39 Section HUD overlay (src/section_hud_overlay.py): the Qt pieces of the section HUDs (src/section_huds.py has what they show and
# write). Appended to the ViewerStateModule section after section_huds.py, so it uses hud_overlay.py's HUD_CSS, ACCENT and widget_alive.
# Pieces, all children of the viewer's drawable: the section switch (top), the tool bar, the inspector (the picked thing: its rows), the asset
# picker (replaces the inspector body) and the status line (bottom). Only the switch, bar, inspector and picker take the mouse. Every click
# calls on_action(name, **payload); the state decides what it writes. ASCII only.
try:
    try:
        from PySide6 import QtGui
    except ImportError:
        from PySide2 import QtGui
except ImportError:
    QtGui = None

SHUD_CSS = HUD_CSS + """
QPushButton#seg { color: #cfd3da; background-color: rgba(255, 255, 255, 18); border: none; border-radius: 4px; padding: 4px 10px; }
QPushButton#seg:hover { background-color: rgba(255, 255, 255, 40); }
QPushButton#seg[active="true"] { color: #1a1a1a; background-color: %(a)s; font-weight: bold; }
QPushButton#seg:disabled { color: #6b7078; }
QPushButton#mini { color: #cfd3da; background-color: rgba(255, 255, 255, 18); border: none; border-radius: 3px; padding: 1px 6px; }
QPushButton#mini[active="true"] { color: #1a1a1a; background-color: %(a)s; }
QPushButton#cell { color: #e6e6e6; background-color: rgba(255, 255, 255, 16); border: 1px solid rgba(255, 255, 255, 30); border-radius: 4px; }
QPushButton#cell[ticked="true"] { border: 2px solid %(a)s; }
QPushButton#cell:disabled { color: #6b7078; background-color: rgba(255, 255, 255, 6); }
QFrame#row { background-color: rgba(255, 255, 255, 12); border-radius: 5px; }
QFrame#row[open="true"] { border: 1px solid %(a)s; }
QLineEdit { color: #e6e6e6; background-color: rgba(255, 255, 255, 20); border: 1px solid rgba(255, 255, 255, 40); border-radius: 3px; padding: 2px 4px; }
""" % {"a": ACCENT}
SHUD_SURFACES = ("sidewalk", "road", "curb", "facade", "rooftop", "entrance", "terrain", "intersection", "railway")
SHUD_MODES = (("scatter", "Scatter"), ("stamp", "Stamp"), ("brush", "Brush"), ("line", "Line"))
SHUD_SETTINGS = (("spacing", "Spacing"), ("density", "Density"), ("smin", "Scale min"), ("smax", "Scale max"), ("yaw", "Turn"), ("seed", "Seed"))
SHUD_PAGE = 24  # thumbnails per page of the picker
SHUD_VEG_TYPES = ("tree", "shrub", "flower", "grass", "rock", "hedge")
SHUD_VEG_SETTINGS = (("density", "Density"), ("spacing", "Spacing"), ("smin", "Scale min"), ("smax", "Scale max"), ("turn", "Turn"), ("seed", "Seed"))
SHUD_KZ_CHIPS = (("", "All"), ("Key Zone", "Key Zone"), ("Street Dressing", "Street Dressing"))

if QtCore is not None:
    class SectionHud(object):
        """The section HUD on `parent` (any widget; the viewer's drawable in Houdini). update(section, model) redraws; layout() places the pieces."""

        def __init__(self, parent, on_action):
            self.parent, self.on_action, self.model, self.section = parent, on_action, None, "plan"
            self.shown, self.open_j, self.pix = True, None, {}
            QW = QtWidgets
            self.switch = self._frame(True)
            row = QW.QHBoxLayout(self.switch)
            row.setContentsMargins(6, 5, 6, 5)
            row.setSpacing(3)
            self.switch_buttons = {}
            for s in SECTIONS:
                b = self._button(self.switch, SECTION_LABELS[s], "seg")
                b.clicked.connect(lambda checked=False, s=s: self.on_action("section", section=s))
                row.addWidget(b)
                self.switch_buttons[s] = b
            self.bar = self._frame(True)
            QW.QHBoxLayout(self.bar).setContentsMargins(6, 5, 6, 5)
            self.bar_buttons = {}
            self.inspector = self._frame(True)
            self.inspector.setFixedWidth(300)
            QW.QVBoxLayout(self.inspector).setContentsMargins(8, 8, 8, 8)
            self.picker = self._frame(True)
            self.picker.setFixedWidth(360)
            QW.QVBoxLayout(self.picker).setContentsMargins(8, 8, 8, 8)
            self.cells = {}
            self.status = self._frame(False)
            sl = QW.QHBoxLayout(self.status)
            sl.setContentsMargins(10, 4, 10, 4)
            self.status_label = QW.QLabel("")
            self.status_label.setWordWrap(True)
            sl.addWidget(self.status_label)
            self.pieces = [self.switch, self.bar, self.inspector, self.picker, self.status]
            for w in self.pieces:
                w.setStyleSheet(SHUD_CSS)
            self.show(True)

        # ----- building blocks
        def _frame(self, mouse):
            frame = QtWidgets.QFrame(self.parent)
            frame.setObjectName("hud")
            if not mouse:
                frame.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)
            return frame

        def _button(self, parent, text, name, active=False, enabled=True):
            b = QtWidgets.QPushButton(text, parent)
            b.setObjectName(name)
            b.setFocusPolicy(QtCore.Qt.NoFocus)  # keys stay with the viewport
            b.setCursor(QtCore.Qt.PointingHandCursor)
            b.setProperty("active", bool(active))
            b.setEnabled(enabled)
            return b

        def _clear(self, frame):
            lay = frame.layout()
            while lay.count():
                item = lay.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.setParent(None)
                    w.deleteLater()
                elif item.layout() is not None:
                    self._clear_layout(item.layout())

        def _clear_layout(self, lay):
            while lay.count():
                item = lay.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.setParent(None)
                    w.deleteLater()
                elif item.layout() is not None:
                    self._clear_layout(item.layout())

        def _line(self, lay):
            h = QtWidgets.QHBoxLayout()
            h.setSpacing(3)
            lay.addLayout(h)
            return h

        # ----- the public side
        def alive(self):
            return widget_alive(self.switch) and widget_alive(self.parent)

        def show(self, on):
            self.shown = bool(on)
            for w in self.pieces:
                w.setVisible(self.shown)
            if self.shown:
                self._visibility()
                self.layout()

        def _visibility(self):
            m = self.model or {}
            for piece in (self.bar, self.inspector, self.picker):
                for child in piece.findChildren(QtWidgets.QWidget):
                    child.show()  # children added to a shown frame stay hidden, and a layout leaves hidden ones out of its size
            picker = bool(m.get("picker"))
            self.bar.setVisible(self.shown and bool(m.get("bar")))
            self.inspector.setVisible(self.shown and bool(m.get("zone") or m.get("veg")) and not picker)
            self.picker.setVisible(self.shown and picker)
            self.status.setVisible(self.shown and bool(m.get("status")))

        def update(self, section, model):
            """Redraw for `section` from its model (kz_hud_state plus "picker": None or {"j", "tab", "items", "ticked", "query", "category"})."""
            if section == self.section and model == self.model:
                return
            self.section, self.model = section, model
            for s, b in self.switch_buttons.items():
                b.setProperty("active", s == section)
                b.style().unpolish(b)
                b.style().polish(b)
            self._build_bar(model)
            self._build_inspector(model)
            self._build_picker(model)
            self.status_label.setText(model.get("status", ""))
            self.show(self.shown)

        # ----- the tool bar
        def _build_bar(self, model):
            self._clear(self.bar)
            self.bar_buttons = {}
            for t in model.get("bar", ()):
                b = self._button(self.bar, t["label"], "seg", t["active"])
                b.clicked.connect(lambda checked=False, t=t["tool"]: self.on_action("add_zone") if t == "add" else self.on_action("tool", tool=t))
                self.bar.layout().addWidget(b)
                self.bar_buttons[t["tool"]] = b

        # ----- the inspector: the picked zone and its layer rows
        def _build_inspector(self, model):
            self._clear(self.inspector)
            if model.get("veg"):
                return self._build_veg_inspector(model["veg"])
            z = model.get("zone")
            if not z:
                return
            lay = self.inspector.layout()
            lay.setSpacing(5)
            head = self._line(lay)
            title = QtWidgets.QLabel(z["name"])
            title.setStyleSheet("font-weight: bold; font-size: 13px;")
            head.addWidget(title, 1)
            self.zone_buttons = {}
            for key, text in (("on", "On"), ("lock", "Lock")):
                b = self._button(self.inspector, text, "mini", z[key])
                b.clicked.connect(lambda checked=False, k=key: self.on_action("zone_toggle", key=k))
                head.addWidget(b)
                self.zone_buttons[key] = b
            save = self._button(self.inspector, "Save", "mini", z["saved"])
            save.clicked.connect(lambda checked=False: self.on_action("zone_save"))
            head.addWidget(save)
            self.zone_buttons["save"] = save
            self.layer_rows, self.layer_buttons = {}, {}
            if self.open_j not in [L["j"] for L in z["layers"]]:
                self.open_j = z["layers"][0]["j"] if z["layers"] else None
            for L in z["layers"]:
                self._build_row(lay, L, L["j"] == self.open_j)
            add = self._button(self.inspector, "+ Add layer", "seg")
            add.clicked.connect(lambda checked=False: self.on_action("layer_add"))
            lay.addWidget(add)
            self.add_layer = add

        def _build_row(self, lay, L, is_open):
            row = QtWidgets.QFrame(self.inspector)
            row.setObjectName("row")
            row.setProperty("open", bool(is_open))
            rl = QtWidgets.QVBoxLayout(row)
            rl.setContentsMargins(6, 5, 6, 5)
            rl.setSpacing(4)
            top = self._line(rl)
            name = self._button(row, ("v " if is_open else "> ") + L["name"], "mini", False)
            name.clicked.connect(lambda checked=False, j=L["j"]: self._open_row(j))
            top.addWidget(name, 1)
            btns = {}
            for key, text in (("on", "On"), ("solo", "Solo"), ("lock", "Lock")):
                b = self._button(row, text, "mini", L[key])
                b.clicked.connect(lambda checked=False, j=L["j"], k=key: self.on_action("layer_toggle", j=j, key=k))
                top.addWidget(b)
                btns[key] = b
            rm = self._button(row, "x", "mini")
            rm.clicked.connect(lambda checked=False, j=L["j"]: self.on_action("layer_remove", j=j))
            top.addWidget(rm)
            btns["remove"] = rm
            if is_open:
                btns.update(self._open_parts(rl, row, L))
            else:
                summary = QtWidgets.QLabel("%s  |  %s  |  %s" % (self._assets_text(L), L["target"], L["mode"]))
                summary.setObjectName("dim")
                rl.addWidget(summary)
            lay.addWidget(row)
            self.layer_rows[L["j"]], self.layer_buttons[L["j"]] = row, btns

        @staticmethod
        def _assets_text(L):
            named = [t[6:].replace("_", " ") for t in L["assets"] if t.startswith("asset:")]
            return ", ".join(named[:2]) + (" +%d" % (len(named) - 2) if len(named) > 2 else "") if named else ("own %s assets" % L["target"] if L["assets"] else "stand-in")

        def _open_parts(self, rl, row, L):
            """The three steps of the open row: Assets, Surface, Mode (and the folded settings)."""
            btns = {}
            j = L["j"]
            a = self._button(row, "Assets:  " + self._assets_text(L), "seg")
            a.clicked.connect(lambda checked=False: self.on_action("open_picker", j=j))
            rl.addWidget(a)
            btns["assets"] = a
            cap = QtWidgets.QLabel("Surface")
            cap.setObjectName("dim")
            rl.addWidget(cap)
            grid = QtWidgets.QGridLayout()
            grid.setSpacing(3)
            for k, s in enumerate(SHUD_SURFACES):
                b = self._button(row, s, "mini", s == L["target"])
                b.clicked.connect(lambda checked=False, s=s: self.on_action("target", j=j, target=s))
                grid.addWidget(b, k // 3, k % 3)
                btns["target:" + s] = b
            rl.addLayout(grid)
            cap = QtWidgets.QLabel("Mode")
            cap.setObjectName("dim")
            rl.addWidget(cap)
            ml = self._line(rl)
            current = {"procedural": "scatter", "surface": "scatter", "brush": "brush", "mask": "brush", "line": "line"}.get(L["mode"], "scatter")
            for mode, text in SHUD_MODES:
                b = self._button(row, text, "mini", mode == current)
                b.clicked.connect(lambda checked=False, mode=mode: self.on_action("mode", j=j, mode=mode))
                ml.addWidget(b)
                btns["mode:" + mode] = b
            sb = self._button(row, "Settings", "mini", getattr(self, "settings_open", None) == j)
            sb.clicked.connect(lambda checked=False: self._toggle_settings(j))
            rl.addWidget(sb)
            btns["settings"] = sb
            if getattr(self, "settings_open", None) == j:
                form = QtWidgets.QGridLayout()
                form.setSpacing(3)
                self.fields = {}
                for k, (key, label) in enumerate(SHUD_SETTINGS):
                    form.addWidget(QtWidgets.QLabel(label), k // 2, (k % 2) * 2)
                    ed = QtWidgets.QLineEdit(("%g" % L["values"][key]) if L["values"].get(key) is not None else "")
                    ed.setFixedWidth(52)
                    ed.editingFinished.connect(lambda key=key, ed=ed: self._apply_setting(j, key, ed.text()))
                    form.addWidget(ed, k // 2, (k % 2) * 2 + 1)
                    self.fields[key] = ed
                rl.addLayout(form)
            return btns

        # ----- the Vegetation inspector: the picked green areas, their park group and its layers
        def _build_veg_inspector(self, v):
            lay = self.inspector.layout()
            lay.setSpacing(5)
            head = self._line(lay)
            title = QtWidgets.QLabel("%d green area%s" % (v["count"], "" if v["count"] == 1 else "s"))
            title.setStyleSheet("font-weight: bold; font-size: 13px;")
            head.addWidget(title, 1)
            g = v["group"]
            sub = QtWidgets.QLabel("%s  |  %s" % ("%.2f ha" % (v["m2"] / 1e4) if v["m2"] >= 1e4 else "%d m2" % round(v["m2"]),
                                                  g["name"] if g else "Master Park" if v["master"] else "different groups" if v["mixed"] else "not scattered"))
            sub.setObjectName("dim")
            lay.addWidget(sub)
            self.layer_rows, self.layer_buttons = {}, {}
            if g is None:
                note = QtWidgets.QLabel("Scatter Selected (the tool bar) makes a park group of these areas, with a tree layer to start from.")
                note.setWordWrap(True)
                note.setObjectName("dim")
                lay.addWidget(note)
                return
            if self.open_j not in [L["j"] for L in g["layers"]]:
                self.open_j = g["layers"][0]["j"] if g["layers"] else None
            for L in g["layers"]:
                self._build_veg_row(lay, L, L["j"] == self.open_j)
            add = self._button(self.inspector, "+ Add layer", "seg")
            add.clicked.connect(lambda checked=False: self.on_action("layer_add"))
            lay.addWidget(add)
            self.add_layer = add

        def _build_veg_row(self, lay, L, is_open):
            row = QtWidgets.QFrame(self.inspector)
            row.setObjectName("row")
            row.setProperty("open", bool(is_open))
            rl = QtWidgets.QVBoxLayout(row)
            rl.setContentsMargins(6, 5, 6, 5)
            rl.setSpacing(4)
            top = self._line(rl)
            j = L["j"]
            name = self._button(row, ("v " if is_open else "> ") + L["name"], "mini", False)
            name.clicked.connect(lambda checked=False: self._open_row(j))
            top.addWidget(name, 1)
            btns = {}
            on = self._button(row, "On", "mini", L["on"])
            on.clicked.connect(lambda checked=False: self.on_action("layer_toggle", j=j, key="on"))
            top.addWidget(on)
            btns["on"] = on
            rm = self._button(row, "x", "mini")
            rm.clicked.connect(lambda checked=False: self.on_action("layer_remove", j=j))
            top.addWidget(rm)
            btns["remove"] = rm
            assets = "own %s assets" % L["type"] if L["assets"] else "stand-in"
            if is_open:
                a = self._button(row, "Assets:  " + assets, "seg")
                a.clicked.connect(lambda checked=False: self.on_action("open_picker", j=j))
                rl.addWidget(a)
                btns["assets"] = a
                cap = QtWidgets.QLabel("Type")
                cap.setObjectName("dim")
                rl.addWidget(cap)
                grid = QtWidgets.QGridLayout()
                grid.setSpacing(3)
                for k, t in enumerate(SHUD_VEG_TYPES):
                    b = self._button(row, t, "mini", t == L["type"])
                    b.clicked.connect(lambda checked=False, t=t: self.on_action("veg_type", j=j, type=t))
                    grid.addWidget(b, k // 3, k % 3)
                    btns["type:" + t] = b
                rl.addLayout(grid)
                sb = self._button(row, "Settings", "mini", getattr(self, "settings_open", None) == j)
                sb.clicked.connect(lambda checked=False: self._toggle_settings(j))
                rl.addWidget(sb)
                btns["settings"] = sb
                if getattr(self, "settings_open", None) == j:
                    form = QtWidgets.QGridLayout()
                    form.setSpacing(3)
                    self.fields = {}
                    for k, (key, label) in enumerate(SHUD_VEG_SETTINGS):
                        form.addWidget(QtWidgets.QLabel(label), k // 2, (k % 2) * 2)
                        ed = QtWidgets.QLineEdit("%g" % L["values"][key])
                        ed.setFixedWidth(52)
                        ed.editingFinished.connect(lambda key=key, ed=ed: self._apply_setting(j, key, ed.text()))
                        form.addWidget(ed, k // 2, (k % 2) * 2 + 1)
                        self.fields[key] = ed
                    rl.addLayout(form)
            else:
                summary = QtWidgets.QLabel("%s  |  %s  |  density %g" % (L["type"], assets, L["values"]["density"]))
                summary.setObjectName("dim")
                rl.addWidget(summary)
            lay.addWidget(row)
            self.layer_rows[j], self.layer_buttons[j] = row, btns

        def _open_row(self, j):
            self.open_j = j
            self.settings_open = None
            self._rebuild()

        def _toggle_settings(self, j):
            self.settings_open = None if getattr(self, "settings_open", None) == j else j
            self._rebuild()

        def _apply_setting(self, j, key, text):
            try:
                value = float(text)
            except ValueError:
                return
            self.on_action("settings_apply", j=j, key=key, value=int(value) if key == "seed" else value)

        def _rebuild(self):
            model, self.model = self.model, None
            if model is not None:
                self.update(self.section, model)

        # ----- the asset picker
        def _build_picker(self, model):
            self._clear(self.picker)
            self.cells = {}
            p = model.get("picker")
            if not p:
                return
            lay = self.picker.layout()
            lay.setSpacing(5)
            tabs = self._line(lay)
            self.picker_tabs = {}
            for tab, text in (("library", "Library"), ("gallery", "Asset Gallery")):
                b = self._button(self.picker, text, "seg", p["tab"] == tab)
                b.clicked.connect(lambda checked=False, tab=tab: self.on_action("picker_tab", tab=tab))
                tabs.addWidget(b)
                self.picker_tabs[tab] = b
            tabs.addStretch(1)
            close = self._button(self.picker, "x", "mini")
            close.clicked.connect(lambda checked=False: self.on_action("picker_close"))
            tabs.addWidget(close)
            self.picker_close = close
            self.search = QtWidgets.QLineEdit(p.get("query", ""))
            self.search.setPlaceholderText("Search name or tag")
            self.search.editingFinished.connect(lambda: self.on_action("picker_query", query=self.search.text()))
            lay.addWidget(self.search)
            if p["tab"] == "library":
                chips = self._line(lay)
                self.picker_chips = {}
                for cat, text in p.get("chips") or SHUD_KZ_CHIPS:
                    b = self._button(self.picker, text, "mini", p.get("category", "") == cat)
                    b.clicked.connect(lambda checked=False, cat=cat: self.on_action("picker_category", category=cat))
                    chips.addWidget(b)
                    self.picker_chips[cat] = b
                chips.addStretch(1)
            rows = max(1, (self.parent.height() - 260) // 98)  # as many rows of thumbnails as fit under the switch
            items = p["items"][:min(SHUD_PAGE, 3 * rows)]
            if not items:
                note = QtWidgets.QLabel((p.get("empty") or "The Library has no Key Zone or Street Dressing assets for this surface yet. Add some in the Asset Library.")
                                        if p["tab"] == "library" else
                                        "The Asset Gallery has no USD assets, or it could not be read. Add some in the Asset Gallery pane.")
                note.setWordWrap(True)
                note.setObjectName("dim")
                lay.addWidget(note)
            grid = QtWidgets.QGridLayout()
            grid.setSpacing(4)
            for k, it in enumerate(items):
                b = QtWidgets.QPushButton(self.picker)
                b.setObjectName("cell")
                b.setFocusPolicy(QtCore.Qt.NoFocus)
                b.setFixedSize(104, 92)
                b.setEnabled(bool(it["usable"]))
                b.setToolTip(it["name"] + ("" if it["usable"] else "  (the USD file is missing on this PC)"))
                b.setProperty("ticked", it["id"] in p["ticked"])
                fm = b.fontMetrics()
                b.setText(fm.elidedText(it["name"], QtCore.Qt.ElideRight, 92))
                pm = self._pixmap(it)
                if pm is not None:
                    b.setIcon(QtGui.QIcon(pm))
                    b.setIconSize(QtCore.QSize(64, 56))
                b.setStyleSheet(SHUD_CSS)
                b.clicked.connect(lambda checked=False, it=it: self.on_action("picker_tick", id=it["id"], source=it["source"]))
                grid.addWidget(b, k // 3, k % 3)
                self.cells[it["id"]] = b
            lay.addLayout(grid)
            use = self._button(self.picker, "Use %d asset%s" % (len(p["ticked"]), "" if len(p["ticked"]) == 1 else "s"), "seg", bool(p["ticked"]), bool(p["ticked"]))
            use.clicked.connect(lambda checked=False: self.on_action("picker_apply"))
            lay.addWidget(use)
            self.picker_use = use

        def _pixmap(self, item):
            """A 64 x 56 thumbnail, loaded once (a file path or the gallery's bytes); None without one."""
            if QtGui is None or not item.get("thumb"):
                return None
            key = (item["source"], item["id"])
            if key not in self.pix:
                pm = QtGui.QPixmap()
                ok = pm.loadFromData(bytes(item["thumb"])) if isinstance(item["thumb"], (bytes, bytearray)) else pm.load(item["thumb"])
                self.pix[key] = pm.scaled(64, 56, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation) if ok else None
            return self.pix[key]

        # ----- placing
        def layout(self):
            """The switch top centre, the tool bar under it on the left, the inspector (or the picker) on the right, the status line bottom centre."""
            W, H = self.parent.width(), self.parent.height()
            for w in self.pieces:
                w.layout().invalidate()
                w.layout().activate()
                w.resize(w.sizeHint())
            self.switch.move(max(12, (W - self.switch.width()) // 2), 10)
            top = self.switch.y() + self.switch.height() + 8
            self.bar.move(12, top)
            self.status.setMaximumWidth(max(240, W - 24 - 320))
            self.status.move(12, self.bar.y() + self.bar.height() + 6)  # the viewer's own help line sits at the bottom
            right = self.picker if self.picker.isVisible() else self.inspector
            right.move(max(12, W - right.width() - 12), top)

        def close(self):
            for w in self.pieces:
                if widget_alive(w):
                    w.hide()
                    w.deleteLater()
