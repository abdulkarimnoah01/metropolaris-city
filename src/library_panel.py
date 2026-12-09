
# ---- Asset Library panel (src/library_panel.py), ported from Arraytron's: the library of src/metropolaris_library.py as
# a section of the city node's Parameters pane, above the node's own parameters (hou.qt.ParmDialog). A category selector
# (1.27: the fixed categories, a district colour chip each), a search box, a table (thumbnail, name, category, type, tags,
# where Deploy places it, file: edit in place, sort by a column, bulk-edit the selected rows) or a grid of thumbnails,
# import buttons (Asset Catalog, USD files, a folder) and the Deploy row (Match / Refill, Deploy, what is deployed). Drag
# USD files onto the view; right-click an asset. Drag a building asset out onto a building in the viewport to replace it.
# The builder prepends the Qt imports and src/metropolaris_library.py; the section runs as a Python Panel registered with
# showInParametersPane for the city type (install_parm_panel in src/metropolaris.py).
THUMB = 64
THUMB_VERSION = 1  # the thumbnail renderer: an asset it could not draw is tried again after an upgrade of it
# Metropolaris Building exports name their prims by material; a colour per material makes the thumbnails readable
PART_COLORS = {'glass': (.35, .5, .62), 'roof': (.32, .32, .34), 'metal': (.5, .52, .55), 'frame': (.4, .4, .42),
               'trim': (.82, .8, .74), 'shop': (.7, .45, .3), 'door': (.35, .25, .18), 'sign': (.85, .3, .3),
               'awning': (.75, .3, .25), 'wood': (.55, .4, .25), 'wall': (.78, .72, .62)}
_open = [True]  # the section's open state, kept while Houdini runs
_thumbs = [False]  # the thumbnail grid instead of the table
ROW_THUMB = 32
COLUMNS = ('', 'Name', 'Category', 'Type', 'Tags', 'Placed As', 'File')
NEW_ITEM = '\x00new'  # the data of the New category... / New type... menu items
ASSET_MIME = 'application/x-metropolaris-asset'  # the drag onto a building: the asset files, one per line (src/city_state.py)


def _placeholder_icon(asset):
    """A tile coloured by the category with the first letter of the name, for an asset without a thumbnail."""
    pixmap = QtGui.QPixmap(THUMB, THUMB)
    pixmap.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(pixmap)
    painter.setRenderHint(QtGui.QPainter.Antialiasing)
    hue = (sum(ord(ch) for ch in asset.get('category', '')) * 37) % 360
    painter.setBrush(QtGui.QColor.fromHsv(hue, 90, 110))
    painter.setPen(QtGui.QColor.fromHsv(hue, 120, 170))
    painter.drawRoundedRect(2, 2, THUMB - 4, THUMB - 4, 9, 9)
    painter.setPen(QtGui.QColor(245, 245, 245))
    font = painter.font()
    font.setPixelSize(30)
    font.setBold(True)
    painter.setFont(font)
    painter.drawText(QtCore.QRect(0, 0, THUMB, THUMB), QtCore.Qt.AlignCenter, (asset['name'][:1] or '?').upper())
    painter.end()
    return QtGui.QIcon(pixmap)


