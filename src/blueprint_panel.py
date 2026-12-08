"""Metropolaris Blueprint (1.21): the paper plan of the city, a Python Panel (interface metropolaris_blueprint).

Embedded in the city HDA as the section BlueprintPanel.py, after a header that imports os, hou and QtCore / QtGui /
QtWidgets (PySide6, or PySide2 in Houdini 20.5). Buildings first: the steps on the left (Boundary, Fill, Districts, Roads,
Lakes & Parks and Cameras (1.22); Dress (1.23); Lookdev (1.24); Publish (1.25); 1.27 retired Buildings, Assets,
Palettes and Populate: the Asset Library and Deploy place the assets, Edit Building in the Interactive Mode edits one),
the map in the middle, the active step's settings on the right, a status line at the bottom; the Scene Viewer beside
the window is the 3D preview. With any Plan other than Blueprint the window shows one button, Start A Blueprint City.
Everything the panel decides goes through the HDA module (blueprint_layers, blueprint_commit, ...): this file only
draws and turns mouse input into those calls."""
import math

PAPER, GRID, INK, WATER, PROPOSAL, SELECT = "#f3e3b3", "#e6d49e", "#111111", "#0e8a8a", "#b0302a", "#d0602a"
LAND, PLAIN = "#e2cd8a", "#b9b2a2"  # the boundary's tint; a building with no district
ASPHALT = "#5a5a5a"  # 1.22: a ground road on the map
LAKE, LAWN, WALL = "#4a8fc7", "#7fb069", "#a89f91"  # 1.22: lake water, park lawn and lake band, park wall
MARKED, LOCKED = "#e0218a", INK  # 1.22: an overridden building's outline, a locked one's (dashed); unlike any zone colour
CAMERA = "#c2185b"  # 1.22: a camera's field of view
NOFIT = "#d62828"
SAND = "#e3cf94"  # 1.36: a shore's beach
CUT = "#d62828"  # 1.34: a cut (parts taken out of the city), hatched
DRESS = "#5a3e8c"  # 1.23 11 Dress: the painted weights of the current layer  # 1.23: a lot no palette asset fits (hatched)
STEPS = (("boundary", "1 Boundary"), ("fill", "2 Fill"), ("districts", "3 Districts"), ("roads", "4 Roads"),
         ("open", "5 Lakes & Parks"), ("cameras", "6 Cameras"), ("dress", "7 Dress"),
         ("lookdev", "8 Lookdev"), ("publish", "9 Publish"), ("demolish", "10 Demolish"))  # 1.27: the tokens of BLUEPRINT_STEPS
HELP = {"boundary": "Click cells to add them; touching cells form one area. Free and Grid draw an area: click points, "
                    "Enter closes. Cut takes a part out of the city (Also Cut Streets takes its streets too). Ctrl-click removes. "
                    "On a converted city the grid stays; what you add here fills beside it.",
        "fill": "The boundary fills with buildings. Change the settings to re-roll; draw a shape to mix it in.",
        "districts": "Pick a colour, select buildings, Apply. Colours stay on the ground when the fill changes.\n"
                     "Click a building, drag a box or Alt-drag a lasso; Shift adds to the selection.",
        "roads": "Pick Highway, Road, Bridge or Interchange and a Mode: Points (click, Enter finishes), Freehand (drag a stroke) "
                 "or Bezier (click an anchor, drag to pull its handle, Enter finishes). A bridge climbs at 6 % to its Height; an "
                 "interchange is placed with a click (drag to turn it). Ctrl-click a road removes it; Shift-click "
                 "selects it to set its width. Blocks a road closes re-lay into rows.",
        "open": "Pick Lake or Park (or River, Sea or Shore); drag freehand or click points, Enter finishes. A river follows the line "
                "(Width) and runs on past both ends; a sea lies on one side of the coast line you draw; a shore is a sea with a "
                "sand beach (draw it by Points, Freehand or Bezier, Grid Snap; Island puts the sea all round a closed ring). "
                "Ctrl-click a lake, park, river, sea or shore removes it. Buildings inside go; two rows face a park; streets cross water on bridges.",
        "cameras": "Drag from where a camera stands to what it looks at. Pick Street, Rooftop or Aerial first. "
                   "Ctrl-click a camera removes it.",
        "dress": "Pick a layer, then drag on the map: Erase thins it there, Paint brings it back. Detail = Built shows "
                 "the dressing.",
        "publish": "Publish writes the next version to the Publish Folder and checks it in a clean stage. While "
                   "proposals wait, the parcels they change are cross-hatched and listed; resolve each pinned building "
                   "a road runs over (Move, Shrink or Release). Progress marks a district's state; it travels with the publish.",
        "demolish": "Click a building, street asset (light, tree, car, person, furniture), drawn road, lake, park, river, sea, "
                    "shore or camera to take it out. Shift-click brings back a demolished building or asset.",
        "lookdev": "Pick the light, then a district or select buildings and set their lit windows and wear. Select "
                   "something in the viewport or a Karma render and press Locate to find it here."}
# 1.34 styles: the paper, grid, ink (outlines and text), the boundary tint, a building with no district, asphalt, water,
# lakes, lawns and walls, and the district colours of the map (window only: the city's own colours never change).
# Sampled from the owner's reference sheets: navy and cream blueprint, charcoal line sheet, midnight line sheet, neon sheet.
STYLE_KEYS = ("PAPER", "GRID", "INK", "WATER", "LAND", "PLAIN", "ASPHALT", "LAKE", "LAWN", "WALL")
STYLES = {
    "classic": dict(PAPER=PAPER, GRID=GRID, INK=INK, WATER=WATER, LAND=LAND, PLAIN=PLAIN, ASPHALT=ASPHALT, LAKE=LAKE, LAWN=LAWN,
                    WALL=WALL, zones={}),
    "blueprint": dict(PAPER="#123f66", GRID="#1c5483", INK="#eadcae", WATER="#3a8fb7", LAND="#f0dfb0", PLAIN="#c9b88a",
                      ASPHALT="#0f3050", LAKE="#3a8fb7", LAWN="#8fb87a", WALL="#c9b88a",
                      zones=dict(residential="#f2d543", commercial="#3f86e8", skyscraper="#db3b5e", industrial="#7c55cc")),
    "charcoal": dict(PAPER="#06141b", GRID="#102630", INK="#d8dde0", WATER="#2f6f86", LAND="#1b2b32", PLAIN="#3b4a52",
                     ASPHALT="#0b1d25", LAKE="#2f6f86", LAWN="#3f6b4f", WALL="#6b7a82",
                     zones=dict(residential="#c9b45a", commercial="#5b8fc7", skyscraper="#c76a6a", industrial="#8c7cc4")),
    "midnight": dict(PAPER="#08204a", GRID="#12336e", INK="#dbe6f5", WATER="#3d7fc0", LAND="#12306a", PLAIN="#4a6590",
                     ASPHALT="#061938", LAKE="#3d7fc0", LAWN="#4f8f7a", WALL="#7f93b5",
                     zones=dict(residential="#f0d37a", commercial="#4f8cff", skyscraper="#e85d7a", industrial="#8f6df0")),
    "neon": dict(PAPER="#030f26", GRID="#0a2547", INK="#35d4ff", WATER="#1f78c8", LAND="#0b2a4f", PLAIN="#1f5a85",
                 ASPHALT="#05152c", LAKE="#1f78c8", LAWN="#2f9f7a", WALL="#2d7298",
                 zones=dict(residential="#f2d12e", commercial="#2f8cff", skyscraper="#ff3b5c", industrial="#8a4dff")),
}
STYLE_LABELS = (("classic", "Classic"), ("blueprint", "Blueprint Blue"), ("charcoal", "Charcoal"), ("midnight", "Midnight"),
                ("neon", "Neon"))


def apply_style(name):
    """Set the map colours (module level names) to the style `name`; an unknown name is Classic."""
    st = STYLES.get(name) or STYLES["classic"]
    globals().update({k: st[k] for k in STYLE_KEYS})
    return st


RINGS = ("district", "site", "cells", "zone_cells", "area_add", "shape_add", "lake_add", "park_add",
         "lot_edit", "cut_add")  # drawn as closed rings


def _pen(colour, width=1.0, cosmetic=True, style=None, alpha=255):
    c = QtGui.QColor(colour)
    c.setAlpha(alpha)
    p = QtGui.QPen(c, width)
    p.setCosmetic(cosmetic)
    p.setCapStyle(QtCore.Qt.RoundCap)
    p.setJoinStyle(QtCore.Qt.RoundJoin)
    if style is not None:
        p.setStyle(style)
    return p


def _brush(colour, alpha=255, pattern=None):
    c = QtGui.QColor(colour)
    c.setAlpha(alpha)
    return QtGui.QBrush(c, pattern) if pattern is not None else QtGui.QBrush(c)


def _path(rings=(), lines=()):
    p = QtGui.QPainterPath()
    for r in rings:
        if len(r) > 2:
            p.addPolygon(QtGui.QPolygonF([QtCore.QPointF(x, z) for x, z in r]))
            p.closeSubpath()
    for ln in lines:
        if len(ln) > 1:
            p.moveTo(ln[0][0], ln[0][1])
            for x, z in ln[1:]:
                p.lineTo(x, z)
    return p


class ButtonBar(QtWidgets.QWidget):
    """A row (or column) of exclusive buttons. `changed(key)` when the artist picks one."""
    changed = QtCore.Signal(str)

    def __init__(self, items=(), big=False, vertical=False):
        super().__init__()
        self.lay = QtWidgets.QVBoxLayout(self) if vertical else QtWidgets.QHBoxLayout(self)
        self.lay.setContentsMargins(4, 2, 4, 2)
        self.group = QtWidgets.QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons, self.keys, self.big = [], [], big
        self.set_items(items)

    def set_items(self, items, current=None):
        for b in self.buttons:
            self.group.removeButton(b)
            b.hide()  # gone now, not at the next event loop (old buttons showed under the new ones)
            b.setParent(None)
            b.deleteLater()
        self.buttons, self.keys = [], []
        while self.lay.count():
            self.lay.takeAt(0)
        for key, label in items:
            b = QtWidgets.QPushButton(label.replace("&", "&&"))  # a lone & is a shortcut mark ("Lakes & Parks", 1.22)
            b.setCheckable(True)
            # a border makes Qt paint the stylesheet background over Houdini's own button style (found in the GUI check)
            b.setStyleSheet("QPushButton{padding:%dpx 10px;border:1px solid #444;border-radius:3px;text-align:left}"
                            "QPushButton:checked{background-color:#e8c56a;color:#111;font-weight:bold;border-color:#b89a40}"
                            % (5 if self.big else 2))
            bold = QtGui.QFont(b.font())
            bold.setBold(True)  # the checked button's bold label must fit too ("Stree" in the 1.22 check)
            b.setMinimumWidth(QtGui.QFontMetrics(bold).horizontalAdvance(label) + 26)
            b.clicked.connect(lambda _=False, k=key: self.changed.emit(k))
            self.group.addButton(b)
            self.lay.addWidget(b)
            self.buttons.append(b)
            self.keys.append(key)
        self.lay.addStretch(1)
        self.set_current(current if current in self.keys else (self.keys[0] if self.keys else None))

    def set_current(self, key):
        for k, b in zip(self.keys, self.buttons):
            b.setChecked(k == key)

    def current(self):
        return next((k for k, b in zip(self.keys, self.buttons) if b.isChecked()), None)


