
# ---- Colour legend overlay (src/legend_overlay.py), 1.27: the district colours of a city in the bottom-left corner of
# the Scene Viewer, with any tool (Select, View, the Interactive Mode). A see-through QLabel parented to the viewer's
# drawable (the QOpenGLWidget named RE_WindowDrawable), moved to its corner on a 0.4 s timer; it never takes mouse
# input and never cooks. It describes the viewer's current node when that is a city, else the city at or above the
# display-flagged node of the viewer's network, else it hides; Show Legend off hides it too. The text is legend_html (src/metropolaris.py),
# which only changes when the city, its colours or the Library change.
# The builder prepends the Qt imports and `import hou`; install_legend (src/metropolaris.py) runs it once per session.
DRAWABLE = 'RE_WindowDrawable'


def _alive(widget):
    try:
        widget.objectName()
        return True
    except (RuntimeError, AttributeError):  # deleted with its pane, or never made
        return False


def _city(node):
    try:
        if node is not None and node.type().name().startswith('metropolaris::city::') and node.parm('show_legend'):
            return node
    except hou.ObjectWasDeleted:
        pass
    return None


def upstream_city(node):
    """The city a node shows: the node itself, or the first city up its first-input chain (city -> camera -> render
    settings with the display flag on the last), or None."""
    for _ in range(64):  # a cycle-safe bound on the chain
        if node is None or _city(node) is not None:
            return node
        inputs = node.inputs()
        node = inputs[0] if inputs else None
    return None


def overlay_origin(drawable_h, label_h, help_h):
    """1.28: the label's top-left corner, x 10, its bottom 8 px above the viewer's help line (help_h high), never
    above the drawable's top."""
    return 10, max(0, drawable_h - label_h - help_h - 8)


def within(rect, outer, slack=4):
    """1.28: True when rect (x, y, w, h) lies inside outer, give or take slack px (both in screen coordinates)."""
    return (rect[0] >= outer[0] - slack and rect[1] >= outer[1] - slack and
            rect[0] + rect[2] <= outer[0] + outer[2] + slack and rect[1] + rect[3] <= outer[1] + outer[3] + slack)


def help_height(drawable, font_h):
    """The height of the viewer's help text at the bottom of the drawable: a visible label among the drawable's
    siblings whose bottom is in the lowest quarter; else 2 lines of the legend's font (4 in a viewport under 600 px wide,
    where the help line wraps)."""
    parent = drawable.parentWidget()
    for widget in parent.findChildren(QtWidgets.QLabel) if parent is not None else ():
        if widget.isVisible() and widget.text() and widget.parentWidget() is not drawable:
            bottom = widget.mapTo(parent, QtCore.QPoint(0, widget.height())).y()
            top = drawable.mapTo(parent, QtCore.QPoint(0, 0)).y()
            if bottom - top > drawable.height() * 3 / 4:
                return widget.height()
    return font_h * (2 if drawable.width() >= 600 else 4)


class LegendOverlay(QtCore.QObject):
    def __init__(self):
        super().__init__()
        self.drawable, self.label, self.told = None, None, set()
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(400)

    def tell(self, cause, error):  # one message per cause, never one per tick
        if cause not in self.told:
            self.told.add(cause)
            print('Metropolaris colour legend (%s): %s' % (cause, error))

    def city(self, viewer):
        node = _city(viewer.currentNode())
        if node is None:
            net = viewer.pwd()
            node = upstream_city(net.displayNode()) if hasattr(net, 'displayNode') else None
        return node

    def find_drawable(self, viewer):
        """The viewer's drawable under the centre of its pane (None while the pane is hidden or covered: with another
        pane maximised the point lands in that pane's drawable, which is not inside the viewer's rect)."""
        pane = viewer.qtScreenGeometry()
        widget = QtWidgets.QApplication.widgetAt(pane.center())
        while widget is not None and widget.objectName() != DRAWABLE:
            widget = widget.parentWidget()
        if widget is None:
            return None
        corner = widget.mapToGlobal(QtCore.QPoint(0, 0))
        inside = within((corner.x(), corner.y(), widget.width(), widget.height()),
                        (pane.x(), pane.y(), pane.width(), pane.height()))
        return widget if inside else None

    def hide(self):
        if _alive(self.label):
            self.label.hide()

    def tick(self):
        if globals().get('SUPPRESS'):  # 1.35: the Interactive Mode's HUD draws the legend itself
            return self.hide()
        try:
            viewer = hou.ui.paneTabOfType(hou.paneTabType.SceneViewer)
            node = self.city(viewer) if viewer is not None else None
            html = node.hdaModule().legend_html(node) if node is not None and node.evalParm('show_legend') else ''
        except Exception as error:
            self.tell('city', error)
            return self.hide()
        if not html:
            return self.hide()
        try:
            if not (_alive(self.drawable) and self.drawable.isVisible()):  # first tick, a closed pane or another tab
                if _alive(self.label):
                    self.label.deleteLater()
                self.label, self.drawable = None, self.find_drawable(viewer)
                if self.drawable is None:
                    return
            if not _alive(self.label):
                self.label = QtWidgets.QLabel(self.drawable)
                self.label.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)
                self.label.setTextFormat(QtCore.Qt.RichText)
            if self.label.text() != html:
                self.label.setText(html)
                self.label.adjustSize()
            self.label.move(*overlay_origin(self.drawable.height(), self.label.height(),
                                            help_height(self.drawable, self.label.fontMetrics().height())))
            self.label.show()
            self.label.raise_()
        except Exception as error:
            self.tell('viewer', error)
            self.hide()