def render_usd_thumbnail(file_path, size=128):
    """A small software render of a USD file's meshes and cubes (flat shaded, three-quarter view from the front) as a
    QImage; no renderer needed. None when there is nothing to draw."""
    import math
    from pxr import Usd, UsdGeom, Gf
    stage = Usd.Stage.Open(file_path, Usd.Stage.LoadAll)
    cache = UsdGeom.XformCache()
    triangles = []  # (three world points, colour)
    for prim in stage.Traverse():
        if not prim.IsA(UsdGeom.Gprim) or UsdGeom.Imageable(prim).ComputePurpose() not in ('default', 'render'):
            continue
        matrix = cache.GetLocalToWorldTransform(prim)
        name = prim.GetName().lower()
        color = next((c for k, c in PART_COLORS.items() if k in name), (.7, .68, .62))
        shown = UsdGeom.Gprim(prim).GetDisplayColorAttr().Get()
        if shown and not any(k in name for k in PART_COLORS):
            color = tuple(float(v) for v in shown[0])
        if prim.IsA(UsdGeom.Mesh):
            mesh = UsdGeom.Mesh(prim)
            world = [matrix.Transform(Gf.Vec3d(p)) for p in (mesh.GetPointsAttr().Get() or [])]
            indices = mesh.GetFaceVertexIndicesAttr().Get() or []
            at = 0
            for count in mesh.GetFaceVertexCountsAttr().Get() or []:
                face = indices[at:at + count]
                at += count
                for k in range(1, count - 1):
                    triangles.append(((world[face[0]], world[face[k]], world[face[k + 1]]), color))
        elif prim.IsA(UsdGeom.Cube):
            h = float(UsdGeom.Cube(prim).GetSizeAttr().Get() or 2.0) * 0.5
            c = [matrix.Transform(Gf.Vec3d(x * h, y * h, z * h)) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
            for a, b, cc, d in ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)):
                triangles += [((c[a], c[b], c[cc]), color), ((c[a], c[cc], c[d]), color)]
    if not triangles:
        return None
    if len(triangles) > 30000:  # shortcut: thins very heavy models (small holes in the thumbnail); fine at 128 px
        triangles = triangles[::len(triangles) // 30000 + 1]
    yaw, pitch = math.radians(-35.0), math.radians(20.0)  # front (+Z) and a bit of the east side, from slightly above
    cy, sy, cp, sp = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)

    def view(p):
        x, y, z = p[0] * cy - p[2] * sy, p[1], p[0] * sy + p[2] * cy
        return x, y * cp - z * sp, y * sp + z * cp  # screen x, screen y (up), depth (larger = nearer)

    projected = [([view(p) for p in tri], color) for tri, color in triangles]
    xs = [q[0] for tri, _ in projected for q in tri]
    ys = [q[1] for tri, _ in projected for q in tri]
    scale = (size - 14) / max(max(xs) - min(xs), max(ys) - min(ys), 1e-9)
    ox = (size - (max(xs) - min(xs)) * scale) / 2.0 - min(xs) * scale
    oy = (size + (max(ys) - min(ys)) * scale) / 2.0 + min(ys) * scale
    image = QtGui.QImage(size, size, QtGui.QImage.Format_ARGB32)
    image.fill(QtGui.QColor(44, 48, 56))
    painter = QtGui.QPainter(image)
    painter.setRenderHint(QtGui.QPainter.Antialiasing)
    painter.setPen(QtCore.Qt.NoPen)
    light = (0.45, 0.75, 0.5)
    for tri, color in sorted(projected, key=lambda t: sum(q[2] for q in t[0])):
        a, b, c = tri
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        shade = 0.35 + 0.65 * abs((nx * light[0] + ny * light[1] + nz * light[2]) / (math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0))
        painter.setBrush(QtGui.QColor(*[min(255, int(v * 255 * shade)) for v in color]))
        painter.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(q[0] * scale + ox, oy - q[1] * scale) for q in tri]))
    painter.end()
    return image


def _exec(widget, *args):
    return widget.exec_(*args) if hasattr(widget, 'exec_') else widget.exec(*args)


class GalleryDialog(QtWidgets.QDialog):
    """Pick USD assets of the Solaris Asset Catalog (Asset Gallery) and import them under a category."""
    def __init__(self, data, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Import from the Asset Catalog')
        self.resize(560, 420)
        self.assets = []
        layout = QtWidgets.QVBoxLayout(self)
        self.info = QtWidgets.QLabel('')
        layout.addWidget(self.info)
        self.grid = QtWidgets.QListWidget()
        self.grid.setViewMode(QtWidgets.QListView.IconMode)
        self.grid.setIconSize(QtCore.QSize(THUMB, THUMB))
        self.grid.setResizeMode(QtWidgets.QListView.Adjust)
        self.grid.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.grid.setGridSize(QtCore.QSize(THUMB + 30, THUMB + 34))
        self.grid.setWordWrap(True)
        layout.addWidget(self.grid, 1)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel('Category'))
        self.category = QtWidgets.QComboBox()
        self.category.addItems(list(CATEGORIES))
        row.addWidget(self.category, 1)
        for text, slot in (('Import selected', self.accept), ('Cancel', self.reject)):
            button = QtWidgets.QPushButton(text)
            button.clicked.connect(slot)
            row.addWidget(button)
        layout.addLayout(row)
        try:
            source = hou.ui.sharedAssetGalleryDataSource(None)
            self.assets = gallery_assets(source) if source is not None else []
        except Exception as error:
            self.info.setText('The Asset Catalog could not be read (%s).' % error)
            return
        self.info.setText('%d USD assets in the Asset Catalog. Select the ones to import (Ctrl / Shift for several).' % len(self.assets)
                          if self.assets else 'The Asset Catalog has no USD assets yet. Add some in the Asset Catalog pane, or use USD Files.')
        for asset in self.assets:
            pixmap = QtGui.QPixmap()
            icon = QtGui.QIcon(pixmap) if asset['thumb'] and pixmap.loadFromData(bytes(asset['thumb'])) else _placeholder_icon(asset)
            item = QtWidgets.QListWidgetItem(icon, asset['name'])
            item.setData(QtCore.Qt.UserRole, asset['id'])
            self.grid.addItem(item)

    def chosen(self):
        return {item.data(QtCore.Qt.UserRole) for item in self.grid.selectedItems()}