class MapView(QtWidgets.QGraphicsView):
    """The paper plan: map x = world x (east), map y = world z (north up). One path item per layer and style."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.setScene(QtWidgets.QGraphicsScene(self))
        self.setRenderHint(QtGui.QPainter.Antialiasing)
        self.setTransformationAnchor(QtWidgets.QGraphicsView.AnchorUnderMouse)
        self.setDragMode(QtWidgets.QGraphicsView.NoDrag)
        self.setBackgroundBrush(_brush(PAPER))
        self.setMouseTracking(True)
        self.setViewportUpdateMode(QtWidgets.QGraphicsView.FullViewportUpdate)  # 1.34: nothing is left behind while the view pans
        self.L, self._pan, self._fitted, self.user_view = None, None, False, False
        self.views = {}  # 1.34: the zoom and pan the artist left on each city node (transform, centre), by node path

    # ---- drawing
    def set_layers(self, L, zone_colours=None, cell_grid=False):
        keep = self.user_view and self.L is not None  # 1.34: every redraw keeps the zoom and the pan the artist chose
        if keep:  # 1.36: the exact scroll position too: centerOn rounds, so each redraw (every cursor move while drawing) crept a pixel
            t0, r0 = QtGui.QTransform(self.transform()), QtCore.QRectF(self.sceneRect())
            c0 = self.mapToScene(self.viewport().rect().center())
            hv0, vv0 = self.horizontalScrollBar().value(), self.verticalScrollBar().value()
        self.L = L
        sc = self.scene()
        sc.clear()
        x0, z0, x1, z1 = L["bounds"]
        pad = max(50.0, .08 * max(x1 - x0, z1 - z0), 3 * L["grid"])
        sc.setSceneRect(x0 - pad, z0 - pad, x1 - x0 + 2 * pad, z1 - z0 + 2 * pad)
        if keep:
            self.setTransform(t0)
            if self.sceneRect() == r0:  # the plan did not grow: put the scroll bars back exactly
                self.horizontalScrollBar().setValue(hv0)
                self.verticalScrollBar().setValue(vv0)
            else:  # it did: keep the same centre
                self.centerOn(c0)
        step = L["grid"] if cell_grid else 10 ** math.floor(math.log10(max(x1 - x0, z1 - z0, 10.0) / 4))
        gx0, gz0 = math.floor((x0 - pad) / step) * step, math.floor((z0 - pad) / step) * step
        gx = [gx0 + i * step for i in range(int((x1 - gx0 + pad) / step) + 2)]
        gz = [gz0 + i * step for i in range(int((z1 - gz0 + pad) / step) + 2)]
        grid = [[(x, gz[0]), (x, gz[-1])] for x in gx] + [[(gx[0], z), (gx[-1], z)] for z in gz]
        sc.addPath(_path(lines=grid), _pen("#c9b47a" if cell_grid else GRID, 1, style=QtCore.Qt.DotLine if cell_grid else None))
        land = _path([_ccw(q) for _, q in L["cells"]] + [_ccw(r) for _, r in L["areas"]] + L["boundary"])
        if not land.isEmpty():  # cells and areas as one region: no borders between touching cells
            land.setFillRule(QtCore.Qt.WindingFill)
            sc.addPath(land.simplified(), _pen(INK, 2), _brush(LAND, 140))
        if L["water"]:
            sc.addPath(_path(L["water"]), _pen(WATER, 2), _brush(WATER, 60))
        for zone in sorted({d[1] for d in L["districts"]}):
            col = (zone_colours or {}).get(zone, INK)
            sc.addPath(_path([d[2] for d in L["districts"] if d[1] == zone]), _pen(col, 1.5),
                       _brush(col, 110, QtCore.Qt.BDiagPattern))
        if L["protected"]:
            sc.addPath(_path(L["protected"]), _pen("#3d7a3d", 1.5), _brush("#3d7a3d", 90, QtCore.Qt.DiagCrossPattern))
        for style in sorted({q[2] for q in L["lots"]}):  # buildings by district colour, plain grey, removed dotted
            rings = [q[1] for q in L["lots"] if q[2] == style]
            if style == "gone":
                sc.addPath(_path(rings), _pen(INK, .6, style=QtCore.Qt.DotLine), QtGui.QBrush())
            else:
                sc.addPath(_path(rings), _pen(INK, .6), _brush((zone_colours or {}).get(style, PLAIN), 230))
        for mark, pen in (("override", _pen(MARKED, 2.5)), ("locked", _pen(LOCKED, 2, style=QtCore.Qt.DashLine))):
            rings = [q for _, q, k in L.get("marks", ()) if k == mark]  # 1.22: hand-edited buildings outlined
            if rings:
                sc.addPath(_path(rings), pen, QtGui.QBrush())
        for wt in sorted({round(w, 1) for _, w in L.get("dress", ())}):  # 1.23 Dress: thinned cells, darker = fewer
            sc.addPath(_path([r for r, w in L["dress"] if round(w, 1) == wt]), QtGui.QPen(QtCore.Qt.NoPen),
                       _brush(DRESS, int(40 + 160 * (1 - wt))))
        if L.get("nofit"):  # 1.23
            sc.addPath(_path([q for _, q in L["nofit"]]), _pen(NOFIT, 1.5), _brush(NOFIT, 200, QtCore.Qt.BDiagPattern))
        if L.get("impact"):  # 1.25: lots the pending proposals change (cross-hatched)
            sc.addPath(_path([q for _, q in L["impact"]]), _pen(PROPOSAL, 1.5), _brush(PROPOSAL, 200, QtCore.Qt.DiagCrossPattern))
        if L.get("cuts"):  # 1.34: parts taken out of a converted city (hatched)
            sc.addPath(_path([r for _, r, _ in L["cuts"]]), _pen(CUT, 1.5), _brush(CUT, 160, QtCore.Qt.BDiagPattern))
        if L.get("gwater"):  # 1.32: the water of a map (rivers, the sea), under everything drawn on it
            sc.addPath(_path(L["gwater"]), _pen(LAKE, 1), _brush(LAKE))
        for _, ring, band in L.get("lakes", ()):  # 1.22: the band, then the park lawns, then the water over both
            if band > 0:
                sc.addPath(_path([ring]), _pen(LAWN, 2 * band, cosmetic=False), QtGui.QBrush())
        for _, line, shut, width in L.get("beaches", ()):  # 1.36: a shore's sand, on the coast line
            sc.addPath(_path(lines=[line + line[:1] if shut else line]), _pen(SAND, 2 * width, cosmetic=False), QtGui.QBrush())
        if L.get("parks"):
            sc.addPath(_path([r for _, r, _ in L["parks"]]), _pen(WALL, 2), _brush(LAWN))
        if L.get("lakes"):
            sc.addPath(_path([r for _, r, _ in L["lakes"]]), _pen(LAKE, 1), _brush(LAKE))
        rails = [r[1] for r in L["roads"] if len(r) > 6 and r[6] == "rail" and len(r[1]) > 1]  # 1.37: a railway: a dark line with white ties
        ground = [r for r in L["roads"] if r[4] <= 0 and len(r[1]) > 1 and not (len(r) > 6 and r[6] == "rail")]
        if rails:
            sc.addPath(_path(lines=rails), _pen(INK, 4))
            sc.addPath(_path(lines=rails), _pen("#ffffff", 2, style=QtCore.Qt.DashLine))
        if ground:  # 1.22 a simplified street: one asphalt surface (roads that meet merge), curbs on its outline, a
            # dashed centre line; a highway's divider and lane lines, each road's clipped where it meets another
            area, clips = _road_surface(ground)
            sc.addPath(area, QtGui.QPen(QtCore.Qt.NoPen), _brush(ASPHALT))
            dash = _pen("#ffffff", 1, style=QtCore.Qt.DashLine)
            for r, clip in zip(ground, clips):
                holder = sc.addPath(clip, QtGui.QPen(QtCore.Qt.NoPen), QtGui.QBrush())
                holder.setFlag(QtWidgets.QGraphicsItem.ItemClipsChildrenToShape)
                marks = ([(_path(lines=[_offset(r[1], s * .6) for s in (1, -1)]), _pen("#ffffff", 1)),
                          (_path(lines=[_offset(r[1], s * r[2] / 4) for s in (1, -1)]), dash)]
                         if len(r) > 6 and r[6] == "highway" else [(_path(lines=[r[1]]), dash)])
                for path, pen in marks:
                    QtWidgets.QGraphicsPathItem(path, holder).setPen(pen)
            sc.addPath(area, _pen(INK, 1), QtGui.QBrush())
        widths = sorted({round(r[2], 1) for r in L["roads"] if r[4] > 0})
        for w in widths:  # decks at their real width (world units), outlined
            lines = [r[1] for r in L["roads"] if round(r[2], 1) == w and r[4] > 0]
            sc.addPath(_path(lines=lines), _pen(INK, w + 2, cosmetic=False))
            sc.addPath(_path(lines=lines), _pen(PAPER, w - 1, cosmetic=False))
        if L["proposals"]:
            rings = [g for _, k, g in L["proposals"] if k in RINGS and len(g) > 2]
            lines = [g for _, k, g in L["proposals"] if not (k in RINGS and len(g) > 2)]
            sc.addPath(_path(rings, lines), _pen(PROPOSAL, 2, style=QtCore.Qt.DashLine))
        if L.get("picked"):
            sc.addPath(_path(L["picked"]), _pen(SELECT, 2.5), _brush(SELECT, 70))
        font = QtGui.QFont("Segoe UI", 9)
        for name, pos, tgt, focal in L.get("cameras", ()):  # 1.22: its field of view (36 mm film) out to what it looks at
            (x0, z0), (x1, z1) = (pos[0], pos[2]), (tgt[0], tgt[2])
            ang, half, d = math.atan2(z1 - z0, x1 - x0), math.atan(18.0 / focal), math.hypot(x1 - x0, z1 - z0)
            wedge = [(x0, z0)] + [(x0 + d * math.cos(ang + s * half), z0 + d * math.sin(ang + s * half)) for s in (-1, 1)]
            sc.addPath(_path([wedge], [[(x0, z0), (x1, z1)]]), _pen(CAMERA, 1.5), _brush(CAMERA, 40))
            dot = sc.addEllipse(-4, -4, 8, 8, _pen(INK, 1), _brush(CAMERA))  # where it stands, fixed on screen
            dot.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
            dot.setPos(x0, z0)
            self._label(name, x0, z0, font)
        for r in L["roads"]:
            if r[3] and len(r[1]) > 1:
                (ax, az), (bx, bz) = r[1][len(r[1]) // 2 - 1], r[1][len(r[1]) // 2]
                self._label(r[3], (ax + bx) / 2, (az + bz) / 2, font, math.degrees(math.atan2(bz - az, bx - ax)))
        for d in L["districts"]:
            self._label(d[1].upper(), sum(p[0] for p in d[2]) / len(d[2]), sum(p[1] for p in d[2]) / len(d[2]), font)
        if L["selection"] is not None:
            it, kind = L["selection"], self.owner.sel[0]
            if kind == "road":
                sc.addPath(_path(lines=[it[1]]), _pen(SELECT, max(it[2], 2) + 4, cosmetic=False, alpha=140))
            else:
                sc.addPath(_path([it[1] if kind == "lot" else it[2]]), _pen(SELECT, 3), _brush(SELECT, 60))
        if not self._fitted:
            self.fit()

    def _label(self, text, x, z, font, angle=0.0):
        t = self.scene().addSimpleText(text, font)
        t.setBrush(_brush(INK))
        t.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
        if angle > 90 or angle < -90:
            angle += 180
        t.setRotation(angle)
        t.setPos(x, z)
        return t

    def remember(self, key):
        """1.34: keep the artist's view of the node at path `key` (only when they set one)."""
        if key and self.L is not None and self.user_view:
            self.views[key] = (QtGui.QTransform(self.transform()), self.mapToScene(self.viewport().rect().center()))

    def restore(self, key):
        """1.34: the view left on the node at path `key`; False when there is none (the plan is framed instead)."""
        v = self.views.get(key)
        if v is None:
            return False
        self.setTransform(v[0])
        self.centerOn(v[1])
        self._fitted = self.user_view = True
        return True

    def fit(self):
        if self.L:
            x0, z0, x1, z1 = self.L["bounds"]
            self.fitInView(QtCore.QRectF(x0 - 20, z0 - 20, x1 - x0 + 40, z1 - z0 + 40), QtCore.Qt.KeepAspectRatio)
            self._fitted, self.user_view = True, False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self.user_view:  # keep the plan framed until the artist pans or zooms
            self.fit()

    # ---- picking
    def tolerance(self):
        return 3.0 / (self.transform().m11() or 1.0)  # 3 px in metres

    def pick(self, x, z):
        """(kind, id) under the world point (x, z): roads within half their width + 3 px, then lots, then districts."""
        L = self.L
        if not L:
            return None
        best, tol = None, self.tolerance()
        for r in L["roads"]:
            for (ax, az), (bx, bz) in zip(r[1], r[1][1:]):
                dx, dz = bx - ax, bz - az
                t = max(0.0, min(1.0, ((x - ax) * dx + (z - az) * dz) / (dx * dx + dz * dz or 1.0)))
                d = math.hypot(ax + dx * t - x, az + dz * t - z) - r[2] / 2
                if d <= tol and (best is None or d < best[0]):
                    best = (d, r[0])
        if best:
            return ("road", best[1])
        for lid, q, state in L["lots"]:
            if state != "gone" and _in_ring(q, x, z):
                return ("lot", lid)
        for d in reversed(L["districts"]):  # the later district wins, as in the build
            if _in_ring(d[2], x, z):
                return ("district", d[0])
        return None

    def pick_camera(self, x, z):
        """1.22: the name of the camera standing within 10 px of (x, z), the nearest; else None."""
        tol, best = 10 * self.tolerance() / 3, None
        for name, pos, _, _ in (self.L or {}).get("cameras", ()):
            d = math.hypot(pos[0] - x, pos[2] - z)
            if d <= tol and (best is None or d < best[0]):
                best = (d, name)
        return best and best[1]

    def pick_open(self, x, z):
        """1.22: ("lake" | "park", id) of the lake water or park under (x, z), the later drawn first; else None."""
        for kind in ("lake", "park"):
            for oid, ring, _ in reversed((self.L or {}).get(kind + "s", ())):
                if _in_ring(ring, x, z):
                    return (kind, oid)
        return None

    def world(self, event):
        p = self.mapToScene(event.pos())
        return p.x(), p.y()

    # ---- mouse: middle drag pans, wheel zooms about the cursor, F fits; the rest goes to the active step's tool
    def wheelEvent(self, event):
        f = 1.2 if event.angleDelta().y() > 0 else 1 / 1.2
        self.scale(f, f)
        self.user_view = True

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.MiddleButton:
            self._pan, self.user_view = event.pos(), True
            return
        self.owner.tool_event("press", *self.world(event), event)

    def mouseMoveEvent(self, event):
        if self._pan is not None:
            d = event.pos() - self._pan
            self._pan = event.pos()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - d.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - d.y())
            return
        self.owner.tool_event("move", *self.world(event), event)

    def mouseReleaseEvent(self, event):
        if event.button() == QtCore.Qt.MiddleButton:
            self._pan = None
            return
        self.owner.tool_event("release", *self.world(event), event)

    def mouseDoubleClickEvent(self, event):
        self.owner.tool_event("double", *self.world(event), event)

    def keyPressEvent(self, event):
        if event.key() == QtCore.Qt.Key_F:
            self.fit()
        elif not self.owner.tool_key(event.key()):
            super().keyPressEvent(event)


