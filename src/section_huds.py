
# ---- 1.39 Section HUDs (src/section_huds.py): what the section HUDs show and what their clicks write. Appended to the ViewerStateModule
# section (after hud_overlay.py), so it shares its imports (hou). Pure data in, dicts out: the Qt widgets are in
# section_hud_overlay.py. Plan / Layout keeps the HUD of hud_overlay.py; Key Zones, Vegetation and Atmosphere get a section HUD.
# ASCII only (the module stays ASCII).
import re

SECTIONS = ("plan", "keyzones", "vegetation", "atmosphere", "traffic")
SECTION_LABELS = {"plan": "Plan / Layout", "keyzones": "Key Zones", "vegetation": "Vegetation", "atmosphere": "Atmosphere", "traffic": "Traffic"}
SECTION_MODE = {"plan": "inspect", "keyzones": "kz", "vegetation": "veg", "atmosphere": "emitter", "traffic": "traffic"}  # the tool a section opens on
_SECTION_OF = {"kz": "keyzones", "veg": "vegetation", "emitter": "atmosphere", "traffic": "traffic"}
KZ_BAR = (("select", "Select"), ("polygon", "Polygon"), ("freehand", "Freehand"))


def section_of(mode):
    """The section whose HUD shows for an Interactive mode: every mode that is not a section's own belongs to Plan / Layout."""
    return _SECTION_OF.get(mode, "plan")


def kz_hud_state(zones, sel, bounds, tool):
    """The Key Zones HUD. `zones` = kzones_of(node), `sel` = the picked zone id or '', `bounds` = authored["keyzones"]["bounds"] (the zones
    that have a boundary), `tool` = ia_kz_tool. State A: nothing picked (the tool bar and a hint); state B: a zone picked (its header and
    its layer rows). A pick that is not a zone of the node is state A."""
    zone = next((z for z in zones if z["id"] == sel), None)
    if not zones:
        bar = [t for t in KZ_BAR if t[0] != "select"]
        status = "Draw your first zone: Polygon or Freehand"
    else:
        bar = list(KZ_BAR) + ([("exclude", "Hole")] if zone else []) + [("add", "Add Zone")]
        status = ("%s selected: choose Assets, Surface and Mode for a layer" % zone["id"]) if zone else "Select a zone, or draw one"
    out = {"state": "B" if zone else "A", "status": status, "zone": None,
           "bar": [{"tool": t, "label": lab, "active": t == tool} for t, lab in bar],
           "outlined": [z["id"] for z in zones if z["id"] in (bounds or {})]}
    if zone:
        out["zone"] = {"id": zone["id"], "name": zone.get("name") or zone["id"], "on": bool(zone.get("on", True)), "lock": bool(zone.get("lock")),
                       "saved": bool(zone.get("saved")), "overlap": zone.get("overlap", "add"), "detail": zone.get("detail", "hero"),
                       "layers": [{"j": j, "name": L["name"], "on": bool(L.get("on", True)), "solo": bool(L.get("solo")), "lock": bool(L.get("lock")),
                                   "assets": [t for t in re.split(r"[\s,;]+", L.get("assets", "")) if t], "target": L.get("target", "sidewalk"),
                                   "mode": L.get("mode", "procedural"), "kind": L.get("kind", "asset"),
                                   "values": {k: L.get(k) for k in ("spacing", "density", "smin", "smax", "yaw", "seed")}}
                                  for j, L in enumerate(zone.get("layers", ()), 1)]}
    return out


# ---- the clicks of the Key Zones HUD: each writes the layer parameters of the city `node` (zone index `i` and layer index `j`, 1-based)
# in one undo step and returns a short message for the prompt line. A value the engine refuses raises ValueError (the HUD shows it).
KZ_HUD_MODES = ("scatter", "stamp", "brush", "line")


def _kz_layer_parm(node, i, j, key):
    p = node.parm("kzl_%s%d_%d" % (key, i, j))
    if p is None:
        raise ValueError("a Key Zone layer has no setting %r" % key)
    return p


def _kz_layer_dict(node, i, j):
    zones = node.hdaModule().kzones_of(node)
    if not 1 <= i <= len(zones) or not 1 <= j <= len(zones[i - 1]["layers"]):
        raise ValueError("zone %s layer %s does not exist" % (i, j))
    return dict(zones[i - 1]["layers"][j - 1])


