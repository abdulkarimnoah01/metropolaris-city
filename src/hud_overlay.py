
# ---- 1.35 HUD overlay (src/hud_overlay.py): the Interactive Mode's heads-up display, drawn by Qt on the Scene Viewer instead of
# Houdini's native HUD table. Appended to the ViewerStateModule section, so it uses its imports and hud_model. Pieces, all children
# of the viewer's drawable (RE_WindowDrawable): the header (logo, node, version, the current tool), the tool rail (a button per
# tool, a click switches the tool), the current tool's card (hints, live values, authored counter), the Districts legend and the
# key bar along the bottom. Only the rail, the card's "i" button and the legend's header button take the mouse; the rest lets it
# through to the viewport. CityState owns one while the state runs (and falls back to the native HUD without Qt or a drawable).
ICONS = {"traffic": "\u21c4", "inspect": "\u25ce", "zone": "\u25a6", "district": "\u25a3", "density": "\u2237", "road": "\u2550", "height": "\u25b2",
         "edit": "\u2302", "override": "\u270e", "stamp": "\u25a9", "lock": "\u26bf", "demolish": "\u2716", "regen": "\u21bb",
         "emitter": "\u2601", "rail": "\u2261", "veg": "\u2618", "kz": "\u2b1a"}
ACCENT = "#ff8a1f"
HUD_CSS = """
QFrame#hud { background-color: rgba(20, 22, 27, 215); border: 1px solid rgba(255, 255, 255, 40); border-radius: 6px; }
QLabel { color: #e6e6e6; background: transparent; }
QLabel#dim { color: #9aa0aa; }
QLabel#chip { color: #cfd3da; background-color: rgba(255, 255, 255, 28); border-radius: 3px; padding: 1px 5px; }
QLabel#badge { color: #1a1a1a; background-color: %(a)s; border-radius: 9px; padding: 2px 9px; font-weight: bold; }
QLabel#logo { color: #1a1a1a; background-color: %(a)s; border-radius: 4px; font-weight: bold; padding: 2px 7px; }
QPushButton#tool { color: #e6e6e6; background: transparent; border: none; border-radius: 4px; text-align: left; padding: 4px 8px; }
QPushButton#tool:hover { background-color: rgba(255, 255, 255, 30); }
QPushButton#tool[active="true"] { background-color: %(a)s; }
QPushButton#tool[active="true"] QLabel { color: #1a1a1a; font-weight: bold; }
QPushButton#tool[active="true"] QLabel#chip { background-color: rgba(0, 0, 0, 40); }
QPushButton#small { color: #e6e6e6; background-color: rgba(255, 255, 255, 28); border: none; border-radius: 9px; }
""" % {"a": ACCENT}


def hud_drawable(viewer):
    """The viewer's drawable (the QOpenGLWidget RE_WindowDrawable) under the centre of its pane, or None."""
    if not hasattr(viewer, "qtScreenGeometry"):  # a stand-in viewer (tests, hython): no pane, the native HUD stays
        return None
    pane = viewer.qtScreenGeometry()
    widget = QtWidgets.QApplication.widgetAt(pane.center())
    while widget is not None and widget.objectName() != "RE_WindowDrawable":
        widget = widget.parentWidget()
    return widget


def widget_alive(widget):
    try:
        widget.objectName()
        return True
    except (RuntimeError, AttributeError):  # deleted with its pane, or never made
        return False