def _offset(line, d):
    """The polyline [(x, z), ...] moved d metres to its left (mitred corners, limited at sharp turns)."""
    nrm = []
    for (ax, az), (bx, bz) in zip(line, line[1:]):
        l = math.hypot(bx - ax, bz - az) or 1.0
        nrm.append((-(bz - az) / l, (bx - ax) / l))
    out = []
    for i, (x, z) in enumerate(line):
        a, b = nrm[max(i - 1, 0)], nrm[min(i, len(nrm) - 1)]
        mx, mz = a[0] + b[0], a[1] + b[1]
        k = max(mx * b[0] + mz * b[1], .5)
        out.append((x + mx * d / k, z + mz * d / k))
    return out


def _road_surface(roads):
    """Ground roads (index tuples) as one asphalt surface, and per road the region its markings may use. Each road
    is stroked at its width with flat ends; where roads share a point a disc of the narrower half width fills the
    corner. At a T the through road's lines carry on and the ending road's stop at its edge; at a crossing (both
    pass through) each stops at the other's edge."""
    st = QtGui.QPainterPathStroker()
    st.setCapStyle(QtCore.Qt.FlatCap)
    st.setJoinStyle(QtCore.Qt.MiterJoin)
    area, meet, strips = QtGui.QPainterPath(), {}, []
    for k, r in enumerate(roads):
        st.setWidth(max(r[2], .1))
        strips.append(st.createStroke(_path(lines=[r[1]])).simplified())
        area = area.united(strips[-1])
        for i, (x, z) in enumerate(r[1]):
            meet.setdefault((round(x, 1), round(z, 1)), {})[k] = (r[2], i in (0, len(r[1]) - 1))
    fill, cuts = QtGui.QPainterPath(), [QtGui.QPainterPath() for _ in roads]
    fill.setFillRule(QtCore.Qt.WindingFill)  # overlapping discs add up
    for (x, z), ks in meet.items():
        if len(ks) > 1:
            lo = min(w for w, _ in ks.values()) / 2
            fill.addEllipse(QtCore.QPointF(x, z), lo, lo)
            near = QtGui.QPainterPath()
            near.addEllipse(QtCore.QPointF(x, z), max(w for w, _ in ks.values()), max(w for w, _ in ks.values()))
            for a, (_, a_ends) in ks.items():
                for b, (_, b_ends) in ks.items():  # a's lines stop at b unless a carries on through a T of b's
                    if b != a and (a_ends or not b_ends):
                        cuts[a] = cuts[a].united(strips[b].intersected(near))
    return area.united(fill), [s.subtracted(c) if not c.isEmpty() else s for s, c in zip(strips, cuts)]


def _ccw(ring):
    """The ring wound one way, so overlapping cells and areas add up instead of cancelling (winding fill)."""
    a = sum(ring[i - 1][0] * ring[i][1] - ring[i][0] * ring[i - 1][1] for i in range(len(ring)))
    return list(ring) if a >= 0 else list(ring)[::-1]


def _in_ring(ring, x, z):
    inside, j = False, len(ring) - 1
    for i in range(len(ring)):
        (xi, zi), (xj, zj) = ring[i], ring[j]
        if (zi > z) != (zj > z) and x < (xj - xi) * (z - zi) / (zj - zi) + xi:
            inside = not inside
        j = i
    return inside


class TaskPanel(QtWidgets.QWidget):
    """Right column: the active step's title, what it does (and messages), its settings; the pending proposals while
    any exist."""

    def __init__(self):
        super().__init__()
        lay = QtWidgets.QVBoxLayout(self)
        self.title = QtWidgets.QLabel("Blueprint")
        self.title.setStyleSheet("font-size:14px;font-weight:bold")
        self.info = QtWidgets.QLabel("")
        self.info.setWordWrap(True)
        self.form_box = QtWidgets.QWidget()
        self.form = QtWidgets.QFormLayout(self.form_box)
        self.pending = QtWidgets.QWidget()  # shown only while proposals wait (Live Edits off)
        pl = QtWidgets.QVBoxLayout(self.pending)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.addWidget(QtWidgets.QLabel("Pending proposals"))
        self.proposals = QtWidgets.QListWidget()
        self.proposals.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        pl.addWidget(self.proposals, 1)
        row = QtWidgets.QHBoxLayout()
        self.accept, self.reject = QtWidgets.QPushButton("Accept"), QtWidgets.QPushButton("Reject")
        row.addWidget(self.accept)
        row.addWidget(self.reject)
        pl.addLayout(row)
        for w in (self.title, self.info, self.form_box):
            lay.addWidget(w)
        lay.addStretch(1)
        lay.addWidget(self.pending)
        self.pending.hide()

    def clear_form(self):
        while self.form.rowCount():
            self.form.removeRow(0)


class Tool:
    """A step's map tool: clicks collect points (a ghost drawn dashed), Enter / double click finishes, Backspace removes
    the last point, Esc cancels. Subclasses set `closed` and implement finish(points) and settings(form)."""
    closed = False

    def __init__(self, panel):
        self.panel, self.pts, self.cursor, self.serial = panel, [], None, 0
        panel.task.clear_form()
        self.settings(panel.task.form)

    def settings(self, form):
        pass

    def bump(self):
        self.serial += 1

    def place(self, x, z):
        return float(x), float(z)

    def click(self, x, z):
        self.pts.append(self.place(x, z))
        self.bump()

    def event(self, kind, x, z, ev):
        if kind == "press" and ev.button() == QtCore.Qt.LeftButton:
            self.click(x, z)
        elif kind == "double":
            self.key(QtCore.Qt.Key_Return)
        elif kind == "move":
            self.cursor = self.place(x, z)
            if self.pts:
                self.bump()
                self.panel.refresh()

    def key(self, key):
        if key in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter):
            pts, self.pts = self.pts, []
            self.bump()
            if len(pts) >= (3 if self.closed else 2):
                self.panel.run(lambda: self.finish(pts))
            elif pts:
                self.say("An area needs three points; these were dropped." if self.closed else "A line needs two points.")
                self.panel.refresh()
            return True
        if key == QtCore.Qt.Key_Backspace and self.pts:
            self.pts.pop()
        elif key == QtCore.Qt.Key_Escape:
            self.pts = []
        else:
            return False
        self.bump()
        self.panel.refresh()
        return True

    def decorate(self, L):
        if self.pts:
            ghost = self.pts + ([self.cursor] if self.cursor else [])
            L["proposals"].append(("ghost", "district" if self.closed and len(ghost) > 2 else "road", [list(p) for p in ghost]))

    def finish(self, pts):
        pass

    def say(self, text):
        self.panel.task.info.setText(text)

    def spin(self, form, label, value, lo, hi, step=1.0, tip="", integer=False):
        w = QtWidgets.QSpinBox() if integer else QtWidgets.QDoubleSpinBox()
        w.setRange(lo, hi)
        w.setSingleStep(step)
        w.setValue(value)
        w.setKeyboardTracking(False)  # typed digits apply on Enter / focus out, not one city cook per keystroke
        w.setToolTip(tip)
        form.addRow(label, w)
        return w


class BoundaryTool(Tool):
    """1 Boundary: Cells (a click adds the cell under it), Free and Grid (click points, Enter closes an area; Grid snaps
    to the cell corners), Cut (1.34: click points, Enter takes that part out of the city; Also Cut Streets takes its streets
    too). Ctrl-click removes the cell under the cursor, else the drawn area or cut there."""
    closed = True

    def settings(self, form):
        self.mode = ButtonBar((("cells", "Cells"), ("free", "Free"), ("grid", "Grid"), ("cut", "Cut")))
        self.mode.changed.connect(self.set_mode)
        form.addRow(self.mode)
        self.streets = QtWidgets.QCheckBox("Also Cut Streets")
        self.streets.setToolTip("A cut takes the buildings inside it; with this on, the streets inside go too.")
        form.addRow(self.streets)
        self.cell = self.spin(form, "Cell Size", self.size(), 10, 1000, 10, "Metres; also the Grid spacing. Remove the "
                              "cells before changing it.")
        self.cell.valueChanged.connect(self._cell_size)

    def size(self):
        return self.panel.authored()["site"]["cell"]

    def set_mode(self, mode):
        self.mode.set_current(mode)
        self.pts = []
        self.bump()

    def place(self, x, z):
        if self.mode.current() == "grid":
            c = self.size()
            return float(round(x / c) * c), float(round(z / c) * c)
        return float(x), float(z)

    def click(self, x, z, ctrl=False):
        m = self.panel.m
        if ctrl:
            hit = m.boundary_hit(self.panel.authored(), x, z)
            if hit is None:
                self.say("Nothing to remove here.")
            elif hit[0] == "cell":
                self.panel.run(lambda: self.panel.commit("cells", {"remove": [hit[1]]}))
            elif hit[0] == "cut":
                self.panel.run(lambda: self.panel.commit("cut_remove", {"cid": hit[1]}))
            else:
                self.panel.run(lambda: self.panel.commit("area_remove", {"aid": hit[1]}))
            return
        if self.mode.current() != "cells":
            return Tool.click(self, x, z)
        c = self.size()
        key = "%d,%d" % (math.floor(x / c), math.floor(z / c))
        if key not in self.panel.authored()["site"]["cells"]:
            self.panel.run(lambda: self.panel.commit("cells", {"add": [key]}))

    def event(self, kind, x, z, ev):
        if kind == "press" and ev.button() == QtCore.Qt.LeftButton or kind == "double" and self.mode.current() == "cells":
            self.click(x, z, bool(ev.modifiers() & QtCore.Qt.ControlModifier))  # quick clicks arrive as a double click
        else:
            Tool.event(self, kind, x, z, ev)

    def finish(self, pts):
        if self.mode.current() == "cut":
            self.panel.commit("cut_add", {"pts": pts, "streets": self.streets.isChecked()})
        else:
            self.panel.commit("area_add", {"pts": pts})

    def _cell_size(self, v):
        try:
            cells = self.panel.authored()["site"]["cells"]
            if cells:  # checked here too: with Live Edits off a proposal would wait and fail on Accept
                raise ValueError("Remove the %d cells before changing the Cell Size" % len(cells))
            self.panel.commit("cell_size", {"size": v})
        except ValueError as e:  # cells exist: refused, the spin box goes back
            self.say(str(e))
            self.cell.blockSignals(True)
            self.cell.setValue(self.size())
            self.cell.blockSignals(False)
        self.panel.refresh(force=True)