def kz_layer_add(node, i):
    """A new layer at the end of zone `i` (name layer, layer 2, ...; sidewalk, built-in stand-in). Returns its index."""
    names = {L["name"] for L in node.hdaModule().kzones_of(node)[i - 1]["layers"]}
    name, n = "layer", 1
    while name in names:
        n += 1
        name = "layer %d" % n
    with hou.undos.group("Metropolaris Add Key Zone Layer"):
        count = node.parm("kzl_count%d" % i)
        count.set(count.eval() + 1)
        j = count.eval()
        _kz_layer_parm(node, i, j, "name").set(name)
        _kz_layer_parm(node, i, j, "target").set("sidewalk")
        _kz_layer_parm(node, i, j, "assets").set("type:sidewalk")
    return j


def kz_layer_remove(node, i, j):
    name = _kz_layer_dict(node, i, j)["name"]
    with hou.undos.group("Metropolaris Remove Key Zone Layer"):
        node.parm("kzl_count%d" % i).removeMultiParmInstance(j - 1)
    return "layer %s removed" % name


def kz_layer_set(node, i, j, key, value):
    """One setting of a layer (any key of KZ_LAYER). ValueError for an unknown key or a value the layer refuses (range, Scale Min above Scale Max)."""
    L = _kz_layer_dict(node, i, j)
    p = _kz_layer_parm(node, i, j, key)
    L[key] = value
    node.hdaModule().kz_layer(**L)
    with hou.undos.group("Metropolaris Key Zone Layer"):
        p.set(value if isinstance(value, (str, float)) else int(value))
    return "%s: %s %s" % (L["name"], key, value)


def kz_layer_assets(node, i, j, tokens):
    """The layer's assets: tokens (asset:<Library name with _ for spaces>, type:<target>, kind:<street kind>, a model name); none = the type's own."""
    L = _kz_layer_dict(node, i, j)
    tokens = [str(t).strip() for t in tokens if str(t).strip()]
    if any(re.search(r"[\s,;]", t) for t in tokens):
        raise ValueError("an asset token has no spaces: %r" % (tokens,))
    with hou.undos.group("Metropolaris Key Zone Assets"):
        _kz_layer_parm(node, i, j, "assets").set(" ".join(tokens) or "type:" + L["target"])
    return "%s: %d assets" % (L["name"], len(tokens))

def kz_layer_target(node, i, j, target):
    """The surface a layer scatters on (one of KZ_TARGETS). A layer with the type's own assets follows the new surface."""
    L = _kz_layer_dict(node, i, j)
    old = L["target"]
    L["target"] = target
    node.hdaModule().kz_layer(**L)
    with hou.undos.group("Metropolaris Key Zone Surface"):
        _kz_layer_parm(node, i, j, "target").set(target)
        if L["assets"].strip() == "type:" + old:
            _kz_layer_parm(node, i, j, "assets").set("type:" + target)
    return "%s: on %s" % (L["name"], target)


def kz_layer_mode(node, i, j, hud_mode):
    """How a layer is placed: scatter (procedural, or surface when it already is), brush (painted mask), line, or stamp (the layer's mode stays,
    the Stamp tool takes over). Brush and Stamp also switch the viewer tool and make this layer the tool's layer."""
    if hud_mode not in KZ_HUD_MODES:
        raise ValueError("a layer mode is one of %s" % ", ".join(KZ_HUD_MODES))
    L = _kz_layer_dict(node, i, j)
    zid = node.hdaModule().kzones_of(node)[i - 1]["id"]
    new = {"scatter": L["mode"] if L["mode"] in ("procedural", "surface") else "procedural", "brush": "brush", "line": "line", "stamp": L["mode"]}[hud_mode]
    if new != L["mode"]:
        L["mode"] = new
        node.hdaModule().kz_layer(**L)
    with hou.undos.group("Metropolaris Key Zone Mode"):
        _kz_layer_parm(node, i, j, "mode").set(new)
        node.parm("kz_sel").set(zid)
        node.parm("ia_kz_layer").set(L["name"])
        if hud_mode in ("brush", "stamp"):
            node.parm("ia_kz_tool").set("paint" if hud_mode == "brush" else "stamp")
    return "%s: %s" % (L["name"], hud_mode)


# ---- the asset picker of the Key Zones HUD: the Metropolaris Library and the native Solaris Asset Gallery as one list of thumbnails
def _asset_legal(name):
    """The Library name as an asset: token has it: letters and digits stay, anything else is _ (the same rule as the deployed model's `lib`)."""
    s = "".join(c if c.isascii() and (c.isalnum() or c == "_") else "_" for c in str(name))
    return "f" + s if not s or s[0].isdigit() else s


