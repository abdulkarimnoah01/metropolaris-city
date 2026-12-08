"""The Map window (1.31): find a place on an OpenStreetMap map, drag a rectangle over the part you want, press one button:
the streets, buildings, parks and water of that rectangle are downloaded, saved as a GeoJSON beside the scene
(<hip folder>/maps/<name>.geojson) and set on the city node (Plan = None, GIS File = that file).

HDA section MapPanel.py: the build puts PANEL_HEADER and src/osm_import.py in front of this file, so its functions
(tile_xy, lonlat_of, geocode, import_area, bbox_size_m, MAX_SIDE_M, ...) are in this namespace. Map (c) OpenStreetMap
contributors. Tiles go to tile.openstreetmap.org with a user agent, are cached on disk and only the visible ones are
asked for (the public tile servers are for light use)."""
import queue
import tempfile
import threading

TILE = 256
CACHE_DIR = os.path.join(tempfile.gettempdir(), "metropolaris_tiles")


class TileMap(QtWidgets.QWidget):
    """Slippy map: wheel zooms, right or middle drag pans, left drag selects the area."""
    selected = QtCore.Signal()

    def __init__(self):
        super().__init__()
        self.setMinimumSize(640, 480)
        self.setMouseTracking(True)
        self.center, self.zoom = (0.0, 20.0), 3  # lon, lat of the view centre
        self.tiles, self.asked, self.jobs, self.done = {}, set(), queue.Queue(), queue.Queue()
        self.box = None  # selection: (s, w, n, e)
        self.drag = None  # ('pan' | 'sel', start screen point, start value)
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

    def paintEvent(self, event):
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), QtGui.QColor(220, 225, 228))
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
        if self.box:
            s, w, nn, e = self.box
            a, b = self.to_screen(w, nn), self.to_screen(e, s)
            r = QtCore.QRectF(a, b).normalized()
            p.fillRect(r, QtGui.QColor(255, 120, 0, 60))
            p.setPen(QtGui.QPen(QtGui.QColor(230, 90, 0), 2))
            p.drawRect(r)
        p.setPen(QtGui.QColor(60, 60, 60))
        p.fillRect(QtCore.QRect(self.width() - 205, self.height() - 18, 205, 18), QtGui.QColor(255, 255, 255, 200))
        p.drawText(self.width() - 200, self.height() - 5, "%s OpenStreetMap contributors" % chr(169))  # chr: a literal non-ASCII character breaks Houdini's panel loader

    # --- mouse
    def mousePressEvent(self, ev):
        if ev.button() == QtCore.Qt.LeftButton:
            self.drag = ("sel", ev.position().toPoint() if hasattr(ev, "position") else ev.pos(), None)
        else:
            self.drag = ("pan", ev.position().toPoint() if hasattr(ev, "position") else ev.pos(), self.center)

    def mouseMoveEvent(self, ev):
        if not self.drag:
            return
        pt = ev.position().toPoint() if hasattr(ev, "position") else ev.pos()
        kind, start, val = self.drag
        if kind == "pan":
            sx, sy = tile_xy(val[1], val[0], self.zoom)
            self.center = lonlat_of(sx - (pt.x() - start.x()) / TILE, sy - (pt.y() - start.y()) / TILE, self.zoom)
        else:
            (w, n), (e, s) = self.to_lonlat(start), self.to_lonlat(pt)
            self.box = (min(s, n), min(w, e), max(s, n), max(w, e))
            self.selected.emit()
        self.update()

    def mouseReleaseEvent(self, ev):
        self.drag = None

    def wheelEvent(self, ev):
        pt = ev.position().toPoint() if hasattr(ev, "position") else ev.pos()
        before = self.to_lonlat(pt)
        self.zoom = max(3, min(18, self.zoom + (1 if ev.angleDelta().y() > 0 else -1)))
        after = self.to_lonlat(pt)  # keep the point under the cursor where it was
        self.center = (self.center[0] + before[0] - after[0], self.center[1] + before[1] - after[1])
        self.update()