FILL_PARMS = (("fill_density", "density", "Density (per ha)", 1, 200, 5, "Buildings per hectare. The sizes win: above what they "
               "allow, the whole mosaic is built."),
              ("fill_min", "smallest", "Smallest Footprint", 4, 100, 1, "Metres, shortest side"),
              ("fill_max", "largest", "Largest Footprint", 6, 300, 5, "Metres, longest side"),
              ("fill_gap", "gap", "Gap", 0, 30, .5, "Metres of open ground between buildings"),
              ("seed_fill", "seed", "Seed", 0, 9999, 1, "Re-rolls the fill; district colours stay"),
              ("fill_shapes", "mix", "Shape Mix", 0, 1, .05, "Share of buildings that take a drawn shape"))


class FillTool(Tool):
    """2 Fill: the fill settings (node parameters, set at once), Draw Shape (click points, Enter adds the footprint),
    the shape list with Delete."""
    closed = True

    def settings(self, form):
        n = self.panel.node
        for name, attr, label, lo, hi, step, tip in FILL_PARMS:
            w = self.spin(form, label, n.evalParm(name), lo, hi, step, tip, integer=name == "seed_fill")
            w.valueChanged.connect(lambda v, name=name: self._set(name, v))
            setattr(self, attr, w)
        self.draw = QtWidgets.QPushButton("Draw Shape")
        self.draw.setCheckable(True)
        self.draw.setToolTip("Click the corners of a building footprint (L, T, hexagon, ...); Enter adds it.")
        self.draw.toggled.connect(lambda on: (setattr(self, "pts", []), self.bump()))
        form.addRow(self.draw)
        self.shapes = QtWidgets.QListWidget()
        self.shapes.setMaximumHeight(90)
        self.list_shapes()
        delete = QtWidgets.QPushButton("Delete Shape")
        delete.clicked.connect(self._delete)
        form.addRow("Shapes", self.shapes)
        form.addRow(delete)

    def list_shapes(self):
        self.shapes.clear()
        for s in self.panel.authored()["site"]["shapes"]:
            self.shapes.addItem("%s  %d corners" % (s["id"], len(s["pts"])))

    def _set(self, name, v):
        with hou.undos.group("Blueprint: %s" % name.replace("_", " ")):
            self.panel.node.parm(name).set(v)
        self.panel.refresh(force=True)

    def _delete(self):
        for it in self.shapes.selectedItems():
            sid = it.text().split()[0]
            self.panel.run(lambda: self.panel.commit("shape_remove", {"sid": sid}))
        self.list_shapes()

    def event(self, kind, x, z, ev):
        if self.draw.isChecked():
            Tool.event(self, kind, x, z, ev)
        elif kind == "press" and ev.button() == QtCore.Qt.LeftButton:
            self.panel.select(self.panel.map.pick(x, z))

    def finish(self, pts):
        self.panel.commit("shape_add", {"pts": pts})
        self.draw.setChecked(False)
        self.list_shapes()


class DistrictTool(Tool):
    """3 Districts: pick a colour, select buildings (click, box drag, Alt-drag lasso; Shift adds), Apply: the colour
    goes on the ground under them (zone_cells), so a refill keeps it."""

    def settings(self, form):
        self.ids, self.drag = [], None
        self.zone = QtWidgets.QComboBox()
        cols = self.panel.colours()
        for z in ("none",) + tuple(self.panel.m.ZONES):
            pm = QtGui.QPixmap(14, 14)
            pm.fill(QtGui.QColor(cols.get(z, PLAIN)))
            self.zone.addItem(QtGui.QIcon(pm), z)
        self.zone.setCurrentText("commercial")
        form.addRow("District", self.zone)
        row = QtWidgets.QHBoxLayout()
        apply_, clear = QtWidgets.QPushButton("Apply"), QtWidgets.QPushButton("Clear Selection")
        apply_.clicked.connect(lambda: self.panel.run(self.apply))
        clear.clicked.connect(lambda: self.select_ids([]))
        row.addWidget(apply_)
        row.addWidget(clear)
        form.addRow(row)
        self.count = QtWidgets.QLabel("0 selected")
        form.addRow(self.count)

    def select_ids(self, ids, add=False):
        self.ids = sorted(set(self.ids) | set(ids)) if add else list(ids)
        self.count.setText("%d selected" % len(self.ids))
        self.bump()
        self.panel.refresh()

    def apply(self):
        ix = self.panel.m.lot_index(self.panel.root())
        if not self.ids or not ix:
            self.say("Select buildings first.")
            return
        z = self.zone.currentText()
        self.panel.commit("zone_cells", {"cells": self.panel.m.lot_cells(ix, self.ids), "zone": "" if z == "none" else z})

    def event(self, kind, x, z, ev):
        if kind == "press" and ev.button() == QtCore.Qt.LeftButton:
            self.drag = {"pts": [(x, z)], "lasso": bool(ev.modifiers() & QtCore.Qt.AltModifier),
                         "add": bool(ev.modifiers() & QtCore.Qt.ShiftModifier)}
        elif kind == "move" and self.drag:
            if self.drag["lasso"]:
                self.drag["pts"].append((x, z))
            else:
                self.drag["pts"][1:] = [(x, z)]
            self.bump()
            self.panel.refresh()
        elif kind == "release" and self.drag:
            d, self.drag = self.drag, None
            self.pick(d["pts"] + [(x, z)], d["lasso"], d["add"])

    def pick(self, pts, lasso=False, add=False):
        """The lots of a click (one point, or a drag under 2 px), a box (first and last point) or a lasso."""
        (x0, z0), (x1, z1) = pts[0], pts[-1]
        ix = self.panel.m.lot_index(self.panel.root())
        if not ix:
            return
        if math.hypot(x1 - x0, z1 - z0) < 2 * self.panel.map.tolerance() / 3:
            hit = self.panel.map.pick(x0, z0)
            self.panel.select(hit if hit and hit[0] == "lot" else None)
            return self.select_ids([hit[1]] if hit and hit[0] == "lot" else [], add)
        live = [k for k, g in enumerate(ix["gone"]) if not g]
        xs, zs = [float(ix["c"][k][0]) for k in live], [float(ix["c"][k][1]) for k in live]
        if lasso:
            inside = self.panel.m._inside(pts, xs, zs) if len(pts) > 2 else [False] * len(live)
        else:
            inside = [min(x0, x1) <= x <= max(x0, x1) and min(z0, z1) <= z <= max(z0, z1) for x, z in zip(xs, zs)]
        self.select_ids([ix["ids"][k] for k, i in zip(live, inside) if i], add)

    def decorate(self, L):
        rows = {q[0]: q[1] for q in L["lots"]}
        L["picked"] = [rows[i] for i in self.ids if i in rows]
        if self.drag and len(self.drag["pts"]) > 1:
            p = self.drag["pts"]
            ring = p if self.drag["lasso"] else [p[0], (p[-1][0], p[0][1]), p[-1], (p[0][0], p[-1][1])]
            L["proposals"].append(("ghost", "district", [list(q) for q in ring]))


class LineTool(Tool):
    """1.36: a Tool that draws a line three ways: Points (click, Enter finishes), Freehand (drag a stroke; it is simplified and
    smoothed) or Bezier (click an anchor, drag to pull its handle, Enter commits the curve), with Grid Snap to the boundary's
    cells. A subclass says when the modes apply (`lines`), where a plain click goes (`line_click`) and what a stroke commits
    (`stroke`)."""

    def line_ui(self, form):
        self.drag, self.anchors, self.pull = None, [], False
        self.mode = ButtonBar((("points", "Points"), ("freehand", "Freehand"), ("bezier", "Bezier")))
        self.mode.changed.connect(self.set_mode)
        form.addRow(self.mode)
        self.snap = QtWidgets.QCheckBox("Grid Snap")
        self.snap.setToolTip("Snap each point to the boundary's cell grid")
        self.snap.toggled.connect(lambda on: (self.bump(), self.panel.refresh()))
        form.addRow(self.snap)

    def lines(self):
        return True

    def line_click(self, x, z, ctrl=False, shift=False):
        Tool.click(self, x, z)

    def stroke(self, pts):
        self.finish(pts)

    def ghost_kind(self):
        return "road"

    def set_mode(self, mode):
        self.mode.set_current(mode)
        self.pts, self.drag, self.anchors, self.pull = [], None, [], False
        self.bump()
        self.panel.refresh()

    def free_place(self, x, z):
        return float(x), float(z)

    def place(self, x, z):
        if self.snap.isChecked():
            c = self.panel.authored()["site"]["cell"]
            return float(round(x / c) * c), float(round(z / c) * c)
        return self.free_place(x, z)

    def event(self, kind, x, z, ev):
        mode = self.mode.current() if self.lines() else "points"
        if kind == "press" and ev.button() == QtCore.Qt.LeftButton:
            ctrl, shift = bool(ev.modifiers() & QtCore.Qt.ControlModifier), bool(ev.modifiers() & QtCore.Qt.ShiftModifier)
            if ctrl or shift or mode == "points":
                self.line_click(x, z, ctrl, shift)
            elif mode == "freehand":
                self.drag = [self.place(x, z)]
            else:  # Bezier: an anchor; dragging pulls its out handle (the in handle mirrors it)
                px, pz = self.place(x, z)
                self.anchors.append([px, pz, 0.0, 0.0])
                self.pull = True
                self.bump()
                self.panel.refresh()
        elif kind == "move" and self.drag is not None:
            self.drag.append(self.place(x, z))
            self.bump()
            self.panel.refresh()
        elif kind == "move" and self.pull:
            a = self.anchors[-1]
            a[2], a[3] = float(x) - a[0], float(z) - a[1]
            self.bump()
            self.panel.refresh()
        elif kind == "release" and self.drag is not None:
            d, self.drag = self.drag + [self.place(x, z)], None
            if len(d) > 3 and max(math.hypot(p[0] - d[0][0], p[1] - d[0][1]) for p in d) >= 5 * self.panel.map.tolerance() / 3:
                self.pts = []
                self.bump()
                self.panel.run(lambda: self.stroke(self.panel.m.freehand_simplify(d)))
            else:  # a click (no drag): a point, as in Points
                self.line_click(*d[0])
        elif kind == "release" and self.pull:
            self.pull = False
        elif kind == "double" and mode == "bezier":
            self.key(QtCore.Qt.Key_Return)
        else:
            Tool.event(self, kind, x, z, ev)

    def key(self, key):
        if not self.lines() or self.mode.current() != "bezier":
            return Tool.key(self, key)
        if key in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter):
            a, self.anchors, self.pull = self.anchors, [], False
            self.bump()
            if len(a) >= 2:
                self.panel.run(lambda: self.stroke(self.panel.m.bezier_flatten([(x, z, -hx, -hz, hx, hz) for x, z, hx, hz in a])))
            elif a:
                self.say("A Bezier line needs two anchors; this one was dropped.")
                self.panel.refresh()
            return True
        if key == QtCore.Qt.Key_Backspace and self.anchors:
            self.anchors.pop()
        elif key == QtCore.Qt.Key_Escape:
            self.anchors, self.pull = [], False
        else:
            return False
        self.bump()
        self.panel.refresh()
        return True

    def decorate(self, L):
        kind = self.ghost_kind()
        if self.anchors:
            if len(self.anchors) > 1:
                L["proposals"].append(("ghost", kind, [list(p) for p in self.panel.m.bezier_flatten(
                    [(x, z, -hx, -hz, hx, hz) for x, z, hx, hz in self.anchors])]))
            for x, z, hx, hz in self.anchors:  # the handles, as thin lines through each anchor
                if hx or hz:
                    L["proposals"].append(("ghost", "road", [[x - hx, z - hz], [x + hx, z + hz]]))
        elif self.drag and len(self.drag) > 1:
            L["proposals"].append(("ghost", kind, [list(p) for p in self.drag]))
        else:
            Tool.decorate(self, L)