def kz_picker_items(source, target="", query="", category="", lib=None, gallery=None):
    """The thumbnails of the picker: [{"id", "name", "file", "thumb" (a file path, or bytes from the gallery, or ''), "tags", "category",
    "token" (what a layer's assets takes), "source", "usable" (the USD file exists on this PC)}].
    source 'library': the Key Zone assets of the surface `target` (none filter when target is '') and the Street Dressing assets, narrowed to
    `category` when given; 'gallery': the USD assets of the Solaris Asset Gallery (`gallery`: a data source, else the shared one). `query`: words
    that all occur in the name, tags or file name. Any failure to read a source gives [] (the picker then says so)."""
    import os
    words = str(query).lower().split()
    found = []
    try:
        if source == "library":
            lib = lib or __import__("metropolaris_library")
            folder = lib.library_dir()
            for a in lib.load_library()["assets"]:
                cat = a.get("category")
                if cat not in (lib.KEYZONE, lib.STREET) or (category and cat != category):
                    continue
                if cat == lib.KEYZONE and target and (a.get("type") or "terrain") != target:
                    continue
                thumb = os.path.join(folder, a["thumb"]) if a.get("thumb") and not os.path.isabs(a["thumb"]) else a.get("thumb", "")
                found.append({"id": a["id"], "name": a["name"], "file": a["file"], "thumb": thumb if thumb and os.path.isfile(thumb) else "",
                              "tags": list(a.get("tags", ())), "category": cat, "token": "asset:" + _asset_legal(a["name"]), "source": "library",
                              "usable": os.path.isfile(a["file"])})
        elif source == "gallery":
            lib = lib or __import__("metropolaris_library")
            src = gallery if gallery is not None else hou.ui.sharedAssetGalleryDataSource(None)
            for g in lib.gallery_assets(src):
                found.append({"id": g["id"], "name": g["name"], "file": g["file"], "thumb": g["thumb"] or "", "tags": g["tags"], "category": "Gallery",
                              "token": "asset:" + _asset_legal(g["name"]), "source": "gallery", "usable": os.path.isfile(g["file"])})
    except Exception:
        return []
    return sorted((f for f in found if all(w in " ".join([f["name"], " ".join(f["tags"]), os.path.basename(f["file"])]).lower() for w in words)),
                  key=lambda f: f["name"].lower())


def kz_pick_assets(node, i, j, items, lib=None, gallery=None):
    """The picker's Use button: the ticked `items` become the layer's assets. A gallery asset is first added to the Library (category Key Zone,
    type = the layer's surface) and the Library is Deployed once (Deploy goes from Blocking to Match), so the layer can draw it. Returns the message."""
    m = node.hdaModule()
    lib = lib or m.library_module()
    L = _kz_layer_dict(node, i, j)
    tokens = []
    from_gallery = [it for it in items if it.get("source") == "gallery"]
    if from_gallery:
        data = lib.load_library()
        src = gallery if gallery is not None else hou.ui.sharedAssetGalleryDataSource(None)
        for a in lib.import_gallery(data, src, [it["id"] for it in from_gallery], category=lib.KEYZONE, suggest=m.suggest_tags):
            if L["target"] in lib.TYPES["key zone"]:
                lib.set_asset(data, a["id"], type=L["target"])
            tokens.append("asset:" + _asset_legal(a["name"]))
        lib.save_library(data)
        m.deploy_press(node)
    tokens = [it["token"] for it in items if it.get("source") != "gallery"] + tokens
    kz_layer_assets(node, i, j, tokens)
    return "%s: %d assets%s" % (L["name"], len(tokens), " (%d added to the Library and deployed)" % len(from_gallery) if from_gallery else "")


# ---- the Vegetation HUD: the green areas (veg_sel), the park group they are scattered with, its layers
VEG_BAR = (("pick", "Pick"), ("draw", "Draw Area"), ("all", "Select All"), ("none", "None"))
VEG_RANGE = {"density": (0.0, 100.0), "spacing": (0.0, 30.0), "smin": (.05, 5.0), "smax": (.05, 5.0), "turn": (0.0, 1.0), "seed": (0, 9999)}
VEG_HUD_TYPES = ("tree", "shrub", "flower", "grass", "rock", "hedge")


