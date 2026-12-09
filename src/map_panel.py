"""The OSM Terminal (1.37; the Map window of 1.31): find a place on an OpenStreetMap map, select the part you want with a box, a
polygon, a lasso, a brush, the city's districts or its whole border, choose the layers, press Download Area: the streets,
buildings, parks and water of the selection are downloaded (masked to it), saved beside the scene (<output folder>/<name>.geojson,
or a folder of 2 km tiles for a big map) and set on the city node (Plan = None, GIS File = that file).

HDA section MapPanel.py: the build puts PANEL_HEADER and src/osm_import.py in front of this file, so its functions
(tile_xy, lonlat_of, geocode_places, import_area, import_tiled, sel_box, sel_stats, mask_doc, fetch_admin, ...) are in this
namespace. Map (c) OpenStreetMap contributors. Tiles go to tile.openstreetmap.org with a user agent, are cached on disk and only
the visible ones are asked for (the public tile servers are for light use). ASCII only: Houdini's panel loader breaks on other
characters, so symbols are written with chr()."""
import queue
import tempfile
import threading

TILE = 256
CACHE_DIR = os.path.join(tempfile.gettempdir(), "metropolaris_tiles")
ACCENT = "#f5c518"
TOOLS = (("box", "Box"), ("polygon", "Polygon"), ("lasso", "Lasso"), ("brush", "Brush"), ("paint", "Paint +"), ("erase", "Erase -"),
         ("districts", "Districts"), ("admin", "Admin Areas"), ("city", "Real City"))
TOOL_TIPS = {"box": "Drag a rectangle. Shift adds to the selection, Ctrl erases from it.",
             "polygon": "Click the corners; double-click, Enter or a click on the first corner closes it. Shift adds, Ctrl erases.",
             "lasso": "Drag a free outline. Shift adds, Ctrl erases.",
             "brush": "Paint a new selection with the brush (Brush Size).",
             "paint": "Paint more onto the selection.",
             "erase": "Paint parts off the selection.",
             "districts": "Click a district (Load Districts first) to add it to the selection or take it off.",
             "admin": "Select every district of the city (its admin areas).",
             "city": "Select the city inside its real border (search a city first)."}
STEPS = ("01  Select Area", "02  Choose Data", "03  Process", "04  Export")
CSS = """
QWidget { background-color: #15171c; color: #d8dade; font-size: 12px; }
QLabel#title { color: %(a)s; font-weight: bold; font-size: 14px; letter-spacing: 2px; }
QLabel#head { color: %(a)s; font-weight: bold; letter-spacing: 1px; margin-top: 8px; }
QLabel#dim { color: #8a8f99; }
QLabel#step { color: #6c717b; padding: 3px 6px; }
QLabel#step[on="true"] { color: #15171c; background-color: %(a)s; font-weight: bold; }
QFrame#side { background-color: #1b1e24; border: 1px solid #2a2e36; }
QLineEdit, QComboBox, QDoubleSpinBox, QListWidget { background-color: #0f1115; border: 1px solid #2f343d; padding: 3px; }
QPushButton, QToolButton { background-color: #232730; border: 1px solid #343a44; padding: 5px 9px; }
QPushButton:hover, QToolButton:hover { border-color: %(a)s; }
QToolButton:checked { background-color: %(a)s; color: #15171c; font-weight: bold; }
QPushButton#go { background-color: %(a)s; color: #15171c; font-weight: bold; padding: 9px; font-size: 13px; }
QPushButton#go:disabled { background-color: #4a4630; color: #8a8f99; }
QProgressBar { border: 1px solid #343a44; text-align: center; }
QProgressBar::chunk { background-color: %(a)s; }
""" % {"a": ACCENT}