class RoadTool(LineTool):
    """4 Roads (1.22): Highway, Road, Bridge or Interchange. Highway and Road: click points, Enter finishes; points snap to road
    ends, junctions and streets within 10 px, or to the cell grid with Grid Snap. Ctrl-click a drawn road removes it.
    Shift-click any road (drawn or of the plan) selects it; Apply Width widens or narrows it (1.25, one road_edit: a
    proposal with Live Edits off). The road type and Grid Snap are window state only: nothing cooks. 1.34 Mode: Points
    (as before), Freehand (drag a stroke; it is simplified and smoothed) and Bezier (click an anchor, drag to pull its
    handle, Enter commits the curve); all three commit a plain road. 1.36 Bridge: the same three ways; the deck climbs at 6 %
    from both ends to Height. Interchange: Cloverleaf or Stack, a click centres it (drag to turn the upper highway),
    Height is the upper highway's."""

    def settings(self, form):
        self.rid = None
        self.yaw = None
        self.line_ui(form)
        self.type = ButtonBar((("highway", "Highway"), ("road", "Road"), ("bridge", "Bridge"), ("interchange", "Interchange"),
                                 ("rail", "Railway")))
        self.type.set_current("road")
        self.type.changed.connect(self.set_type)
        form.addRow(self.type)
        self.ikind = ButtonBar((("cloverleaf", "Cloverleaf"), ("stack", "Stack")))
        form.addRow("Interchange", self.ikind)
        self.height = self.spin(form, "Height", self.panel.m.BRIDGE_H, 4, 12, 1, "Metres the bridge deck, or the interchange's upper highway, stands above the ground (4 to 12 m)")
        self.picked = QtWidgets.QLabel("No road selected (Shift-click one)")
        form.addRow(self.picked)
        self.width = QtWidgets.QDoubleSpinBox()
        self.width.setRange(2, 200)
        self.width.setSuffix(" m")
        self.width.setKeyboardTracking(False)
        self.width.setToolTip("The full width of the selected road, curb to curb")
        apply_ = QtWidgets.QPushButton("Apply Width")
        apply_.clicked.connect(self.apply_width)
        form.addRow("Width", self.width)
        form.addRow(apply_)
        self.set_type("road")

    def set_type(self, kind):
        self.type.set_current(kind)
        form = self.panel.task.form
        for w, show in ((self.ikind, kind == "interchange"), (self.height, kind in ("bridge", "interchange"))):
            w.setVisible(show)
            form.labelForField(w).setVisible(show)
        self.mode.setVisible(kind != "interchange")
        self.pts, self.drag, self.anchors, self.pull, self.yaw = [], None, [], False, None
        self.bump()
        if getattr(self.panel, "tool", None) is self:
            self.panel.refresh()

    def lines(self):
        return self.type.current() != "interchange"

    def apply_width(self):
        if self.rid is None:
            return self.say("Shift-click a road first.")
        rid, w = self.rid, float(self.width.value())
        self.panel.run(lambda: self.panel.commit("road_edit", {"rid": rid, "w": w}))

    def free_place(self, x, z):
        m, ix = self.panel.m, self.panel.m.lot_index(self.panel.root())
        if ix and ix["roads"] and self.type.current() in ("highway", "road"):
            x, z, _ = m.snap_plan_point(m.road_snap_arrays(ix["roads"]), x, z, 10 * self.panel.map.tolerance() / 3)
        return float(x), float(z)

    def click(self, x, z, ctrl=False, shift=False):
        if shift:
            hit = self.panel.map.pick(x, z)
            road = next((r for r in (self.panel.map.L or {}).get("roads", ()) if hit and hit == ("road", r[0])), None)
            self.rid = road[0] if road else None
            self.panel.select(hit if road else None)
            if road is None:
                self.picked.setText("No road selected (Shift-click one)")
                return self.say("Shift-click a road to select it.")
            self.picked.setText("Road %s: %.1f m" % (road[0], road[2]))
            self.width.setValue(road[2])
            return
        if not ctrl:
            return Tool.click(self, x, z)
        hit = self.panel.map.pick(x, z)
        road = next((r for r in (self.panel.map.L or {}).get("roads", ()) if hit and hit == ("road", r[0])), None)
        if road is None or not road[5]:
            self.say("Ctrl-click a drawn road to remove it.")
            return
        self.panel.run(lambda: self.panel.commit("remove_road", {"rid": road[0]}))

    line_click = click

    def event(self, kind, x, z, ev):
        if self.type.current() == "interchange" and not (ev.modifiers() & (QtCore.Qt.ControlModifier | QtCore.Qt.ShiftModifier)):
            if kind == "press" and ev.button() == QtCore.Qt.LeftButton:
                self.drag = [self.place(x, z)]
                self.yaw = 0.0
            elif kind == "move" and self.drag is not None:
                p0 = self.drag[0]
                if math.hypot(x - p0[0], z - p0[1]) > 5 * self.panel.map.tolerance() / 3:
                    self.yaw = math.atan2(z - p0[1], x - p0[0])
                self.bump()
                self.panel.refresh()
            elif kind == "release" and self.drag is not None:
                (px, pz), yaw, self.drag, self.yaw = self.drag[0], self.yaw or 0.0, None, None
                self.bump()
                data = {"x": px, "z": pz, "yaw": round(yaw, 4), "kind": self.ikind.current(), "h": self.height.value()}
                self.panel.run(lambda: self.panel.commit("interchange_add", data))
            return
        LineTool.event(self, kind, x, z, ev)

    def decorate(self, L):
        if self.drag and self.type.current() == "interchange":
            m, (px, pz), yaw = self.panel.m, self.drag[0], self.yaw or 0.0
            cs, sn = math.cos(yaw), math.sin(yaw)
            for r in m.interchange_roads(self.ikind.current(), self.height.value()):
                L["proposals"].append(("ghost", "road", [[px + q[0] * cs - q[1] * sn, pz + q[0] * sn + q[1] * cs] for q in r["pts"]]))
        else:
            LineTool.decorate(self, L)

    def stroke(self, pts):
        self.finish(pts)

    def finish(self, pts):
        kind, m = self.type.current(), self.panel.m
        if kind == "bridge":
            self.panel.commit("bridge_add", {"pts": pts, "h": self.height.value()})
        else:
            self.panel.commit("road", dict(pts=pts, **m.BLUEPRINT_ROADS[kind]))


class OpenTool(LineTool):
    """5 Lakes & Parks (1.22): Lake or Park; drag freehand (a lasso) or click points, Enter finishes. A lake's shore is
    always smoothed; a park keeps its clicked corners and is smoothed when drawn freehand. Park: Edge Street (a road
    runs around it) or Sidewalk; Lake: Band, the grass ring between the water and the buildings. Ctrl-click a lake or
    park removes it. 1.32 River: a line, Width across, Band; the water runs on past both ends. Sea: a coast line, the water
    on its Right or Left (looking along the way you drew it), reaching far past the city. 1.36 Shore: a coast with a sand
    Beach on the land side, drawn by Points, Freehand or Bezier, with Grid Snap; the sea lies on its Right or Left, or
    with Island all round the closed ring. Type, Edge, Band, Width, Beach and Water Side are window state only: nothing cooks."""
    closed = True

    def settings(self, form):
        self.line_ui(form)
        self.type = ButtonBar((("lake", "Lake"), ("park", "Park"), ("river", "River"), ("sea", "Sea"), ("shore", "Shore")))
        self.type.changed.connect(self.set_type)
        form.addRow(self.type)
        self.width = self.spin(form, "Width", self.panel.m.RIVER_WIDTH, 5, 500, 5, "Metres across the river")
        self.side = ButtonBar((("right", "Right"), ("left", "Left")))
        self.side.setToolTip("The side of the coast line the sea lies on, looking along the way you draw it")
        form.addRow("Water Side", self.side)
        self.island = QtWidgets.QCheckBox("Island")
        self.island.setToolTip("Close the line into a ring: the sea lies all round it, outside")
        self.island.toggled.connect(lambda on: self.set_type("shore"))
        form.addRow(self.island)
        self.edge = ButtonBar((("street", "Street"), ("sidewalk", "Sidewalk")))
        self.edge.setToolTip("Street: a road runs around the park, the buildings face it across the road. Sidewalk: the "
                             "buildings stand behind the wall, a sidewalk between.")
        form.addRow("Edge", self.edge)
        self.band = self.spin(form, "Band", self.panel.m.LAKE_BAND, 0, 200, 5, "Metres of grass and trees between the "
                              "water and the buildings")
        self.beach = self.spin(form, "Beach", self.panel.m.BEACH_WIDTH, 0, 200, 5, "Metres of sand on the land side of the coast")
        self.set_type("park")

    def lines(self):
        return self.type.current() in ("river", "sea", "shore")

    def set_type(self, kind):
        self.type.set_current(kind)
        form = self.panel.task.form
        for w, show in ((self.edge, kind == "park"), (self.band, kind in ("lake", "river")), (self.width, kind == "river"),
                        (self.side, kind == "sea" or kind == "shore" and not self.island.isChecked()), (self.beach, kind == "shore"),
                        (self.island, kind == "shore"), (self.mode, kind in ("river", "sea", "shore")), (self.snap, True)):
            w.setVisible(show)
            if form.labelForField(w):
                form.labelForField(w).setVisible(show)
        self.closed = kind in ("lake", "park") or kind == "shore" and self.island.isChecked()
        self.pts, self.drag, self.anchors, self.pull = [], None, [], False
        self.bump()

    def ghost_kind(self):
        return "district" if self.closed else "road"

    def line_click(self, x, z, ctrl=False, shift=False):
        if ctrl:
            return self.remove(x, z)
        Tool.click(self, x, z)

    def event(self, kind, x, z, ev):
        if self.lines():
            return LineTool.event(self, kind, x, z, ev)
        if kind == "press" and ev.button() == QtCore.Qt.LeftButton:  # a lake or a park: a drag is a lasso, a click a point
            if ev.modifiers() & QtCore.Qt.ControlModifier:
                return self.remove(x, z)
            self.drag = [self.place(x, z)]
        elif kind == "move" and self.drag is not None:
            self.drag.append(self.place(x, z))
            self.bump()
            self.panel.refresh()
        elif kind == "release" and self.drag is not None:
            d, self.drag = self.drag + [self.place(x, z)], None
            if len(d) > 3 and max(math.hypot(p[0] - d[0][0], p[1] - d[0][1]) for p in d) >= 5 * self.panel.map.tolerance() / 3:
                self.pts = []
                self.bump()
                self.panel.run(lambda: self.finish(d[:-1] if d[-1] == d[-2] else d, freehand=True))
            else:
                Tool.click(self, *d[0])
        else:
            Tool.event(self, kind, x, z, ev)

    def remove(self, x, z):
        hit = self.panel.map.pick_open(x, z)
        if hit is None:
            self.say("Ctrl-click a lake or park to remove it.")
            return
        self.panel.run(lambda: self.panel.commit("open_remove", {"oid": hit[1]}))

    def stroke(self, pts):
        self.finish(pts, freehand=True)

    def finish(self, pts, freehand=False):
        kind = self.type.current()
        if kind == "lake":
            self.panel.commit("lake_add", {"pts": pts, "band": self.band.value()})
        elif kind == "river":
            self.panel.commit("river_add", {"pts": pts, "width": self.width.value(), "band": self.band.value()})
        elif kind == "sea":
            self.panel.commit("sea_add", {"pts": pts, "water": self.side.current()})
        elif kind == "shore":
            self.panel.commit("shore_add", {"pts": pts, "water": self.side.current(), "beach": self.beach.value(),
                                            "closed": self.island.isChecked()})
        else:
            self.panel.commit("park_add", {"pts": pts, "edge": self.edge.current(), "smooth": freehand})

VIEWS = {"street": (1.7, 10.0), "rooftop": (60.0, 20.0), "aerial": (300.0, 0.0)}  # camera / look height, metres


