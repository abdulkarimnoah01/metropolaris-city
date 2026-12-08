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
    """Slippy map: wheel zooms, right or middle drag pans, left drag selects the area. With a big map loaded (set_tiled) the left
    button edits the green Detail Area instead: drag inside it to move it by whole tiles, drag outside to draw a new one."""
    selected = QtCore.Signal()
    detail_changed = QtCore.Signal()

    def __init__(self):
        super().__init__()
        self.setMinimumSize(640, 480)
        self.setMouseTracking(True)
        self.center, self.zoom = (0.0, 20.0), 3  # lon, lat of the view centre
        self.tiles, self.asked, self.jobs, self.done = {}, set(), queue.Queue(), queue.Queue()
        self.box = None  # selection: (s, w, n, e)
        self.index, self.detail, self.limit = None, None, DETAIL_LIMIT  # 1.35 a big map: its index, the Detail Area (tile rectangle), the limit
        self.mode = "select"  # "detail": a big map is loaded and the left button edits the Detail Area
        self.drag = None  # ('pan' | 'sel' | 'move' | 'draw', start screen point, start value)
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
        if self.index is not None:  # a big map: its tiles, and the Detail Area in green
            p.setPen(QtGui.QPen(QtGui.QColor(60, 60, 60, 90), 1))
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
        pt = ev.position().toPoint() if hasattr(ev, "position") else ev.pos()
        if ev.button() == QtCore.Qt.LeftButton and self.mode == "detail":
            tile = self.tile_at(pt)
            if tile is not None:
                inside = self.detail and self.detail[0] <= tile[0] <= self.detail[2] and self.detail[1] <= tile[1] <= self.detail[3]
                self.drag = ("move" if inside else "draw", pt, (tile, self.detail))
            return
        if ev.button() == QtCore.Qt.LeftButton:
            self.drag = ("sel", pt, None)
        else:
            self.drag = ("pan", pt, self.center)

    def mouseMoveEvent(self, ev):
        if not self.drag:
            return
        pt = ev.position().toPoint() if hasattr(ev, "position") else ev.pos()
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
        self.map.detail_changed.connect(self.on_detail)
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
        self.detail_label.setStyleSheet("color:#2d7d46")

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
            self.detail_label.setText("Drag a rectangle to select a new area to download.")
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
        if max(w, h) > MAX_MAP_M:  # 1.35: past the big map limit
            self.size.setText("Selected: %.0f km x %.0f km. That is too big: at most %d km on a side." % (w / 1000, h / 1000, MAX_MAP_M / 1000))
            self.size.setStyleSheet("color:#c0392b")
            self.go.setEnabled(False)
        elif max(w, h) > MAX_SIDE_M:  # a big map: downloaded in tiles, the generator builds a Detail Area of it in full
            n = len(split_box(self.map.box))
            self.size.setText("Selected: %.1f km x %.1f km, a big map: %d tiles of %d km, downloaded one after the other (about %d minutes). "
                              "The finished tiles are kept if you cancel." % (w / 1000, h / 1000, n, TILE_M / 1000, max(1, round(n * 8 / 60))))
            self.size.setStyleSheet("color:#b9770e")
            self.go.setEnabled(w > 50 and h > 50 and not getattr(self, "busy", False))  # not while a download runs: a second one would race it
        else:
            self.size.setText("Selected: about %d m x %d m" % (w, h))
            self.size.setStyleSheet("color:#2d7d46")
            self.go.setEnabled(w > 50 and h > 50 and not getattr(self, "busy", False))

    def download(self):
        node = self._node()
        if node is None:
            self.say("Select the Metropolaris node first (or open this window from its Plan tab).", True)
            return
        box, name = self.map.box, self.name
        if max(bbox_size_m(*box)) > MAX_SIDE_M:
            return self.download_tiled(box, name)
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

    def download_tiled(self, box, name):
        """1.35: a big map in tiles, into <hip folder>/maps/<name>_<box hash>/ (the same selection: the same folder, so a second press
        resumes it). The thread reports through self.events; check() collects it."""
        import hashlib
        folder = os.path.join(hou.text.expandString("$HIP"), "maps", "%s_%s" % (name, hashlib.md5(repr(box).encode()).hexdigest()[:6]))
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
                self.events.put(("done", folder, import_tiled(box, folder, progress=progress, cancel=stop), None))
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
        self.say("Done: %d tiles, %d buildings, saved in %s and set on %s (Detail Area on)." % (
            done, sum(t["buildings"] for t in index["tiles"]), folder.replace("\\", "/"), self.node.name()))

    def check(self):
        while not self.events.empty():
            self.tiled_event(self.events.get())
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
        self.cancel_flag = True  # a running tile download stops after its current tile
        self.poll.stop()
        self.map.timer.stop()
        super().closeEvent(event)


def onCreateInterface():
    return MapPanel()