if QtCore is not None:
    class HudOverlay(object):
        """The HUD pieces on `parent` (any widget; the viewer's drawable in Houdini). `on_pick(mode)` is called when a rail button
        is clicked. update(model, legend_html) redraws from hud_model; layout() places the pieces in the parent's corners."""

        def __init__(self, parent, on_pick=None):
            self.parent, self.on_pick, self.model, self.legend_html = parent, on_pick, None, None
            self.shown, self.compact, self.legend_open = True, False, True
            QW = QtWidgets
            self.head = self._frame()
            self.logo, self.title, self.sub, self.badge = QW.QLabel("M"), QW.QLabel("METROPOLARIS"), QW.QLabel(""), QW.QLabel("")
            self.logo.setObjectName("logo")
            self.sub.setObjectName("dim")
            self.badge.setObjectName("badge")
            self.title.setStyleSheet("font-weight: bold; letter-spacing: 1px;")
            col = QW.QVBoxLayout()
            col.setSpacing(0)
            col.addWidget(self.title)
            col.addWidget(self.sub)
            row = QW.QHBoxLayout(self.head)
            row.setContentsMargins(8, 6, 10, 6)
            row.addWidget(self.logo)
            row.addLayout(col)
            row.addSpacing(10)
            row.addWidget(self.badge)
            self.rail = self._frame(mouse=True)
            lay = QW.QVBoxLayout(self.rail)
            lay.setContentsMargins(5, 5, 5, 5)
            lay.setSpacing(1)
            self.buttons = {}
            for mode in PLAN_RAIL:
                button = QW.QPushButton(self.rail)
                button.setObjectName("tool")
                button.setFocusPolicy(QtCore.Qt.NoFocus)  # keys stay with the viewport
                button.setCursor(QtCore.Qt.PointingHandCursor)
                inner = QW.QHBoxLayout(button)
                inner.setContentsMargins(4, 0, 4, 0)
                glyph, name, key = QW.QLabel(ICONS[mode]), QW.QLabel(RAIL_LABELS[mode]), QW.QLabel(KEYS[mode].upper())
                glyph.setFixedWidth(18)
                key.setObjectName("chip")
                for w in (glyph, name, key):
                    w.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)  # the click goes to the button under them
                inner.addWidget(glyph)
                inner.addWidget(name, 1)
                inner.addWidget(key)
                button.setFixedSize(168, 26)
                button.clicked.connect(lambda checked=False, md=mode: self.pick(md))
                lay.addWidget(button)
                self.buttons[mode] = button
            self.card = self._frame()
            self.card_title, self.card_hints, self.card_values, self.card_foot = (QW.QLabel(), QW.QLabel(), QW.QLabel(), QW.QLabel())
            self.card_title.setStyleSheet("font-weight: bold; font-size: 13px;")
            self.card_foot.setObjectName("dim")
            for w in (self.card_hints, self.card_values):
                w.setTextFormat(QtCore.Qt.RichText)
            cl = QW.QVBoxLayout(self.card)
            cl.setContentsMargins(10, 8, 30, 8)
            cl.setSpacing(4)
            for w in (self.card_title, self.card_hints, self.card_values, self.card_foot):
                cl.addWidget(w)
            self.info = self._small("i", "Show or hide the key hints of the tool")
            self.info.clicked.connect(self.toggle_compact)
            self.legend = self._frame()
            self.legend_body = QW.QLabel()
            self.legend_body.setTextFormat(QtCore.Qt.RichText)
            ll = QW.QVBoxLayout(self.legend)
            ll.setContentsMargins(8, 22, 8, 6)
            ll.addWidget(self.legend_body)
            self.legend_head = QW.QLabel("DISTRICTS", self.legend)
            self.legend_head.setObjectName("dim")
            self.legend_head.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)
            self.legend_head.move(10, 5)
            self.legend_btn = self._small("-", "Fold the Districts legend")
            self.legend_btn.clicked.connect(self.toggle_legend)
            self.bar = self._frame()
            bl = QW.QHBoxLayout(self.bar)
            bl.setContentsMargins(8, 4, 8, 4)
            bl.setSpacing(10)
            self.chips = {}
            for mode in PLAN_RAIL:
                chip = QW.QLabel("<b>%s</b> %s" % (KEYS[mode].upper(), RAIL_LABELS[mode]))
                chip.setTextFormat(QtCore.Qt.RichText)
                bl.addWidget(chip)
                self.chips[mode] = chip
            self.pieces = [self.head, self.rail, self.card, self.legend, self.bar, self.info, self.legend_btn]
            for w in (self.head, self.rail, self.card, self.legend, self.bar):
                w.setStyleSheet(HUD_CSS)
            self.show(True)

        def _frame(self, mouse=False):
            frame = QtWidgets.QFrame(self.parent)
            frame.setObjectName("hud")
            if not mouse:
                frame.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)
            return frame

        def _small(self, text, tip):
            button = QtWidgets.QPushButton(text, self.parent)
            button.setObjectName("small")
            button.setStyleSheet(HUD_CSS)
            button.setFixedSize(18, 18)
            button.setToolTip(tip)
            button.setFocusPolicy(QtCore.Qt.NoFocus)
            return button

        def pick(self, mode):
            if self.on_pick is not None:
                self.on_pick(mode)

        def alive(self):
            return widget_alive(self.head) and widget_alive(self.parent)

        def show(self, on):
            self.shown = bool(on)
            for w in self.pieces:
                has_legend = bool(self.legend_html) or w not in (self.legend, self.legend_btn)  # no legend before the first build
                w.setVisible(self.shown and has_legend)
            if self.shown:
                self.layout()

        def toggle(self):
            self.show(not self.shown)

        def toggle_compact(self):
            self.compact = not self.compact
            self.update(self.model, self.legend_html, force=True)

        def toggle_legend(self):
            self.legend_open = not self.legend_open
            self.update(self.model, self.legend_html, force=True)

        def update(self, model, legend_html="", force=False):
            """Redraw from a hud_model dict and the legend's HTML ('' hides the legend)."""
            if model is None or (not force and model == self.model and legend_html == self.legend_html):
                return
            self.model, self.legend_html = model, legend_html
            head, card = model["header"], model["card"]
            self.sub.setText("%s  \u00b7  %s" % (head["node"], head["version"]) if head["version"] else head["node"])
            self.badge.setText(head["tool"])
            for r in model["rail"]:
                button = self.buttons[r["mode"]]
                if button.property("active") != r["active"]:
                    button.setProperty("active", r["active"])
                    button.style().unpolish(button)
                    button.style().polish(button)
                self.chips[r["mode"]].setStyleSheet("color: %s;" % (ACCENT if r["active"] else "#cfd3da"))
            self.card_title.setText(card["title"])
            hints = "".join("<tr><td>%s&nbsp;&nbsp;</td><td align='right'><span style='color:%s'>%s</span></td></tr>" % (a, ACCENT, b)
                            for a, b in card["hints"])
            self.card_hints.setText("<table cellspacing='1'>%s</table>" % hints)
            self.card_hints.setVisible(not self.compact)
            values = "".join("<tr><td style='color:#9aa0aa'>%s&nbsp;&nbsp;</td><td>%s</td></tr>" % (a, b) for a, b in card["values"])
            self.card_values.setText("<table cellspacing='1'>%s</table>" % values if values else "")
            self.card_values.setVisible(bool(values))
            self.card_foot.setText(card["footer"])
            self.legend_body.setText(legend_html if self.legend_open else "")
            self.legend_body.setVisible(self.legend_open)
            self.legend_btn.setText("-" if self.legend_open else "+")
            self.show(self.shown)

        def layout(self):
            """Place the pieces: header top left, the rail under it, the card beside the rail, the legend bottom left above the key
            bar, the key bar bottom centre (dropped when the viewport is too narrow for it)."""
            W, H = self.parent.width(), self.parent.height()
            for w in (self.head, self.rail, self.card, self.legend, self.bar):
                w.adjustSize()
            self.head.move(12, 12)
            self.rail.move(12, self.head.y() + self.head.height() + 8)
            self.card.move(self.rail.x() + self.rail.width() + 8, self.rail.y())
            self.info.move(self.card.x() + self.card.width() - 24, self.card.y() + 6)
            low = H - 30  # the viewer's own help line sits at the bottom
            self.bar.move(max(12, (W - self.bar.width()) // 2), low - self.bar.height())
            self.bar.setVisible(self.shown and self.bar.width() <= W - 24)
            self.legend.move(12, low - (self.bar.height() + 8 if self.bar.isVisible() else 0) - self.legend.height())
            self.legend_btn.move(self.legend.x() + self.legend.width() - 24, self.legend.y() + 4)

        def close(self):
            for w in self.pieces:
                if widget_alive(w):
                    w.hide()
                    w.deleteLater()