class CameraTool(Tool):
    """7 Cameras (1.22): drag from where a camera stands to what it looks at; Street, Rooftop or Aerial fill Height and
    Look Height (metres above the flat Blueprint ground), Focal in mm. The list names the cameras (shot_01, ...): Look
    Through puts the Scene Viewer on one, Delete or a Ctrl-click on the map removes it. View, heights and focal are
    window state only: nothing cooks until a camera is added."""

    def settings(self, form):
        self.drag = None
        self.view = ButtonBar((("street", "Street"), ("rooftop", "Rooftop"), ("aerial", "Aerial")))
        self.view.changed.connect(self.set_view)
        form.addRow(self.view)
        self.height = self.spin(form, "Height", 1.7, 0, 5000, 1, "Metres above the ground where the camera stands")
        self.look = self.spin(form, "Look Height", 10, 0, 5000, 1, "Metres above the ground of what it looks at")
        self.focal = self.spin(form, "Focal", 35, 8, 600, 5, "Lens focal length in mm (36 mm film)")
        self.cams = QtWidgets.QListWidget()
        self.cams.setMaximumHeight(110)
        form.addRow("Cameras", self.cams)
        row = QtWidgets.QHBoxLayout()
        look, delete = QtWidgets.QPushButton("Look Through"), QtWidgets.QPushButton("Delete")
        look.clicked.connect(self.look_through)
        delete.clicked.connect(self._delete)
        row.addWidget(look)
        row.addWidget(delete)
        form.addRow(row)
        self.set_view("street")

    def set_view(self, view):
        self.view.set_current(view)
        self.height.setValue(VIEWS[view][0])
        self.look.setValue(VIEWS[view][1])

    def _picked(self):
        it = self.cams.selectedItems()
        return it[0].text().split()[0] if it else None

    def event(self, kind, x, z, ev):
        if kind == "press" and ev.button() == QtCore.Qt.LeftButton:
            if ev.modifiers() & QtCore.Qt.ControlModifier:
                return self.remove(self.panel.map.pick_camera(x, z))
            self.drag = [(float(x), float(z)), (float(x), float(z))]
        elif kind == "move" and self.drag:
            self.drag[1] = (float(x), float(z))
            self.bump()
            self.panel.refresh()
        elif kind == "release" and self.drag:
            (x0, z0), self.drag = self.drag[0], None
            self.bump()
            self.panel.run(lambda: self.add(x0, z0, float(x), float(z)))

    def add(self, x0, z0, x1, z1):
        a, st = self.panel.authored(), self.panel.state()
        a["site"]["cameras"] += [p["data"]["item"] for p in st["proposals"]  # pending cameras keep their names too
                                 if p["kind"] == "site_add" and p["data"].get("key") == "cameras"]
        item = self.panel.m.camera_item(a, x0, z0, x1, z1, self.height.value(), self.look.value(), self.focal.value())
        self.panel.commit("site_add", {"key": "cameras", "item": item})

    def remove(self, name):
        if name is None:
            return self.say("Ctrl-click a camera to remove it.")
        self.panel.run(lambda: self.panel.commit("camera_remove", {"name": name}))

    def _delete(self):
        name = self._picked()
        if name is None:
            return self.say("Pick a camera in the list first.")
        self.remove(name)

    def look_through(self):
        name = self._picked()
        if name is None:
            return self.say("Pick a camera in the list first.")
        root = self.panel.root()
        path = root[:root.rfind("/")] + "/Cameras/" + self.panel.m.shot_prim_name(name)
        try:  # shortcut: setCamera with a USD prim path in a LOP viewer is not checked headless (GUI only)
            hou.ui.paneTabOfType(hou.paneTabType.SceneViewer).curViewport().setCamera(path)
            self.say("Looking through %s." % path)
        except (AttributeError, TypeError, hou.Error):  # no Scene Viewer (hython) or a viewer that refuses a path
            self.say("Look through %s from the Scene Viewer's camera menu." % path)

    def decorate(self, L):
        if self.drag:
            L["proposals"].append(("ghost", "road", [list(p) for p in self.drag]))
        texts = ["%s  %g m, %g mm" % (c[0], round(c[1][1], 1), round(c[3], 1)) for c in L.get("cameras", ())]
        if texts != [self.cams.item(i).text() for i in range(self.cams.count())]:  # rebuilt on change, keeping the pick
            picked = self._picked()
            self.cams.clear()
            for t in texts:
                self.cams.addItem(t)
                self.cams.item(self.cams.count() - 1).setSelected(t.split()[0] == picked)


TOOLS = {"boundary": BoundaryTool, "fill": FillTool, "districts": DistrictTool, "roads": RoadTool, "open": OpenTool,
         "cameras": CameraTool}


class DressTool(Tool):
    """7 Dress (1.23): one dressing layer at a time: On (its lay_ parm), Spacing or Density, the Curb Offset of the
    street layers, and a brush (Erase / Paint, Radius, Falloff) that paints the layer's weights on the 10 m cells: a
    drag is one Blueprint edit (proposal kind dress). Clear Layer drops its weights. The brush settings are window
    state only: nothing cooks until a stroke ends."""
    LAYERS = (("lights", "Street Lights", "lay_lights", "light_spacing", "Spacing"),
              ("trees", "Street Trees", "lay_trees", "dens_trees", "Density"),
              ("furniture", "Furniture", "lay_furniture", "dens_furniture", "Density"),
              ("vehicles", "Vehicles", "lay_vehicles", "dens_vehicles", "Density"),
              ("people", "Pedestrians", "lay_people", "dens_people", "Density"),
              ("promenade", "Promenade", "lay_promenade", "promenade_spacing", "Spacing"))

    def settings(self, form):
        self.stroke, self._loading = None, True
        self.layer = QtWidgets.QComboBox()
        for key, label, _, _, _ in self.LAYERS:
            self.layer.addItem(label, key)
        self.layer.currentIndexChanged.connect(lambda _: (self.load(), self.bump(), self.panel.refresh()))
        form.addRow("Layer", self.layer)
        self.on = QtWidgets.QCheckBox("On")
        self.on.toggled.connect(lambda v: self.set_parm(self.spec()[2], int(v)))
        form.addRow(self.on)
        self.amount = self.spin(form, "Spacing", 25, 0, 200, .5, "Spacing in metres, or a density multiplier")
        self.amount.valueChanged.connect(lambda v: self.set_parm(self.spec()[3], v))
        self.curb = self.spin(form, "Curb Offset", 0, 0, 5, .25, "Metres the lights, trees, hydrants and bins step back "
                              "from the curb")
        self.curb.valueChanged.connect(lambda v: self.set_parm("dress_curb", v))
        self.mode = ButtonBar((("erase", "Erase"), ("paint", "Paint")))
        form.addRow(self.mode)
        self.radius = self.spin(form, "Radius", 30, 2, 500, 5, "Brush radius in metres")
        self.falloff = self.spin(form, "Falloff", .5, 0, 1, .1, "Share of the radius that fades out")
        self.clear_btn = QtWidgets.QPushButton("Clear Layer")
        self.clear_btn.setToolTip("Drop this layer's painted weights")
        self.clear_btn.clicked.connect(self.clear)
        form.addRow(self.clear_btn)
        self.load()

    def spec(self):
        return self.LAYERS[max(self.layer.currentIndex(), 0)]

    def set_parm(self, name, value):
        if not self._loading:
            self.panel.node.parm(name).set(value)

    def load(self):
        node, (_, _, on, amount, label) = self.panel.node, self.spec()
        self._loading = True
        pt = node.parm(amount).parmTemplate()  # the parm's own range: no spacing of 0 m
        self.amount.setRange(pt.minValue(), pt.maxValue())
        self.on.setChecked(bool(node.evalParm(on)))
        self.amount.setValue(node.evalParm(amount))
        self.panel.task.form.labelForField(self.amount).setText(label)
        self.curb.setValue(node.evalParm("dress_curb"))
        self.curb.setEnabled(self.spec()[0] in ("lights", "trees", "furniture"))
        self._loading = False

    def weights(self):
        return self.panel.authored().get("dress", {}).get(self.spec()[0], {})

    def clear(self):
        if not self.weights():
            return self.say("This layer has no painted weights.")
        self.panel.run(lambda: self.panel.commit("dress", {"layer": self.spec()[0], "cells": {k: 1.0 for k in self.weights()}}))

    def event(self, kind, x, z, ev):
        if kind == "press" and ev.button() == QtCore.Qt.LeftButton:
            self.stroke = [(float(x), float(z))]
        elif kind == "move" and self.stroke is not None:
            self.stroke.append((float(x), float(z)))
            self.bump()
            self.panel.refresh()
        elif kind == "release" and self.stroke is not None:
            pts, self.stroke = self.stroke + [(float(x), float(z))], None
            cells = self.panel.m.dress_brush(self.panel.authored(), self.spec()[0], pts, self.radius.value(),
                                             self.falloff.value(), self.mode.current())
            self.bump()
            self.panel.run(lambda: self.panel.commit("dress", {"layer": self.spec()[0], "cells": cells}))
        else:
            Tool.event(self, kind, x, z, ev)

    def decorate(self, L):
        c = self.panel.authored()["cell"]
        L["dress"] = [([(i * c, j * c), ((i + 1) * c, j * c), ((i + 1) * c, (j + 1) * c), (i * c, (j + 1) * c)], w)
                      for k, w in sorted(self.weights().items()) for i, j in [map(int, k.split(","))]]
        if self.stroke and len(self.stroke) > 1:
            L["proposals"].append(("ghost", "road", [list(q) for q in self.stroke]))


TOOLS["dress"] = DressTool


class LookdevTool(DistrictTool):
    """12 Lookdev (1.24): the Light (the look parm: Day, Dusk, Night, ...); for a district colour or the selected
    buildings, Occupancy (the share of lit windows) and Wear (x Weathering), each with its own tick, Apply / Clear as one
    Blueprint edit (proposal kind lookdev). Locate reads the Scene Viewer's selection (a viewport or Karma render pick)
    and finds it on the map: a building is selected here, a street dressing item opens 11 Dress on its layer."""

    def settings(self, form):
        m, node = self.panel.m, self.panel.node
        self.ids, self.drag, self._loading = [], None, True
        self.light = QtWidgets.QComboBox()
        pt = node.parm("look").parmTemplate()
        for item, label in zip(pt.menuItems(), pt.menuLabels()):
            self.light.addItem(label, item)
        self.light.setCurrentIndex(max(self.light.findData(node.evalParm("look")), 0))
        self.light.currentIndexChanged.connect(lambda _: None if self._loading else node.parm("look").set(self.light.currentData()))
        form.addRow("Light", self.light)
        self.scope = ButtonBar((("zone", "District"), ("lot", "Selected")))
        self.scope.changed.connect(lambda _: self.show_entry())
        form.addRow(self.scope)
        self.zone = QtWidgets.QComboBox()
        self.zone.addItems(list(m.ZONES))
        self.zone.setCurrentText("commercial")
        self.zone.currentTextChanged.connect(lambda _: self.show_entry())
        form.addRow("District", self.zone)
        self.occ_on, self.wear_on = QtWidgets.QCheckBox("Occupancy"), QtWidgets.QCheckBox("Wear")
        self.occ, self.wear = QtWidgets.QDoubleSpinBox(), QtWidgets.QDoubleSpinBox()
        for box, (lo, hi), v, tip in ((self.occ, m.LOOKDEV_KEYS["occupancy"], .5, "Share of windows lit at dusk and night"),
                                      (self.wear, m.LOOKDEV_KEYS["wear"], 1.0, "Multiplier on the Weathering grime; 0: none")):
            box.setRange(lo, hi)
            box.setSingleStep(.05 if hi <= 1 else .1)
            box.setValue(v)
            box.setToolTip(tip)
            box.setKeyboardTracking(False)
        form.addRow(self.occ_on, self.occ)
        form.addRow(self.wear_on, self.wear)
        row = QtWidgets.QHBoxLayout()
        for label, attr, fn in (("Apply", "apply_btn", self.apply), ("Clear", "clear_btn", self.clear),
                                ("Locate", "locate_btn", self.locate)):
            b = QtWidgets.QPushButton(label)
            b.clicked.connect(fn)
            row.addWidget(b)
            setattr(self, attr, b)
        self.locate_btn.setToolTip("Find the viewport's selected prim (a viewport or Karma render pick) on the map")
        form.addRow(row)
        self.count = QtWidgets.QLabel("0 selected")
        self.count.setWordWrap(True)
        form.addRow(self.count)
        self._loading = False
        self.show_entry()

    def keys(self):
        return (["zone:" + self.zone.currentText()] if self.scope.current() == "zone"
                else ["lot:%s" % i for i in self.ids])

    def edit(self, values):
        if not self.keys():
            return self.say("Select buildings first, or pick District.")
        self.panel.run(lambda: self.panel.commit("lookdev", dict(values, keys=self.keys())))
        self.show_entry()

    def apply(self):
        v = {k: w.value() for k, on, w in (("occupancy", self.occ_on, self.occ), ("wear", self.wear_on, self.wear))
             if on.isChecked()}
        if not v:
            return self.say("Tick Occupancy or Wear first.")
        self.edit(v)

    def clear(self):
        self.edit({})

    def show_entry(self):
        keys = self.keys()
        e = self.panel.authored().get("lookdev", {}).get(keys[0], {}) if len(keys) == 1 else {}
        base = "%d selected" % len(self.ids) if self.scope.current() == "lot" else self.zone.currentText()
        self.count.setText(base + (": " + ", ".join("%s %g" % kv for kv in sorted(e.items())) if e else ""))

    def select_ids(self, ids, add=False):
        DistrictTool.select_ids(self, ids, add)
        if self.ids:
            self.scope.set_current("lot")
        self.show_entry()

    def locate(self):
        try:
            sv = hou.ui.paneTabOfType(hou.paneTabType.SceneViewer)
            sel = sv.currentSceneGraphSelection() if sv is not None else ()
        except AttributeError:  # no hou.ui (hython)
            sel = ()
        if not sel:
            return self.say("Select a building or a dressing item in the viewport first.")
        self.locate_path(sel[0])

    def locate_path(self, path):
        """Find the prim `path` (an instance as .../Name[12]) on the map. Returns what locate() found."""
        m, node = self.panel.m, self.panel.node
        r = m.locate(node.stage(), self.panel.root(), path, cell=self.panel.authored()["cell"])
        if r is None:
            self.say("%s is not part of this city." % path)
        elif r["kind"] == "building":
            self.panel.select(("lot", r["id"]))
            self.select_ids([r["id"]])
        elif r["kind"] == "dress" and r["layer"] in m.DRESS_LAYERS:
            self.panel.set_step("dress")
            t = self.panel.tool
            t.layer.setCurrentIndex(max(t.layer.findData(r["layer"]), 0))
            t.say("Located: a %s item in cell %s." % (r["layer"], r["cell"]))
        else:
            self.say("Located: %s (%s)." % (r["kind"], r.get("layer", "no Blueprint layer")))
        return r