class LibraryPanel(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.node = None
        self.data = load_library()
        self._dirty = False
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(4, 2, 4, 2)
        outer.setSpacing(3)
        self.toggle = QtWidgets.QToolButton()
        self.toggle.setCheckable(True)
        self.toggle.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        self.toggle.setAutoRaise(True)
        self.toggle.toggled.connect(self.on_toggle)
        outer.addWidget(self.toggle)
        self.body = QtWidgets.QWidget()
        outer.addWidget(self.body)
        body = QtWidgets.QVBoxLayout(self.body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(3)
        top = QtWidgets.QHBoxLayout()
        self.category = QtWidgets.QComboBox()
        self.category.currentIndexChanged.connect(self.refresh_list)
        top.addWidget(self.category, 1)
        body.addLayout(top)
        find = QtWidgets.QHBoxLayout()
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText('Search name or tag')
        self.search.textChanged.connect(self.refresh_list)
        find.addWidget(self.search, 1)
        self.thumbs = QtWidgets.QToolButton()
        self.thumbs.setText('Thumbnails')
        self.thumbs.setCheckable(True)
        self.thumbs.setToolTip('Show the assets as a grid of thumbnails instead of the table')
        self.thumbs.toggled.connect(self.show_view)
        find.addWidget(self.thumbs)
        body.addLayout(find)
        self.table = QtWidgets.QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.DoubleClicked | QtWidgets.QAbstractItemView.EditKeyPressed
                                   | QtWidgets.QAbstractItemView.AnyKeyPressed)
        self.table.setIconSize(QtCore.QSize(ROW_THUMB, ROW_THUMB))
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(ROW_THUMB + 4)
        self.table.horizontalHeader().setStretchLastSection(True)
        for col, width in enumerate((ROW_THUMB + 8, 150, 110, 80, 150, 150)):
            self.table.setColumnWidth(col, width)
        self.table.setMinimumHeight(140)
        self.table.setAcceptDrops(True)
        self.table.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.context_menu)
        self.table.itemChanged.connect(self.cell_edited)
        self.table.dragEnterEvent = self._drag_enter
        self.table.dragMoveEvent = self._drag_enter
        self.table.dropEvent = self._drop
        body.addWidget(self.table, 1)
        self.grid = QtWidgets.QListWidget()
        self.grid.setViewMode(QtWidgets.QListView.IconMode)
        self.grid.setIconSize(QtCore.QSize(THUMB, THUMB))
        self.grid.setResizeMode(QtWidgets.QListView.Adjust)
        self.grid.setMovement(QtWidgets.QListView.Static)
        self.grid.setGridSize(QtCore.QSize(THUMB + 26, THUMB + 32))
        self.grid.setWordWrap(True)
        self.grid.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.grid.setMinimumHeight(THUMB + 40)
        self.grid.setAcceptDrops(True)
        self.grid.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self.context_menu)
        self.grid.dragEnterEvent = self._drag_enter
        self.grid.dragMoveEvent = self._drag_enter
        self.grid.dropEvent = self._drop
        body.addWidget(self.grid, 1)
        for view in (self.table, self.grid):  # Deploy Asset: drag an asset onto a building in the viewport
            view.setDragEnabled(True)
            view.startDrag = self.start_drag
        sel = QtWidgets.QHBoxLayout()  # 1.34: Category and Type menus that always act on the selected assets
        self.sel_cat, self.sel_type = QtWidgets.QComboBox(), QtWidgets.QComboBox()
        self.sel_cat.setToolTip('Set the category of every selected asset (table or thumbnails)')
        self.sel_type.setToolTip('Set the type of every selected asset: the types all their categories allow')
        sel.addWidget(self.sel_cat, 1)
        sel.addWidget(self.sel_type, 1)
        self.sel_cat.activated.connect(self.sel_category_picked)
        self.sel_type.activated.connect(self.sel_type_picked)
        body.addLayout(sel)
        for view in (self.table, self.grid):
            view.itemSelectionChanged.connect(self.selection_menus)
        bulk = QtWidgets.QHBoxLayout()  # the selected rows at once
        self.tag_edit = QtWidgets.QLineEdit()
        self.tag_edit.setPlaceholderText('tag, e.g. brick, pre-war, glass')
        self.tag_edit.setToolTip('Tags to add to or remove from the selected assets (comma separated). Tags are labels for '
                                 'search; the category and Type decide where Deploy places an asset (the Placed As column).')
        self.tag_edit.returnPressed.connect(lambda: self.bulk_tags(True))
        bulk.addWidget(self.tag_edit, 1)
        for text, add in (('Add Tag', True), ('Remove Tag', False)):
            button = QtWidgets.QPushButton(text)
            button.clicked.connect(lambda checked=False, add=add: self.bulk_tags(add))
            bulk.addWidget(button)
        body.addLayout(bulk)
        buttons = QtWidgets.QHBoxLayout()
        for text, tip, slot in (('Asset Catalog...', 'Import assets from the Solaris Asset Catalog (Asset Gallery)', self.import_gallery_dialog),
                                ('USD Files...', 'Add USD files to the library', self.import_files_dialog),
                                ('Folder...', 'Add every USD file under a folder to the library', self.import_folder_dialog)):
            button = QtWidgets.QPushButton(text)
            button.setToolTip(tip)
            button.clicked.connect(slot)
            buttons.addWidget(button)
        body.addLayout(buttons)
        deploy = QtWidgets.QHBoxLayout()  # 1.27: the Library's assets into the city
        self.deploy_mode = QtWidgets.QComboBox()
        self.deploy_mode.addItem('Match', 'match')
        self.deploy_mode.addItem('Refill', 'refill')
        self.deploy_mode.setToolTip('Match: every building takes the closest asset of its district and type, stretched to '
                                    'fit. Refill: street rows are re-cut to the assets\' own widths (Lots = Frontage Rows; '
                                    'blocks with edited buildings keep theirs).')
        deploy.addWidget(self.deploy_mode)
        self.deploy_btn = QtWidgets.QPushButton('Deploy')
        self.deploy_btn.setToolTip('Save the Library into this node (a snapshot) and place the assets in their districts')
        self.deploy_btn.clicked.connect(self.deploy)
        deploy.addWidget(self.deploy_btn)
        self.deploy_info = QtWidgets.QLabel('')
        self.deploy_info.setWordWrap(True)
        deploy.addWidget(self.deploy_info, 1)
        body.addLayout(deploy)
        self.status = QtWidgets.QLabel('')
        self.status.setStyleSheet('color: #9aa4b2;')
        body.addWidget(self.status)
        self.thumbs.setChecked(_thumbs[0])
        self.show_view(_thumbs[0])
        self.toggle.setChecked(_open[0])
        self.on_toggle(_open[0])

    # ---- data
    def save(self):
        try:
            save_library(self.data)
        except OSError as error:
            self.say('Could not save the library: %s' % error)
            return
        try:  # Place Tagged Assets reads the library when the node cooks: cook again to follow the edit
            if self.node is not None and self.node.evalParm('tags_on') and self.node.evalParm('tags_library'):
                self.node.cook(force=True)
        except Exception:  # an older node without the parameters, or a deleted node
            pass
        self.show_deploy()

    def say(self, text):
        self.status.setText(text)

    def current_category(self):
        index = self.category.currentIndex()
        return None if index <= 0 else self.category.itemData(index)

    def reload_categories(self, select=None):
        self.category.blockSignals(True)
        self.category.clear()
        self.category.addItem('All (%d)' % len(self.data['assets']), None)
        held = {a.get('category') or UNCATEGORIZED for a in self.data['assets']}
        names = all_categories(self.data) + sorted(held - set(all_categories(self.data)) - {UNCATEGORIZED})  # older categories, never placed
        if UNCATEGORIZED in held:
            names.append(UNCATEGORIZED)
        for name in names:
            self.category.addItem(self.chip(name), '%s (%d)' % (name, sum(1 for a in self.data['assets'] if a.get('category') == name)), name)
        self.category.setCurrentIndex(next((i for i in range(self.category.count()) if select and self.category.itemData(i) == select), 0))
        self.category.blockSignals(False)
        self.refresh_list()

    def refresh_list(self, *args):
        self.grid.clear()
        assets = query_assets(self.data, self.current_category(), self.search.text())
        self.fill_table(assets)
        for asset in assets:
            item = QtWidgets.QListWidgetItem(self.icon_for(asset), asset['name'])
            item.setData(QtCore.Qt.UserRole, asset['id'])
            item.setToolTip('%s\n%s\nCategory: %s%s' % (asset['name'], asset['file'], asset.get('category', ''),
                                                        ('\nTags: ' + ', '.join(asset['tags'])) if asset.get('tags') else ''))
            self.grid.addItem(item)
        if self._dirty:
            self._dirty = False
            self.save()
        self.toggle.setText('ASSET LIBRARY   %d' % len(self.data['assets']))
        self.selection_menus()

    def selection_menus(self):
        """1.34: refill the Category and Type menus above the table for the selected assets (disabled with none selected)."""
        if not hasattr(self, 'sel_type'):  # the category menu refilled the list while the panel was still being built
            return
        assets = self.selected_assets()
        for box in (self.sel_cat, self.sel_type):
            box.blockSignals(True)
            box.clear()
            box.setEnabled(bool(assets))
        self.sel_cat.addItem('Set category...', None)
        self.sel_type.addItem('Set type...', None)
        if assets:
            for name in all_categories(self.data):
                self.sel_cat.addItem(self.chip(name), name, name)
            self.sel_cat.addItem('New category...', NEW_ITEM)
            for typ in common_types(self.data, assets):
                self.sel_type.addItem(typ, typ)
            if len({a.get('category') for a in assets}) == 1:  # a new type belongs to one category
                self.sel_type.addItem('New type...', NEW_ITEM)
        for box in (self.sel_cat, self.sel_type):
            box.blockSignals(False)

    def sel_category_picked(self, index):
        value = self.sel_cat.itemData(index)
        if value is not None:
            self.category_picked(None, value)

    def sel_type_picked(self, index):
        value = self.sel_type.itemData(index)
        if value is not None:
            self.type_picked(None, value, self.sel_type.itemText(index))

    def make_thumbnail(self, asset):
        """Render a thumbnail once into the library's thumbs folder (a file that cannot be drawn is marked nothumb)."""
        try:
            image = render_usd_thumbnail(asset['file'])
            relative = 'thumbs/%s.png' % asset['id']
            if image is not None:
                os.makedirs(os.path.join(library_dir(), 'thumbs'), exist_ok=True)
                if image.save(os.path.join(library_dir(), relative)):
                    asset['thumb'] = relative
            if not asset.get('thumb'):
                asset['nothumb'] = THUMB_VERSION
        except Exception:
            asset['nothumb'] = THUMB_VERSION
        self._dirty = True

    def icon_for(self, asset):
        if not asset.get('thumb') and os.path.isfile(asset['file']) and int(asset.get('nothumb') or 0) < THUMB_VERSION:
            self.make_thumbnail(asset)
        if asset.get('thumb') and os.path.exists(os.path.join(library_dir(), asset['thumb'])):
            return QtGui.QIcon(os.path.join(library_dir(), asset['thumb']))
        return _placeholder_icon(asset)

    def chip(self, category):
        """1.27: a category's colour chip: the node's district colour (zone_color_<district>), grey otherwise."""
        name = category_name(category, self.data)
        colour = QtGui.QColor.fromRgbF(*category_color(name, self.data)) if name else QtGui.QColor(110, 110, 110)  # 1.33: a added category has its own
        district = (name or '').lower()
        try:
            t = self.node.parmTuple('zone_color_' + district) if district in DISTRICTS else None
            if t is not None:
                colour = QtGui.QColor.fromRgbF(*t.eval())
        except Exception:  # no node, or a deleted one
            pass
        pix = QtGui.QPixmap(12, 12)
        pix.fill(colour)
        return QtGui.QIcon(pix)

    def placed_as(self, asset):
        """1.27: where Deploy places the asset (asset_placement): '<District>: <type>', 'Street: <kind>' or 'Other: not placed'."""
        where, typ = asset_placement(asset)
        if where is None:
            return 'Other: not placed'
        if where == 'street':
            return 'Street: %s' % (typ or 'pick a kind (not placed)')
        return '%s: %s' % (where.title(), typ or 'any type')

    def fill_table(self, assets):
        table = self.table
        table.blockSignals(True)
        table.setSortingEnabled(False)
        table.setRowCount(0)  # drops the rows' Type menus too
        table.setRowCount(len(assets))
        for row, asset in enumerate(assets):
            icon = QtWidgets.QTableWidgetItem(self.icon_for(asset), '')
            icon.setFlags(icon.flags() & ~QtCore.Qt.ItemIsEditable)
            icon.setData(QtCore.Qt.UserRole, asset['id'])
            cells = [icon]
            typ = asset_placement(asset)[1] or ''
            for col, text in enumerate((asset['name'], asset.get('category', ''), typ, ', '.join(asset.get('tags', ())),
                                        self.placed_as(asset), os.path.basename(asset['file'])), 1):
                item = QtWidgets.QTableWidgetItem(text)
                item.setData(QtCore.Qt.UserRole, asset['id'])
                if col in (2, 3, 5, 6):  # 1.33: Category and Type are menus
                    item.setFlags(item.flags() & ~QtCore.Qt.ItemIsEditable)
                    item.setForeground(QtGui.QColor(160, 170, 182))
                if col == 6:
                    item.setToolTip(asset['file'])
                cells.append(item)
            for col, item in enumerate(cells):
                table.setItem(row, col, item)
            table.setCellWidget(row, 2, self.category_box(asset))
            if category_name(asset.get('category'), self.data):  # 1.27: the types (kinds) the category allows; 1.33: and the ones added
                table.setCellWidget(row, 3, self.type_box(asset))
        table.setSortingEnabled(True)
        table.blockSignals(False)

    def cell_edited(self, item):
        """A Name or Tags cell edited in place (Category and Type are menus: category_box, type_box)."""
        asset = find_asset(self.data, item.data(QtCore.Qt.UserRole))
        column = COLUMNS[item.column()]
        if asset is None or column not in ('Name', 'Tags'):
            return
        text = item.text().strip()
        if column == 'Name':
            set_asset(self.data, asset['id'], name=text)
        else:
            set_asset(self.data, asset['id'], tags=re.split(r'[,;]+', text))
        self.save()
        QtCore.QTimer.singleShot(0, lambda: self.reload_categories(self.current_category()))  # not inside the edit signal

    def category_box(self, asset):
        """1.33: a row's Category menu: the districts (their colour), Street Dressing, Other, the categories added, then New category..."""
        box = QtWidgets.QComboBox()
        names = all_categories(self.data)
        current = asset.get('category') or UNCATEGORIZED
        if current not in names:  # Uncategorized or an older category: shown until another one is chosen
            names = [current] + names
        for name in names:
            box.addItem(self.chip(name), name, name)
        box.addItem('New category...', NEW_ITEM)
        box.setCurrentIndex(names.index(current))
        box.setToolTip('Where Deploy places the asset: a district, Street Dressing or Other. Applies to every selected row.')
        box.wheelEvent = lambda event: event.ignore()  # the wheel scrolls the table, never changes a category
        box.activated.connect(lambda index, i=asset['id'], box=box: self.category_picked(i, box.itemData(index)))
        return box

    def type_box(self, asset):
        """1.27 / 1.33: a row's Type menu: what the category allows, then New type... (applies to every selected row)."""
        box = QtWidgets.QComboBox()
        box.addItems([''] + list(allowed_types(asset.get('category'), self.data)))
        box.addItem('New type...', NEW_ITEM)
        box.setCurrentText(asset.get('type') or asset_placement(asset)[1] or '')
        box.setToolTip('The building type (Street Dressing: the kind) Deploy places the asset as. Applies to every selected row.')
        box.wheelEvent = lambda event: event.ignore()
        box.activated.connect(lambda index, i=asset['id'], box=box: self.type_picked(i, box.itemData(index), box.itemText(index)))
        return box

    def category_picked(self, asset_id, value):
        if value == NEW_ITEM:
            QtCore.QTimer.singleShot(0, lambda: self.new_category(asset_id))  # a dialog, not inside the menu's own signal
        else:
            QtCore.QTimer.singleShot(0, lambda: self.apply_to_selection(asset_id, category=value))

    def type_picked(self, asset_id, value, text):
        if value == NEW_ITEM:
            QtCore.QTimer.singleShot(0, lambda: self.new_type(asset_id))
        else:
            QtCore.QTimer.singleShot(0, lambda: self.apply_to_selection(asset_id, type=text))

    def ask_text(self, title, label):
        """A name from the user, or None."""
        text, ok = QtWidgets.QInputDialog.getText(self, title, label)
        return clean_name(text) if ok and clean_name(text) else None

    def ask_color(self):
        """A colour (r, g, b) from the user, or None."""
        colour = QtWidgets.QColorDialog.getColor(QtGui.QColor(160, 160, 160), self, 'Category colour')
        return (colour.redF(), colour.greenF(), colour.blueF()) if colour.isValid() else None

    def new_category(self, asset_id):
        """1.33: add a category (a label with a colour; Deploy does not place it) and give it to the selected rows."""
        name = self.ask_text('New category', 'Category name')
        colour = self.ask_color() if name else None
        if name and colour is not None:
            try:
                name = add_category(self.data, name, colour)
            except ValueError as error:
                self.say(str(error))
                name = None
            if name:
                return self.apply_to_selection(asset_id, category=name)
        self.refresh_list()  # the menu shows the row's own value again

    def new_type(self, asset_id):
        """1.33: add a type to the row's category (a label: Deploy matches the built-in types only) and give it to the selected rows."""
        asset = find_asset(self.data, asset_id) if asset_id else next(iter(self.selected_assets()), None)  # 1.34: None = the selection
        name = self.ask_text('New type', 'Type name') if asset else None
        if name:
            try:
                name = add_type(self.data, asset.get('category'), name)
            except ValueError as error:
                self.say(str(error))
                name = None
            if name:
                return self.apply_to_selection(asset_id, type=name)
        self.refresh_list()

    def apply_to_selection(self, asset_id, category=None, type=None):
        """1.33: set a category and / or a type on every selected row (only the clicked row when it is not selected), one save."""
        ids = [a['id'] for a in self.selected_assets()]
        if asset_id is not None and asset_id not in ids:
            ids = [asset_id]
        if not ids:
            return self.say('Select assets first.')
        try:
            result = set_assets(self.data, ids, category=category, type=type)
        except ValueError as error:
            self.say(str(error))
            return self.refresh_list()
        self.save()
        skipped = len(result['skipped'])
        self.say('%d changed%s.' % (result['changed'], ', %d skipped (their category does not take that type)' % skipped if skipped else ''))
        self.reload_categories(self.current_category())
        self.reselect(ids)

    def reselect(self, ids):
        """Select the rows (thumbnails) of these asset ids again after the list was rebuilt."""
        ids = set(ids)
        if self.thumbs.isChecked():
            for index in range(self.grid.count()):
                item = self.grid.item(index)
                item.setSelected(item.data(QtCore.Qt.UserRole) in ids)
            return
        for row in range(self.table.rowCount()):
            if self.table.item(row, 0).data(QtCore.Qt.UserRole) in ids:
                self.table.selectionModel().select(self.table.model().index(row, 0),
                                                   QtCore.QItemSelectionModel.Select | QtCore.QItemSelectionModel.Rows)
        self.selection_menus()

    def show_view(self, thumbs):
        _thumbs[0] = thumbs
        self.grid.setVisible(thumbs)
        self.table.setVisible(not thumbs)

    def view(self):
        return self.grid if self.thumbs.isChecked() else self.table

    def selected_assets(self):
        if self.thumbs.isChecked():
            ids = [i.data(QtCore.Qt.UserRole) for i in self.grid.selectedItems()]
        else:
            ids = [self.table.item(r.row(), 0).data(QtCore.Qt.UserRole) for r in self.table.selectionModel().selectedRows()]
        return [a for a in (find_asset(self.data, i) for i in ids) if a]

    def start_drag(self, supported=None):
        """Deploy Asset (1.32): drag the selected assets out of the panel; dropped on a building in the viewport, the first
        one replaces it (1.37: dropped on a street asset or a plant, it swaps that item). The viewport must be in the Metropolaris tool, so this enters it (the tool stays as it is)."""
        if self.node is None:
            return self.say('Pick a city node first (select it in the network).')
        try:
            files = getattr(self.node.hdaModule(), 'direct_files', lambda assets: [])(self.selected_assets())  # older versions: none
        except Exception:  # the node was deleted
            return self.say('Pick a city node first (select it in the network).')
        if not files:
            return self.say('Select an asset whose file exists to drag.')
        self.node.hdaModule().interactive_tool(self.node)
        mime = QtCore.QMimeData()
        mime.setData(ASSET_MIME, QtCore.QByteArray('\n'.join(files).encode('utf-8')))
        items = self.grid.selectedItems() if self.thumbs.isChecked() else [self.table.item(r.row(), 0) for r in self.table.selectionModel().selectedRows()]
        drag = QtGui.QDrag(self)
        drag.setMimeData(mime)
        drag.setPixmap(items[0].icon().pixmap(48, 48))
        self.say('Drop on a building, a street asset or a plant in the viewport.')
        (getattr(drag, 'exec', None) or drag.exec_)(QtCore.Qt.CopyAction)  # PySide2 has exec_ only


    def bulk_tags(self, add):
        assets = self.selected_assets()
        words = [clean_name(t).lower() for t in re.split(r'[,;]+', self.tag_edit.text()) if clean_name(t)]
        if not assets or not words:
            return self.say('Select assets and type a tag first.')
        for asset in assets:
            tags = set(asset.get('tags', ()))
            set_asset(self.data, asset['id'], tags=sorted(tags | set(words) if add else tags - set(words)))
        self.save()
        self.refresh_list()
        self.say('%s %s %s %d asset(s).' % ('Added' if add else 'Removed', ', '.join(words), 'to' if add else 'from', len(assets)))

    def set_node(self, node):
        self.node = node
        self.show_deploy()
        if node is not None and self.toggle.isChecked():  # pick up changes made by another node's panel or a script
            # (the open state, not isVisible: a new pane gets its node before its window is shown)
            self.data = load_library()
            self.reload_categories(self.current_category())

    def on_toggle(self, checked):
        _open[0] = checked
        self.body.setVisible(checked)
        self.toggle.setArrowType(QtCore.Qt.DownArrow if checked else QtCore.Qt.RightArrow)
        if checked:
            self.data = load_library()
        self.reload_categories(self.current_category())
        self.fit_splitter()

    def fit_splitter(self):
        """1.26: collapsed, the section is one row and the splitter gives the rest to the parameters (it kept its open
        height before); opened again, it takes back the height it had."""
        split = self.parentWidget()
        if not isinstance(split, QtWidgets.QSplitter):
            return
        sizes = split.sizes()
        row = self.toggle.sizeHint().height() + 4  # the layout's top and bottom margins
        if self.toggle.isChecked():
            self.setMaximumHeight(16777215)  # QWIDGETSIZE_MAX
            h = getattr(self, 'open_height', 420)
        else:
            if sizes and sizes[0] > row + 8:
                self.open_height = sizes[0]
            self.setMaximumHeight(row)
            h = row
        if len(sizes) > 1 and sum(sizes) > 0:
            split.setSizes([h, max(sum(sizes) - h, 100)] + sizes[2:])

    # ---- importing
    def finish_import(self, assets, what):
        self.save()
        self.reload_categories(self.current_category())
        self.say('Imported %d %s into %s.' % (len(assets), what, self.current_category() or 'the library'))

    def import_category(self):
        return category_name(self.current_category(), self.data)  # None for All, Uncategorized and older categories

    def suggest(self):
        """The city HDA's tag suggester (tree, car, house, ... from the file and folder names), or None."""
        try:
            return self.node.type().hdaModule().suggest_tags
        except Exception:
            return None

    def import_gallery_dialog(self):
        dialog = GalleryDialog(self.data, self)
        if _exec(dialog):
            added = import_gallery(self.data, hou.ui.sharedAssetGalleryDataSource(None), dialog.chosen(), category=dialog.category.currentText() or None,
                                   suggest=self.suggest())
            self.finish_import(added, 'assets')

    def import_files_dialog(self):
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(self, 'Add USD files to the library', '', 'USD files (*.usd *.usda *.usdc *.usdz)')
        if paths:
            self.finish_import(import_files(self.data, paths, category=self.import_category(), suggest=self.suggest()), 'files')

    def import_folder_dialog(self):
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, 'Add every USD file under a folder')
        if folder:
            self.finish_import(import_files(self.data, [folder], category=self.import_category(), suggest=self.suggest()), 'files')

    def _drag_enter(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def _drop(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            self.finish_import(import_files(self.data, paths, category=self.import_category(), suggest=self.suggest()), 'files')
            event.acceptProposedAction()

    # ---- Deploy (1.27)
    def show_deploy(self):
        try:
            self.deploy_info.setText(self.node.hdaModule().deploy_status(self.node) if self.node is not None else '')
        except Exception:  # an older node without Deploy, or a deleted node
            self.deploy_info.setText('')

    def deploy_tick(self):
        """1.28: on the legend's 0.4 s timer, show the Deploy info again when the node's Deploy mode or Library digest
        changed (Deploy set on the Assets tab, not through the panel)."""
        try:
            key = (self.node.evalParm('deploy'), self.node.evalParm('deploy_key')) if self.node is not None else None
        except Exception:  # an older node without Deploy, or a deleted node
            key = None
        if key != getattr(self, '_deploy_seen', None):
            self._deploy_seen = key
            self.show_deploy()

    def deploy(self):
        """Snapshot the Library into the node and place its assets (the module's deploy_press, one undo step)."""
        if self.node is None:
            return self.say('Select a Metropolaris city node first.')
        self.save()
        try:
            n = self.node.hdaModule().deploy_press(self.node, self.deploy_mode.currentData())
        except Exception as error:
            return self.say('Deploy failed: %s' % error)
        self.show_deploy()
        self.say('Deployed %d assets (%s).' % (n, self.deploy_mode.currentText()))

    # ---- editing
    def context_menu(self, pos):
        assets = self.selected_assets()
        if not assets:
            return
        menu = QtWidgets.QMenu(self)
        menu.addAction('Rename...', self.rename_selected)
        menu.addAction('Tags...', self.tag_selected)
        menu.addAction('Show in file browser', lambda: os.startfile(os.path.dirname(assets[0]['file'])) if os.path.isdir(os.path.dirname(assets[0]['file'])) else None)
        menu.addSeparator()
        menu.addAction('Remove from the library', self.remove_selected)
        _exec(menu, self.view().viewport().mapToGlobal(pos))


    def rename_selected(self):
        assets = self.selected_assets()
        if assets:
            name, ok = QtWidgets.QInputDialog.getText(self, 'Rename asset', 'Name', text=assets[0]['name'])
            if ok and set_asset(self.data, assets[0]['id'], name=name):
                self.save()
                self.refresh_list()

    def tag_selected(self):
        assets = self.selected_assets()
        if assets:
            text, ok = QtWidgets.QInputDialog.getText(self, 'Tags', 'Tags, comma separated (labels for search; the category and Type decide where Deploy places it)',
                                                      text=', '.join(assets[0].get('tags', [])))
            if ok:
                for asset in assets:
                    set_asset(self.data, asset['id'], tags=text.split(','))
                self.save()
                self.refresh_list()

    def remove_selected(self):
        assets = self.selected_assets()
        if assets and QtWidgets.QMessageBox.question(self, 'Remove', 'Remove %d asset(s) from the library? The USD files are not deleted.' % len(assets)) == QtWidgets.QMessageBox.Yes:
            for asset in assets:
                remove_asset(self.data, asset['id'])
            self.save()
            self.reload_categories(self.current_category())


def is_city(node):
    try:
        return node is not None and node.type().name().startswith('metropolaris::city::') and node.parm('bank') is not None
    except hou.ObjectWasDeleted:
        return False


class LegendLabel(QtWidgets.QLabel):
    """1.27: the colour legend under the parameters, the backup of the viewport overlay: legend_html of the city,
    checked on a 0.4 s timer (the html only changes when the build, its colours or the Library change). Hidden without
    a city, with Show Legend off, or before the first build."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.node = None
        self.setTextFormat(QtCore.Qt.RichText)
        self.setContentsMargins(6, 4, 6, 4)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(400)
        self.hide()

    def set_node(self, node):
        self.node = node
        self.refresh()

    def refresh(self):
        try:
            html = self.node.hdaModule().legend_html(self.node) if is_city(self.node) and self.node.evalParm('show_legend') else ''
        except Exception:  # an older city without the legend, or a deleted node
            html = ''
        if html != self.text():
            self.setText(html)
        self.setVisible(bool(html))


class ParmPanel(QtWidgets.QWidget):
    """The Parameters pane of a city node: the Asset Library on top, the node's own parameters below, then (1.27) the
    colour legend."""
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        split = QtWidgets.QSplitter(QtCore.Qt.Vertical)  # drag the bar to give the table or the parameters more room
        self.library = LibraryPanel(split)
        self.dialog = hou.qt.ParmDialog(None, False)
        split.addWidget(self.library)
        split.addWidget(self.dialog)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setSizes([420, 520])
        self.library.fit_splitter()  # collapsed from the start: one row
        layout.addWidget(split)
        self.legend = LegendLabel()
        layout.addWidget(self.legend)
        self.legend.timer.timeout.connect(self.library.deploy_tick)  # 1.28: Deploy info follows the Assets tab

    def set_node(self, node):
        city = node if is_city(node) else None
        self.library.set_node(city)
        self.legend.set_node(city)
        self.library.setVisible(city is not None)
        try:
            self.dialog.setNode(node)
        except Exception:
            self.dialog.setNode(None)


_panel = None


def onCreateInterface():
    global _panel
    _panel = ParmPanel()
    return _panel


def onNodePathChanged(node):
    if _panel is not None:
        _panel.set_node(node)


def onActivateInterface():
    if _panel is not None:
        try:
            _panel.set_node(kwargs['paneTab'].currentNode())
        except Exception:
            pass


def onDestroyInterface():
    global _panel
    if _panel is not None:
        try:
            _panel.dialog.setNode(None)
        except Exception:
            pass
    _panel = None