class TileMap(QtWidgets.QWidget):
    """Slippy map: wheel zooms, right or middle drag pans, the left button runs the selection tool (TOOLS). The selection is a list
    of shapes [(op, ring[, tag])] (osm_import.sel_inside); `box` is its bounding box (s, w, n, e). With a big map loaded (set_tiled)
    the left button edits the green Detail Area instead: drag inside it to move it by whole tiles, drag outside to draw a new one."""
    selected = QtCore.Signal()
    detail_changed = QtCore.Signal()
    hovered = QtCore.Signal(float, float)
    clicked_at = QtCore.Signal(float, float)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(560, 420)
        self.setMouseTracking(True)
        self.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.center, self.zoom = (0.0, 20.0), 3  # lon, lat of the view centre
        self.tiles, self.asked, self.jobs, self.done = {}, set(), queue.Queue(), queue.Queue()
        self.box = None  # selection box: (s, w, n, e)
        self.sel, self.draft, self.cursor = [], [], None  # 1.37: the shapes, the shape being drawn, the mouse (screen point)
        self.tool, self.brush_m, self.smooth, self.snap = "box", 150.0, True, False
        self.overlays, self.city_rings = [], []  # 1.37: the loaded admin areas (dicts of fetch_admin), the city's border
        self._path, self._path_sel = None, None
        self.index, self.detail, self.limit = None, None, DETAIL_LIMIT  # 1.35 a big map: its index, the Detail Area (tile rectangle), the limit
        self.mode = "select"  # "detail": a big map is loaded and the left button edits the Detail Area
        self.drag = None  # ('pan' | 'sel' | 'move' | 'draw' | 'lasso' | 'brush', start screen point, start value)
        for _ in range(2):
            threading.Thread(target=self._worker, daemon=True).start()
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._drain)
        self.timer.start(150)

    # --- coordinates
    def to_screen(self, lon, lat):
        cx, cy = tile_xy(self.center[1], self.center[0], self.zoom)
        x, y = tile_xy(lat, lon, self.zoom)
        return QtCore.QPointF(self.width() / 2 + (x - cx) * TILE, self.height() / 2 + (y - cy) * TILE)

    def to_lonlat(self, p):
        cx, cy = tile_xy(self.center[1], self.center[0], self.zoom)
        return lonlat_of(cx + (p.x() - self.width() / 2) / TILE, cy + (p.y() - self.height() / 2) / TILE, self.zoom)

    def m_per_px(self):
        return 156543.03 * math.cos(math.radians(self.center[1])) / 2 ** self.zoom

    def view_box(self):
        """(s, w, n, e) of what the map shows."""
        (w, n), (e, s) = self.to_lonlat(QtCore.QPointF(0, 0)), self.to_lonlat(QtCore.QPointF(self.width(), self.height()))
        return s, w, n, e

    def look_at(self, box):
        """Centre and zoom the view on box = (s, w, n, e), with some margin."""
        s, w, n, e = box
        self.center = ((w + e) / 2, (s + n) / 2)
        for z in range(18, 2, -1):
            x0, y0 = tile_xy(n, w, z)
            x1, y1 = tile_xy(s, e, z)
            if (x1 - x0) * TILE < self.width() * .7 and (y1 - y0) * TILE < self.height() * .7:
                self.zoom = z
                break
        else:
            self.zoom = 3
        self.update()

    # --- 1.37 the selection
    def set_sel(self, sel):
        self.sel = list(sel)
        self.box = sel_box(self.sel)
        self.selected.emit()
        self.update()

    def selection(self):
        """The selection to download: the shapes, or the plain box when only a box was set."""
        return self.sel or ([("+", box_ring(self.box))] if self.box else [])

    def add_shape(self, ring, op="+", new=False):
        """Add (op "+") or erase (op "-") a drawn shape; `new` starts the selection again. Smooth Boundary rounds polygons and
        lassos; Snap To Districts adds the loaded districts whose centre lies in an added shape instead of the shape."""
        if len(ring) < 3:
            return
        if self.smooth and self.tool in ("polygon", "lasso"):
            ring = smooth_ring(ring)
        sel = [] if new else list(self.sel)
        if self.snap and self.overlays and self.tool in ("box", "polygon", "lasso"):
            for a in self.overlays:
                c = [sum(p[k] for r in a["rings"] for p in r) / sum(len(r) for r in a["rings"]) for k in (0, 1)]
                if osm_pip(c, ring):
                    sel = [sh for sh in sel if len(sh) < 3 or sh[2] != a["id"]]
                    sel += [(op, r, a["id"]) for r in a["rings"]]
        else:
            sel.append((op, [tuple(p) for p in ring]))
        self.set_sel(sel)

    def toggle_area(self, area, on=None):
        """Add an admin area to the selection or (on False, or None and already in) take it off."""
        has = any(len(sh) > 2 and sh[2] == area["id"] for sh in self.sel)
        on = (not has) if on is None else on
        sel = [sh for sh in self.sel if not (len(sh) > 2 and sh[2] == area["id"])]
        if on:
            sel += [("+", r, area["id"]) for r in area["rings"]]
        self.set_sel(sel)
        return on

    def area_at(self, lon, lat):
        """The smallest loaded admin area holding the point, or None."""
        hit = [a for a in self.overlays if any(osm_pip((lon, lat), r) for r in a["rings"])]
        return max(hit, key=lambda a: a["level"]) if hit else None

    def _sel_path(self):
        """The selection as a QPainterPath in zoom-0 pixels (union of the added shapes minus the erased ones), cached."""
        key = id(self.sel), len(self.sel), self.box
        if self._path_sel != key:
            path = QtGui.QPainterPath()
            for sh in self.selection():
                poly = QtGui.QPolygonF([QtCore.QPointF(*[v * TILE for v in tile_xy(p[1], p[0], 0)]) for p in sh[1]])
                part = QtGui.QPainterPath()
                part.addPolygon(poly)
                part.closeSubpath()
                path = path.united(part) if sh[0] == "+" else path.subtracted(part)
            self._path, self._path_sel = path, key
        return self._path

    def _world(self):
        """QTransform from zoom-0 pixels to the screen."""
        k = 2 ** self.zoom
        cx, cy = tile_xy(self.center[1], self.center[0], self.zoom)
        tr = QtGui.QTransform()
        tr.translate(self.width() / 2 - cx * TILE, self.height() / 2 - cy * TILE)
        tr.scale(k, k)
        return tr

    # --- 1.35 big maps: the tile grid and the Detail Area
    def set_tiled(self, index, rect, limit=None):
        """Show the tiles of a downloaded big map and its Detail Area (a tile rectangle (i0, j0, i1, j1), or None)."""
        self.index, self.detail, self.mode = index, tuple(rect) if rect else None, "detail"
        if limit is not None:
            self.limit = limit
        self.update()

    def clear_tiled(self):
        self.index, self.detail, self.mode = None, None, "select"
        self.update()

    def try_detail(self, rect):
        """Take `rect` as the Detail Area when all its tiles exist and it holds at most `limit` buildings (one tile always passes).
        Returns True and emits detail_changed, or False and changes nothing."""
        if self.index is None:
            return False
        grid = tile_grid(self.index)
        if any((i, j) not in grid for i in range(rect[0], rect[2] + 1) for j in range(rect[1], rect[3] + 1)):
            return False
        if rect_buildings(self.index, rect) > self.limit and (rect[0] != rect[2] or rect[1] != rect[3]):
            return False
        if tuple(rect) != self.detail:
            self.detail = tuple(rect)
            self.detail_changed.emit()
            self.update()
        return True

    def moved(self, rect, dx, dy):
        """`rect` shifted by dx, dy tiles, or None when that leaves the map."""
        cand = (rect[0] + dx, rect[1] + dy, rect[2] + dx, rect[3] + dy)
        grid = tile_grid(self.index) if self.index else {}
        if all((i, j) in grid for i in range(cand[0], cand[2] + 1) for j in range(cand[1], cand[3] + 1)):
            return cand
        return None

    def tile_at(self, p):
        """(i, j) of the finished tile under the screen point p, or None."""
        lon, lat = self.to_lonlat(p)
        x, z = local_m(self.index["origin"], lon, lat)
        rect = snap_rect(self.index, (x, z), (x, z))
        return None if rect is None else (rect[0], rect[1])

    def _lonlat_box(self, rect):
        grid = tile_grid(self.index)
        tiles = [grid[(i, j)]["box"] for i in range(rect[0], rect[2] + 1) for j in range(rect[1], rect[3] + 1) if (i, j) in grid]
        return min(t[0] for t in tiles), min(t[1] for t in tiles), max(t[2] for t in tiles), max(t[3] for t in tiles)

    # --- tiles (downloaded off the GUI thread; pixmaps are made on it)
    def _worker(self):
        while True:
            z, x, y = self.jobs.get()
            path = os.path.join(CACHE_DIR, str(z), str(x), "%d.png" % y)
            try:
                if not os.path.isfile(path):
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    data = _open(TILE_URL % (z, x, y), None, 20)
                    with open(path + ".tmp", "wb") as fh:
                        fh.write(data)
                    os.replace(path + ".tmp", path)
                self.done.put((z, x, y, path))
            except Exception:
                self.done.put((z, x, y, None))

    def _drain(self):
        got = False
        while not self.done.empty():
            z, x, y, path = self.done.get()
            if path:
                pm = QtGui.QPixmap(path)
                if not pm.isNull():
                    self.tiles[(z, x, y)] = pm
                    got = True
            else:
                self.asked.discard((z, x, y))  # a failed tile is asked for again at the next repaint
        if got:
            self.update()

    def _ring_poly(self, ring):
        return QtGui.QPolygonF([self.to_screen(p[0], p[1]) for p in ring])

    def paintEvent(self, event):
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), QtGui.QColor(28, 31, 37))
        cx, cy = tile_xy(self.center[1], self.center[0], self.zoom)
        n = 2 ** self.zoom
        x0, x1 = int(cx - self.width() / 2 / TILE) - 1, int(cx + self.width() / 2 / TILE) + 1
        y0, y1 = int(cy - self.height() / 2 / TILE) - 1, int(cy + self.height() / 2 / TILE) + 1
        for ty in range(max(y0, 0), min(y1, n - 1) + 1):
            for tx in range(x0, x1 + 1):
                key = (self.zoom, tx % n, ty)
                at = QtCore.QPointF(self.width() / 2 + (tx - cx) * TILE, self.height() / 2 + (ty - cy) * TILE)
                pm = self.tiles.get(key)
                if pm is not None:
                    p.drawPixmap(at, pm)
                elif key not in self.asked:
                    self.asked.add(key)
                    self.jobs.put(key)
        p.fillRect(self.rect(), QtGui.QColor(10, 12, 16, 70))  # the terminal look: the map a little darker
        acc = QtGui.QColor(ACCENT)
        if self.city_rings:  # the city's real border
            p.setPen(QtGui.QPen(QtGui.QColor(230, 80, 200), 2, QtCore.Qt.DashLine))
            for r in self.city_rings:
                p.drawPolygon(self._ring_poly(r))
        if self.overlays:  # the districts
            p.setPen(QtGui.QPen(QtGui.QColor(80, 200, 230, 200), 1))
            for a in self.overlays:
                for r in a["rings"]:
                    p.drawPolygon(self._ring_poly(r))
        if self.index is not None:  # a big map: its tiles, and the Detail Area in green
            p.setPen(QtGui.QPen(QtGui.QColor(200, 200, 200, 90), 1))
            for t in self.index["tiles"]:
                s, w, nn, e = t["box"]
                p.drawRect(QtCore.QRectF(self.to_screen(w, nn), self.to_screen(e, s)).normalized())
            if self.detail:
                s, w, nn, e = self._lonlat_box(self.detail)
                r = QtCore.QRectF(self.to_screen(w, nn), self.to_screen(e, s)).normalized()
                p.fillRect(r, QtGui.QColor(40, 200, 80, 70))
                p.setPen(QtGui.QPen(QtGui.QColor(20, 160, 60), 3))
                p.drawRect(r)
        elif self.box:
            path = self._world().map(self._sel_path())
            fill = QtGui.QColor(acc)
            fill.setAlpha(60)
            p.fillPath(path, fill)
            p.setPen(QtGui.QPen(acc, 2))
            p.drawPath(path)
        if self.draft:  # the shape being drawn
            p.setPen(QtGui.QPen(acc, 2, QtCore.Qt.DashLine))
            pts = [self.to_screen(q[0], q[1]) for q in self.draft]
            if self.cursor is not None and self.tool == "polygon":
                pts.append(QtCore.QPointF(self.cursor))
            p.drawPolyline(QtGui.QPolygonF(pts))
        if self.cursor is not None and self.tool in ("brush", "paint", "erase") and self.mode == "select":
            rp = self.brush_m / max(self.m_per_px(), 1e-9)
            p.setPen(QtGui.QPen(QtGui.QColor(255, 90, 90) if self.tool == "erase" else acc, 1.5))
            p.setBrush(QtCore.Qt.NoBrush)
            p.drawEllipse(QtCore.QPointF(self.cursor), rp, rp)
        p.setPen(QtGui.QColor(200, 200, 200))
        p.fillRect(QtCore.QRect(self.width() - 205, self.height() - 18, 205, 18), QtGui.QColor(15, 17, 21, 200))
        p.drawText(self.width() - 200, self.height() - 5, "%s OpenStreetMap contributors" % chr(169))  # chr: a literal non-ASCII character breaks Houdini's panel loader

    # --- mouse and keys
    def _pt(self, ev):
        return QtCore.QPointF(ev.position() if hasattr(ev, "position") else ev.pos())  # QPointF: QPoint - QPointF is not defined in PySide6

    def _dab(self, pt):
        lon, lat = self.to_lonlat(pt)
        self.sel.append(("-" if self.tool == "erase" else "+", disc_ring(lon, lat, self.brush_m)))
        self.set_sel(self.sel)

    def mousePressEvent(self, ev):
        pt = self._pt(ev)
        if ev.button() == QtCore.Qt.LeftButton and self.mode == "detail":
            tile = self.tile_at(pt)
            if tile is not None:
                inside = self.detail and self.detail[0] <= tile[0] <= self.detail[2] and self.detail[1] <= tile[1] <= self.detail[3]
                self.drag = ("move" if inside else "draw", pt, (tile, self.detail))
            return
        if ev.button() != QtCore.Qt.LeftButton:
            self.drag = ("pan", pt, self.center)
            return
        mods = ev.modifiers()
        self.op = "-" if mods & QtCore.Qt.ControlModifier else "+"
        self.new = not (mods & (QtCore.Qt.ShiftModifier | QtCore.Qt.ControlModifier))
        lonlat = self.to_lonlat(pt)
        if self.tool == "box":
            self.drag = ("sel", pt, None)
        elif self.tool == "polygon":
            if len(self.draft) > 2 and (pt - self.to_screen(*self.draft[0])).manhattanLength() < 10:
                self.finish_polygon()
            else:
                self.draft.append(lonlat)
            self.update()
        elif self.tool == "lasso":
            self.draft, self.drag = [lonlat], ("lasso", pt, None)
        elif self.tool in ("brush", "paint", "erase"):
            if self.tool == "brush" and self.new:
                self.sel = []
            self.drag = ("brush", pt, None)
            self._dab(pt)
        elif self.tool == "districts":
            self.clicked_at.emit(*lonlat)

    def finish_polygon(self):
        if len(self.draft) > 2:
            self.add_shape(self.draft, getattr(self, "op", "+"), getattr(self, "new", True))
        self.draft = []
        self.update()

    def mouseDoubleClickEvent(self, ev):
        if self.tool == "polygon":
            self.finish_polygon()

    def keyPressEvent(self, ev):
        if self.tool == "polygon" and ev.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter):
            self.finish_polygon()
        elif ev.key() == QtCore.Qt.Key_Escape:
            self.draft = []
            self.update()
        elif ev.key() == QtCore.Qt.Key_Backspace and self.draft:
            self.draft.pop()
            self.update()
        else:
            super().keyPressEvent(ev)

    def mouseMoveEvent(self, ev):
        pt = self._pt(ev)
        self.cursor = pt
        self.hovered.emit(*self.to_lonlat(pt))
        if not self.drag:
            if self.tool in ("polygon", "brush", "paint", "erase"):
                self.update()
            return
        kind, start, val = self.drag
        if kind in ("move", "draw"):
            tile = self.tile_at(pt)
            if tile is None:
                return
            (t0, rect0) = val
            if kind == "draw":
                self.try_detail((min(t0[0], tile[0]), min(t0[1], tile[1]), max(t0[0], tile[0]), max(t0[1], tile[1])))
            else:
                cand = self.moved(rect0, tile[0] - t0[0], tile[1] - t0[1])
                if cand is not None:
                    self.try_detail(cand)
            return
        if kind == "pan":
            sx, sy = tile_xy(val[1], val[0], self.zoom)
            self.center = lonlat_of(sx - (pt.x() - start.x()) / TILE, sy - (pt.y() - start.y()) / TILE, self.zoom)
        elif kind == "sel":
            (w, n), (e, s) = self.to_lonlat(start), self.to_lonlat(pt)
            self.draft = [(w, n), (e, n), (e, s), (w, s), (w, n)]
        elif kind == "lasso":
            if (pt - self.to_screen(*self.draft[-1])).manhattanLength() > 4:
                self.draft.append(self.to_lonlat(pt))
        elif kind == "brush":
            if (pt - start).manhattanLength() > self.brush_m / max(self.m_per_px(), 1e-9) / 2:
                self.drag = ("brush", pt, None)
                self._dab(pt)
        self.update()

    def mouseReleaseEvent(self, ev):
        kind = self.drag[0] if self.drag else None
        self.drag = None
        if kind == "sel" and len(self.draft) > 3:
            ring = self.draft[:4]
            if abs(ring[0][0] - ring[1][0]) > 1e-7 and abs(ring[0][1] - ring[2][1]) > 1e-7:
                self.add_shape(ring, self.op, self.new)
        elif kind == "lasso":
            self.add_shape(self.draft, self.op, self.new)
        if kind in ("sel", "lasso"):
            self.draft = []
        self.update()

    def leaveEvent(self, ev):
        self.cursor = None
        self.update()

    def wheelEvent(self, ev):
        pt = self._pt(ev)
        before = self.to_lonlat(pt)
        self.zoom = max(3, min(18, self.zoom + (1 if ev.angleDelta().y() > 0 else -1)))
        after = self.to_lonlat(pt)  # keep the point under the cursor where it was
        self.center = (self.center[0] + before[0] - after[0], self.center[1] + before[1] - after[1])
        self.update()