TOOLS["lookdev"] = LookdevTool


class PublishTool(Tool):
    """9 Publish (1.25): a versioned publish (blueprint_publish) of the city, a district or a Site camera's shot, with
    what it will hold and the last version; the change impact of the pending proposals (blueprint_impact: listed per
    district, cross-hatched on the map); the pinned buildings a road runs over, each resolved by Move, Shrink or
    Release (pin_resolution, a Blueprint edit). Progress (1.23; in Populate until 1.27) sets a district colour's
    progress (planned ... final) in the Blueprint state."""

    def settings(self, form):
        m, node = self.panel.m, self.panel.node
        self.result = None
        self.name = QtWidgets.QLineEdit(node.name())
        self.name.setToolTip("The publish name: a folder under the Publish Folder, one v### folder per publish")
        self.name.editingFinished.connect(self.show_review)
        form.addRow("Name", self.name)
        self.scope = ButtonBar((("city", "City"), ("district", "District"), ("shot", "Shot")))
        self.scope.changed.connect(lambda _: self.show_review())
        form.addRow(self.scope)
        self.zone, self.camera = QtWidgets.QComboBox(), QtWidgets.QComboBox()
        self.zone.addItems(list(m.ZONES))
        self.camera.addItems([c["name"] for c in self.panel.authored()["site"]["cameras"]])
        form.addRow("District", self.zone)
        form.addRow("Camera", self.camera)
        self.review = QtWidgets.QLabel("")
        self.review.setWordWrap(True)
        form.addRow(self.review)
        self.publish_btn = QtWidgets.QPushButton("Publish")
        self.publish_btn.clicked.connect(self.publish)
        form.addRow(self.publish_btn)
        self.impact, self.conflicts = QtWidgets.QListWidget(), QtWidgets.QListWidget()
        for w in (self.impact, self.conflicts):
            w.setMaximumHeight(110)
        form.addRow("Changes", self.impact)
        form.addRow("Conflicts", self.conflicts)
        row = QtWidgets.QHBoxLayout()
        for label, how in (("Move", "move"), ("Shrink", "shrink"), ("Release", "release")):
            b = QtWidgets.QPushButton(label)
            b.clicked.connect(lambda _=False, h=how: self.resolve(h))
            row.addWidget(b)
            setattr(self, how + "_btn", b)
        form.addRow(row)
        row, self._loading = QtWidgets.QHBoxLayout(), True
        self.pzone, self.pstate = QtWidgets.QComboBox(), QtWidgets.QComboBox()
        self.pzone.addItems(list(m.ZONES))
        self.pstate.addItems(("",) + tuple(m.PROGRESS))
        self.pstate.setToolTip("The district's progress; it travels with the publish")
        self.pzone.currentTextChanged.connect(lambda _: self.load_progress())
        self.pstate.currentTextChanged.connect(self.set_progress)
        row.addWidget(self.pzone)
        row.addWidget(self.pstate)
        form.addRow("Progress", row)
        self.load_progress()
        self.show_review()

    def load_progress(self):
        self._loading = True
        b = self.panel.m.blueprint_load(self.panel.node.evalParm("blueprint"))
        self.pstate.setCurrentText(b["progress"].get(self.pzone.currentText(), ""))
        self._loading = False

    def set_progress(self, value):
        if not self._loading:
            self.panel.run(lambda: self.panel.m.blueprint_set_progress(self.panel.node, self.pzone.currentText(), value))

    def show_review(self):
        m, node = self.panel.m, self.panel.node
        try:
            b = m.blueprint_load(node.evalParm("blueprint"))
        except ValueError as e:
            return self.review.setText("The Blueprint state is broken: %s" % e)
        name = self.name.text().strip()
        old = m.publish_versions(node.evalParm("bp_publish_dir"), name) if name else []
        text = "Next: %s v%03d of revision %d (%s); last: %s" % (
            name or "(no name)", int(old[-1][1:]) + 1 if old else 1, b["rev"], self.scope.current(), old[-1] if old else "none")
        if b["proposals"]:
            text += ". %d pending proposals: accept or reject them first" % len(b["proposals"])
        if b["review"]:
            text += ". To review: " + ", ".join(b["review"])
        self.review.setText(text)

    def publish(self):
        def go():
            try:
                man = self.panel.m.blueprint_publish(self.panel.node, self.name.text().strip(), self.scope.current(),
                                                     self.zone.currentText(), self.camera.currentText())
            except (OSError, RuntimeError) as e:  # a disk or USD error (Tf.ErrorException is a RuntimeError)
                raise ValueError("Publish failed: %s" % e)
            self.result = man
            self.say("Published %s %s (%d tiles, %d changed): %s" % (
                man["name"], man["version"], len(man["tiles"]), len(man["changed"]),
                "verified in a clean stage" if man["ok"] else "problems: " + "; ".join(man["problems"][:3])))
        self.panel.run(go)
        self.show_review()

    def selected_conflict(self):
        it = self.conflicts.selectedItems()
        if it:
            return it[0].text()
        return self.conflicts.item(0).text() if self.conflicts.count() == 1 else None

    def resolve(self, how):
        lid = self.selected_conflict()
        if lid is None:
            return self.say("Pick a conflict first.")
        m = self.panel.m

        def go():
            a = self.panel.authored()
            m.blueprint_apply(a, m.blueprint_load(self.panel.node.evalParm("blueprint"))["proposals"])  # a pending pin too
            kind, data = m.pin_resolution(m.lot_index(self.panel.root()), a, lid, how)
            self.panel.commit(kind, data)
        self.panel.run(go)

    def decorate(self, L):
        m, root = self.panel.m, self.panel.root()
        imp, ix = m.blueprint_impact(root), m.lot_index(root) or {}
        rings = {q[0]: q[1] for q in L["lots"]}
        L["impact"] = []
        texts = []
        if imp:
            old = m.accepted_index(root)
            L["impact"] = [(i, rings[i]) for i in imp["added"] + imp["moved"] if i in rings]
            for i in imp["removed"]:
                r = old["row"][i]
                L["impact"].append((i, m._corners(tuple(old["c"][r]), tuple(old["t"][r]), *map(float, old["wd"][r]))))
            texts = ["%d changed: %d added, %d removed, %d moved; %d unchanged" % (
                len(imp["added"]) + len(imp["removed"]) + len(imp["moved"]), len(imp["added"]), len(imp["removed"]),
                len(imp["moved"]), imp["unchanged"])]
            texts += ["%s: %d" % (z or "no district", n) for z, n in sorted(imp["by_zone"].items())]
        if texts != [self.impact.item(k).text() for k in range(self.impact.count())]:
            self.impact.clear()
            self.impact.addItems(texts)
        conf = list(ix.get("conflicts", ()))
        if conf != [self.conflicts.item(k).text() for k in range(self.conflicts.count())]:
            self.conflicts.clear()
            self.conflicts.addItems(conf)
        self.show_review()  # the revision, pending proposals and review list change on Accept / Reject too


TOOLS["publish"] = PublishTool


class DemolishTool(Tool):
    """10 Demolish (1.36): a click takes out what is under the cursor: a camera, a street asset (light, tree, car, person,
    furniture), a building, a drawn road or a lake, park, river, sea or shore. Shift-click brings back the asset or the
    demolished building there. Each click is one Blueprint edit."""

    def settings(self, form):
        form.addRow(QtWidgets.QLabel("Click: demolish.  Shift-click: bring back."))

    def reach(self):  # an asset is a point: 3 px on the map, kept between 1.5 and 4 m
        return max(1.5, min(4.0, self.panel.map.tolerance()))

    def event(self, kind, x, z, ev):
        if kind == "press" and ev.button() == QtCore.Qt.LeftButton:
            self.hit(float(x), float(z), bool(ev.modifiers() & QtCore.Qt.ShiftModifier))

    def hit(self, x, z, restore):
        p, m, mp = self.panel, self.panel.m, self.panel.map
        asset = m.asset_near(x, z, self.reach())
        if restore:
            gone = [(l, ax, az) for l, pts in p.authored().get("removed", {}).items() for ax, az in pts
                    if math.hypot(ax - x, az - z) <= self.reach()]
            if gone:
                return p.run(lambda: p.commit("remove_assets", {"items": gone[:1], "on": False}))
            lid = next((i for i, q, _ in (mp.L or {}).get("lots", ()) if i in p.authored()["demolished"] and _in_ring(q, x, z)), None)
            if lid is None:
                return self.say("Nothing demolished here.")
            return p.run(lambda: p.commit("mark", {"mark": "demolished", "ids": [lid], "on": False}))
        name = mp.pick_camera(x, z)
        if name is not None:
            return p.run(lambda: p.commit("camera_remove", {"name": name}))
        if asset is not None:
            return p.run(lambda: p.commit("remove_assets", {"items": [asset[:1] + asset[2:]], "on": True}))
        hit = mp.pick(x, z)
        if hit and hit[0] == "lot":
            return p.run(lambda: p.commit("mark", {"mark": "demolished", "ids": [hit[1]], "on": True}))
        road = next((r for r in (mp.L or {}).get("roads", ()) if hit and hit == ("road", r[0]) and r[5]), None)
        if road is not None:
            return p.run(lambda: p.commit("remove_road", {"rid": road[0]}))
        if mp.pick_open(x, z) is not None:
            return p.run(lambda: p.commit("open_remove", {"oid": mp.pick_open(x, z)[1]}))
        self.say("Nothing to demolish here.")


TOOLS["demolish"] = DemolishTool


