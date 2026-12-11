# Metropolaris Interactive Mode (1.14): the Python Viewer State of metropolaris::city, embedded as the ViewerStateModule
# section (the pattern of Arraytron Stamp, without depending on it). Select the city node, then press Enter in the viewport.
# 1.35: the keys run along the keyboard in the order of the HUD's rail: Q W E R T Y U I O P A S D (RAIL, KEYS below).
#   Q Inspect    hover a building: its ID, zone, family, height and tile in the HUD; click selects it
#   W Zone Paint LMB drag paints the zone (1-7 chooses it); Ctrl drag erases back to the procedural zone
#   Y Height     LMB drag raises, Ctrl drag lowers, Shift drag resets the height factor of the cells under the brush
#   A Demolish   LMB click or drag over buildings demolishes them; on a demolished footprint it restores them
#   P Lock       LMB click or drag locks buildings (zone, height and family stay as they are); on a locked one it unlocks
#   T Road Draw  LMB adds points (snapping to street points and streets, Shift: 15 degree angles), Enter builds the road,
#                Backspace removes the last point, Ctrl click deletes a street (1.15). Crossings become junctions.
#   R Density    LMB drag raises, Ctrl drag lowers, Shift drag resets the share of lots built under the brush (1.16)
#   E District Paint  LMB click or drag picks buildings (Pick: each building, or its whole street block); the zone cells under
#                them take the Paint Zone (Districts tab, 1-7); Ctrl clears them again (1.31, was District Draw)
#   S Regenerate LMB click or drag gives the cells under the brush a new variation: their buildings are drawn again;
#                Ctrl drag goes back to the original ones (1.16)
#   O Stamp      a ghost of the building follows the mouse (turned to face the nearest street when Align To Street is
#                on; red where it would collide); LMB places it, Ctrl LMB deletes a stamped building, Ctrl / Shift
#                mousewheel rotates / scales (1.17)
#   - Style      (retired in 1.26, no key) LMB drag paints the architectural style (1-5 chooses it); Ctrl drag erases it (1.17)
#   I Override   LMB click or drag gives buildings the Override height, type and style; Ctrl click or drag clears their
#                overrides; Shift click copies a building's values into the Override parameters (1.18)
#   - Sculpt     (retired in 1.26, no key) LMB drag raises, lowers, flattens, smooths or terraces the ground (1.19)
#   U Edit Building (1.26), D Emitter (1.28): see HINTS below.
# Shift / Ctrl + mousewheel (or [ ] and - =): brush radius / strength. Esc cancels a stroke. Each stroke or click writes the
# Authored City Data parameter once, as one undo step (Ctrl+Z). The brushes paint on the ground plane y = 0.
# Deploy Asset (1.32): drag an asset from the Asset Library panel onto a building in the viewport (any tool). The building
# under the mouse gets a green box while you drag; the drop replaces it with the asset (Ctrl+Z undoes it).
import glob
import hou
import numpy as np
import os
import random
import time
import traceback

try:
    from PySide6 import QtCore, QtWidgets
except ImportError:
    try:
        from PySide2 import QtCore, QtWidgets  # Houdini 20.5
    except ImportError:
        QtCore = QtWidgets = None

STATE_NAME = "metropolaris_city"  # replaced by the HDA's DefaultState (one name per version) in createViewerStateTemplate
STRICT = False  # the tests set it: errors are raised instead of shown in the viewer
MODES = ("inspect", "zone", "height", "demolish", "lock", "road", "density", "district", "regen", "stamp", "style",
         "override", "sculpt", "edit", "emitter", "rail", "veg", "kz", "traffic")  # append only; 1.37 rail: the Railway tool; veg: Vegetation; 1.39 kz: Key Zone
RETIRED = ("style", "sculpt")  # 1.26: off the tool menu and keys; kept in MODES so the code paths and old data stay valid
LIVE = tuple(md for md in MODES if md not in RETIRED)  # the tools of the menu, the keys and the HUD
LABELS = {"inspect": "Inspect", "zone": "Zone Paint", "height": "Height Paint", "demolish": "Demolish", "lock": "Lock",
          "road": "Road Draw", "density": "Density Paint", "district": "District Paint", "regen": "Regional Regenerate",
          "stamp": "Building Stamp", "style": "Architecture Paint", "override": "Override", "sculpt": "Terrain Sculpt",
          "edit": "Edit Building", "emitter": "Emitter", "rail": "Railway", "veg": "Vegetation", "kz": "Key Zone", "traffic": "Traffic"}
# 1.35: the tools in the order of the HUD's rail, and the keys that follow it along the keyboard: Q W E R T Y U I O P A S D
RAIL = ("inspect", "zone", "district", "density", "road", "height", "edit", "override", "stamp", "lock", "demolish", "regen", "emitter", "rail",
        "veg", "kz", "traffic")
RAIL_LABELS = {"inspect": "Inspect", "zone": "Zoning", "district": "Districts", "density": "Density", "road": "Road", "height": "Height",
                "edit": "Building", "override": "Override", "stamp": "Stamp", "lock": "Lock", "demolish": "Demolish",
                "regen": "Regenerate", "emitter": "Emitter", "rail": "Railway", "veg": "Vegetation", "kz": "Key Zone", "traffic": "Traffic"}
KEYS = dict(zip(RAIL, "qwertyuiopasdfgkj"))  # retired tools (style, sculpt) have no key
# 1.39: Emitter (Atmosphere), Vegetation and Key Zone belong to their own section HUD (its switch on top); the Plan HUD lists the rest. They keep their keys.
SECTION_MODES = ("emitter", "veg", "kz", "traffic")
PLAN_RAIL = tuple(md for md in RAIL if md not in SECTION_MODES)
EDIT_KEYS = ("zones", "districts", "density", "height", "styles", "reseed", "ground", "stamps", "overrides", "demolished", "locked",
             "roads", "roads_removed", "edit", "removed")  # the authored lists the HUD's edit counter adds up
HOVER_MODES = ("inspect", "edit", "override", "lock", "demolish")  # the tools whose card shows the building under the mouse
HANDLE = "ed_handle"  # 1.26 Edit Building: the xform handle on the selected building
MODEL_EXT = (".usd", ".usda", ".usdc", ".usdz")
BRUSH = ("zone", "height", "density", "regen", "style", "sculpt")  # the modes with a brush ring
# Architecture Paint overlay colours per style (REGIONS presets); a style missing here draws white
STYLE_COLORS = {"generic": (.75, .75, .78), "manhattan": (.75, .35, .2), "tokyo": (.2, .85, .95), "paris": (.95, .85, .55),
                "gulf": (1.0, .7, .1)}
POINTS = ("road", "rail")  # the modes that place points (snapping, Enter, Backspace, Esc)
HINTS = {"traffic": [("Choose the traffic simulation in the HUD", "click")], "inspect": [("Building details in the HUD", "hover"), ("Select the building", "LMB")],
         "zone": [("Paint the zone", "LMB drag"), ("Erase back to the procedural zone", "Ctrl LMB drag"), ("Choose the zone", "1 - 7")],
         "height": [("Raise", "LMB drag"), ("Lower", "Ctrl LMB drag"), ("Reset to the generated height", "Shift LMB drag")],
         "demolish": [("Demolish a building, light, tree, car, person or furniture (again: restore)", "LMB click or drag")],
         "lock": [("Lock (on a locked building: unlock)", "LMB click or drag")],
         "road": [("Add a point (snaps to streets); Freehand: drag a stroke; Bezier: drag to pull a handle", "LMB"),
                  ("Finish the line (Points, Bezier)", "Enter"), ("Remove the last point", "Backspace"),
                  ("Snap the angle to 15 degrees", "Shift"), ("Delete the street under the mouse", "Ctrl LMB")],
         "density": [("Build more lots", "LMB drag"), ("Build fewer lots", "Ctrl LMB drag"), ("Reset to the zone's share", "Shift LMB drag")],
         "district": [("Paint the building or its block", "LMB click or drag"), ("Clear it again", "Ctrl LMB click or drag"),
                      ("Choose the zone", "1 - 7"), ("Building / Block", "Districts tab")],
         "regen": [("Regenerate the buildings under the brush", "LMB click or drag"),
                   ("Back to the original buildings", "Ctrl LMB drag")],
         "stamp": [("Place the building", "LMB"), ("Delete a stamped building", "Ctrl LMB"),
                   ("Rotate 15 degrees", "Ctrl mousewheel"), ("Scale", "Shift mousewheel")],
         "style": [("Paint the architectural style", "LMB drag"), ("Erase back to the Region", "Ctrl LMB drag"),
                   ("Choose the style", "1 - 5")],
         "override": [("Give the Override values", "LMB click or drag"), ("Clear the overrides", "Ctrl LMB click or drag"),
                      ("Copy a building's values", "Shift LMB")],
         "sculpt": [("Sculpt the ground", "LMB drag"), ("Raise <-> Lower", "Ctrl LMB drag"),
                    ("Reset to the generated terrain", "Shift LMB drag"), ("Choose the operation", "1 - 5")],
         "edit": [("Select the building", "LMB"), ("Move, turn, scale it", "handle drag"),
                  ("Model, Reset, Delete", "Interactive tab")],
         "emitter": [("Add an emitter on a roof or the ground", "LMB"), ("Select an emitter", "LMB on it"),
                     ("Move it", "LMB drag"), ("Remove the selected emitter", "Delete")],
         "rail": [("Add a point; Freehand: drag a stroke; Bezier: drag to pull a handle", "LMB"),
                  ("Finish the line (Points, Bezier)", "Enter"), ("Remove the last point", "Backspace"),
                  ("Snap the angle to 15 degrees", "Shift"), ("Delete the railway under the mouse", "Ctrl LMB"),
                  ("Bed width, line mode, Grid Snap", "Interactive tab")],
         "veg": [("Pick green areas (drag: every area touched; Shift adds, Ctrl takes off, empty ground clears)", "LMB"),
                 ("Draw a new green area (Draw Area tool)", "LMB drag"), ("Scatter the picked areas: Scatter Selected on the tool bar", "HUD"),
                 ("Without the HUD: give an area the Planting (Ctrl takes it off), draw on empty ground, choose the Planting", "LMB / 1 - 9")],
         "kz": [("Select Zone: click inside it. Polygon / Exclusion: click corners (Ctrl takes the last back), Enter closes; or drag a freehand ring", "LMB"),
                ("Freehand: drag around the area (Shift adds a second ring to the zone)", "LMB drag"),
                ("Paint Mask: brush the layer (Ctrl erases)", "LMB drag"), ("Stamp Item / Erase Item on the layer", "LMB click"),
                ("Choose the tool", "1 - 7"), ("Brush radius", "[ ]"), ("Close the ring / take the last point back / cancel", "Enter / Backspace / Esc")]}
EMITTER_PICK = 8.0  # 1.28 Emitter: a click this close (m) to an emitter selects it
EMITTER_COLORS = {"smoke": (.55, .5, .45, 1.0), "steam": (.9, .95, 1.0, 1.0), "fog": (.4, .8, 1.0, 1.0)}
RING = 48
MAX_BOXES = 4000  # overlay boxes drawn at most (locked, demolished, stroke)
BLUE, RED, YELLOW, GREY = (.25, .6, 1.0, 1.0), (1.0, .25, .2, 1.0), (1.0, .85, .1, 1.0), (.8, .8, .8, 1.0)
ORANGE = (1.0, .55, .1, 1.0)  # overridden buildings (I)
GREEN = (.3, 1.0, .4, 1.0)  # the building a dragged Library asset would replace
ASSET_MIME = "application/x-metropolaris-asset"  # the Library panel's drag: the asset files, one per line
VIEW_WIDGETS = ("RE_Window", "RE_WindowDrawable")  # Houdini's viewport widgets (the window around its GL one too)


def guarded(func):
    """A callback that never breaks the viewer: the error goes to the console and the prompt line (tests re-raise it)."""
    def run(self, kwargs):
        try:
            return func(self, kwargs)
        except Exception as exc:
            if STRICT:
                raise
            traceback.print_exc()
            try:
                self.scene_viewer.setPromptMessage("Metropolaris error: %s" % exc, hou.promptMessageType.Error)
            except Exception:
                pass
            return False
    run.__name__ = func.__name__
    return run


def key_is(kwargs, key, mode):
    """True when a key event is the hotkey of `mode` as bound in the Hotkey Editor, or its default key."""
    try:
        import viewerstate.utils as su
        sym = su.hotkeySymbolOrKeyString(kwargs)
        if sym and hou.hotkeys.isKeyMatch(sym, su.hotkeyContextForState(STATE_NAME, hou.lopNodeTypeCategory()) + "." + mode):
            return True
    except Exception:
        pass
    return (key or "").lower() == KEYS[mode]


def pick_lot(ix, origin, direction, with_t=False):
    """Row of the building the ray hits first (oriented boxes; a demolished one by its footprint), or None. with_t: (row,
    distance along the ray)."""
    if ix is None or not len(ix["ids"]):
        return None
    c, t, wd = ix["c"], ix["t"], ix["wd"]
    px, py, pz = origin[0] - c[:, 0], origin[1] - ix["y0"], origin[2] - c[:, 1]
    d = np.where(np.abs(direction) < 1e-12, 1e-12, direction)
    p = np.stack([px * t[:, 0] + pz * t[:, 1], py, -px * t[:, 1] + pz * t[:, 0]], 1)
    v = np.stack([d[0] * t[:, 0] + d[2] * t[:, 1], np.full(len(c), d[1]), -d[0] * t[:, 1] + d[2] * t[:, 0]], 1)
    v = np.where(np.abs(v) < 1e-12, 1e-12, v)
    hi = np.stack([wd[:, 0] / 2, np.where(ix["gone"], .5, ix["h"]), wd[:, 1] / 2], 1)
    lo = hi * [-1, 0, -1]
    t1, t2 = (lo - p) / v, (hi - p) / v
    near, far = np.minimum(t1, t2).max(1), np.maximum(t1, t2).min(1)
    ok = (near <= far) & (far >= 0)
    if not ok.any():
        return None
    near = np.where(ok, np.maximum(near, 0), np.inf)
    k = int(np.argmin(near))
    return (k, float(near[k])) if with_t else k