osm_pip = _pip  # osm_import's point in polygon, under a name the map uses


def _head(text):
    lab = QtWidgets.QLabel(text.upper())
    lab.setObjectName("head")
    return lab


def _side(width):
    fr = QtWidgets.QFrame()
    fr.setObjectName("side")
    fr.setFixedWidth(width)
    lay = QtWidgets.QVBoxLayout(fr)
    lay.setContentsMargins(10, 8, 10, 8)
    return fr, lay


class MapPanel(QtWidgets.QWidget):
    """The OSM Terminal, bound to one city node (open_map binds it; else the selected city node)."""

    def __init__(self, node=None):
        super().__init__()
        self.setStyleSheet(CSS)
        self.node, self.m, self.name, self.result = None, None, "map", queue.Queue()
        self.place, self.hits, self.admin_q = None, [], queue.Queue()
        root = QtWidgets.QVBoxLayout(self)
        # header: title, search, place, coordinates, CRS
        top = QtWidgets.QHBoxLayout()
        title = QtWidgets.QLabel("METROPOLARIS // OSM TERMINAL")
        title.setObjectName("title")
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText("Search a city or place (Osaka, Brooklyn Bridge) and press Enter")
        self.locate = QtWidgets.QPushButton("Locate")
        self.found = QtWidgets.QComboBox()
        self.found.setMinimumWidth(220)
        self.coords = QtWidgets.QLabel("LAT --  LON --")
        self.coords.setObjectName("dim")
        crs = QtWidgets.QLabel("CRS  WGS84 %s local metres" % chr(8594))
        crs.setObjectName("dim")
        for w_, k_ in ((title, 0), (self.search, 2), (self.locate, 0), (self.found, 1), (self.coords, 0), (crs, 0)):
            top.addWidget(w_, k_)
        root.addLayout(top)
        body = QtWidgets.QHBoxLayout()
        # left: steps, presets, real cities
        left, ll = _side(230)
        ll.addWidget(_head("Workflow"))
        self.steps = []
        for s_ in STEPS:
            lab = QtWidgets.QLabel(s_)
            lab.setObjectName("step")
            ll.addWidget(lab)
            self.steps.append(lab)
        ll.addWidget(_head("Quick Presets"))
        self.view_btn = QtWidgets.QPushButton("Current View")
        self.view_btn.setToolTip("Select what the map shows.")
        self.city_btn = QtWidgets.QPushButton("Real City / District")
        self.city_btn.setToolTip("Select the searched city inside its real border.")
        self.saved = QtWidgets.QComboBox()
        self.saved.setToolTip("Saved Areas: pick one to select it again.")
        self.save_btn = QtWidgets.QPushButton("Save Area")
        self.recent = QtWidgets.QComboBox()
        self.recent.setToolTip("Recent places: pick one to go there.")
        for w_ in (self.view_btn, self.city_btn, QtWidgets.QLabel("Saved Areas"), self.saved, self.save_btn,
                   QtWidgets.QLabel("Recent"), self.recent):
            ll.addWidget(w_)
        ll.addWidget(_head("Real Cities"))
        self.load_admin = QtWidgets.QPushButton("Load Districts")
        self.load_admin.setToolTip("Download the searched city's districts (its admin areas) to pick them below or with the Districts tool.")
        self.districts = QtWidgets.QListWidget()
        ll.addWidget(self.load_admin)
        ll.addWidget(self.districts, 1)
        body.addWidget(left)
        # centre: tool bar and the map
        mid = QtWidgets.QVBoxLayout()
        bar = QtWidgets.QHBoxLayout()
        self.tool_group = QtWidgets.QButtonGroup(self)
        self.tool_buttons = {}
        for key, label in TOOLS:
            b = QtWidgets.QToolButton()
            b.setText(label)
            b.setCheckable(True)
            b.setToolTip(TOOL_TIPS[key])
            b.clicked.connect(lambda _=False, k=key: self.set_tool(k))
            self.tool_group.addButton(b)
            self.tool_buttons[key] = b
            bar.addWidget(b)
        bar.addStretch(1)
        mid.addLayout(bar)
        self.map = TileMap()
        mid.addWidget(self.map, 1)
        self.hint = QtWidgets.QLabel("Search a place, then select the area with a tool. Move the map: right mouse button. Zoom: mouse wheel.")
        self.hint.setObjectName("dim")
        self.hint.setWordWrap(True)
        mid.addWidget(self.hint)
        body.addLayout(mid, 1)
        # right: selection settings, info, layers, download
        right, rl = _side(250)
        rl.addWidget(_head("Selection"))
        self.mode_label = QtWidgets.QLabel("Mode: Box")
        rl.addWidget(self.mode_label)
        form = QtWidgets.QFormLayout()
        self.brush = QtWidgets.QDoubleSpinBox()
        self.brush.setRange(10, 5000)
        self.brush.setValue(150)
        self.brush.setSuffix(" m")
        self.feather = QtWidgets.QDoubleSpinBox()
        self.feather.setRange(0, 500)
        self.feather.setSuffix(" m")
        self.feather.setToolTip("Streets and areas this close outside the selection are kept too.")
        form.addRow("Brush Size", self.brush)
        form.addRow("Feather", self.feather)
        rl.addLayout(form)
        self.snap = QtWidgets.QCheckBox("Snap To Districts")
        self.snap.setToolTip("A box, polygon or lasso selects the loaded districts whose centre it holds.")
        self.smooth = QtWidgets.QCheckBox("Smooth Boundary")
        self.smooth.setChecked(True)
        rl.addWidget(self.snap)
        rl.addWidget(self.smooth)
        self.clear_btn = QtWidgets.QPushButton("Clear Selection")
        rl.addWidget(self.clear_btn)
        rl.addWidget(_head("Selection Info"))
        self.info = QtWidgets.QLabel("No area selected yet.")
        self.info.setWordWrap(True)
        rl.addWidget(self.info)
        rl.addWidget(_head("Layers"))
        self.layer_boxes = {}
        for key, label in zip(MAP_LAYERS, ("Roads", "Buildings", "Landuse / Zoning", "Water")):
            cb = QtWidgets.QCheckBox(label)
            cb.setChecked(True)
            cb.toggled.connect(self.on_selected)
            rl.addWidget(cb)
            self.layer_boxes[key] = cb
        rl.addStretch(1)
        self.size = QtWidgets.QLabel("No area selected yet.")
        self.size.setWordWrap(True)
        rl.addWidget(self.size)
        self.go = QtWidgets.QPushButton("Download Area")
        self.go.setObjectName("go")
        self.go.setToolTip("Downloads the layers of the selection from OpenStreetMap and sets them on the city node (Plan = None, "
                           "GIS File). Press Reload Geometry afterwards if the city does not update.")
        self.go.setEnabled(False)
        rl.addWidget(self.go)
        body.addWidget(right)
        root.addLayout(body, 1)
        # bottom: output, format, process, CRS
        bottom = QtWidgets.QHBoxLayout()
        self.out_dir = QtWidgets.QLineEdit("$HIP/maps")
        self.out_dir.setToolTip("Output folder ($HIP works).")
        self.fmt = QtWidgets.QComboBox()
        self.fmt.addItems(["Metropolaris GeoJSON (auto)", "Single GeoJSON", "Tiled GeoJSON (2 km)"])
        self.proc = QtWidgets.QComboBox()
        self.proc.addItems(["Raw", "Clean"])
        self.proc.setToolTip("Clean drops buildings under %d m2 and street pieces under %d m." % (CLEAN_MIN_M2, CLEAN_MIN_M))
        for w_, k_ in ((QtWidgets.QLabel("Output"), 0), (self.out_dir, 2), (QtWidgets.QLabel("Format"), 0), (self.fmt, 1),
                       (QtWidgets.QLabel("Process"), 0), (self.proc, 0), (QtWidgets.QLabel("CRS: EPSG:4326 in, metres out"), 0)):
            bottom.addWidget(w_, k_)
        root.addLayout(bottom)
        self.detail_label = QtWidgets.QLabel("")  # 1.35 a big map: the green Detail Area
        self.detail_label.setWordWrap(True)
        self.mode_btn = QtWidgets.QPushButton("Draw A New Area")
        self.mode_btn.setToolTip("Go back to selecting an area to download (the city keeps its map until the download finishes).")
        self.mode_btn.clicked.connect(self.toggle_mode)
        self.mode_btn.hide()
        detail_row = QtWidgets.QHBoxLayout()
        detail_row.addWidget(self.detail_label, 1)
        detail_row.addWidget(self.mode_btn)
        root.addLayout(detail_row)
        self.progress_bar = QtWidgets.QProgressBar()
        self.cancel_btn = QtWidgets.QPushButton("Cancel")
        self.cancel_btn.setToolTip("Stop after the tile being downloaded. The finished tiles are kept: Download again finishes the rest.")
        self.cancel_btn.clicked.connect(self.cancel)
        prow = QtWidgets.QHBoxLayout()
        prow.addWidget(self.progress_bar, 1)
        prow.addWidget(self.cancel_btn)
        root.addLayout(prow)
        self.progress_bar.hide()
        self.cancel_btn.hide()
        self.busy, self.cancel_flag, self.cancel_after, self.done_tiles = False, False, None, 0
        self.events = queue.Queue()  # the tile download thread's progress and result
        self.status = QtWidgets.QLabel("")
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        self.search.returnPressed.connect(self.do_search)
        self.locate.clicked.connect(self.do_search)
        self.found.activated.connect(self.pick_result)
        self.map.selected.connect(self.on_selected)
        self.map.detail_changed.connect(self.on_detail)
        self.map.hovered.connect(lambda lon, lat: self.coords.setText("LAT %.5f  LON %.5f" % (lat, lon)))
        self.map.clicked_at.connect(self.on_click_area)
        self.go.clicked.connect(self.download)
        self.view_btn.clicked.connect(lambda: self.map.set_sel([("+", box_ring(self.map.view_box()))]))
        self.city_btn.clicked.connect(lambda: self.set_tool("city"))
        self.save_btn.clicked.connect(self.save_area)
        self.saved.activated.connect(self.pick_saved)
        self.recent.activated.connect(self.pick_recent)
        self.load_admin.clicked.connect(self.fetch_districts)
        self.districts.itemChanged.connect(self.on_district_item)
        self.clear_btn.clicked.connect(lambda: self.map.set_sel([]))
        self.brush.valueChanged.connect(lambda v: setattr(self.map, "brush_m", float(v)))
        self.snap.toggled.connect(lambda v: setattr(self.map, "snap", bool(v)))
        self.smooth.toggled.connect(lambda v: setattr(self.map, "smooth", bool(v)))
        self.poll = QtCore.QTimer(self)
        self.poll.timeout.connect(self.check)
        self.poll.start(200)
        self.tool_buttons["box"].setChecked(True)
        self.set_step(0)
        self.load_areas()
        if node is not None:
            self.bind(node)

    # --- 1.37 the terminal's own parts
    def set_step(self, k):
        for i, lab in enumerate(self.steps):
            lab.setProperty("on", "true" if i == k else "false")
            lab.style().unpolish(lab)
            lab.style().polish(lab)

    def set_tool(self, key):
        """Switch the selection tool. Admin Areas and Real City act at once on the loaded districts / the searched city."""
        self.tool_buttons[key].setChecked(True)
        self.map.tool, self.map.draft = key, []
        self.mode_label.setText("Mode: %s" % dict(TOOLS)[key])
        self.hint.setText(TOOL_TIPS[key] + " Move the map: right mouse button. Zoom: mouse wheel.")
        if key == "city":
            if not self.place or not self.place["rings"]:
                self.say("Search a city first: its real border comes with the search.", True)
            else:
                self.map.city_rings = self.place["rings"]
                self.map.set_sel([("+", r) for r in self.place["rings"]])
        elif key == "admin":
            if not self.map.overlays:
                self.say("Load Districts first (Real Cities, on the left).", True)
            else:
                self.map.set_sel([("+", r, a["id"]) for a in self.map.overlays for r in a["rings"]])
                self.sync_district_items()
        self.map.update()

    def layers(self):
        return tuple(k for k, cb in self.layer_boxes.items() if cb.isChecked())

    def _areas_file(self):
        try:
            return os.path.join(hou.text.expandString("$HIP"), "maps", "areas.json")
        except Exception:
            return None

    def load_areas(self):
        """Saved Areas and Recent places from <hip folder>/maps/areas.json."""
        self.areas = {"saved": {}, "recent": []}
        f = self._areas_file()
        if f and os.path.isfile(f):
            try:
                with open(f, encoding="utf-8") as fh:
                    self.areas.update(json.load(fh))
            except (OSError, ValueError):
                pass
        self.saved.clear()
        self.saved.addItems(sorted(self.areas["saved"]))
        self.recent.clear()
        self.recent.addItems([r[0] for r in self.areas["recent"]])

    def _store_areas(self):
        f = self._areas_file()
        if f:
            os.makedirs(os.path.dirname(f), exist_ok=True)
            with open(f, "w", encoding="utf-8") as fh:
                json.dump(self.areas, fh, indent=1)
        self.load_areas()

    def save_area(self):
        sel = self.map.selection()
        if not sel:
            return self.say("Select an area first.", True)
        name, ok = QtWidgets.QInputDialog.getText(self, "Save Area", "Name of the area:", text=self.name)
        if ok and name.strip():
            self.areas["saved"][name.strip()] = [[sh[0], [list(p) for p in sh[1]]] for sh in sel]
            self._store_areas()

    def pick_saved(self, i):
        sel = self.areas["saved"].get(self.saved.itemText(i))
        if sel:
            self.map.set_sel([(sh[0], [tuple(p) for p in sh[1]]) for sh in sel])
            self.map.look_at(self.map.box)

    def pick_recent(self, i):
        name, box = self.areas["recent"][i]
        self.name = safe_name(name.split(",")[0])
        self.map.look_at(tuple(box))

    def fetch_districts(self):
        if not self.place or self.place["osm_type"] not in ("relation", "way"):
            return self.say("Search a city first (a place with a border), then Load Districts.", True)
        self.say("Downloading the districts of %s..." % self.place["name"].split(",")[0])
        place = self.place

        def work():
            try:
                self.admin_q.put((fetch_admin(place["osm_type"], place["osm_id"]), None))
            except Exception as e:
                self.admin_q.put((None, str(e)))
        threading.Thread(target=work, daemon=True).start()

    def set_districts(self, areas):
        """Show the admin areas on the map and in the Real Cities list (check boxes)."""
        self.map.overlays = areas
        self.districts.blockSignals(True)
        self.districts.clear()
        for a in areas:
            it = QtWidgets.QListWidgetItem("%s  (level %d)" % (a["name"], a["level"]))
            it.setFlags(it.flags() | QtCore.Qt.ItemIsUserCheckable)
            it.setCheckState(QtCore.Qt.Unchecked)
            it.setData(QtCore.Qt.UserRole, a["id"])
            self.districts.addItem(it)
        self.districts.blockSignals(False)
        self.map.update()

    def sync_district_items(self):
        ids = {sh[2] for sh in self.map.sel if len(sh) > 2}
        self.districts.blockSignals(True)
        for k in range(self.districts.count()):
            it = self.districts.item(k)
            it.setCheckState(QtCore.Qt.Checked if it.data(QtCore.Qt.UserRole) in ids else QtCore.Qt.Unchecked)
        self.districts.blockSignals(False)

    def on_district_item(self, it):
        area = next((a for a in self.map.overlays if a["id"] == it.data(QtCore.Qt.UserRole)), None)
        if area is not None:
            self.map.toggle_area(area, it.checkState() == QtCore.Qt.Checked)

    def on_click_area(self, lon, lat):
        area = self.map.area_at(lon, lat)
        if area is None:
            return self.say("No loaded district there. Load Districts first (Real Cities).", True)
        self.map.toggle_area(area)
        self.sync_district_items()

    # --- binding and the 1.35 big map
    def bind(self, node):
        self.node = node
        self.m = node.hdaModule()
        self.show_node_map()

    def show_node_map(self):
        """A node that reads a big map: show its tiles and its Detail Area (the green rectangle)."""
        folder = self.m.tiled_folder(self.node.evalParm("gis_file"))
        index = tiled_index(folder) if folder else None
        if index is None or not any(t["done"] for t in index["tiles"]):
            return
        limit = self.node.evalParm("detail_limit")
        rect = rect_of_m(index, [self.node.evalParm(k) for k in ("detail_x0", "detail_z0", "detail_x1", "detail_z1")])
        self.map.set_tiled(index, rect, limit)
        cov = index["coverage"]
        self.map.look_at((cov["south"], cov["west"], cov["north"], cov["east"]))
        self.mode_btn.show()
        self.mode_btn.setText("Draw A New Area")
        self.say_detail()

    def say_detail(self):
        if self.map.index is None or not self.map.detail:
            self.detail_label.setText("")
            return
        d = self.map.detail
        n = rect_buildings(self.map.index, d)
        self.detail_label.setText("Detail area (green): %d buildings in %d tiles, at most %d. The generator builds it in full; every "
                                  "building outside is a box. Drag inside it to move it, drag outside to draw a new one."
                                  % (n, (d[2] - d[0] + 1) * (d[3] - d[1] + 1), self.map.limit))
        self.detail_label.setStyleSheet("color:#5fd38a")

    def on_detail(self):
        """The green rectangle changed: the node follows."""
        try:
            self.m.detail_apply(self.node, self.map.detail)
        except Exception as e:
            self.say("The Detail Area was not set: %s" % e, True)
            return
        self.say_detail()

    def toggle_mode(self):
        if self.map.mode == "detail":
            self.map.mode = "select"
            self.map.index_hidden, self.map.index = self.map.index, None
            self.mode_btn.setText("Edit The Detail Area")
            self.detail_label.setText("Select a new area to download.")
        else:
            self.map.index = getattr(self.map, "index_hidden", None)
            self.map.mode = "detail" if self.map.index is not None else "select"
            self.mode_btn.setText("Draw A New Area")
            self.say_detail()
        self.map.update()

    def cancel(self):
        self.cancel_flag = True

    def _node(self):
        if self.node is None:
            sel = [n for n in hou.selectedNodes() if n.type().name().startswith("metropolaris::city::")]
            if sel:
                self.bind(sel[0])
        return self.node

    def say(self, text, bad=False):
        self.status.setStyleSheet("color:%s" % ("#ff6b5b" if bad else "#5fd38a"))
        self.status.setText(text)

    def do_search(self):
        text = self.search.text().strip()
        if not text:
            return
        self.say("Searching...")
        QtWidgets.QApplication.processEvents()
        try:
            self.hits = geocode_places(text)
        except Exception as e:
            self.say("The place search did not answer (%s). Check the internet connection." % e, True)
            return
        self.found.clear()
        self.found.addItems([h["name"] for h in self.hits])
        if not self.hits:
            self.say("Nothing found. Try another name.", True)
            return
        self.say("")
        self.pick_result(0)

    def pick_result(self, i):
        self.place = self.hits[i]
        name, box = self.place["name"], self.place["box"]
        self.name = safe_name(name.split(",")[0])
        self.map.city_rings = self.place["rings"]
        self.map.overlays = []
        self.districts.clear()
        self.map.look_at(box)
        self.areas["recent"] = [[name, list(box)]] + [r for r in self.areas["recent"] if r[0] != name][:7]
        try:
            self._store_areas()
        except OSError:
            pass

    def on_selected(self):
        box = self.map.box
        if box is None:
            self.size.setText("No area selected yet.")
            self.info.setText("No area selected yet.")
            self.go.setEnabled(False)
            self.set_step(0)
            return
        self.set_step(1)
        w, h = bbox_size_m(*box)
        area, per = sel_stats(self.map.selection())
        layers = self.layers()
        n = len(split_box(box))
        self.info.setText("Area  %.2f km2\nPerimeter  %.1f km\nBox  %.1f x %.1f km\nTiles  %d of %d km\nData  about %.0f MB (estimate)"
                          % (area / 1e6, per / 1000, w / 1000, h / 1000, n, TILE_M / 1000, estimate_mb(area, layers)))
        if not layers:
            self.size.setText("Check at least one layer.")
            self.size.setStyleSheet("color:#ff6b5b")
            self.go.setEnabled(False)
        elif max(w, h) > MAX_MAP_M:  # 1.35: past the big map limit
            self.size.setText("Selected: %.0f km x %.0f km. That is too big: at most %d km on a side." % (w / 1000, h / 1000, MAX_MAP_M / 1000))
            self.size.setStyleSheet("color:#ff6b5b")
            self.go.setEnabled(False)
        elif self.tiled(box):  # a big map: downloaded in tiles, the generator builds a Detail Area of it in full
            self.size.setText("Selected: %.1f km x %.1f km, a big map: %d tiles of %d km, downloaded one after the other (about %d minutes). "
                              "The finished tiles are kept if you cancel." % (w / 1000, h / 1000, n, TILE_M / 1000, max(1, round(n * 8 / 60))))
            self.size.setStyleSheet("color:#f5c518")
            self.go.setEnabled(w > 50 and h > 50 and not getattr(self, "busy", False))  # not while a download runs: a second one would race it
        else:
            self.size.setText("Selected: about %d m x %d m" % (w, h))
            self.size.setStyleSheet("color:#5fd38a")
            self.go.setEnabled(w > 50 and h > 50 and not getattr(self, "busy", False))

    def tiled(self, box):
        """Tiled download? Auto: above MAX_SIDE_M on a side; the Format menu can force either (a single file only up to MAX_SIDE_M)."""
        big = max(bbox_size_m(*box)) > MAX_SIDE_M
        return big or self.fmt.currentIndex() == 2

    def _out(self):
        try:
            return hou.text.expandString(self.out_dir.text().strip() or "$HIP/maps")
        except Exception:
            return os.path.join(hou.text.expandString("$HIP"), "maps")

    def download(self):
        node = self._node()
        if node is None:
            self.say("Select the Metropolaris node first (or open this window from its Plan tab).", True)
            return
        box, name, sel = self.map.box, self.name, self.map.selection()
        opts = dict(sel=sel, layers=self.layers(), clean=self.proc.currentIndex() == 1, feather=self.feather.value())
        self.set_step(2)
        if self.tiled(box):
            return self.download_tiled(box, name, opts)
        dst = os.path.join(self._out(), "%s_%d.geojson" % (name, int(time.time()) % 100000))
        self.go.setEnabled(False)
        self.say("Downloading from OpenStreetMap... this can take a minute.")

        def work():
            try:
                self.result.put((dst, import_area(box, dst, **opts), None))
            except Exception as e:
                self.result.put((dst, None, str(e)))
        threading.Thread(target=work, daemon=True).start()

    def download_tiled(self, box, name, opts=None):
        """1.35: a big map in tiles, into <output>/<name>_<selection hash>/ (the same selection: the same folder, so a second press
        resumes it). The thread reports through self.events; check() collects it."""
        import hashlib
        opts = opts or {}
        key = repr((box, opts.get("sel"), opts.get("layers"), opts.get("clean"), opts.get("feather")))
        folder = os.path.join(self._out(), "%s_%s" % (name, hashlib.md5(key.encode()).hexdigest()[:6]))
        self.busy, self.cancel_flag, self.done_tiles = True, False, 0
        self.go.setEnabled(False)
        self.progress_bar.setRange(0, len(split_box(box)))
        self.progress_bar.setValue(0)
        self.progress_bar.show()
        self.cancel_btn.show()
        self.say("Downloading the tiles from OpenStreetMap, one after the other...")

        def progress(done, total, tile):
            self.done_tiles = done
            self.events.put(("progress", done, total, tile))

        def stop():
            return self.cancel_flag or (self.cancel_after is not None and self.done_tiles >= self.cancel_after)

        def work():
            try:
                self.events.put(("done", folder, import_tiled(box, folder, progress=progress, cancel=stop, **opts), None))
            except Exception as e:
                self.events.put(("done", folder, None, str(e)))
        threading.Thread(target=work, daemon=True).start()

    def tiled_event(self, ev):
        if ev[0] == "progress":
            self.progress_bar.setValue(ev[1])
            self.progress_bar.setFormat("%d of %d tiles" % (ev[1], ev[2]))
            return
        _, folder, index, err = ev
        self.busy = False
        self.progress_bar.hide()
        self.cancel_btn.hide()
        self.go.setEnabled(self.map.box is not None)
        if err:
            self.say(err, True)
            return
        done = sum(1 for t in index["tiles"] if t["done"])
        if index["status"] != "complete":
            self.say("Stopped: %d of %d tiles are kept in %s. Press Download again to finish the rest." % (
                done, len(index["tiles"]), folder.replace("\\", "/")))
            return
        try:
            rect, box = self.m.map_apply_tiled(self.node, folder)
        except Exception as e:
            self.say("Downloaded, but the node was not set: %s" % e, True)
            return
        self.map.set_tiled(index, rect, self.node.evalParm("detail_limit"))
        self.mode_btn.show()
        self.mode_btn.setText("Draw A New Area")
        self.say_detail()
        self.set_step(3)
        self.say("Done: %d tiles, %d buildings, saved in %s and set on %s (Detail Area on)." % (
            done, sum(t["buildings"] for t in index["tiles"]), folder.replace("\\", "/"), self.node.name()))

    def check(self):
        while not self.events.empty():
            self.tiled_event(self.events.get())
        while not self.admin_q.empty():
            areas, err = self.admin_q.get()
            if err:
                self.say("The districts did not download (%s)." % err, True)
            elif not areas:
                self.say("OpenStreetMap has no districts inside that place.", True)
            else:
                self.set_districts(areas)
                self.say("%d districts loaded: tick them on the left or click them with the Districts tool." % len(areas))
        while not self.result.empty():
            dst, done, err = self.result.get()
            self.go.setEnabled(self.map.box is not None)
            if err:
                self.say(err, True)
                continue
            try:
                self.m.map_apply(self.node, dst)
            except Exception as e:
                self.say("Downloaded, but the node was not set: %s" % e, True)
                continue
            self.set_step(3)
            self.say("Done: %d features saved to %s and set on %s." % (done[0], dst.replace("\\", "/"), self.node.name()))

    def closeEvent(self, event):
        self.cancel_flag = True  # a running tile download stops after its current tile
        self.poll.stop()
        self.map.timer.stop()
        super().closeEvent(event)


def onCreateInterface():
    return MapPanel()