class BlueprintPanel(QtWidgets.QWidget):
    """The Blueprint window, bound to one city node (open_blueprint binds it; else the selected city node)."""

    def __init__(self, node=None):
        super().__init__()
        self.node, self.m, self.key, self.sel, self.tool, self.link_serial, self.on_plan = None, None, None, None, None, None, None
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.start = QtWidgets.QPushButton("Start A Blueprint City")
        self.start.setToolTip("Plan = Blueprint: draw the city outline, it fills with buildings, colour them by district. "
                              "Asks first when the node has authored data.")
        self.start.setStyleSheet("QPushButton{padding:12px;font-size:14px}")
        self.start.clicked.connect(lambda: self.run(lambda: self.m.blueprint_start(self.node)))
        root.addWidget(self.start)
        self.body = QtWidgets.QWidget()
        mid = QtWidgets.QHBoxLayout(self.body)
        mid.setContentsMargins(0, 0, 0, 0)
        self.steps = ButtonBar(STEPS, big=True, vertical=True)
        self.map = MapView(self)
        self.task = TaskPanel()
        self.task.setMinimumWidth(280)
        mid.addWidget(self.steps)
        mapbox = QtWidgets.QWidget()
        mv = QtWidgets.QVBoxLayout(mapbox)
        mv.setContentsMargins(0, 0, 0, 0)
        mv.setSpacing(0)
        self.legend = QtWidgets.QLabel("")  # 1.34: the district colours in use, one swatch each
        self.legend.setTextFormat(QtCore.Qt.RichText)
        mv.addWidget(self.map, 1)
        mv.addWidget(self.legend)
        mid.addWidget(mapbox, 3)
        mid.addWidget(self.task, 1)
        root.addWidget(self.body, 1)
        bottom = QtWidgets.QHBoxLayout()
        self.status = QtWidgets.QLabel("")
        self.live = QtWidgets.QCheckBox("Live Edits")
        self.detail = QtWidgets.QComboBox()
        self.detail.addItems(["Planning", "Built"])
        self.detail.setToolTip("Planning: plain massing, quick to cook. Built: the city with its Look settings (facades, "
                               "street dressing) on the same plan.")
        self.live.setToolTip("On: every edit is applied at once. Off: edits become dashed proposals until accepted.")
        self.style = QtWidgets.QComboBox()
        for k_, label_ in STYLE_LABELS:
            self.style.addItem(label_, k_)
        self.style.setToolTip("The look of this window: Classic paper, Blueprint Blue, Charcoal, Midnight or Neon. It changes "
                              "the map only, never the city.")
        self.style_name = "classic"
        fit = QtWidgets.QPushButton("Fit")
        fit.setToolTip("Frame the whole plan (F)")
        fit.clicked.connect(lambda: self.map.fit())
        bottom.addWidget(self.status, 1)
        bottom.addWidget(fit)
        bottom.addWidget(self.style)
        bottom.addWidget(self.detail)
        bottom.addWidget(self.live)
        root.addLayout(bottom)
        self.steps.changed.connect(self.set_step)
        self.style.activated.connect(lambda i: self.pick_style(self.style.itemData(i)))
        self.live.toggled.connect(lambda on: self.node is not None and self.node.parm("bp_live").set(on))
        self.detail.currentIndexChanged.connect(
            lambda i: self.node is not None and self.node.parm("bp_detail").set(("planning", "built")[i]))
        self.task.accept.clicked.connect(lambda: self.run(lambda: self.m.blueprint_button(self.node, "accept", self._picked_ids())))
        self.task.reject.clicked.connect(lambda: self.run(lambda: self.m.blueprint_button(self.node, "reject", self._picked_ids())))
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(300)
        QtWidgets.QApplication.instance().focusChanged.connect(self._keep_focus)
        self.bind(node or self._selected_city())

    def _keep_focus(self, old, new):
        """Houdini focuses a Python panel's root after every click in it, which took the focus off the field just
        clicked (typed digits went nowhere): the root forwards focus to the child focused last."""
        if new is not None and new is not self and self.isAncestorOf(new):
            self.setFocusProxy(new)

    # ---- binding and refresh
    def _selected_city(self):
        for n in hou.selectedNodes():
            if n.type().name().startswith("metropolaris::city"):
                return n
        return None

    def bind(self, node):
        try:
            old = self.node.path() if self.node is not None else None  # 1.34: the view goes with its node
        except Exception:  # the node was deleted
            old = None
        self.map.remember(old)
        self.node, self.on_plan, self.tool = node, None, None
        self.m = node.hdaModule() if node is not None else None
        if self.m is not None and not hasattr(self.m, "fill_lots"):  # a city node older than 1.21: nothing to draw
            self.node, self.m = None, None
        self.key = None
        self.map._fitted = self.map.restore(node.path() if node is not None else None)
        if not self.map._fitted:
            self.map.user_view = False
        self.refresh(force=True)

    def alive(self):
        try:
            return self.node is not None and self.node.path() is not None
        except hou.ObjectWasDeleted:
            self.node = None
            return False

    def state(self):
        try:
            return self.m.blueprint_load(self.node.evalParm("blueprint"))
        except ValueError:
            return self.m.blueprint_load("")

    def authored(self):
        try:
            return self.m.authored_load(self.node.evalParm("authored"))
        except ValueError:
            return self.m.authored_load("")

    def root(self):
        return self.node.evalParm("city_root").rstrip("/")

    def colours(self):
        cols = {}
        for z in self.m.ZONES:
            t = self.node.parmTuple("zone_color_" + z)
            if t is not None:
                cols[z] = QtGui.QColor.fromRgbF(*t.eval()).name()
        cols.update(STYLES.get(self.style_name, STYLES["classic"])["zones"])  # 1.34: a style's own district colours (map only)
        return cols

    def pick_style(self, name):
        """1.34: the artist picked a style: kept on the node (UI-only parameter, nothing cooks) and drawn at once."""
        p = self.node.parm("bp_style") if self.alive() else None
        if p is not None:
            p.set(name)
        self.set_style(name)

    def set_style(self, name):
        if name not in STYLES:
            name = "classic"
        self.style_name = name
        apply_style(name)
        self.map.setBackgroundBrush(_brush(PAPER))
        self.style.blockSignals(True)
        self.style.setCurrentIndex(max(0, self.style.findData(name)))
        self.style.blockSignals(False)
        self.legend.setStyleSheet("background:%s;color:%s;padding:3px 8px" % (PAPER, INK))
        self.key = None  # redraw with the new colours

    def draw_legend(self, L, cols):
        used = sorted({d[1] for d in L["districts"]} | {q[2] for q in L["lots"] if q[2] and q[2] != "gone"})
        self.legend.setText("&nbsp;&nbsp;".join('<span style="color:%s">&#9632;</span> %s' % (cols.get(z, PLAIN), z) for z in used))
        self.legend.setVisible(bool(used))

    def refresh(self, force=False):
        if not self.alive():
            self.start.hide()
            self.body.hide()
            self.status.setText("No 1.21 city node: select a Metropolaris city and press Open Blueprint on its Blueprint tab.")
            return
        on = self.node.parm("plan_source").evalAsString() == "blueprint"
        if on != self.on_plan:  # off-plan: only the Start button
            self.on_plan = on
            self.start.setVisible(not on)
            self.body.setVisible(on)
            self.live.setVisible(on)
            self.tool, self.key = None, None
            if on:
                self.set_step(self.node.parm("bp_stage").evalAsString())
        if not on:
            self.status.setText("%s plans with %s. Start a Blueprint city to draw its outline and fill it with buildings."
                                % (self.node.path(), self.node.parm("plan_source").evalAsString()))
            return
        ix = self.m.lot_index(self.root())
        self._follow_link()
        p = self.node.parm
        want = p("bp_style").evalAsString() if p("bp_style") is not None else self.style_name  # 1.34
        if want != self.style_name:
            self.set_style(want)
        key = (self.style_name, ix["serial"] if ix else 0, p("authored").evalAsString(), p("blueprint").evalAsString(), self.sel,
               getattr(self.tool, "serial", 0))
        if key == self.key and not force:
            return
        self.key = key
        st, a = self.state(), self.authored()
        L = self.m.blueprint_layers(ix, a, st, self.sel)
        if not (L["cells"] or L["areas"] or L["lots"]):  # an empty city: ten cells either way to start in
            g = 5 * L["grid"]
            L["bounds"] = (-g, -g, g, g)
        if self.tool is not None:
            self.tool.decorate(L)
        grid = self.steps.current() == "boundary" or isinstance(self.tool, LineTool) and self.tool.snap.isChecked()
        cols = self.colours()
        self.map.set_layers(L, cols, cell_grid=grid)
        self.draw_legend(L, cols)
        self.live.blockSignals(True)
        self.live.setChecked(bool(self.node.evalParm("bp_live")))
        self.live.blockSignals(False)
        self.detail.blockSignals(True)
        self.detail.setCurrentIndex(int(self.node.parm("bp_detail").evalAsString() == "built"))
        self.detail.blockSignals(False)
        texts = ["%s  %s" % (pr["id"], pr["kind"].replace("_", " ")) for pr in st["proposals"]]
        lw = self.task.proposals
        if texts != [lw.item(i).text() for i in range(lw.count())]:  # rebuilt only on change, keeping the picked ones
            picked = set(self._picked_ids() or ())
            lw.clear()
            for t in texts:
                lw.addItem(t)
                lw.item(lw.count() - 1).setSelected(t.split()[0] in picked)
        self.task.pending.setVisible(bool(texts))
        self.status.setText(self.summary(ix, a, st))

    def summary(self, ix, a, st):
        """Status line: areas, hectares, buildings, the per-building marks the fill no longer makes, Live Edits."""
        s = a["site"]
        cells = {tuple(int(v) for v in k.split(",")) for k in s["cells"]}
        groups, seen = 0, set()
        for c in cells:  # touching cells (sharing an edge) form one area
            if c in seen:
                continue
            groups += 1
            todo = [c]
            while todo:
                i, j = todo.pop()
                if (i, j) in seen or (i, j) not in cells:
                    continue
                seen.add((i, j))
                todo += [(i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)]
        ha = len(cells) * s["cell"] ** 2 / 1e4 + sum(
            .5 * abs(sum(r[i - 1][0] * r[i][1] - r[i][0] * r[i - 1][1] for i in range(len(r)))) for r in
            (ar["pts"] for ar in s["areas"])) / 1e4
        n = int((~ix["gone"]).sum()) if ix else 0
        ids = set(ix["ids"]) if ix else set()
        stale = sum(1 for i in set(a["demolished"]) | set(a["overrides"]) | set(a["locked"]) if i not in ids)  # roads remove some
        out = "%d areas, %.1f ha, %d buildings (%.0f per ha)" % (groups + len(s["areas"]), ha, n, n / ha if ha else 0)
        if stale:
            out += ", %d building marks no longer used (the fill changed)" % stale
        nofit = sum(1 for p in ((ix or {}).get("pick") or {}).values() if p[3])  # 1.23 Populate
        if nofit:
            out += ", %d lots no palette asset fits" % nofit
        return out + "   revision %d, %s, %d pending" % (st["rev"], "Live Edits" if self.live.isChecked() else "on Accept",
                                                       len(st["proposals"]))

    # ---- steps and selection
    def set_step(self, step):
        step = step if step in TOOLS else "boundary"
        self.steps.set_current(step)
        self.task.title.setText(dict(STEPS)[step])
        self.task.info.setText(HELP[step])
        if self.node is not None and self.node.parm("bp_stage").evalAsString() != step:
            with hou.undos.disabler():  # a step switch is not an undo step: Ctrl+Z takes back the last edit
                self.node.parm("bp_stage").set(step)
        self.setFocusProxy(None)  # the old step's fields are deleted below
        self.tool = TOOLS[step](self) if self.node is not None else None
        self.key = None

    # ---- edits: every change goes through the HDA module
    def run(self, fn):
        try:
            fn()
        except (ValueError, hou.Error) as e:
            msg = "Not applied: %s" % (e.instanceMessage() if isinstance(e, hou.Error) else e)
            self.task.info.setText(msg)
            self.status.setText(msg)
            return
        self.refresh(force=True)

    def commit(self, kind, data, propose=False):
        return self.m.blueprint_commit(self.node, kind, data, propose)

    def _picked_ids(self):
        ids = [i.text().split()[0] for i in self.task.proposals.selectedItems()]
        return ids or None

    def select(self, sel):
        self.sel = sel
        if self.alive():  # the viewport's Inspect follows (BLUEPRINT_SEL)
            self.link_serial = self.m.select_linked(self.root(), sel[0] if sel else None, sel[1] if sel else None)
            self._redraw_viewport()
        self.refresh(force=True)

    def _redraw_viewport(self):
        try:
            sv = hou.ui.paneTabOfType(hou.paneTabType.SceneViewer)
            if sv is not None:
                sv.curViewport().draw()
        except AttributeError:  # no hou.ui (hython)
            pass

    def _follow_link(self):
        s = self.m.BLUEPRINT_SEL.get(self.root())
        if s and s["serial"] != self.link_serial:
            self.link_serial = s["serial"]
            self.sel = (s["kind"], s["id"]) if s["kind"] else None

    def tool_event(self, kind, x, z, event):
        if self.tool is not None:
            self.tool.event(kind, x, z, event)

    def tool_key(self, key):
        return self.tool is not None and self.tool.key(key)

    def closeEvent(self, event):
        self.timer.stop()
        try:
            QtWidgets.QApplication.instance().focusChanged.disconnect(self._keep_focus)
        except (RuntimeError, TypeError):
            pass
        super().closeEvent(event)


def onCreateInterface():
    return BlueprintPanel()