def veg_hud_state(areas, sel, groups, group_of, master_on, tool="pick", assets_of=None):
    """The Vegetation HUD. `areas` = veg_area_rows(node) [(id, m2, group name)], `sel` = the picked area ids, `groups` = plantings_of(node),
    `group_of` = {picked id: its group id ('' none, 'master' the Master Park)}, `master_on`, `tool` = pick / draw, `assets_of` = {layer type: Library Park assets of it}.
    State A: nothing picked; state B: areas picked, the inspector shows their group and its layers."""
    sel = [i for i in sel if i in {a[0] for a in areas}]
    bar = list(VEG_BAR) + ([("scatter", "Scatter Selected")] if sel else []) + [("master", "Master Park")]
    out = {"state": "B" if sel else "A", "zone": None, "veg": None, "picker": None,
           "bar": [{"tool": t, "label": lab, "active": (t == tool) if t in ("pick", "draw") else (t == "master" and bool(master_on))} for t, lab in bar]}
    if not areas:
        out["status"] = "No green areas yet: cook the city (they appear after the first build)"
        return out
    if not sel:
        out["status"] = "Draw an area: drag a ring on the ground" if tool == "draw" else "Click a green area (Shift adds, Ctrl takes off), or Select All"
        return out
    ids = sorted({group_of.get(i, "") for i in sel})
    grp = next((g for g in groups if g["id"] in ids), None) if len(ids) == 1 else None
    gi = groups.index(grp) + 1 if grp else 0
    area_m2 = sum(a[1] for a in areas if a[0] in sel)
    veg = {"count": len(sel), "ids": list(sel), "m2": area_m2, "mixed": len(ids) > 1, "master": ids == ["master"], "group": None,
           "template": ""}
    if grp:
        veg["group"] = {"gi": gi, "id": grp["id"], "name": grp["name"],
                        "layers": [{"j": j, "name": L["name"], "type": L["type"], "on": bool(L["on"]), "assets": int((assets_of or {}).get(L["type"], 0)),
                                    "values": {k: L[k] for k in ("density", "spacing", "smin", "smax", "turn", "seed")}}
                                   for j, L in enumerate(grp["layers"], 1)]}
        out["status"] = "%d area%s in %s: choose Assets and Type for a layer" % (len(sel), "" if len(sel) == 1 else "s", grp["name"])
    elif veg["mixed"]:
        out["status"] = "The picked areas are in different groups: Scatter Selected puts them all in one new group"
    elif veg["master"]:
        out["status"] = "%d area%s scattered by the Master Park (Vegetation tab): Scatter Selected gives them a group of their own" % (len(sel), "" if len(sel) == 1 else "s")
    else:
        out["status"] = "%d area%s not scattered yet: Scatter Selected plants them" % (len(sel), "" if len(sel) == 1 else "s")
    out["veg"] = veg
    return out


def _veg_parm(node, gi, j, key):
    p = node.parm("vl_%s%d_%d" % (key, gi, j))
    if p is None:
        raise ValueError("a park layer has no setting %r" % key)
    return p


def _veg_layer_dict(node, gi, j):
    groups = node.hdaModule().plantings_of(node)
    if not 1 <= gi <= len(groups) or not 1 <= j <= len(groups[gi - 1]["layers"]):
        raise ValueError("group %s layer %s does not exist" % (gi, j))
    return dict(groups[gi - 1]["layers"][j - 1])


def veg_layer_add(node, gi):
    """A new tree layer at the end of park group `gi`. Returns its index."""
    names = {L["name"] for L in node.hdaModule().plantings_of(node)[gi - 1]["layers"]}
    name, n = "layer", 1
    while name in names:
        n += 1
        name = "layer %d" % n
    with hou.undos.group("Metropolaris Add Park Layer"):
        count = node.parm("vl_count%d" % gi)
        count.set(count.eval() + 1)
        j = count.eval()
        _veg_parm(node, gi, j, "name").set(name)
        _veg_parm(node, gi, j, "type").set("tree")
    return j


def veg_layer_remove(node, gi, j):
    name = _veg_layer_dict(node, gi, j)["name"]
    with hou.undos.group("Metropolaris Remove Park Layer"):
        node.parm("vl_count%d" % gi).removeMultiParmInstance(j - 1)
    return "layer %s removed" % name


def veg_layer_set(node, gi, j, key, value):
    """One setting of a park layer (any key of VEG_LAYER). ValueError for an unknown key, a type outside VEG_TYPES or a value the parameter refuses."""
    L = _veg_layer_dict(node, gi, j)
    p = _veg_parm(node, gi, j, key)
    if key in VEG_RANGE:
        lo, hi = VEG_RANGE[key]
        if not lo <= value <= hi:
            raise ValueError("%s runs from %g to %g" % (key, lo, hi))
        if key == "smin" and value > L["smax"] or key == "smax" and value < L["smin"]:
            raise ValueError("Scale Min cannot be above Scale Max")
    L[key] = value
    node.hdaModule().veg_layer(**L)
    with hou.undos.group("Metropolaris Park Layer"):
        try:
            p.set(value if isinstance(value, (str, float)) else int(value))
        except Exception as exc:
            raise ValueError("%s: %s" % (key, exc))
    return "%s: %s %s" % (L["name"], key, value)