class MapPanel(QtWidgets.QWidget):
    """The Map window, bound to one city node (open_map binds it; else the selected city node)."""

    def __init__(self, node=None):
        super().__init__()
        self.node, self.m, self.name, self.result = None, None, "map", queue.Queue()
        root = QtWidgets.QVBoxLayout(self)
        top = QtWidgets.QHBoxLayout()
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText("Type a city or place, for example Osaka or Brooklyn Bridge, then press Enter")
        self.found = QtWidgets.QComboBox()
        self.found.setMinimumWidth(240)
        top.addWidget(self.search, 2)
        top.addWidget(self.found, 1)
        root.addLayout(top)
        self.map = TileMap()
        root.addWidget(self.map, 1)
        self.hint = QtWidgets.QLabel("1. Search a place   2. Drag a rectangle over the part you want (left mouse button)   "
                                     "Move the map: right mouse button.  Zoom: mouse wheel.")
        self.hint.setWordWrap(True)
        root.addWidget(self.hint)
        bottom = QtWidgets.QHBoxLayout()
        self.size = QtWidgets.QLabel("No area selected yet.")
        self.go = QtWidgets.QPushButton("Download And Use This Area")
        self.go.setStyleSheet("QPushButton{padding:10px 18px;font-size:14px}")
        self.go.setToolTip("Downloads the streets, buildings, parks and water of the rectangle from OpenStreetMap and sets "
                           "them on the city node (Plan = None, GIS File). Press Reload Geometry afterwards if the city "
                           "does not update.")
        self.go.setEnabled(False)
        bottom.addWidget(self.size, 1)
        bottom.addWidget(self.go)
        root.addLayout(bottom)
        self.status = QtWidgets.QLabel("")
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        self.search.returnPressed.connect(self.do_search)
        self.found.activated.connect(self.pick_result)
        self.map.selected.connect(self.on_selected)
        self.go.clicked.connect(self.download)
        self.poll = QtCore.QTimer(self)
        self.poll.timeout.connect(self.check)
        self.poll.start(200)
        self.hits = []
        if node is not None:
            self.bind(node)

    def bind(self, node):
        self.node = node
        self.m = node.hdaModule()

    def _node(self):
        if self.node is None:
            sel = [n for n in hou.selectedNodes() if n.type().name().startswith("metropolaris::city::")]
            if sel:
                self.bind(sel[0])
        return self.node

    def say(self, text, bad=False):
        self.status.setStyleSheet("color:%s" % ("#c0392b" if bad else "#2d7d46"))
        self.status.setText(text)

    def do_search(self):
        text = self.search.text().strip()
        if not text:
            return
        self.say("Searching...")
        QtWidgets.QApplication.processEvents()
        try:
            self.hits = geocode(text)
        except Exception as e:
            self.say("The place search did not answer (%s). Check the internet connection." % e, True)
            return
        self.found.clear()
        self.found.addItems([h[0] for h in self.hits])
        if not self.hits:
            self.say("Nothing found. Try another name.", True)
            return
        self.say("")
        self.pick_result(0)

    def pick_result(self, i):
        name, box = self.hits[i]
        self.name = safe_name(name.split(",")[0])
        self.map.look_at(box)

    def on_selected(self):
        w, h = bbox_size_m(*self.map.box)
        big = max(w, h) > MAX_SIDE_M
        self.size.setText("Selected: about %d m x %d m%s" % (w, h, "   (large: slow to download and to build; 1 to 2 km is comfortable)"
                                                            if big else ""))
        self.size.setStyleSheet("color:%s" % ("#c0392b" if big else "#2d7d46"))
        self.go.setEnabled(max(w, h) <= 6 * MAX_SIDE_M and w > 50 and h > 50)

    def download(self):
        node = self._node()
        if node is None:
            self.say("Select the Metropolaris node first (or open this window from its Plan tab).", True)
            return
        box, name = self.map.box, self.name
        hipdir = hou.text.expandString("$HIP")
        dst = os.path.join(hipdir, "maps", "%s_%d.geojson" % (name, int(time.time()) % 100000))
        self.go.setEnabled(False)
        self.say("Downloading from OpenStreetMap... this can take a minute.")

        def work():
            try:
                self.result.put((dst, import_area(box, dst), None))
            except Exception as e:
                self.result.put((dst, None, str(e)))
        threading.Thread(target=work, daemon=True).start()

    def check(self):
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
            self.say("Done: %d features saved to %s and set on %s." % (done[0], dst.replace("\\", "/"), self.node.name()))

    def closeEvent(self, event):
        self.poll.stop()
        self.map.timer.stop()
        super().closeEvent(event)


def onCreateInterface():
    return MapPanel()