def view_ray(vp, x, y, base):
    """World ray (origin, unit direction) through pixel (x, y) (origin bottom left) of the perspective viewport `vp`, found
    from mapToScreen of 8 points around `base` (a direct linear transform): GeometryViewport.mapToWorld gives no usable ray
    in a Solaris viewport. shortcut: perspective only (an orthographic view is singular here); upgrade when needed."""
    b = np.array(tuple(base), np.float64)
    corners = [(sx, sy, sz) for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
    uv = np.array([tuple(vp.mapToScreen(hou.Vector3(*(b + 20.0 * np.array(c)))))[:2] for c in corners])
    u0, sc = uv.mean(0), uv.std() or 1.0
    rows = []
    for (X, Y, Z), (u, v) in zip(corners, (uv - u0) / sc):
        rows.append([X, Y, Z, 1, 0, 0, 0, 0, -u * X, -u * Y, -u * Z, -u])
        rows.append([0, 0, 0, 0, X, Y, Z, 1, -v * X, -v * Y, -v * Z, -v])
    P = np.linalg.svd(np.array(rows))[2][-1].reshape(3, 4)
    c = -np.linalg.solve(P[:, :3], P[:, 3])  # the camera, in the unit-cube frame around base
    d = np.linalg.solve(P[:, :3], np.array([(x - u0[0]) / sc, (y - u0[1]) / sc, 1.0]))
    d /= np.linalg.norm(d)
    return b + 20.0 * c, d if d @ -c >= 0 else -d


def box_corners(ix, rows, flat=False):
    """(n, 8, 3) corners of the buildings `rows` (flat: a 0.5 m slab, for footprints)."""
    rows = np.asarray(rows, np.int64)
    c, t, wd = ix["c"][rows], ix["t"][rows], ix["wd"][rows]
    y0 = ix["y0"][rows]
    h = np.full(len(rows), .5) if flat else ix["h"][rows]
    out = np.zeros((len(rows), 8, 3))
    for k, (sx, sy, sz) in enumerate([(a, b, e) for a in (-.5, .5) for b in (0, 1) for e in (-.5, .5)]):
        lx, lz = sx * wd[:, 0], sz * wd[:, 1]
        out[:, k, 0] = c[:, 0] + t[:, 0] * lx - t[:, 1] * lz
        out[:, k, 1] = y0 + sy * h
        out[:, k, 2] = c[:, 1] + t[:, 1] * lx + t[:, 0] * lz
    return out


EDGES = np.array(((0, 1), (2, 3), (4, 5), (6, 7), (0, 2), (1, 3), (4, 6), (5, 7), (0, 4), (1, 5), (2, 6), (3, 7)), np.int64)


def boxes_geo(corners):
    geo = hou.Geometry()
    corners = corners[:MAX_BOXES]
    if len(corners):
        geo.createPoints([tuple(q) for q in corners.reshape(-1, 3).tolist()])
        geo.createPolygons((EDGES[None] + 8 * np.arange(len(corners))[:, None, None]).reshape(-1, 2).tolist(), False)
    return geo


def points_geo(pts):
    geo = hou.Geometry()
    if len(pts):
        geo.createPoints([tuple(float(v) for v in q) for q in pts])
    return geo


def road_ghost_geo(pts, width):
    """The ghost of a road being drawn: its centre line and both edges, 0.6 m above the ground."""
    geo = hou.Geometry()
    pts = np.asarray(pts, np.float64)
    if len(pts) < 2:
        return geo
    d = np.diff(pts, axis=0)
    d /= np.maximum(np.linalg.norm(d, axis=1), 1e-9)[:, None]
    seg_n = np.stack([-d[:, 1], d[:, 0]], 1)
    n = np.vstack([seg_n[:1], seg_n[:-1] + seg_n[1:], seg_n[-1:]])  # a vertex takes the mean of its segments' normals
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-9)[:, None]
    for off in (0.0, width / 2, -width / 2):
        q = pts + n * off
        made = geo.createPoints([(float(x), .6, float(z)) for x, z in q])
        poly = geo.createPolygon(is_closed=False)
        for p in made:
            poly.addVertex(p)
    return geo


def outline_geo(polys, closed=True):
    """Closed outlines of the polygons [[(x, z), ...], ...], 0.7 m above the ground."""
    geo = hou.Geometry()
    for pts in polys:
        made = list(geo.createPoints([(float(x), .7, float(z)) for x, z in pts]))
        poly = geo.createPolygon(is_closed=False)
        for p in made + (made[:1] if closed and len(made) > 2 else []):
            poly.addVertex(p)
    return geo


def stamp_models(path):
    """The USD files a Stamp Models value names (expanded): one file, a folder of them, or a glob pattern; sorted."""
    if not path:
        return []
    if os.path.isdir(path):
        path = os.path.join(path, "*")
    files = glob.glob(path) if any(ch in path for ch in "*?[") else [path] if os.path.isfile(path) else []
    return sorted(f.replace("\\", "/") for f in files if f.lower().endswith(MODEL_EXT))


def stamp_ghost_geo(c, t, w, d, h):
    """The ghost of a stamp: its box (frame t, w along it, d across) and a tick from the centre to the front."""
    one = {"c": np.array([c], np.float64), "t": np.array([t], np.float64), "wd": np.array([[w, d]], np.float64),
           "y0": np.zeros(1), "h": np.array([h], np.float64)}
    geo = boxes_geo(box_corners(one, [0]))
    n = (-t[1], t[0])  # the front: a model's +Z, the side a street-aligned stamp faces
    made = geo.createPoints([(c[0], .7, c[1]), (c[0] + n[0] * (d / 2 + 4), .7, c[1] + n[1] * (d / 2 + 4))])
    poly = geo.createPolygon(is_closed=False)
    for q in made:
        poly.addVertex(q)
    return geo


def seg_nearest(p, a, b):
    """Distances from p to the segments a[i]-b[i] and the nearest points on them."""
    d = b - a
    t = np.clip(((p - a) * d).sum(1) / np.maximum((d * d).sum(1), 1e-12), 0, 1)
    q = a + t[:, None] * d
    return np.linalg.norm(q - p, axis=1), q


def hud_template(mode, icon="MISC_paint"):
    rows = [{"id": "mode", "label": "Mode", "key": " ".join(KEYS[m].upper() for m in RAIL)},
            {"id": "mode_g", "type": "choicegraph", "count": len(RAIL)},
            {"type": "divider", "label": LABELS[mode]}]
    rows += [{"label": a, "key": b} for a, b in HINTS[mode]]
    rows += [{"type": "divider", "label": "Values"}]
    if mode in ("zone", "district"):
        rows.append({"id": "v_zone", "label": "Zone"})
    if mode in BRUSH:
        rows.append({"id": "v_brush", "label": "Radius" if mode in ("zone", "regen", "style", "sculpt") else "Radius / Strength"})
    if mode == "sculpt":
        rows.append({"id": "v_sculpt", "label": "Sculpt"})
    if mode == "style":
        rows.append({"id": "v_style", "label": "Style"})
    if mode in POINTS:
        rows.append({"id": "v_road", "label": "Road"})
    if mode == "stamp":
        rows.append({"id": "v_stamp", "label": "Stamp"})
    if mode == "override":
        rows.append({"id": "v_ov", "label": "Override"})
    if mode == "edit":
        rows.append({"id": "v_edit", "label": "Edit"})
    if mode == "emitter":
        rows.append({"id": "v_em", "label": "Emitter"})
    if mode == "kz":
        rows.append({"id": "v_kz", "label": "Key Zone"})
    rows += [{"id": "v_hover", "label": "Building"}, {"id": "v_data", "label": "Authored"}, {"type": "divider", "label": "Keys"}]
    # 1.20: no list of all 13 tools (the Mode row's key strip and the Tool menu name them), only the active tool's keys
    if mode in BRUSH:
        rows.append({"label": "Brush radius / strength", "key": "Shift / Ctrl mousewheel"})
    rows.append({"label": "Cancel", "key": "Esc"})
    return {"title": "Metropolaris", "desc": "Interactive Mode", "icon": icon, "rows": rows}


def hud_model(mode, vals, node_name="", version="", edits=0):
    """1.35: what the HUD overlay draws for `mode`: header, rail (every tool, the current one active), the tool's card (title, hints,
    live values, footer) and the key bar. `vals` is the dict the native HUD takes (ids of hud_template's rows)."""
    values = [(r["label"], vals.get(r["id"], "-")) for r in hud_template(mode)["rows"]
              if r.get("id", "").startswith("v_") and r["id"] not in ("v_hover", "v_data")]
    if mode in HOVER_MODES:
        values.append(("Building", vals.get("v_hover", "-")))
    rail = [{"mode": md, "label": RAIL_LABELS[md], "key": KEYS[md].upper(), "active": md == mode} for md in PLAN_RAIL]
    return {"header": {"title": "METROPOLARIS", "node": node_name, "version": version, "tool": LABELS[mode]},
            "rail": rail, "bar": [(r["key"], r["label"]) for r in rail],
            "card": {"title": LABELS[mode], "hints": list(HINTS[mode]), "values": values,
                     "footer": "%d authored edit%s" % (edits, "" if edits == 1 else "s") if edits else "no authored edits"}}


if QtCore is not None:
    class _DropFilter(QtCore.QObject):
        """An application event filter: the Library panel's drag (mime ASSET_MIME) goes to the state while it is over a viewport."""

        def __init__(self, state):
            QtCore.QObject.__init__(self)
            self.state = state

        def eventFilter(self, obj, event):
            T = QtCore.QEvent.Type
            t = event.type()
            if t == T.DragLeave:
                self.state.drag_end()
                if obj.objectName() in VIEW_WIDGETS:  # redraw so the box goes (an item view's update() needs an index)
                    obj.update()
                return False
            if t not in (T.DragEnter, T.DragMove, T.Drop) or not event.mimeData().hasFormat(ASSET_MIME):
                return False
            try:
                return self.state.on_drag(obj, event, t == T.Drop)
            except Exception:
                if STRICT:
                    raise
                traceback.print_exc()
                return False