def veg_picker_items(source, vtype, query="", category="Park", lib=None, gallery=None):
    """Thumbnails for a park layer's assets, as kz_picker_items: source 'library' lists the Park assets of type `vtype` (`category` 'Park':
    the ones the layer already draws) or, for '', every Park asset and every asset the city never places (category Other or an older one),
    which Use makes Park `vtype` assets; the district and Street Dressing assets are never listed (Use would take them out of their district).
    'gallery' lists the Solaris Asset Gallery. Items that are Park assets of `vtype` are marked "in_use"."""
    import os
    words = str(query).lower().split()
    found = []
    try:
        lib = lib or __import__("metropolaris_library")
        if source == "library":
            folder = lib.library_dir()
            for a in lib.load_library()["assets"]:
                where, typ = lib.asset_placement(a)
                in_use = (where, typ) == ("park", vtype)
                if where not in ("park", None) or category == "Park" and not in_use:
                    continue
                thumb = os.path.join(folder, a["thumb"]) if a.get("thumb") and not os.path.isabs(a["thumb"]) else a.get("thumb", "")
                found.append({"id": a["id"], "name": a["name"], "file": a["file"], "thumb": thumb if thumb and os.path.isfile(thumb) else "",
                              "tags": list(a.get("tags", ())), "category": a.get("category") or "", "token": "", "source": "library",
                              "usable": os.path.isfile(a["file"]), "in_use": in_use})
        elif source == "gallery":
            src = gallery if gallery is not None else hou.ui.sharedAssetGalleryDataSource(None)
            for g in lib.gallery_assets(src):
                found.append({"id": g["id"], "name": g["name"], "file": g["file"], "thumb": g["thumb"] or "", "tags": g["tags"], "category": "Gallery",
                              "token": "", "source": "gallery", "usable": os.path.isfile(g["file"]), "in_use": False})
    except Exception:
        return []
    return sorted((f for f in found if all(w in " ".join([f["name"], " ".join(f["tags"]), os.path.basename(f["file"])]).lower() for w in words)),
                  key=lambda f: f["name"].lower())


def veg_pick_assets(node, gi, j, items, lib=None, gallery=None):
    """The picker's Use button for a park layer: the ticked items become Library Park assets of the layer's type (a gallery asset is added as
    Park, a Library asset gets category Park and the type), then the Library is deployed, so every layer of that type draws them."""
    m = node.hdaModule()
    lib = lib or m.library_module()
    vtype = _veg_layer_dict(node, gi, j)["type"]
    data = lib.load_library()
    lib_ids = [it["id"] for it in items if it.get("source") != "gallery"]
    gal_ids = [it["id"] for it in items if it.get("source") == "gallery"]
    ids = list(lib_ids)
    if gal_ids:
        src = gallery if gallery is not None else hou.ui.sharedAssetGalleryDataSource(None)
        ids += [a["id"] for a in lib.import_gallery(data, src, gal_ids, category="Park", suggest=m.suggest_tags)]
    lib.set_assets(data, ids, category="Park", type=vtype)
    lib.save_library(data)
    m.deploy_press(node)
    return "%d asset%s now draw as park %ss" % (len(ids), "" if len(ids) == 1 else "s", vtype)


def atmo_hud_state(emitters, sel, tool="emitter"):
    """The Atmosphere HUD (so far the Emitter tool; areas for clouds and fog come with the Atmosphere Areas plan). `emitters` =
    atmo_emitters(node), `sel` = the picked emitter id ('' none)."""
    e = next((x for x in emitters if x["id"] == sel), None)
    status = ("%s %s, strength %.2g: drag moves it, Delete removes it" % (e["id"], e["kind"], e["strength"])) if e else \
        "Click a roof or the ground to add an emitter (its kind and strength: Interactive tab); click one to pick it"
    return {"state": "B" if e else "A", "status": status, "zone": None, "veg": None, "picker": None,
            "bar": [{"tool": "emitter", "label": "Emitter", "active": tool == "emitter"}]}


def plan_hud_state():
    """Plan / Layout: only the section switch shows (the Plan HUD draws the rest)."""
    return {"state": "P", "status": "", "zone": None, "veg": None, "picker": None, "bar": []}