class CityState(object):
    def __init__(self, state_name, scene_viewer):
        self.state_name, self.scene_viewer = state_name, scene_viewer
        self.node = None
        self.stroke = None  # the authored data being edited, until the button is released
        self.hover = None
        self.sel = None
        self.hud_mode = None
        self.hud_vals = None
        self.hud = None  # 1.35: the Qt HUD overlay (None: the native HUD)
        self.shud, self.shud_on, self.shud_msg, self.picker = None, None, "", None  # 1.39 the section HUD, whether a section (not Plan) uses it, its last message, the asset picker
        self.plan_mode, self.veg_tool, self.park_counts = "inspect", "pick", None  # the last Plan tool, the Vegetation tool (pick / draw), cached Park asset counts
        self.drawn_key = None
        self.last = None  # last ground point of the stroke
        self.road_pts = []  # Road Draw: the points placed so far, [(x, z)]
        self.road_press = False
        self.road_free = None  # 1.36 Freehand: the stroke being dragged, [(x, z)]
        self.road_anchors, self.road_pull = [], False  # 1.36 Bezier: [x, z, handle dx, handle dz] anchors; True while a handle is dragged
        self.road_ic = None  # 1.36 Interchange: [x, z, yaw] while it is dragged
        self.asset, self.assets = None, []  # 1.36 Demolish: the street asset under the mouse (pick_asset), and those of the stroke
        self.road_key = None  # (index serial) of the snap arrays below
        self.snap_kind = None
        self.stamp_p = None  # Building Stamp: the last ground point, and the HUD line of the stamp under the mouse
        self.stamp_info = "-"
        self.kz_pts, self.kz_free, self.kz_ctrl, self.kz_cells = [], None, False, {}  # 1.39 Key Zone: polygon corners, the freehand stroke, Ctrl at the press, painted cells
        self.msg = None  # a message for the prompt line, set after the HUD update
        self.sculpt_target = None  # Terrain Sculpt: the ground height where the stroke started (Flatten)
        self.models_key = self.models = None
        self.drop_filter = None  # Deploy Asset: the application event filter that sees the Library panel's drag
        G = hou.drawableGeometryType
        self.ring = hou.GeometryDrawable(scene_viewer, G.Line, "metropolaris_brush")
        self.hbox = hou.GeometryDrawable(scene_viewer, G.Line, "metropolaris_hover")
        self.sbox = hou.GeometryDrawable(scene_viewer, G.Line, "metropolaris_selected")
        self.locked = hou.GeometryDrawable(scene_viewer, G.Line, "metropolaris_locked")
        self.gone = hou.GeometryDrawable(scene_viewer, G.Line, "metropolaris_demolished")
        self.ovr = hou.GeometryDrawable(scene_viewer, G.Line, "metropolaris_overridden")
        self.marks = hou.GeometryDrawable(scene_viewer, G.Line, "metropolaris_stroke")
        self.ghost = hou.GeometryDrawable(scene_viewer, G.Line, "metropolaris_road_ghost")
        self.snapmark = hou.GeometryDrawable(scene_viewer, G.Point, "metropolaris_road_snap")
        self.ghost.setParams({"color1": hou.Vector4((1.0, .85, .1, 1.0)), "line_width": 2.0})
        self.linkroad = hou.GeometryDrawable(scene_viewer, G.Line, "metropolaris_linked_road")  # 1.21: picked on the map
        self.linkroad.setParams({"color1": hou.Vector4(YELLOW), "line_width": 3.0})
        self.link_serial = None
        self.parks = hou.GeometryDrawable(scene_viewer, G.Line, "metropolaris_parks_selected")  # 1.38: the Park Areas selection
        self.parks.setParams({"color1": hou.Vector4(YELLOW), "line_width": 3.5})
        self.phover = hou.GeometryDrawable(scene_viewer, G.Line, "metropolaris_parks_hover")
        self.phover.setParams({"color1": hou.Vector4(GREEN), "line_width": 2.0})
        self.kzd = hou.GeometryDrawable(scene_viewer, G.Line, "metropolaris_kz_zones")  # 1.39 Key Zone: the zones, the selected one, the holes, the painted cells
        self.kzd.setParams({"color1": hou.Vector4(GREEN), "line_width": 2.0})
        self.kzs = hou.GeometryDrawable(scene_viewer, G.Line, "metropolaris_kz_selected")
        self.kzs.setParams({"color1": hou.Vector4(YELLOW), "line_width": 3.5})
        self.kzx = hou.GeometryDrawable(scene_viewer, G.Line, "metropolaris_kz_holes")
        self.kzx.setParams({"color1": hou.Vector4(RED), "line_width": 2.0})
        self.kzm = hou.GeometryDrawable(scene_viewer, G.Point, "metropolaris_kz_mask")
        self.kzm.setParams({"color1": hou.Vector4(ORANGE), "radius": 3.0})
        self.ems = {}  # 1.28 Emitter: one point drawable per kind, and the selected one
        self.em_drag = self.em_drag_p = None
        self.cells = {}  # one point drawable per zone / height sign
        self.hbox.setParams({"color1": hou.Vector4(GREY), "line_width": 1.5})
        self.sbox.setParams({"color1": hou.Vector4(YELLOW), "line_width": 2.5})
        self.locked.setParams({"color1": hou.Vector4(BLUE), "line_width": 2.0})
        self.gone.setParams({"color1": hou.Vector4(RED), "line_width": 2.0})
        self.ovr.setParams({"color1": hou.Vector4(ORANGE), "line_width": 2.0})

    # ----- node data
    def _m(self):
        return self.node.hdaModule()

    def _mode(self):
        try:
            return self.node.parm("ia_mode").evalAsString()
        except Exception:
            return "inspect"

    def _authored(self):
        return self._m().authored_load(self.node.evalParm("authored")) if self.stroke is None else self.stroke

    def _index(self):
        root = self.node.evalParm("city_root").rstrip("/")
        ix = self._m().lot_index(root)
        if ix is None:  # not cooked in this session yet
            self.node.cook(force=False)
            ix = self._m().lot_index(root)
        return ix

    def _set(self, name, value, lo, hi):
        self.node.parm(name).set(min(max(value, lo), hi))

    # ----- enter, exit
    @guarded
    def onEnter(self, kwargs):
        self.node = kwargs["node"]
        self.hud_mode = None
        self._hud_open()
        self._hud()
        self._overlays(force=True)
        self._handle(force=True)
        self._drop_filter(True)

    @guarded
    def onExit(self, kwargs):
        self.stroke = None
        self._drop_filter(False)
        self._hud_close()
        for d in self._drawables():
            d.show(False)

    @guarded
    def onInterrupt(self, kwargs):
        self.ring.show(False)
        self.hbox.show(False)
        self.phover.show(False)
        if self.hud is not None:
            self.hud.show(False)
        if self.shud is not None:
            self.shud.show(False)
            self.shud_on = None

    @guarded
    def onResume(self, kwargs):
        self.hud_mode = None
        self.shud_on = None
        if self.hud is not None:
            self.hud.show(True)
        self._hud()

    # ----- 1.35 HUD overlay
    def _hud_open(self):
        """Draw the HUD with Qt on the viewer's drawable; without Qt or a drawable (hython, a hidden pane) the native HUD stays."""
        if QtCore is None or self.hud is not None:
            return
        try:
            drawable = hud_drawable(self.scene_viewer)
            if drawable is not None:
                self.hud = HudOverlay(drawable, self._hud_pick)
                self.shud, self.shud_on = SectionHud(drawable, self._section_action), None
                self.shud.show(False)
                self._legend_suppress(True)
                self.scene_viewer.hudInfo(show=False)  # the Qt HUD replaces the native one (its leftover text sat under the new HUD)
        except Exception:
            if STRICT:
                raise
            self.hud = None

    def _hud_close(self):
        if self.shud is not None:
            self.shud.close()
            self.shud, self.shud_on, self.picker = None, None, None
        if self.hud is not None:
            self.hud.close()
            self.hud = None
            self._legend_suppress(False)

    def _legend_suppress(self, on):
        """The HUD has its own Districts legend: the colour legend overlay stands down while it runs."""
        import sys
        holder = sys.modules.get("metropolaris_legend_overlay")
        if holder is not None:
            holder.SUPPRESS = on

    def _version(self):
        try:
            return self.node.type().nameComponents()[3]
        except Exception:
            return ""

    def _hud_pick(self, mode):
        """A rail button was clicked: the same switch as the tool's key."""
        self._switch(mode)

    # ----- 1.39 section HUDs: the model each section shows and what its clicks do
    def _kz_zone(self):
        """(1-based index, zone dict) of the selected Key Zone; ValueError when none is selected."""
        zid = self.node.evalParm("kz_sel")
        for i, z in enumerate(self._m().kzones_of(self.node), 1):
            if z["id"] == zid:
                return i, z
        raise ValueError("select a zone first")

    def _veg_state(self):
        """The Vegetation HUD's inputs: (areas, picked ids, park groups, {picked id: its group id}). A picked id that is not a green area of the last build is dropped."""
        n, m = self.node, self._m()
        groups = m.plantings_of(n)
        P = dict(plantings=groups + [g for g in (m.master_group(n),) if g])
        A = self._authored()
        areas = m.veg_area_rows(n)
        known = {r[0] for r in areas}
        sel = [i for i in n.evalParm("veg_sel").split() if i in known]
        return areas, sel, groups, {i: m.planting_of(P, A, i) for i in sel}

    def _veg_group(self):
        """(1-based index, group dict) of the park group every picked area shares; ValueError when none is picked, they differ or one has no group."""
        areas, sel, groups, group_of = self._veg_state()
        ids = {group_of[i] for i in sel}
        if not sel:
            raise ValueError("pick a green area first")
        if len(ids) != 1 or ids & {"", "master"}:
            raise ValueError("pick areas of one park group (Scatter Selected makes a group of the picked areas)")
        gi = next(k for k, g in enumerate(groups, 1) if g["id"] in ids)
        return gi, groups[gi - 1]

    def _park_counts(self):
        """{Park type: how many Library assets} (read at most every 3 seconds; {} when the Library cannot be read)."""
        if self.park_counts is None or time.time() - self.park_counts[0] > 3.0:
            counts = {}
            try:
                lib = self._m().library_module()
                for a in lib.load_library()["assets"]:
                    where, typ = lib.asset_placement(a)
                    if where == "park":
                        counts[typ] = counts.get(typ, 0) + 1
            except Exception:
                pass
            self.park_counts = (time.time(), counts)
        return self.park_counts[1]

    def _picker_items(self):
        p, m = self.picker, self._m()
        if p["section"] == "vegetation":
            _, g = self._veg_group()
            vtype = g["layers"][p["j"] - 1]["type"] if 0 < p["j"] <= len(g["layers"]) else "tree"
            p["items"] = veg_picker_items(p["tab"], vtype, p["query"], p["category"], lib=m.library_module())
            p["type"] = vtype
            return
        _, z = self._kz_zone()
        target = z["layers"][p["j"] - 1]["target"] if 0 < p["j"] <= len(z["layers"]) else ""
        p["items"] = kz_picker_items(p["tab"], target, p["query"], p["category"], lib=m.library_module())

    def _picker_model(self, ctx, section, chips, empty):
        """The picker as the overlay draws it; a picker opened for another zone, group or section is dropped."""
        p = self.picker
        if p is not None and (p["section"] != section or p["ctx"] != ctx):
            p = self.picker = None
        if p is None:
            return None
        return {"j": p["j"], "tab": p["tab"], "items": p["items"], "ticked": list(p["ticked"]), "query": p["query"], "category": p["category"],
                "chips": chips, "empty": empty}

    def _shud_model(self, sec):
        n, m = self.node, self._m()
        if sec == "plan":
            return plan_hud_state()
        if sec == "atmosphere":
            model = atmo_hud_state(m.atmo_emitters(n), n.evalParm("ia_em_sel"))
        elif sec == "traffic":
            mode = n.parm("traffic_mode").evalAsString()
            model = {"bar": [{"tool": t, "label": t.title(), "active": t == mode} for t in ("off", "lite", "standard")],
                     "status": "%s km/h | Shot %s to %s" % tuple(n.evalParm(k) for k in ("traffic_speed", "traffic_start", "traffic_end"))}
        elif sec == "vegetation":
            areas, sel, groups, group_of = self._veg_state()
            model = veg_hud_state(areas, sel, groups, group_of, bool(n.evalParm("veg_master_on")), self.veg_tool, self._park_counts())
            g = (model["veg"] or {}).get("group")
            vtype = next((L["type"] for L in (g or {}).get("layers", ()) if self.picker and L["j"] == self.picker["j"]), "tree")
            model["picker"] = self._picker_model(g["id"] if g else None, "vegetation", (("Park", "Park %ss" % vtype), ("", "All")),
                                                 "No Park %ss in the Library yet: tick assets under All or the Asset Gallery and press Use." % vtype)
        else:
            a = self._authored()
            zid = n.evalParm("kz_sel")
            model = kz_hud_state(m.kzones_of(n), zid, ((a.get("keyzones") or {}).get("bounds")) or {}, n.parm("ia_kz_tool").evalAsString())
            model["picker"] = self._picker_model(zid, "keyzones", None, None)
        if self.shud_msg:
            model["status"] = self.shud_msg
        return model

    def _shud_refresh(self):
        """The section switch shows in every tool; the Plan HUD in the Plan tools, the section HUD (tool bar, inspector, picker) in the others."""
        if self.shud is None:
            return
        mode = self._mode()
        sec = section_of(mode)
        if sec == "plan":
            self.plan_mode = mode
        full = sec != "plan"
        if full != bool(self.shud_on):
            self.shud_on = full
            if self.hud is not None:
                self.hud.show(not full)
        if not self.shud.shown:
            self.shud.show(True)
        self.shud.update(sec, self._shud_model(sec))

    def _section_action(self, act, **kw):
        """A click on the section HUD. A refused value (ValueError) shows its text in the status line; anything else is a bug and is raised in tests."""
        try:
            self.shud_msg = self._section_do(act, **kw) or ""
        except ValueError as exc:
            self.shud_msg = str(exc)
        except Exception:
            if STRICT:
                raise
            traceback.print_exc()
            self.shud_msg = "that did not work (see the console)"
        self._overlays(force=True)
        self._hud()

    def _section_do(self, act, **kw):
        n, m = self.node, self._m()
        sec = section_of(self._mode())
        if act == "section":
            if kw["section"] != sec:
                self._switch(self.plan_mode if kw["section"] == "plan" else SECTION_MODE[kw["section"]])
            return ""
        if sec == "vegetation":
            return self._veg_do(act, **kw)
        if sec == "traffic" and act == "tool" and kw["tool"] in ("off", "lite", "standard"):
            with hou.undos.group("Metropolaris Traffic"):
                n.parm("traffic_mode").set(kw["tool"])
            return ""
        if sec != "keyzones":
            return ""
        if act == "tool":
            n.parm("ia_kz_tool").set(kw["tool"])
            self.kz_pts, self.kz_free = [], None
            return ""
        if act == "add_zone":
            n.parm("kz_sel").set(m.kz_zone_add(n, "custom"))
            return "New zone: add a layer, then draw its boundary with Polygon or Freehand"
        i, z = self._kz_zone()
        if act == "zone_save":
            return m.kz_zone_save(n, n.parm("kz_saved%d" % i))
        if act == "zone_toggle":
            key = kw["key"]
            with hou.undos.group("Metropolaris Key Zone"):
                n.parm("kz_%s%d" % (key, i)).set(0 if z[key] else 1)
            return ""
        if act == "layer_add":
            self.shud.open_j = kz_layer_add(n, i)
            return "layer added: choose Assets, Surface and Mode"
        j = kw.get("j")
        if act == "layer_remove":
            return kz_layer_remove(n, i, j)
        if act == "layer_toggle":
            return kz_layer_set(n, i, j, kw["key"], not z["layers"][j - 1][kw["key"]])
        if act == "target":
            return kz_layer_target(n, i, j, kw["target"])
        if act == "mode":
            return kz_layer_mode(n, i, j, kw["mode"]) + ("" if kw["mode"] == "scatter" else ": now draw in the viewport")
        if act == "settings_apply":
            return kz_layer_set(n, i, j, kw["key"], kw["value"])
        if act == "open_picker":
            self.picker = {"section": "keyzones", "ctx": z["id"], "j": j, "tab": "library", "query": "", "category": "", "ticked": {}, "items": []}
            self._picker_items()
            return ""
        return self._picker_do(act, lambda items: kz_pick_assets(n, i, self.picker["j"], items, lib=m.library_module()), **kw)

    def _veg_do(self, act, **kw):
        """The clicks of the Vegetation HUD: the tool bar (pick / draw, select all / none, Scatter Selected, Master Park), the park group's layers, the picker."""
        n, m = self.node, self._m()
        if act == "tool":
            tool = kw["tool"]
            if tool in ("pick", "draw"):
                self.veg_tool = tool
                return ""
            if tool == "master":
                with hou.undos.group("Metropolaris Master Park"):
                    n.parm("veg_master_on").set(0 if n.evalParm("veg_master_on") else 1)
                return "Master Park %s: the areas in no group are %sscattered" % (("on", "") if n.evalParm("veg_master_on") else ("off", "not "))
            return m.veg_say(m.veg_area_button(n, tool))
        gi, g = self._veg_group()
        j = kw.get("j")
        if act == "layer_add":
            self.shud.open_j = veg_layer_add(n, gi)
            return "layer added: choose Assets and Type"
        if act == "layer_remove":
            return veg_layer_remove(n, gi, j)
        if act == "layer_toggle":
            return veg_layer_set(n, gi, j, "on", 0 if g["layers"][j - 1]["on"] else 1)
        if act == "veg_type":
            return veg_layer_set(n, gi, j, "type", kw["type"])
        if act == "settings_apply":
            return veg_layer_set(n, gi, j, kw["key"], kw["value"])
        if act == "open_picker":
            self.picker = {"section": "vegetation", "ctx": g["id"], "j": j, "tab": "library", "query": "", "category": "Park", "ticked": {}, "items": []}
            self._picker_items()
            return ""
        return self._picker_do(act, lambda items: veg_pick_assets(n, gi, self.picker["j"], items, lib=m.library_module()), **kw)

    def _picker_do(self, act, apply, **kw):
        """The picker's clicks, shared by every section: close, tab, search, category, tick, Use (`apply(items)` writes and returns the message)."""
        p = self.picker
        if p is None:
            return ""
        if act == "picker_close":
            self.picker = None
        elif act in ("picker_tab", "picker_query", "picker_category"):
            p[{"picker_tab": "tab", "picker_query": "query", "picker_category": "category"}[act]] = list(kw.values())[0]
            self._picker_items()
        elif act == "picker_tick":
            if kw["id"] in p["ticked"]:
                del p["ticked"][kw["id"]]
            else:
                p["ticked"][kw["id"]] = next(it for it in p["items"] if it["id"] == kw["id"] and it["source"] == kw["source"])
        elif act == "picker_apply":
            msg = apply(list(p["ticked"].values()))
            self.picker, self.park_counts = None, None
            return msg
        return ""

    def _switch(self, mode):
        self.node.parm("ia_mode").set(mode)
        self._road_clear()
        self.kz_pts, self.kz_free = [], None
        self.ring.show(False)
        self.hbox.show(False)
        self._overlays(force=True)
        self._hud()
        self._handle(force=True)

    # ----- drawing
    def _drawables(self):
        return ([self.ring, self.hbox, self.sbox, self.locked, self.gone, self.ovr, self.marks, self.ghost, self.snapmark,
                 self.linkroad, self.parks, self.phover, self.kzd, self.kzs, self.kzx, self.kzm] + list(self.cells.values()) + list(self.ems.values()))

    def _park_rings(self, ids):
        """1.38: the rings of the green areas `ids` of the last build."""
        return [ring for aid, ring in self._m()._LOT_CACHE.get("green_areas") or () if aid in ids] if ids else []

    def _parks_draw(self):
        """1.38 Vegetation: the Park Areas selection outlined in yellow (only in the Vegetation tool)."""
        sel = self.node.evalParm("veg_sel").split() if self._mode() == "veg" else []
        rings = self._park_rings(set(sel))
        if rings:
            self.parks.setGeometry(outline_geo(rings))
        self.parks.show(bool(rings))

    def _park_hover(self, mode, p):
        """1.38 Vegetation: the green area under the mouse, outlined in green."""
        area = self._m().green_area_at(p[0], p[2]) if mode == "veg" and p is not None else None
        rings = self._park_rings({area}) if area else []
        if rings:
            self.phover.setGeometry(outline_geo(rings))
        self.phover.show(bool(rings))

    def _linked(self):
        """1.21 Blueprint: follow a selection made on the map (a lot gets the selection box, a road its centre line)."""
        root = self.node.evalParm("city_root").rstrip("/")
        s = self._m().BLUEPRINT_SEL.get(root)
        if not s or s["serial"] == self.link_serial:
            return
        self.link_serial = s["serial"]
        ix = self._index()
        self.sel = ix["row"].get(s["id"]) if ix and s["kind"] == "lot" else None
        self._box(self.sbox, self.sel)
        road = next((r for r in (ix["roads"] if ix else ()) if r[0] == s["id"]), None) if s["kind"] == "road" else None
        if road:
            self.linkroad.setGeometry(outline_geo([road[1]], closed=False))
        self.linkroad.show(road is not None)

    def _cell_drawable(self, name, color):
        d = self.cells.get(name)
        if d is None:
            d = self.cells[name] = hou.GeometryDrawable(self.scene_viewer, hou.drawableGeometryType.Point, "metropolaris_cells_" + name)
            d.setParams({"color1": hou.Vector4(tuple(color) + (1.0,)), "radius": 3.0})
        return d

    def _overlays(self, force=False):
        """Locked buildings (blue boxes), demolished footprints (red), and in the paint modes the painted cells."""
        ix, a, mode = self._index(), self._authored(), self._mode()
        key = (id(ix), ix and ix["serial"], self.node.evalParm("authored") if self.stroke is None else None, mode,
               self.node.evalParm("veg_sel"), self.node.evalParm("kz_sel"), self.node.evalParm("ia_kz_tool"), self.node.evalParm("ia_kz_layer"))
        if key == self.drawn_key and not force and self.stroke is None:
            return
        self.drawn_key = key
        self._parks_draw()
        self._kz_draw(a)
        rows = [ix["row"][i] for i in a["locked"] if ix and i in ix["row"]]
        self.locked.setGeometry(boxes_geo(box_corners(ix, rows) if rows else np.zeros((0, 8, 3))))
        self.locked.show(bool(rows))
        rows = [ix["row"][i] for i in a["demolished"] if ix and i in ix["row"]]
        self.gone.setGeometry(boxes_geo(box_corners(ix, rows, flat=True) if rows else np.zeros((0, 8, 3))))
        self.gone.show(bool(rows))
        rows = [ix["row"][i] for i in a["overrides"] if ix and i in ix["row"]] if mode == "override" else []
        self.ovr.setGeometry(boxes_geo(box_corners(ix, rows) if rows else np.zeros((0, 8, 3))))
        self.ovr.show(bool(rows))
        groups = {}
        c = a["cell"]
        if mode in ("zone", "district"):  # District Paint shows the painted cells too
            zc = self._m().ZONES
            for k, z in a["zones"].items():
                groups.setdefault(z, []).append(k)
            colors = {z: zc[z]["color"] for z in zc}
        elif mode in ("height", "density"):
            for k, v in a[mode].items():
                groups.setdefault("up" if v > 1 else "down", []).append(k)
            colors = {"up": (1.0, .55, .1), "down": (.2, .8, 1.0)}
        elif mode == "regen":
            groups = {"regen": list(a["reseed"])} if a["reseed"] else {}
            colors = {"regen": (.8, .4, 1.0)}
        elif mode == "sculpt":
            for k, v in a["ground"].items():
                groups.setdefault("ground_up" if v > 0 else "ground_down", []).append(k)
            colors = {"ground_up": (1.0, .55, .1), "ground_down": (.2, .8, 1.0)}
        elif mode == "style":
            for k, s in a["styles"].items():
                groups.setdefault("style_" + s, []).append(k)
            colors = {"style_" + s: STYLE_COLORS.get(s, (1, 1, 1)) for s in set(a["styles"].values())}
        for name, d in self.cells.items():
            if name not in groups:
                d.show(False)
        self._emitters_draw()
        for name, keys in groups.items():
            ij = np.array([[int(v) for v in k.split(",")] for k in keys], np.float64)
            cx, cz = (ij[:, 0] + .5) * c, (ij[:, 1] + .5) * c
            h = self._terrain()  # 1.19: on the hills
            pts = np.stack([cx, (np.asarray(h(cx, cz), np.float64) + .5) if h else np.full(len(ij), .3), cz], 1)
            d = self._cell_drawable(name, colors[name])
            d.setGeometry(points_geo(pts))
            d.show(True)

    def _ring_at(self, p, r):
        geo = hou.Geometry()
        ang = np.linspace(0, 2 * np.pi, RING + 1)
        h = self._terrain()  # 1.19: the ring lies on the hills
        xz = [(p[0] + r * np.cos(a), p[2] + r * np.sin(a)) for a in ang]
        pts = geo.createPoints([(x, (h(x, z) if h else p[1]) + .5, z) for x, z in xz])
        poly = geo.createPolygon(is_closed=False)
        for q in pts:
            poly.addVertex(q)
        return geo

    def _brush(self, p, ctrl=False, shift=False):
        mode = self._mode()
        if p is None or mode not in BRUSH:
            self.ring.show(False)
            return
        if mode == "zone":
            color = GREY if ctrl else tuple(self._m().ZONES[self.node.parm("ia_zone").evalAsString()]["color"]) + (1.0,)
        elif mode == "style":
            color = GREY if ctrl else tuple(STYLE_COLORS.get(self.node.parm("ia_style").evalAsString(), (1, 1, 1))) + (1.0,)
        elif mode == "sculpt":
            op = self._sculpt_op(ctrl)
            color = GREY if shift else (.2, .8, 1.0, 1.0) if op == "lower" else (1.0, .55, .1, 1.0) if op == "raise" else YELLOW
        else:  # height and density
            color = GREY if shift else (.2, .8, 1.0, 1.0) if ctrl else (1.0, .55, .1, 1.0)
        self.ring.setParams({"color1": hou.Vector4(color), "line_width": 2.0})
        self.ring.setGeometry(self._ring_at(p, self.node.evalParm("ia_radius")))
        self.ring.show(True)

    def _box(self, drawable, row, flat=False, ix=None):
        ix = ix or self._index()
        if row is None or ix is None:
            drawable.show(False)
            return
        drawable.setGeometry(boxes_geo(box_corners(ix, [row], flat)))
        drawable.show(True)

    # ----- 1.26 Edit Building: the edited index and the xform handle
    def _edited(self, ix):
        """The lot index with the authored edits applied (moved, turned, scaled), for picking and boxes in Edit Building."""
        edits = self._authored()["edit"] if ix is not None else {}
        rows = [(ix["row"][i], e) for i, e in edits.items() if i in ix["row"]] if edits else []
        if not rows:
            return ix
        key = (ix["serial"], self.node.evalParm("authored"))
        if getattr(self, "edited_key", None) != key:
            c, t, wd, y0, h = (np.array(ix[k], np.float64) for k in ("c", "t", "wd", "y0", "h"))
            for r, e in rows:
                mv, s = e.get("t", (0.0, 0.0, 0.0)), e.get("s", 1.0)
                yaw = np.arctan2(-t[r][1], t[r][0]) + np.radians(e.get("ry", 0.0))
                c[r] += (mv[0], mv[2])
                y0[r] += mv[1]
                t[r] = (np.cos(yaw), -np.sin(yaw))
                wd[r] *= s
                h[r] *= s
            self.edited_key, self.edited_ix = key, dict(ix, c=c, t=t, wd=wd, y0=y0, h=h)
        return self.edited_ix

    def _handle(self, force=False):
        """Show the handle on the selected building in Edit Building (hidden otherwise); move it when the fields change."""
        n = self.node
        on = self._mode() == "edit" and bool(n.evalParm("ia_ed_id"))
        key = (on, n.evalParm("ia_ed_id"), tuple(n.parmTuple("ia_ed_t").eval()), n.evalParm("ia_ed_ry"), n.evalParm("ia_ed_s"))
        if key == getattr(self, "handle_key", None) and not force:
            return
        self.handle_key = key
        try:
            self.scene_viewer.showHandle(HANDLE, on)
            if on:
                hou.Handle(self.scene_viewer, HANDLE).update()
        except Exception:
            if STRICT:
                raise

    def _gen(self):
        """(x, y, z, yaw) generated for the selected building, or None."""
        if self.node is None:  # Houdini asks for the handle's values before onEnter
            return None
        ix = self._index()
        row = ix["row"].get(self.node.evalParm("ia_ed_id")) if ix is not None else None
        return None if row is None else self._m().edit_gen(ix, row)

    @guarded
    def onStateToHandle(self, kwargs):
        g = self._gen() if kwargs.get("handle") == HANDLE else None
        if g is None:
            return
        n = self.node
        t, s = n.parmTuple("ia_ed_t").eval(), n.evalParm("ia_ed_s")
        kwargs["parms"].update(tx=g[0] + t[0], ty=g[1] + t[1], tz=g[2] + t[2], rx=0.0, ry=g[3] + n.evalParm("ia_ed_ry"), rz=0.0,
                               sx=s, sy=s, sz=s)

    @guarded
    def onBeginHandleToState(self, kwargs):
        if kwargs.get("handle") == HANDLE:
            self.scene_viewer.beginStateUndo("Metropolaris Edit Building")

    @guarded
    def onHandleToState(self, kwargs):
        """A handle drag: the fields follow (UI_ONLY, so nothing cooks); the release writes the edit."""
        g = self._gen() if kwargs.get("handle") == HANDLE else None
        if g is None:
            return
        n, p, mod = self.node, kwargs["parms"], kwargs.get("mod_parms") or ()
        n.parmTuple("ia_ed_t").set((p["tx"] - g[0], p["ty"] - g[1], p["tz"] - g[2]))
        n.parm("ia_ed_ry").set((p["ry"] - g[3] + 180.0) % 360.0 - 180.0)
        axis = next((k for k in ("sx", "sy", "sz") if k in mod), None)
        if axis:  # the scale stays uniform: the axis dragged decides
            n.parm("ia_ed_s").set(max(float(p[axis]), .01))
        self.handle_key = None

    @guarded
    def onEndHandleToState(self, kwargs):
        if kwargs.get("handle") != HANDLE:
            return
        try:
            self._m().edit_apply(self.node, undo=False)
        finally:
            self.scene_viewer.endStateUndo()
        self._hud()

    @guarded
    def onDraw(self, kwargs):
        handle = kwargs["draw_handle"]
        if self.node is None:  # a draw before onEnter
            return
        self._linked()
        for d in self._drawables():
            d.draw(handle)

    # ----- HUD
    def _describe(self, row):
        ix = self._index()
        if row is None or ix is None:
            return "-"
        i = ix["ids"][row]
        a = self._authored()
        state = " (locked)" if i in a["locked"] else " (demolished)" if ix["gone"][row] else ""
        state += " (override)" if i in a["overrides"] else ""
        size = self.node.evalParm("tile_size")
        tile = ("T_%03d_%03d" % (int(np.floor(ix["c"][row][0] / size)), int(np.floor(-ix["c"][row][1] / size)))).replace("-", "m")
        style = ix["style"][row] if "style" in ix else ""
        return "%s  %s %s  %.0f m  %s%s%s" % (i, ix["zone"][row] or "-", ix["fam"][row], ix["h"][row], tile,
                                            "  " + style if style else "", state)

    def _describe_asset(self, asset):
        """1.37: the HUD line of a street asset or plant (layer, id, x, z, t)."""
        try:
            info = self._m().inspect_info(self.node.evalParm("city_root"), asset=asset, authored=self._authored())
        except Exception:
            if STRICT:
                raise
            info = None
        if not info:
            return "%s %s" % (asset[0], asset[1])
        return "%s  %s %s  %s%s" % (info["id"], info["category"], info["type"], os.path.basename(info["model_file"]) or info["model"],
                                    "  (swapped)" if info["swapped"] else "")

    def _hud(self):
        mode = self._mode()
        if self.hud is not None and not self.hud.alive():  # its viewer pane was closed: back to the native HUD
            self.hud = None
            self._legend_suppress(False)
        if self.hud_mode != mode:
            self.hud_mode, self.hud_vals = mode, None
            if self.hud is None:
                try:
                    self.scene_viewer.hudInfo(template=hud_template(mode, self._icon()))
                    self.scene_viewer.hudInfo(show=True)
                except Exception:
                    if STRICT:
                        raise
        a = self._authored()
        vals = {"mode": LABELS[mode], "mode_g": RAIL.index(mode) if mode in RAIL else 0,
                "v_hover": self._describe(self.hover) if self.asset is None or self.hover is not None else self._describe_asset(self.asset),
                "v_data": self._m().authored_summary(a)}
        if mode in ("zone", "district"):
            zp = "ia_zone" if mode == "zone" else "dp_zone"  # District Paint keeps its zone on the Districts tab
            vals["v_zone"] = "%d  %s" % (self.node.evalParm(zp) + 1, self.node.parm(zp).evalAsString())
        if mode in ("zone", "regen", "style", "sculpt"):
            vals["v_brush"] = "%.3g m" % self.node.evalParm("ia_radius")
        if mode == "sculpt":
            op = self.node.parm("ia_sculpt_op").evalAsString()
            vals["v_sculpt"] = "%d  %s  %s" % (self.node.evalParm("ia_sculpt_op") + 1, op,
                                               "%.3g m" % self.node.evalParm("ia_sculpt_amount") if op in ("raise", "lower") else
                                               "step %.3g m" % self.node.evalParm("ia_sculpt_step") if op == "terrace" else "")
        if mode == "style":
            vals["v_style"] = "%d  %s  (Region: %s)" % (self.node.evalParm("ia_style") + 1, self.node.parm("ia_style").evalAsString(),
                                                         self.node.parm("region").evalAsString())
        if mode in ("height", "density"):
            vals["v_brush"] = "%.3g m / %.2f" % (self.node.evalParm("ia_radius"), self.node.evalParm("ia_strength"))
        snapped = "  (on a %s)" % self.snap_kind if self.snap_kind else ""
        if mode in POINTS:
            cls = self.node.parm("ia_road_class").evalAsString()
            rtype = self._rt()
            what = {"road": "%s %g m" % (cls, self._m().ROAD_WIDTHS[cls]), "bridge": "bridge %g m up" % self.node.evalParm("ia_road_h"),
                    "rail": "railway %g m" % self.node.evalParm("ia_rail_w"),
                    "interchange": "%s interchange, %g m up" % (self.node.parm("ia_ikind").evalAsString(), self.node.evalParm("ia_road_h")),
                    "shore": "shore, beach %g m, sea %s" % (self.node.evalParm("ia_shore_beach"), "all round" if self.node.evalParm("ia_shore_island")
                                                          else self.node.parm("ia_shore_side").evalAsString())}[rtype]
            vals["v_road"] = "%s, %s, %d points, snap %g m%s%s" % (what, self._rm(), len(self.road_pts) + len(self.road_anchors),
                                                                 self.node.evalParm("ia_snap"),
                                                                 ", grid" if self.node.evalParm("ia_grid_snap") else "", snapped)
        if mode == "stamp":
            vals["v_stamp"] = self.stamp_info
        if mode == "override":
            h, fam, style = self._ov_values()
            lh = self.node.evalParm("level_height")
            vals["v_ov"] = "  ".join(("%.0f m (%d floors)" % (h, max(1, round(h / lh))) if h is not None else "height kept",
                                      fam or "type kept", style or "style kept"))
        if mode == "emitter":
            i = self.node.evalParm("ia_em_sel")
            e = next((x for x in self._m().atmo_emitters(self.node) if x["id"] == i), None)
            vals["v_em"] = "%s  %s, strength %.2g" % (i, e["kind"], e["strength"]) if e else "new: %s, strength %.2g" % (
                self.node.parm("ia_em_kind").evalAsString(), self.node.evalParm("ia_em_strength"))
        if mode == "kz":
            zid = self.node.evalParm("kz_sel")
            z = next((z for z in self._m().kzones_of(self.node) if z["id"] == zid), None)
            vals["v_kz"] = "%s | %s | layer %s" % ("%s %s" % (zid, z["name"]) if z else "no zone selected", self.node.parm("ia_kz_tool").evalAsString(),
                                                   self.node.evalParm("ia_kz_layer") or "-")
        if mode == "edit":
            n = self.node
            i, e = n.evalParm("ia_ed_id"), a["edit"].get(n.evalParm("ia_ed_id"), {})
            vals["v_edit"] = "%s  %s" % (i, "  ".join("%s %s" % (k, v) for k, v in sorted(e.items())) or "not edited") if i else "-"
        self._handle()
        if vals != self.hud_vals:
            self.hud_vals = vals
            try:
                if self.hud is not None:
                    edits = sum(len(a[k]) for k in EDIT_KEYS if k in a)
                    try:
                        legend = self._m().legend_html(self.node) if self.node.evalParm("show_legend") else ""
                    except Exception:
                        legend = ""
                    self.hud.update(hud_model(mode, vals, self.node.name(), self._version(), edits), legend)
                else:
                    self.scene_viewer.hudInfo(values=vals)
            except Exception:
                if STRICT:
                    raise
        if self.hud is not None:
            self._shud_refresh()
        warn = ""
        if mode in ("zone", "density", "district") and self.node.parm("zone_mode").evalAsString() == "off":
            warn = " Zoning is Off (Districts tab): this shows once it is Automatic or Painted."
        self.scene_viewer.setPromptMessage("Metropolaris %s: %s.%s" % (LABELS[mode], "; ".join("%s %s" % (b, a_) for a_, b in HINTS[mode]), warn))

    # ----- 1.32 Deploy Asset: an asset dragged from the Library panel onto a building
    def _drop_filter(self, on):
        """Watch the application for the Library panel's drag while this state is the current one."""
        app = QtWidgets.QApplication.instance() if QtCore is not None else None
        if app is None:  # no Qt (hython)
            return
        if on and self.drop_filter is None:
            self.drop_filter = _DropFilter(self)
            app.installEventFilter(self.drop_filter)
        elif not on and self.drop_filter is not None:
            app.removeEventFilter(self.drop_filter)
            self.drop_filter = None
            self.drag_end()

    def drag_end(self):
        self.marks.show(False)
        self._redraw()

    def _redraw(self):
        """Houdini does not redraw the viewport during a Qt drag: ask for it so onDraw shows or hides the box."""
        try:
            self.scene_viewer.curViewport().draw()
        except AttributeError:  # a stub viewer without a viewport (tests)
            pass

    def _drop_row(self, obj, pos, ix):
        """Row of the building under `pos` (local, top left origin) of the viewport widget `obj`, or None."""
        ray = self._drop_ray(obj, pos)
        row = None if ray is None else pick_lot(ix, *ray)
        return None if row is None or ix["gone"][row] else row

    def _drop_target(self, obj, pos, ix):
        """1.37: what a drop at `pos` lands on: (row, None) for a building, (None, asset) for a street asset or plant standing in
        front of it (pick_asset), (None, None) for nothing."""
        ray = self._drop_ray(obj, pos)
        if ray is None:
            return None, None
        row, asset = self._demolish_pick(ix, *ray)
        return (None if row is None or ix["gone"][row] else row), asset

    def _drop_ray(self, obj, pos):
        """The view ray (origin, direction) under `pos` of the viewport widget `obj`, or None outside this viewer's viewports."""
        k = obj.devicePixelRatioF()
        x, y = pos.x() * k, (obj.height() - pos.y()) * k  # Houdini's viewport origin is the bottom left
        vps = [(vp, tuple(vp.size())) for vp in self.scene_viewer.viewports() if tuple(vp.size())[2:] != (101, 101)]  # 101 x 101: hidden
        # the widget of this Scene Viewer's viewports (not another Houdini pane): its size is that of their union
        if not vps or abs(max(s[0] + s[2] for _, s in vps) - obj.width() * k) > 2 or abs(max(s[1] + s[3] for _, s in vps) - obj.height() * k) > 2:
            return None
        for vp, (vx, vy, w, h) in vps:
            if vx <= x < vx + w and vy <= y < vy + h:
                return view_ray(vp, x - vx, y - vy, vp.defaultCamera().pivot())
        return None

    def on_drag(self, obj, event, drop):
        """The Library panel's drag at `event` (widget `obj`): over a viewport, the building under the mouse gets a green box
        and the drop puts the asset on it. True when the event is taken (the cursor shows no drop over empty ground)."""
        if obj.objectName() not in VIEW_WIDGETS:
            return False
        ix = self._index()
        if ix is None:
            return False
        row, asset = self._drop_target(obj, event.position().toPoint() if hasattr(event, "position") else event.pos(), ix)
        if asset is not None:  # 1.37 Deploy anything: a street asset or plant takes the dragged asset
            self.drag_end()
            if not drop:
                self.snapmark.setParams({"color1": hou.Vector4(GREEN), "radius": 9.0})
                self.snapmark.setGeometry(points_geo([(asset[2], 1.5, asset[3])]))
                self.snapmark.show(True)
                obj.update()
                self._redraw()
                event.acceptProposedAction()
                return True
            self.snapmark.show(False)
            event.acceptProposedAction()
            self.swap_asset(asset, bytes(event.mimeData().data(ASSET_MIME)).decode("utf-8").split("\n")[0].strip())
            return True
        if row is None:
            self.drag_end()
            if not drop:
                self.scene_viewer.setPromptMessage("Metropolaris Deploy Asset: no building under the cursor (a street, a demolished building or outside the viewport).")
            event.ignore()
            return True
        if not drop:
            self.marks.setParams({"color1": hou.Vector4(GREEN), "line_width": 3.0})
            self.marks.setGeometry(boxes_geo(box_corners(ix, [row])))
            self.marks.show(True)
            obj.update()  # the viewport does not redraw by itself during a drag
            self._redraw()
            event.acceptProposedAction()
            return True
        self.drag_end()
        event.acceptProposedAction()
        self.place_asset(ix["ids"][row], bytes(event.mimeData().data(ASSET_MIME)).decode("utf-8").split("\n")[0].strip())
        return True

    def swap_asset(self, asset, file):
        """1.37 Deploy anything: the street asset or plant `asset` (layer, id, x, z, t) takes the Library asset `file` (dropping the
        asset it already has gives it back the city's own; one undo step)."""
        m = self._m()
        layer, aid, x, z = asset[:4]
        try:
            a = m.authored_load(self.node.evalParm("authored"))
            same = any(abs(p[0] - x) < m.REMOVE_TOL and abs(p[1] - z) < m.REMOVE_TOL and p[2] == file.replace("\\", "/")
                       for p in a.get("swapped", {}).get(layer, ()))
            if not same:
                m.asset_size(file)
            m.authored_swap_assets(a, [(layer, x, z)], None if same else file)
            with hou.undos.group("Metropolaris Swap Asset"):
                self.node.parm("authored").set(m.authored_dump(a))
            msg = ("Metropolaris Swap Asset: %s %s %s (Ctrl+Z undoes it)." % (layer, aid, "is back to the city's own" if same else
                                                                               "now uses " + os.path.basename(file)))
        except ValueError as exc:
            msg = "Metropolaris Swap Asset: %s." % exc
        self._overlays()
        self.scene_viewer.setPromptMessage(msg)
        return msg

    def place_asset(self, id, file):
        """Replace building `id` with the Library asset `file` (it keeps its proportions, shrunk to fit; one undo step)."""
        m = self._m()
        try:
            m.asset_size(file)
            a = m.authored_load(self.node.evalParm("authored"))
            m.authored_edit(a, id, model=file, fit="keep")
            with hou.undos.group("Metropolaris Deploy Asset"):  # a drop is not a state callback: no beginStateUndo
                self.node.parm("authored").set(m.authored_dump(a))
            msg = "Metropolaris Deploy Asset: %s now uses %s (Ctrl+Z undoes it)." % (id, os.path.basename(file))
        except ValueError as exc:
            msg = "Metropolaris Deploy Asset: %s." % exc
        if self.node.evalParm("ia_ed_id") == id:
            m.edit_select(self.node, id)  # Edit Building's fields show the new model, so its next apply keeps it
        self._overlays()
        self.scene_viewer.setPromptMessage(msg)
        return msg

    def _icon(self):
        try:
            return self.node.type().definition().icon() or "MISC_paint"
        except Exception:
            return "MISC_paint"

    # ----- events
    def _ray(self, ui_event):
        o, d = ui_event.ray()
        return np.array(tuple(o), np.float64), np.array(tuple(d), np.float64)

    def _terrain(self):
        """Ground h(x, z) of the city as the brushes see it (1.19): the generated terrain of the last build plus the
        sculpted offsets of the authored data (the stroke's own while sculpting). None when flat."""
        ix = self._index()
        root = self.node.evalParm("city_root").rstrip("/")
        ground = self._authored()["ground"]
        key = (ix and ix["serial"], root, tuple(sorted(ground.items())))
        if key != getattr(self, "terrain_key", None):
            self.terrain_key = key
            self.terrain_fn = self._m().terrain_with(self._m().GROUND.get(root), ground)
        return self.terrain_fn

    def _ground(self, o, d):
        """Where the ray meets the ground: the plane y = 0, or the terrain (1.19), found by marching down the ray from
        above the highest ground and refining the first crossing."""
        h = self._terrain()
        if h is None:
            if abs(d[1]) < 1e-9:
                return None
            t = -o[1] / d[1]
            return o + t * d if t > 0 else None
        if d[1] >= -1e-6:
            return None
        lo_y, hi_y = -200.0, 1000.0  # the ground stays inside: relief up to 300 m, sculpting -150 .. +400 m
        t0, t1 = max((o[1] - hi_y) / -d[1], 0.0), (o[1] - lo_y) / -d[1]
        below = lambda t: o[1] + t * d[1] - h(o[0] + t * d[0], o[2] + t * d[2]) <= 0
        n = 200
        prev = t0
        for k in range(1, n + 1):
            t = t0 + (t1 - t0) * k / n
            if below(t):
                a, b = prev, t
                for _ in range(30):
                    mid = .5 * (a + b)
                    a, b = (a, mid) if below(mid) else (mid, b)
                return o + b * d
            prev = t
        return None

    @guarded
    def onMouseEvent(self, kwargs):
        ev = kwargs["ui_event"]
        dev, reason = ev.device(), ev.reason()
        R = hou.uiEventReason
        o, d = self._ray(ev)
        p = self._ground(o, d)
        mode = self._mode()
        if mode == "traffic":
            self.ring.show(False)
            self.hbox.show(False)
            return False
        ix = self._index()
        if mode in POINTS:
            self.ring.show(False)
            self.hbox.show(False)
            return self._road_mouse(reason, dev, p, ix)
        if mode == "stamp":
            self.ring.show(False)
            return self._stamp_mouse(reason, dev, o, d, p, ix)
        if mode == "emitter":
            self.ring.show(False)
            self.hbox.show(False)
            return self._emitter_mouse(reason, dev, o, d, p, ix)
        if mode == "kz":
            self.hbox.show(False)
            return self._kz_mouse(reason, dev, p)
        pix = self._edited(ix) if mode == "edit" else ix  # 1.26: edited buildings are picked where they stand
        self.hover, self.asset = self._demolish_pick(pix, o, d) if mode in ("demolish", "inspect") else (pick_lot(pix, o, d), None)
        ctrl, shift = dev.isCtrlKey(), dev.isShiftKey()
        if mode in ("demolish", "inspect"):
            self._asset_mark(self.asset)
        if mode in BRUSH:
            self.hbox.show(False)
            self._brush(p, ctrl, shift)
        else:
            self.ring.show(False)
            self._box(self.hbox, self.hover, bool(ix is not None and self.hover is not None and ix["gone"][self.hover]), ix=pix)
        start = reason in (R.Start, R.Picked) and dev.isLeftButton()
        if start:
            self.stroke, self.last, self.touched, self.ids, self.on = self._m().authored_load(self.node.evalParm("authored")), None, set(), [], None
            self.assets = []
        if self.stroke is not None and (start or reason == R.Active):
            self._stroke_step(mode, p, ix, ctrl, shift)
        if self.stroke is not None and reason in (R.Changed, R.Picked):
            self._commit(mode, ix)
        self._park_hover(mode, p)
        self._overlays()
        self._hud()
        if self.msg:
            self.scene_viewer.setPromptMessage(self.msg)
            self.msg = None
        return True

    def _demolish_pick(self, ix, o, d):
        """(row, asset) under the mouse for Demolish: the building a ray hits, or the street asset (a light, a tree, a car, a
        person, furniture) when it stands in front of it."""
        hit = pick_lot(ix, o, d, True)
        try:
            self.traffic_positions = None
            if self.node.parm("traffic_mode").evalAsString() != "off":
                self.traffic_positions = self._m().traffic_pick_positions(self.node, hou.frame())
            asset = self._m().pick_asset(o, d, vehicle_positions=self.traffic_positions) if self.traffic_positions is not None else self._m().pick_asset(o, d)
        except Exception:
            if STRICT:
                raise
            asset = None
        if asset is not None and (hit is None or asset[4] < hit[1]):
            return None, asset
        return (None if hit is None else hit[0]), None

    def _asset_mark(self, asset):
        """The point drawn on the asset Demolish would take (nothing while a stroke is marking its own)."""
        if self.stroke is not None and self.assets:
            return
        if asset is None:
            self.snapmark.show(False)
            return
        self.snapmark.setParams({"color1": hou.Vector4(RED), "radius": 9.0})
        point = (asset[2], 1.5, asset[3])
        if asset[0] == "vehicles" and getattr(self, "traffic_positions", None):
            x, y, z = self.traffic_positions.get(asset[1], point)
            point = (x, y + 1., z)
        self.snapmark.setGeometry(points_geo([point]))
        self.snapmark.show(True)

    def _stroke_step(self, mode, p, ix, ctrl, shift):
        m = self._m()
        if mode == "inspect":  # 1.37: the full card of the building or street asset clicked
            info = None
            try:
                root = self.node.evalParm("city_root")
                info = m.inspect_info(root, lid=None if self.hover is None or ix is None else ix["ids"][self.hover],
                                      asset=self.asset if self.hover is None else None, authored=self._authored())
            except Exception:
                if STRICT:
                    raise
            self.node.parm("ia_inspect").set(m.inspect_text(info))
        if mode in ("inspect", "edit"):
            self.sel = self.hover
            self._box(self.sbox, self.sel, ix=self._edited(ix) if mode == "edit" else None)
            self.linkroad.show(False)
            if ix is not None:  # 1.21: the Blueprint map selects it too
                self.link_serial = m.select_linked(self.node.evalParm("city_root"), "lot" if self.sel is not None else None,
                                                   None if self.sel is None else ix["ids"][self.sel])
            if mode == "edit" and self.on is None:  # 1.26: the building the Interactive tab and the handle edit
                self.on = "select"
                m.edit_select(self.node, "" if self.sel is None or ix is None else ix["ids"][self.sel])
                self._handle(force=True)
            return
        if mode == "demolish" and self.asset is not None:  # 1.36: a street asset (light, tree, car, person, furniture)
            layer, _, x, z, _ = self.asset
            if self.on is None:  # the first item decides: remove, or (already removed) bring back
                self.on = not any(abs(p[0] - x) < m.REMOVE_TOL and abs(p[1] - z) < m.REMOVE_TOL
                                  for p in self.stroke.get("removed", {}).get(layer, ()))
            if (layer, x, z) not in self.assets:
                self.assets.append((layer, x, z))
            self.snapmark.setParams({"color1": hou.Vector4(RED if self.on else GREY), "radius": 9.0})
            self.snapmark.setGeometry(points_geo([(a_[1], 1.5, a_[2]) for a_ in self.assets]))
            self.snapmark.show(True)
            return
        if mode == "veg":  # 1.37 Vegetation: the green areas a stroke touches, or a new one drawn on empty ground
            if p is None:
                return
            area = m.green_area_at(p[0], p[2])
            if self.on is None:  # Shift picks parks for Park Areas / Solo; else plant or draw
                if self.shud_on:  # 1.39 the Vegetation HUD: a click picks (Shift adds, Ctrl takes off), the Draw Area tool draws
                    self.on = ("draw", ctrl) if self.veg_tool == "draw" else ("pick", ctrl, not shift)
                else:
                    self.on = ("pick", ctrl) if shift else ("draw", ctrl) if area is None and not ctrl else ("area", ctrl)
                self.vpts = []
            if self.on[0] == "pick":
                if area is not None and area not in self.ids:
                    self.ids.append(area)
                return
            if self.on[0] == "area" and area is not None and area not in self.ids:
                self.ids.append(area)
            if self.on[0] == "draw" and (not self.vpts or np.hypot(*(p - self.vpts[-1])[[0, 2]]) > 2.0):
                self.vpts.append(p)
            mk = [(q[0], q[1] + .5, q[2]) for q in self.vpts] or [(p[0], p[1] + .5, p[2])]
            self.snapmark.setParams({"color1": hou.Vector4(GREY if ctrl else GREEN), "radius": 6.0})
            self.snapmark.setGeometry(points_geo(mk))
            self.snapmark.show(True)
            return
        if mode in ("demolish", "lock"):
            if self.hover is None:
                return
            i = ix["ids"][self.hover]
            kind = "demolished" if mode == "demolish" else "locked"
            if self.on is None:  # the first building decides: add, or (already in the set) remove
                self.on = i not in self.stroke[kind]
            if i not in self.ids:
                self.ids.append(i)
            rows = [ix["row"][k] for k in self.ids]
            self.marks.setParams({"color1": hou.Vector4((RED if mode == "demolish" else BLUE) if self.on else GREY), "line_width": 3.0})
            self.marks.setGeometry(boxes_geo(box_corners(ix, rows)))
            self.marks.show(True)
            return
        if mode == "district":  # 1.31 District Paint: the hovered building, or its whole street block
            if self.hover is None:
                return
            self.on = "clear" if ctrl else "set"
            rows = m.block_rows(ix, self.hover) if self.node.parm("dp_pick").evalAsString() == "block" else [self.hover]
            self.ids += [ix["ids"][r] for r in rows if ix["ids"][r] not in self.ids]
            self.marks.setParams({"color1": hou.Vector4(GREY if ctrl else tuple(m.ZONES[self.node.parm("dp_zone").evalAsString()]["color"]) + (1.0,)),
                                  "line_width": 3.0})
            self.marks.setGeometry(boxes_geo(box_corners(ix, [ix["row"][k] for k in self.ids])))
            self.marks.show(True)
            return
        if mode == "override":
            if self.hover is None:
                return
            i = ix["ids"][self.hover]
            if shift:  # copy the building under the mouse into the Override parameters, once per click
                if self.on is None:
                    self.on = "copy"
                    n = self.node
                    n.parm("ia_ov_h_on").set(1)
                    self._set("ia_ov_h", float(ix["h"][self.hover]), 3.0, 600.0)
                    fam = ix["fam"][self.hover]
                    n.parm("ia_ov_fam").set(fam if fam in n.parm("ia_ov_fam").menuItems() else "keep")
                    n.parm("ia_ov_style").set(ix["style"][self.hover] or n.parm("region").evalAsString())
                return
            self.on = "clear" if ctrl else "set"
            if i not in self.ids:
                self.ids.append(i)
            self.marks.setParams({"color1": hou.Vector4(GREY if ctrl else ORANGE), "line_width": 3.0})
            self.marks.setGeometry(boxes_geo(box_corners(ix, [ix["row"][k] for k in self.ids])))
            self.marks.show(True)
            return
        if p is None:
            return
        r = self.node.evalParm("ia_radius")
        if mode == "sculpt" and self.last is None:  # Flatten levels to the ground where the stroke starts
            self.sculpt_target = float(p[1])
        # dabs every half radius from the last point, so a fast stroke leaves no gaps
        a0 = self.last if self.last is not None else p
        n = max(1, int(np.ceil(np.hypot(*(p - a0)[[0, 2]]) / max(r * .5, 1e-3))))
        for k in range(1, n + 1) if self.last is not None else [1]:
            q = a0 + (p - a0) * (k / n)
            if mode == "zone":
                m.authored_paint_zone(self.stroke, q[0], q[2], r, None if ctrl else self.node.parm("ia_zone").evalAsString())
            elif mode == "regen":
                m.authored_paint_reseed(self.stroke, q[0], q[2], r, self.touched, reset=ctrl)
            elif mode == "style":
                m.authored_paint_style(self.stroke, q[0], q[2], r, None if ctrl else self.node.parm("ia_style").evalAsString())
            elif mode == "sculpt":
                nd = self.node
                m.authored_sculpt(self.stroke, q[0], q[2], r, "reset" if shift else self._sculpt_op(ctrl), nd.evalParm("ia_sculpt_amount"),
                                  self.touched, m.GROUND.get(nd.evalParm("city_root").rstrip("/")), self.sculpt_target,
                                  nd.evalParm("ia_sculpt_step"))
            else:  # height or density
                s = self.node.evalParm("ia_strength")
                m.authored_paint_height(self.stroke, q[0], q[2], r, None if shift else 1.0 / (1.0 + s) if ctrl else 1.0 + s,
                                        self.touched, mode)
        self.last = p

    def _commit(self, mode, ix):
        m, a = self._m(), self.stroke
        if mode in ("demolish", "lock") and self.ids:
            m.authored_set(a, "demolished" if mode == "demolish" else "locked", self.ids, self.on, ix)
        if mode == "demolish" and self.assets:  # 1.36
            m.authored_remove_assets(a, [(layer, x, z) for layer, x, z in self.assets], bool(self.on))
            self.assets = []
            self.snapmark.show(False)
        msg = None
        if mode == "veg" and self.shud_on and self.on is not None:
            self.shud_msg = ""  # the HUD shows the pick, not the last button's message
        if mode == "veg" and self.on is not None and self.on[0] == "pick":  # 1.38: the Park Areas selection (veg_sel)
            cur = self.node.evalParm("veg_sel").split()
            replace = len(self.on) > 2 and self.on[2]
            new = ([] if not self.ids and not self.on[1] else [i for i in cur if i not in self.ids] if self.on[1]
                   else list(self.ids) if replace else cur + [i for i in self.ids if i not in cur])
            self.scene_viewer.beginStateUndo("Metropolaris Park Areas")
            try:
                self.node.parm("veg_sel").set(" ".join(new))
            finally:
                self.scene_viewer.endStateUndo()
            msg = "Metropolaris Park Areas: %d selected (press Scatter Selected on the Vegetation tab)." % len(new)
        elif mode == "veg" and self.on is not None:  # 1.37 Vegetation
            name = self.node.parm("ia_veg_planting").evalAsString()
            try:
                if self.on[0] == "area" and self.ids:
                    m.authored_planting(a, self.ids, None if self.on[1] else name)
                    msg = "Metropolaris Vegetation: %s %s." % (" ".join(self.ids), "back to Default Planting" if self.on[1] else "planted with " + (name or "nothing"))
                elif self.on[0] == "draw" and len(self.vpts) >= 3:
                    pid = m.authored_park_add(a, [(float(q[0]), float(q[2])) for q in self.vpts], "sidewalk", smooth=True)
                    if name:
                        m.authored_planting(a, [pid], name)
                    msg = "Metropolaris Vegetation: new green area %s%s." % (pid, " planted with " + name if name else "")
                    if self.shud_on:
                        self.node.parm("veg_sel").set(pid)  # picked: Scatter Selected plants it once the city has cooked
            except ValueError as exc:
                msg = "Metropolaris Vegetation: %s." % exc
            self.vpts = []
            self.snapmark.show(False)
        if mode == "district" and self.ids and self.on in ("set", "clear"):
            m.authored_paint_buildings(a, ix, [ix["row"][k] for k in self.ids],
                                       self.node.parm("dp_zone").evalAsString() if self.on == "set" else None)
        if mode == "override" and self.ids and self.on in ("set", "clear"):
            vals = self._ov_values() if self.on == "set" else (None, None, None)
            done = m.authored_override(a, self.ids, *vals)
            skipped = [i for i in self.ids if i not in done and (i in a["locked"] or i.startswith("as_"))]
            if skipped:
                msg = "Metropolaris Override: %s kept (locked buildings keep their values; edit a stamp in Building Stamp)." % " ".join(skipped)
        if mode in ("inspect", "edit") and self.sel is not None:
            self.scene_viewer.setPromptMessage("Metropolaris: %s" % self._describe(self.sel))
        self.stroke = None
        self.marks.show(False)
        self._write(a, LABELS[mode])
        self.msg = msg  # shown by onMouseEvent after the HUD's own prompt

    def _sculpt_op(self, ctrl=False):
        """Terrain Sculpt (retired, no key): the operation of the Sculpt menu; Ctrl swaps raise and lower."""
        op = self.node.parm("ia_sculpt_op").evalAsString()
        return {"raise": "lower", "lower": "raise"}.get(op, op) if ctrl else op

    def _ov_values(self):
        """Override (I): the height (or None), building type and style a click gives."""
        n = self.node
        fam, style = n.parm("ia_ov_fam").evalAsString(), n.parm("ia_ov_style").evalAsString()
        return (n.evalParm("ia_ov_h") if n.evalParm("ia_ov_h_on") else None, None if fam == "keep" else fam,
                None if style == "keep" else style)

    def _write(self, a, label):
        """Write the authored data, one undo step, only when it changed."""
        text = self._m().authored_dump(a)
        if text != self.node.evalParm("authored"):
            self.scene_viewer.beginStateUndo("Metropolaris %s" % label)
            try:
                self.node.parm("authored").set(text)
            finally:
                self.scene_viewer.endStateUndo()

    # ----- Emitter (1.28): manual atmosphere emitters in atmo_emitters
    def _emitter_point(self, o, d, p, ix):
        """Where a click puts an emitter: on the roof of the building under the mouse, else on the ground."""
        row = pick_lot(ix, o, d) if ix is not None else None
        if row is None or abs(d[1]) < 1e-9:
            return p
        y = float(ix["y0"][row] + ix["h"][row])
        return o + (y - o[1]) / d[1] * d

    def _emitter_draw_list(self, ems):
        sel = self.node.evalParm("ia_em_sel")
        groups = {}
        for e in ems:
            q = self.em_drag_p if e["id"] == self.em_drag and self.em_drag_p is not None else e["p"]
            groups.setdefault("sel" if e["id"] == sel else e["kind"], []).append((q[0], q[1] + .5, q[2]))
        on = self._mode() == "emitter"
        for k, d in self.ems.items():
            d.show(on and k in groups)
        for k, pts in groups.items() if on else ():
            d = self.ems.get(k)
            if d is None:
                d = self.ems[k] = hou.GeometryDrawable(self.scene_viewer, hou.drawableGeometryType.Point, "metropolaris_emitter_" + k)
                d.setParams({"color1": hou.Vector4(YELLOW if k == "sel" else EMITTER_COLORS[k]), "radius": 7.0})
            d.setGeometry(points_geo(pts))
            d.show(True)

    def _emitters_draw(self):
        try:
            ems = self._m().atmo_emitters(self.node)
        except ValueError:
            ems = []
        self._emitter_draw_list(ems)

    def _write_emitters(self, ems, label):
        """Write the emitters, one undo step, only when they changed."""
        text = self._m().emitters_dump(ems)
        if text != self.node.evalParm("atmo_emitters"):
            self.scene_viewer.beginStateUndo("Metropolaris %s" % label)
            try:
                self.node.parm("atmo_emitters").set(text)
            finally:
                self.scene_viewer.endStateUndo()

    def _emitter_mouse(self, reason, dev, o, d, p, ix):
        R = hou.uiEventReason
        m, n = self._m(), self.node
        q = self._emitter_point(o, d, p, ix)
        ems = m.atmo_emitters(n)
        near = None
        if q is not None and ems:
            dist = [np.hypot(e["p"][0] - q[0], e["p"][2] - q[2]) for e in ems]
            k = int(np.argmin(dist))
            near = ems[k] if dist[k] <= EMITTER_PICK else None
        if reason in (R.Start, R.Picked) and dev.isLeftButton():
            self.em_drag = self.em_drag_p = None
            if near is not None:  # select it (its kind and strength show on the tool's fields); a drag moves it
                n.parm("ia_em_sel").set(near["id"])
                n.parm("ia_em_kind").set(near["kind"])
                n.parm("ia_em_strength").set(near["strength"])
                self.em_drag = near["id"] if reason == R.Start else None
            elif q is not None:
                eid = m.emitters_add(ems, n.parm("ia_em_kind").evalAsString(), q, n.evalParm("ia_em_strength"))
                self._write_emitters(ems, "Add Emitter")
                n.parm("ia_em_sel").set(eid)
        elif reason == R.Active and self.em_drag and q is not None:
            self.em_drag_p = [float(v) for v in q]
        elif reason == R.Changed and self.em_drag:
            if self.em_drag_p is not None:
                for e in ems:
                    if e["id"] == self.em_drag:
                        e["p"] = self.em_drag_p
                self._write_emitters(ems, "Move Emitter")
            self.em_drag = self.em_drag_p = None
        self._emitter_draw_list(ems)
        self._hud()
        return True

    def _emitter_delete(self):
        n = self.node
        i = n.evalParm("ia_em_sel")
        ems = self._m().atmo_emitters(n)
        if not any(e["id"] == i for e in ems):
            return False
        self._write_emitters([e for e in ems if e["id"] != i], "Delete Emitter")
        n.parm("ia_em_sel").set("")
        self._emitters_draw()
        self._hud()
        return True

    # ----- Road Draw (1.15)
    def _road_arrays(self, ix):
        """Street segments and snap points (street ends and junctions) of the last build, kept until it changes."""
        key = None if ix is None else ix["serial"]
        if key == self.road_key and hasattr(self, "sa"):
            return
        self.road_key = key
        # 1.21: shared with the Blueprint map (metropolaris.road_snap_arrays / snap_plan_point)
        self.sa, self.sb, self.sr, self.sw, self.sv = self._m().road_snap_arrays(ix["roads"] if ix else ())

    def _snap(self, p, shift):
        """The point a click at p (x, z) adds: a street end or junction, else the nearest point of a street (within Snap
        Distance), else (Shift) the 15 degree direction from the last point, else p itself."""
        self._road_arrays(self._index())
        x, z, self.snap_kind = self._m().snap_plan_point((self.sa, self.sb, self.sr, self.sw, self.sv), p[0], p[1],
                                                         self.node.evalParm("ia_snap"), self.road_pts[:1])
        if self.snap_kind:
            return np.array((x, z), np.float64)
        if shift and self.road_pts:
            o = np.array(self.road_pts[-1], np.float64)
            v = p - o
            step = np.radians(15.0)
            ang = np.round(np.arctan2(v[1], v[0]) / step) * step
            self.snap_kind = "angle"
            return o + np.hypot(v[0], v[1]) * np.array([np.cos(ang), np.sin(ang)])
        self.snap_kind = None
        return p

    def _rt(self):
        return "rail" if self._mode() == "rail" else self.node.parm("ia_road_type").evalAsString()

    def _rm(self):
        return "interchange" if self._rt() == "interchange" else self.node.parm("ia_road_mode").evalAsString()

    def _cell(self):
        """The boundary's cell size (the Grid Snap grid), read again only when the authored data changes."""
        text = self.node.evalParm("authored")
        if getattr(self, "cell_key", None) != text:
            self.cell_key, self.cell_size = text, float(self._m().authored_load(text)["site"].get("cell", self._m().FILL_CELL))
        return self.cell_size

    def _road_q(self, p, shift):
        """The ground point (x, z) a click at p adds: on the cell grid with Grid Snap, else the street snap (not for a shore)."""
        if p is None:
            return None
        pp = np.array([p[0], p[2]])
        if self.node.evalParm("ia_grid_snap"):
            c = self._cell()
            self.snap_kind = "grid"
            return np.round(pp / c) * c
        if self._rt() in ("shore", "rail"):  # a coast or a railway never snaps onto a street
            self.snap_kind = None
            return pp
        return self._snap(pp, shift)

    def _road_mouse(self, reason, dev, p, ix):
        R = hou.uiEventReason
        q = self._road_q(p, dev.isShiftKey())
        mode = self._rm()
        xz = None if q is None else (float(q[0]), float(q[1]))
        if reason == R.Start and dev.isLeftButton():
            self.road_press, self.road_ctrl = True, dev.isCtrlKey()
            if xz is not None and not self.road_ctrl:
                if mode == "freehand":
                    self.road_free = [xz]
                elif mode == "bezier":
                    self.road_anchors.append([xz[0], xz[1], 0.0, 0.0])
                    self.road_pull = True
                elif mode == "interchange":
                    self.road_ic = [xz[0], xz[1], 0.0]
        elif reason == R.Active and xz is not None:
            if self.road_free is not None:
                if np.hypot(xz[0] - self.road_free[-1][0], xz[1] - self.road_free[-1][1]) >= 3.0:
                    self.road_free.append(xz)
            elif self.road_pull and self.road_anchors:
                a = self.road_anchors[-1]
                a[2], a[3] = xz[0] - a[0], xz[1] - a[1]
            elif self.road_ic is not None and np.hypot(xz[0] - self.road_ic[0], xz[1] - self.road_ic[1]) >= 5.0:
                self.road_ic[2] = float(np.arctan2(xz[1] - self.road_ic[1], xz[0] - self.road_ic[0]))
        elif reason in (R.Changed, R.Picked) and (self.road_press or reason == R.Picked):
            ctrl = self.road_ctrl if self.road_press else dev.isCtrlKey()
            pressed, self.road_press = self.road_press, False
            if ctrl:
                self._road_delete(None if p is None else np.array([p[0], p[2]]), ix)
            elif self.road_free is not None:
                free, self.road_free = self.road_free, None
                spread = max(np.hypot(f[0] - free[0][0], f[1] - free[0][1]) for f in free)
                if len(free) > 3 and spread >= 15.0:
                    self._road_commit(self._m().freehand_simplify(free))
                else:  # a click, not a stroke: a point
                    self._road_point(free[0])
            elif self.road_pull:
                self.road_pull = False
            elif self.road_ic is not None:
                ic, self.road_ic = self.road_ic, None
                self._road_interchange(ic)
            elif xz is not None and mode == "bezier":
                self.road_anchors.append([xz[0], xz[1], 0.0, 0.0])
            elif xz is not None and mode == "interchange":
                self._road_interchange([xz[0], xz[1], 0.0])
            elif xz is not None:
                self._road_point(xz)
        self._road_draw(q)
        self._hud()
        return True

    def _road_point(self, xz):
        if not self.road_pts or np.hypot(*(np.array(self.road_pts[-1]) - np.array(xz))) > .5:
            self.road_pts.append((float(xz[0]), float(xz[1])))

    def _road_draw(self, q):
        t, mode = self._rt(), self._rm()
        cur = [(float(q[0]), float(q[1]))] if q is not None else []
        self.ghost.setParams({"color1": hou.Vector4(YELLOW), "line_width": 2.0})
        m = self._m()
        geo, show = None, False
        if mode == "interchange":
            c = self.road_ic or (cur[0] + (0.0,) if cur else None)
            if c is not None:
                cs, sn = np.cos(c[2]), np.sin(c[2])
                polys = [[(c[0] + x * cs - z * sn, c[1] + x * sn + z * cs) for x, z in r["pts"]]
                         for r in m.interchange_roads(self.node.parm("ia_ikind").evalAsString(), self.node.evalParm("ia_road_h"))]
                geo, show = outline_geo(polys, False), True
        elif mode == "bezier" and self.road_anchors:
            anchors = [(x, z, -hx, -hz, hx, hz) for x, z, hx, hz in self.road_anchors] + [(c[0], c[1], 0, 0, 0, 0) for c in cur if not self.road_pull]
            try:
                pts = m.bezier_flatten(anchors)
            except ValueError:
                pts = [tuple(a[:2]) for a in self.road_anchors]
            handles = [[(x - hx, z - hz), (x + hx, z + hz)] for x, z, hx, hz in self.road_anchors if hx or hz]
            geo, show = outline_geo([pts] + handles, False), len(pts) >= 2
        else:
            pts = (self.road_free if self.road_free is not None else list(self.road_pts) + cur)
            if t == "shore":
                geo, show = outline_geo([pts], bool(self.node.evalParm("ia_shore_island"))), len(pts) >= 2
            else:
                cls = self.node.parm("ia_road_class").evalAsString()
                geo, show = road_ghost_geo(pts, {"bridge": 14.0, "rail": self.node.evalParm("ia_rail_w")}.get(t) or m.ROAD_WIDTHS[cls]), len(pts) >= 2
        self.ghost.setGeometry(geo if geo is not None else hou.Geometry())
        self.ghost.show(show)
        if q is not None and self.snap_kind:
            color = {"point": (.3, 1.0, .4, 1.0), "street": (.25, .6, 1.0, 1.0), "angle": (1.0, .85, .1, 1.0),
                     "grid": (1.0, 1.0, 1.0, 1.0)}[self.snap_kind]
            self.snapmark.setParams({"color1": hou.Vector4(color), "radius": 6.0})
            self.snapmark.setGeometry(points_geo([(q[0], .7, q[1])]))
            self.snapmark.show(True)
        else:
            self.snapmark.show(False)

    def _road_clear(self):
        self.road_pts, self.road_press, self.snap_kind = [], False, None
        self.road_free, self.road_anchors, self.road_pull, self.road_ic = None, [], False, None
        self.ghost.show(False)
        self.snapmark.show(False)

    def _road_finish(self):
        """Enter: the Bezier anchors, else the clicked points, become the road (or bridge, or shore)."""
        if self.road_anchors:
            a, self.road_anchors, self.road_pull = self.road_anchors, [], False
            if len(a) < 2:
                self.scene_viewer.setPromptMessage("Metropolaris Road Draw: a Bezier line needs two anchors.")
                return
            return self._road_commit(self._m().bezier_flatten([(x, z, -hx, -hz, hx, hz) for x, z, hx, hz in a]))
        need = 3 if self._rt() == "shore" and self.node.evalParm("ia_shore_island") else 2
        if len(self.road_pts) < need:
            self.scene_viewer.setPromptMessage("Metropolaris Road Draw: click at least %d points, then press Enter." % need)
            return
        self._road_commit(list(self.road_pts))

    def _write_new(self, fn, label, done):
        """Run `fn(a)` on the authored data and write it; a ValueError (a shore that crosses itself) is shown, nothing written."""
        m = self._m()
        a = m.authored_load(self.node.evalParm("authored"))
        try:
            what = fn(m, a)
        except ValueError as e:
            self._road_clear()
            self.scene_viewer.setPromptMessage("Metropolaris Road Draw: %s." % e)
            return
        self._road_clear()
        self._write(a, label)
        self.scene_viewer.setPromptMessage("Metropolaris: %s." % done(what))

    def _road_commit(self, pts):
        t, n = self._rt(), self.node
        n_pts = len(pts)
        if t == "bridge":
            return self._write_new(lambda m, a: m.authored_bridge_add(a, pts, h=n.evalParm("ia_road_h")), "Bridge",
                                   lambda rid: "bridge %s built (%d points)" % (rid, n_pts))
        if t == "shore":
            return self._write_new(lambda m, a: m.authored_shore_add(a, pts, water=n.parm("ia_shore_side").evalAsString(),
                                                                     beach=n.evalParm("ia_shore_beach"),
                                                                     closed=bool(n.evalParm("ia_shore_island"))), "Shore",
                                   lambda rid: "shore %s built (%d points)" % (rid, n_pts))
        if t == "rail":
            r, wd = self._m().BLUEPRINT_ROADS["rail"], n.evalParm("ia_rail_w")
            return self._write_new(lambda m, a: m.authored_add_road(a, pts, r["cls"], w=wd, kind="rail"), "Railway",
                                   lambda rid: "railway %s built (%d points)" % (rid, n_pts))
        cls = n.parm("ia_road_class").evalAsString()
        return self._write_new(lambda m, a: m.authored_add_road(a, pts, cls), "Road Draw",
                               lambda rid: "road %s built (%d points)" % (rid, n_pts))

    def _road_interchange(self, ic):
        n = self.node
        kind, h = n.parm("ia_ikind").evalAsString(), n.evalParm("ia_road_h")
        return self._write_new(lambda m, a: m.authored_interchange_add(a, ic[0], ic[1], ic[2], kind, h), "Interchange",
                               lambda ids: "%s interchange built (%d roads)" % (kind, len(ids)))
    def _road_delete(self, p, ix):
        self._road_arrays(ix)
        if p is None or not len(self.sa):
            return
        d, _ = seg_nearest(p, self.sa, self.sb)
        i = int(np.argmin(d))
        rid, _, w, mine = ix["roads"][self.sr[i]][:4]
        if d[i] > w / 2 + 3:
            self.scene_viewer.setPromptMessage("Metropolaris Road Draw: no street under the mouse.")
            return
        m = self._m()
        a = m.authored_load(self.node.evalParm("authored"))
        try:
            m.authored_remove_road(a, rid)
        except ValueError as e:  # the map is older than the authored data
            self.scene_viewer.setPromptMessage("Metropolaris Road Draw: %s." % e)
            return
        self._write(a, "Delete Road")
        self.scene_viewer.setPromptMessage("Metropolaris: street %s deleted%s." % (rid, "" if mine else " (a street of the plan, kept in roads_removed)"))

    # ----- Building Stamp (1.17)
    def _stamp_spec(self, a):
        """What the next click places: dict(fam or model, w, d, h, size, label), or None (no model found)."""
        n = self.node
        if n.parm("ia_stamp_src").evalAsString() != "model":
            fam = n.parm("ia_stamp_fam").evalAsString()
            w, d, h = (n.evalParm(k) for k in ("ia_stamp_w", "ia_stamp_d", "ia_stamp_h"))
            return dict(fam=fam, w=w, d=d, h=h, label="%s %g x %g x %g m" % (fam, w, d, h))
        spec = n.evalParm("ia_stamp_file")
        if spec != self.models_key:
            self.models_key, self.models = spec, stamp_models(spec)
        if not self.models:
            return None
        k = (len(a["stamps"]) % len(self.models) if n.parm("ia_stamp_pick").evalAsString() == "sequential"
             else random.Random(len(a["stamps"])).randrange(len(self.models)))
        f, size = self.models[k], n.evalParm("ia_stamp_size")
        mw, mh, md = self._m().model_size(f)
        hip = hou.text.expandString("$HIP")
        if hip and f.startswith(hip + "/") and os.path.expandvars("$HIP") == hip:  # keep the scene portable
            f = "$HIP" + f[len(hip):]
        return dict(model=f, size=size, w=size * mw, d=size * md, h=size * mh,
                    label="%s %g m (%d of %d)" % (os.path.basename(f), size, k + 1, len(self.models)))

    def _stamp_plan(self, p, ix, a):
        """Where a click at the ground point p places the stamp: dict(x, z, yaw, w, d, h, box, hits, spec), or None."""
        spec = self._stamp_spec(a)
        if spec is None or p is None:
            return None
        m, n = self._m(), self.node
        c = np.array([p[0], p[2]], np.float64)
        rot = n.evalParm("ia_stamp_rot")
        yaw, w, d = rot, spec["w"], spec["d"]
        self._road_arrays(ix)
        aligned = False
        if n.evalParm("ia_stamp_align") and len(self.sa):
            dist, q = seg_nearest(c, self.sa, self.sb)
            i = int(np.argmin(dist))
            try:
                walk = n.evalParm("sidewalk")
            except Exception:
                walk = 3.0
            if dist[i] <= self.sw[i] / 2 + walk + max(w, d) + 20:
                u = self.sb[i] - self.sa[i]
                u /= max(np.hypot(*u), 1e-9)
                nv = np.array([-u[1], u[0]])
                side = 1.0 if np.dot(c - q[i], nv) >= 0 else -1.0
                s = -side * nv  # from the building toward the street: its front
                r = np.radians(rot)
                half = (abs(w * np.sin(r)) + abs(d * np.cos(r))) / 2  # its depth across the street, turned by rot
                c = q[i] - s * (self.sw[i] / 2 + walk + half)
                yaw, aligned = np.degrees(np.arctan2(s[0], s[1])) + rot, True
        yr = np.radians(yaw)
        t = (float(np.cos(yr)), float(-np.sin(yr)))
        box = m._corners((float(c[0]), float(c[1])), t, w, d)
        hits = [s["id"] for s in a["stamps"] if m._overlap(box, m.stamp_box(s))]
        reach = np.hypot(w, d) / 2
        if len(self.sa):
            dist, _ = seg_nearest(c, self.sa, self.sb)
            for i in np.nonzero(dist < reach + self.sw / 2)[0]:
                u = self.sb[i] - self.sa[i]
                L = float(np.hypot(*u))
                if L > 1e-6 and m._overlap(box, m._corners(tuple((self.sa[i] + self.sb[i]) / 2), tuple(u / L), L, self.sw[i])):
                    hits.append("a street")
                    break
        for i in a["locked"]:
            r = ix["row"].get(i) if ix else None
            if r is not None and np.hypot(*(ix["c"][r] - c)) < reach + np.hypot(*ix["wd"][r]) / 2 and \
                    m._overlap(box, m._corners(tuple(ix["c"][r]), tuple(ix["t"][r]), *ix["wd"][r])):
                hits.append(i)
        return dict(x=float(c[0]), z=float(c[1]), yaw=float(yaw) % 360, t=t, w=w, d=d, h=spec["h"], box=box, hits=hits,
                    spec=spec, aligned=aligned)

    def _stamp_draw(self, plan):
        if plan is None:
            self.ghost.show(False)
            spec = self.node.evalParm("ia_stamp_file")
            self.stamp_info = "no USD model found in %s" % spec if self.node.parm("ia_stamp_src").evalAsString() == "model" else "-"
            return
        ok = not plan["hits"] or self.node.evalParm("ia_stamp_overlap")
        color = (.3, 1.0, .4, 1.0) if not plan["hits"] else (1.0, .6, .1, 1.0) if ok else RED
        self.ghost.setParams({"color1": hou.Vector4(color), "line_width": 2.0})
        self.ghost.setGeometry(stamp_ghost_geo((plan["x"], plan["z"]), plan["t"], plan["w"], plan["d"], plan["h"]))
        self.ghost.show(True)
        self.stamp_info = "%s, yaw %.0f%s%s" % (plan["spec"]["label"], plan["yaw"], ", facing the street" if plan["aligned"] else "",
                                               "  OVERLAPS %s" % ", ".join(plan["hits"][:3]) if plan["hits"] else "")

    # ----- 1.39 Key Zone: select a zone, draw its boundary, paint a layer's mask, stamp or erase items
    def _kz_tool(self):
        return self.node.parm("ia_kz_tool").evalAsString()

    def _kz_layer(self):
        """The layer Paint, Stamp and Erase work on: the Layer parameter, else the selected zone's first layer ('' when it has none)."""
        items = [t for t in self.node.parm("ia_kz_layer").menuItems() if t]  # the selected zone's layers
        got = self.node.evalParm("ia_kz_layer")
        return got if got in items else (items[0] if items else "")

    def _kz_ring(self, ring, excl, shift, source="draw"):
        """A drawn ring becomes the selected zone's boundary (a new zone of the New Zone Type when none is selected; Shift adds the ring
        beside the zone's others; an exclusion ring cuts a hole). Returns the prompt message."""
        m, n = self._m(), self.node
        try:
            ring = m.kz_ring_clean(ring)
        except ValueError as exc:
            return "Metropolaris Key Zone: %s." % exc
        zid = n.evalParm("kz_sel")
        if excl and not zid:
            return "Metropolaris Key Zone: select a zone first (Select Zone), then cut the hole."
        if not zid:
            self.scene_viewer.beginStateUndo("Metropolaris Add Key Zone")
            try:
                zid = m.kz_zone_add(n, n.parm("ia_kz_preset").evalAsString(), group=False)
            finally:
                self.scene_viewer.endStateUndo()
        a = m.authored_load(n.evalParm("authored"))
        cur = ((a.get("keyzones") or {}).get("bounds") or {}).get(zid) or {"incl": [], "excl": []}
        if excl:
            m.authored_kz_bounds(a, zid, excl=cur["excl"] + [ring], source=cur.get("source") or source)
        else:
            m.authored_kz_bounds(a, zid, incl=cur["incl"] + [ring] if shift else [ring], source=source)
        self._write(a, "Key Zone Boundary")
        return "Metropolaris Key Zone: %s %s." % (zid, "hole cut" if excl else "boundary set")

    def _kz_ghost(self, cur):
        """The ring being drawn (polygon corners or the freehand stroke), with the mouse as its last point."""
        pts = list(self.kz_free if self.kz_free is not None else self.kz_pts) + ([cur] if cur is not None and self.kz_free is None else [])
        self.ghost.setParams({"color1": hou.Vector4(RED if self._kz_tool() == "exclude" else YELLOW), "line_width": 2.0})
        if len(pts) >= 2:
            self.ghost.setGeometry(outline_geo([pts], closed=False))
        self.ghost.show(len(pts) >= 2)

    def _kz_draw(self, a):
        """The Key Zone tool's overlays: every zone's boundary (green), the selected one (yellow), the holes (red), the painted cells of the layer."""
        on = self._mode() == "kz"
        k = a.get("keyzones") or {}
        bounds, sel = k.get("bounds") or {}, self.node.evalParm("kz_sel")
        for dr, rings in ((self.kzd, [r for z, v in bounds.items() if z != sel for r in v["incl"]]),
                          (self.kzs, list((bounds.get(sel) or {}).get("incl", ()))), (self.kzx, [r for v in bounds.values() for r in v["excl"]])):
            if on and rings:
                dr.setGeometry(outline_geo(rings))
            dr.show(bool(on and rings))
        cells = ((k.get("masks") or {}).get(sel) or {}).get(self._kz_layer(), {}) if on and self._kz_tool() == "paint" else {}
        pts = [(int(c.split(",")[0]) + .5, .4, int(c.split(",")[1]) + .5) for c in list(cells)[:MAX_BOXES]]
        if pts:
            self.kzm.setGeometry(points_geo(pts))
        self.kzm.show(bool(pts))

    def _kz_paint(self, xz, erase):
        """One dab of the mask brush: the cells under it join the stroke (weights, or 0 to erase)."""
        n, cells = self.node, self._m().kz_brush_cells(xz[0], xz[1], self.node.evalParm("ia_kz_radius"), self.node.evalParm("ia_kz_weight"))
        for c, w in cells.items():
            self.kz_cells[c] = 0.0 if erase else max(w, self.kz_cells.get(c, 0.0))
        pts = [(int(c.split(",")[0]) + .5, .5, int(c.split(",")[1]) + .5) for c in list(self.kz_cells)[:MAX_BOXES]]
        self.snapmark.setParams({"color1": hou.Vector4(GREY if erase else ORANGE), "radius": 4.0})
        self.snapmark.setGeometry(points_geo(pts))
        self.snapmark.show(bool(pts))

    def _kz_mouse(self, reason, dev, p):
        R = hou.uiEventReason
        m, n, tool = self._m(), self.node, self._kz_tool()
        ctrl, shift = dev.isCtrlKey(), dev.isShiftKey()
        xz = None if p is None else (float(p[0]), float(p[2]))
        msg = None
        if tool == "paint" and xz is not None:
            self.ring.setGeometry(self._ring_at(p, n.evalParm("ia_kz_radius")))
            self.ring.show(True)
        else:
            self.ring.show(False)
        ring_tool = tool in ("polygon", "freehand", "exclude")
        if reason == R.Start and dev.isLeftButton():
            self.road_press, self.kz_ctrl, self.kz_cells = True, ctrl, {}
            self.kz_free = [xz] if ring_tool and xz is not None else None
            if tool == "paint" and xz is not None:
                self._kz_paint(xz, ctrl)
        elif reason == R.Active and xz is not None and self.road_press:
            if self.kz_free is not None and np.hypot(xz[0] - self.kz_free[-1][0], xz[1] - self.kz_free[-1][1]) >= 1.0:
                self.kz_free.append(xz)
            elif tool == "paint":
                self._kz_paint(xz, self.kz_ctrl)
        elif reason in (R.Changed, R.Picked) and (self.road_press or reason == R.Picked):
            pressed, self.road_press = self.road_press, False
            ctrl = self.kz_ctrl if pressed else ctrl
            free, self.kz_free = self.kz_free, None
            a = m.authored_load(n.evalParm("authored"))
            zid, layer = n.evalParm("kz_sel"), self._kz_layer()
            if tool == "select" and xz is not None:
                have = [z["id"] for z in m.kzones_of(n)]
                hit = m.kz_zone_at(a, xz[0], xz[1], have)
                n.parm("kz_sel").set(hit or "")
                shown = [z for z in have if z in ((a.get("keyzones") or {}).get("bounds") or {})]
                msg = "Metropolaris Key Zone: %s." % ("%s selected" % hit if hit else "no zone here (outlined zones: %s; or draw one with Polygon / Freehand)" % (", ".join(shown) or "none yet"))
            elif ring_tool and free is not None and len(free) > 3 and max(np.hypot(f[0] - free[0][0], f[1] - free[0][1]) for f in free) >= 5.0:
                msg = self._kz_ring(free, tool == "exclude", shift, "freehand")
                self.kz_pts = []
            elif ring_tool and tool != "freehand" and xz is not None:  # a click: a corner (Ctrl takes the last one back)
                self.kz_pts = self.kz_pts[:-1] if ctrl else self.kz_pts + [xz]
            elif tool == "paint" and self.kz_cells:
                if zid and layer:
                    m.authored_kz_mask(a, zid, layer, self.kz_cells)
                    self._write(a, "Key Zone Paint")
                    msg = "Metropolaris Key Zone: %d cells %s on %s." % (len(self.kz_cells), "erased" if self.kz_ctrl else "painted", layer)
                else:
                    msg = "Metropolaris Key Zone: select a zone and a layer first (Interactive tab)."
                self.kz_cells = {}
                self.snapmark.show(False)
            elif tool in ("stamp", "erase") and xz is not None:
                if not (zid and layer):
                    msg = "Metropolaris Key Zone: select a zone and a layer first (Interactive tab)."
                elif tool == "stamp":
                    m.authored_kz_edit(a, zid, layer, "stamp", x=xz[0], z=xz[1], yaw=float(np.radians(n.evalParm("ia_kz_rot"))))
                    self._write(a, "Key Zone Stamp")
                    msg = "Metropolaris Key Zone: item stamped on %s." % layer
                else:
                    iid = m.kz_instance_near("kz:%s:%s" % (zid, layer), xz[0], xz[1])
                    if iid:
                        m.authored_kz_edit(a, zid, layer, "erase", ids=[iid])
                        self._write(a, "Key Zone Erase")
                    msg = "Metropolaris Key Zone: %s." % ("%s erased" % iid if iid else "no item of %s under the mouse" % layer)
        self._kz_ghost(xz)
        self._overlays()
        self._hud()
        if msg:
            self.scene_viewer.setPromptMessage(msg)
        return True
    def _stamp_mouse(self, reason, dev, o, d, p, ix):
        R = hou.uiEventReason
        m = self._m()
        a = m.authored_load(self.node.evalParm("authored"))
        self.stamp_p = p
        ctrl = dev.isCtrlKey()
        row = pick_lot(ix, o, d) if ctrl else None
        sid = ix["ids"][row] if row is not None and ix["ids"][row].startswith("as_") else None
        if ctrl:  # delete: highlight the stamped building under the mouse
            self.ghost.show(False)
            self._box(self.hbox, ix["row"][sid] if sid else None)
            self.stamp_info = "delete %s" % sid if sid else "no stamped building under the mouse"
            plan = None
        else:
            self.hbox.show(False)
            plan = self._stamp_plan(p, ix, a)
            self._stamp_draw(plan)
        msg = None
        if reason == R.Start and dev.isLeftButton():
            self.road_press = True
        elif reason in (R.Changed, R.Picked) and (self.road_press or reason == R.Picked):
            self.road_press = False
            if ctrl and sid:
                m.authored_remove_stamp(a, sid)
                self._write(a, "Delete Stamp")
                self.hbox.show(False)
                msg = "Metropolaris: stamped building %s deleted." % sid
            elif plan is not None and plan["hits"] and not self.node.evalParm("ia_stamp_overlap"):
                msg = ("Metropolaris Building Stamp: it would overlap %s (turn on Allow Overlap to place it anyway)."
                       % ", ".join(plan["hits"][:3]))
            elif plan is not None:
                s = plan["spec"]
                new = m.authored_add_stamp(a, plan["x"], plan["z"], plan["yaw"], w=s["w"], d=s["d"], h=s["h"],
                                           fam=s.get("fam", "block"), model=s.get("model", ""), size=s.get("size", 30.0))
                self._write(a, "Building Stamp")
                msg = "Metropolaris: %s placed (%s)." % (new, s["label"])
                self._stamp_draw(self._stamp_plan(p, self._index(), a))  # the next one (sequential / random pick)
        self._overlays()
        self._hud()
        if msg:  # after the HUD, which sets the prompt line to the mode's hints
            self.scene_viewer.setPromptMessage(msg)
        return True

    @guarded
    def onMouseWheelEvent(self, kwargs):
        dev = kwargs["ui_event"].device()
        sign = 1 if dev.mouseWheel() > 0 else -1 if dev.mouseWheel() < 0 else 0
        if sign and self._mode() == "stamp" and (dev.isCtrlKey() or dev.isShiftKey()):
            n = self.node
            if dev.isCtrlKey():
                n.parm("ia_stamp_rot").set((n.evalParm("ia_stamp_rot") + 15 * sign + 180) % 360 - 180)
            elif n.parm("ia_stamp_src").evalAsString() == "model":
                self._set("ia_stamp_size", n.evalParm("ia_stamp_size") * 1.1 ** sign, 4.0, 300.0)
            else:
                for k, lo, hi in (("ia_stamp_w", 4.0, 200.0), ("ia_stamp_d", 4.0, 200.0), ("ia_stamp_h", 3.0, 600.0)):
                    self._set(k, n.evalParm(k) * 1.1 ** sign, lo, hi)
            self._stamp_draw(self._stamp_plan(self.stamp_p, self._index(), self._authored()))
            self._hud()
            return True
        if not sign or self._mode() not in BRUSH:
            return False
        if dev.isShiftKey():
            self._set("ia_radius", self.node.evalParm("ia_radius") * 1.1 ** sign, 1.0, 2000.0)
        elif dev.isCtrlKey() and self._mode() == "sculpt":
            self._set("ia_sculpt_amount", self.node.evalParm("ia_sculpt_amount") * 1.1 ** sign, .1, 100.0)
        elif dev.isCtrlKey():
            self._set("ia_strength", self.node.evalParm("ia_strength") + .05 * sign, .05, 1.0)
        else:
            return False
        self._hud()
        return True

    @guarded
    def onKeyEvent(self, kwargs):
        dev = kwargs["ui_event"].device()
        key = dev.keyString()
        if key == "F1" and dev.isShiftKey() and self.hud is not None:  # Shift+F1 hides the HUD, as the native one
            self.hud.toggle()
            return True
        if self._mode() in POINTS:
            if key in ("Enter", "Return"):
                self._road_finish()
                self._hud()
                return True
            if key in ("Backspace", "BackSpace") and (self.road_pts or self.road_anchors):
                (self.road_anchors or self.road_pts).pop()
                self._road_draw(None)
                self._hud()
                return True
            if key in ("Esc", "Escape") and (self.road_pts or self.road_anchors or self.road_free is not None):
                self._road_clear()
                self.scene_viewer.setPromptMessage("Metropolaris: road cancelled.")
                self._hud()
                return True
        if self.picker is not None and key in ("Esc", "Escape"):
            self.picker = None
            self._hud()
            return True
        if self._mode() == "kz" and (self.kz_pts or self.kz_free) and key in ("Enter", "Return", "Backspace", "BackSpace", "Esc", "Escape"):
            if key in ("Enter", "Return"):
                self.msg = self._kz_ring(self.kz_pts, self._kz_tool() == "exclude", False)
            elif key in ("Backspace", "BackSpace"):
                self.kz_pts = self.kz_pts[:-1]
            self.kz_pts, self.kz_free = ([], None) if key in ("Enter", "Return", "Esc", "Escape") else (self.kz_pts, None)
            self._kz_ghost(None)
            self._hud()
            if self.msg:
                self.scene_viewer.setPromptMessage(self.msg)
                self.msg = None
            return True
        if self._mode() == "emitter" and key in ("Delete", "Del", "Backspace", "BackSpace"):
            if not self._emitter_delete():  # used up either way: passed on, Houdini would delete the selected node
                self.scene_viewer.setPromptMessage("Metropolaris: select an emitter (click it) to delete it.")
            return True
        if key in ("Esc", "Escape") and self.stroke is not None:
            self.stroke = None
            self.marks.show(False)
            self.drawn_key = None
            self._overlays()
            self.scene_viewer.setPromptMessage("Metropolaris: stroke cancelled.")
            return True
        for mode in LIVE:
            if key_is(kwargs, key, mode):
                self._switch(mode)
                return True
        mode, n = self._mode(), self.node
        if mode in ("zone", "district") and len(key) == 1 and key.isdigit() and 1 <= int(key) <= len(self._m().ZONES):
            n.parm("ia_zone" if mode == "zone" else "dp_zone").set(int(key) - 1)
        elif mode == "style" and len(key) == 1 and key.isdigit() and 1 <= int(key) <= len(self.node.parm("ia_style").menuItems()):
            n.parm("ia_style").set(int(key) - 1)
        elif mode == "sculpt" and len(key) == 1 and key.isdigit() and 1 <= int(key) <= len(n.parm("ia_sculpt_op").menuItems()):
            n.parm("ia_sculpt_op").set(int(key) - 1)
        elif mode == "veg" and len(key) == 1 and key.isdigit() and 1 <= int(key) <= len(n.parm("ia_veg_planting").menuItems()):
            n.parm("ia_veg_planting").set(n.parm("ia_veg_planting").menuItems()[int(key) - 1])
        elif mode == "kz" and len(key) == 1 and key.isdigit() and 1 <= int(key) <= len(n.parm("ia_kz_tool").menuItems()):
            n.parm("ia_kz_tool").set(int(key) - 1)
        elif mode == "kz" and key in ("[", "]"):
            self._set("ia_kz_radius", n.evalParm("ia_kz_radius") * (1.1 if key == "]" else 1 / 1.1), .5, 100.0)
        elif mode in BRUSH and key in ("[", "]"):
            self._set("ia_radius", n.evalParm("ia_radius") * (1.1 if key == "]" else 1 / 1.1), 1.0, 2000.0)
        elif mode in ("height", "density") and key in ("-", "_", "=", "+"):
            self._set("ia_strength", n.evalParm("ia_strength") + (.05 if key in ("=", "+") else -.05), .05, 1.0)
        else:
            return False
        self._hud()
        return True


def createViewerStateTemplate():
    """Mandatory entry point: the state template of the city node (Solaris)."""
    global STATE_NAME
    STATE_NAME = kwargs["type"].definition().sections()["DefaultState"].contents().strip()
    template = hou.ViewerStateTemplate(STATE_NAME, "Metropolaris Interactive", hou.lopNodeTypeCategory())
    template.bindFactory(CityState)
    template.bindIcon("MISC_paint")
    template.bindHandle("xform", HANDLE)  # 1.26 Edit Building: shown by CityState._handle
    try:
        import viewerstate.utils as su
        defs = hou.PluginHotkeyDefinitions()
        for mode in LIVE:
            su.defineHotkey(defs, STATE_NAME, mode, KEYS[mode], LABELS[mode], "Metropolaris Interactive Mode: " + LABELS[mode],
                            hou.lopNodeTypeCategory())
        template.bindHotkeyDefinitions(defs)
    except Exception:
        pass
    return template
