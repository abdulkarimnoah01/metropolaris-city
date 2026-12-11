"""Build otls/metropolaris_building_1.39.hda: a SOP asset that generates a detailed building from native SOP nodes
(Grid, PolyExtrude, Box, Tube, Name, Merge, Switch, Copy to Points, Match Size, one layout wrangle), plus an internal
LOP network (SOP Import, Material Library, Configure Layer, USD ROP) that exports it as a Metropolaris library model.
Run with hython:

    hython tools/build_building.py

Conventions (what Metropolaris' Model Library expects): Y-up, metres, base centred on the origin, street front +Z.
"""
import os

import hou

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))).replace("\\", "/")
# METROPOLARIS_OTLS_DIR builds into another folder (e.g. otls/h20.5 with an older Houdini) and skips the demo files
OTLS = os.environ.get("METROPOLARIS_OTLS_DIR", "").replace("\\", "/") or ROOT + "/otls"
HDA = OTLS + "/metropolaris_building_1.39.hda"
H = hou.exprLanguage.Hscript


def mk(parent, typ, name, *inputs, **parms):
    n = parent.createNode(typ, name)
    for i, src in enumerate(inputs):
        if src is not None:
            n.setInput(i, src)
    for k, v in parms.items():
        if isinstance(v, tuple):
            for p, x in zip(n.parmTuple(k), v):
                p.setExpression(x.lstrip("="), H) if isinstance(x, str) else p.set(x)
        elif isinstance(v, str) and v.startswith("="):
            n.parm(k).setExpression(v[1:], H)
        else:
            n.parm(k).set(v)
    return n


def token(n, parm, word):  # menu token containing word (menu tokens differ between node versions)
    return next(t for t in n.parm(parm).menuItems() if word in t.lower())


def named(parent, name, src, parts):
    """Name SOP: prim attribute name per group; parts: [(group, value)], group "" = all."""
    n = mk(parent, "name", name, src, numnames=len(parts))
    for i, (g, v) in enumerate(parts, 1):
        n.parm("group%d" % i).set(g)
        n.parm("name%d" % i).set(v)
    return n


def box(parent, name, part, size, t):
    return named(parent, name + "_n", mk(parent, "box", name, size=size, t=t), [("", part)])


def quad(parent, name):
    """Unit quad in XY, centred, facing +Z (the XY grid faces -Z, hence the reverse)."""
    g = mk(parent, "grid", name, size=(1, 1), rows=2, cols=2)
    g.parm("orient").set(token(g, "orient", "xy"))
    return mk(parent, "reverse", name + "_facez", g)


def opening(parent, name, w, h, y, recess, inner, ring="wall"):
    """Unit wall panel (XY, facing +Z, centred) with a recessed opening: ring of wall, reveal (trim), inner face."""
    g = quad(parent, name + "_quad")
    a = mk(parent, "polyextrude::2.0", name + "_open", g, dist=0, xformfront=1, outputfront=1, outputfrontgrp=1, frontgrp="opening", outputsidegrp=1,
           outputside=1, sidegrp="ring", scalex=w, scaley=h, translatey=y)
    a.parm("xformspace").set(token(a, "xformspace", "global"))
    b = mk(parent, "polyextrude::2.0", name + "_recess", a, group="opening", dist=recess, outputfront=1, outputfrontgrp=1, frontgrp="inner", outputsidegrp=1,
           outputside=1, sidegrp="reveal")
    return named(parent, name + "_parts", b, [("ring", ring), ("reveal", "trim"), ("inner", inner)])


def module(parent, name, parts):
    m = mk(parent, "merge", name + "_merge")
    for i, p in enumerate(parts):
        m.setInput(i, p)
    n = mk(parent, "name", name, m, attribname="piece", numnames=1)
    n.parm("name1").set(name)
    return n


hou.hipFile.clear(suppress_save_prompt=True)
geo = hou.node("/obj").createNode("geo", "build")
sub = geo.createNode("subnet", "building")
C = sub
WW, WH, WY, RC = 'ch("../win_w")', 'ch("../win_h")', .05, '-ch("../recess")'

# ---- modules: panels are unit quads (scaled to bay x floor), everything else is in metres along Z
win = opening(C, "win", "=" + WW, "=" + WH, WY, "=" + RC, "glass")
win_parts = [win,
             box(C, "win_sill", "trim", ("=%s + .08" % WW, .02, .16), (0, "=%s - %s / 2 - .01" % (WY, WH), .08)),
             box(C, "win_mullion", "frame", (.025, "=" + WH, .04), (0, WY, "=%s + .03" % RC)),
             box(C, "win_transom", "frame", ("=" + WW, .015, .04), (0, "=%s + %s * .2" % (WY, WH), "=%s + .03" % RC))]
mods = [module(C, "window", win_parts)]
mods.append(module(C, "balcony", win_parts + [
    box(C, "bal_slab", "trim", (.92, .025, 1.3), (0, -.4875, .65)),
    box(C, "bal_rail", "metal", (.92, .3, .04), (0, -.325, 1.28)),
    box(C, "bal_side_l", "metal", (.02, .3, 1.3), (-.45, -.325, .65)),
    box(C, "bal_side_r", "metal", (.02, .3, 1.3), (.45, -.325, .65))]))
mods.append(module(C, "curtain", [opening(C, "cw", .94, .9, 0, -.06, "glass", ring="frame"),
                                  box(C, "cw_mullion", "frame", (.015, .9, .05), (0, 0, -.035))]))
shop_parts = [opening(C, "shp", .9, .72, -.1, -.15, "shop"),
              box(C, "shp_mull_l", "metal", (.015, .72, .04), (-.3, -.1, -.12)),
              box(C, "shp_mull_r", "metal", (.015, .72, .04), (.3, -.1, -.12)),
              box(C, "shp_sign", "sign", (.9, .12, .08), (0, .37, .04))]
plain_shop = mk(C, "merge", "shop_plain")
for i, p in enumerate(shop_parts):
    plain_shop.setInput(i, p)
awning = mk(C, "merge", "shop_awning", plain_shop, box(C, "shp_awning", "awning", (.92, .025, 1.1), (0, .28, .55)))
mods.append(module(C, "shop", [mk(C, "switch", "shop_awnings", plain_shop, awning, input='=ch("../awnings")')]))
mods.append(module(C, "door", [opening(C, "dr", .42, .64, -.17, -.3, "door"),
                               box(C, "dr_canopy", "trim", (.7, .025, .9), (0, .2, .45))]))
blank = quad(C, "blank_quad")
mods.append(module(C, "blank", [named(C, "blank_n", blank, [("", "wall")])]))
for part in ("trim", "wall", "roof", "metal"):
    mods.append(module(C, "box_" + part, [box(C, "unit_" + part, part, (1, 1, 1), (0, 0, 0))]))
mods.append(module(C, "ac", [box(C, "ac_body", "metal", (1.6, 1, 1), (0, .5, 0)),
                             box(C, "ac_grille", "frame", (1.1, .04, .7), (0, 1.02, 0))]))
tank = mk(C, "tube", "tank_drum", rad=(1.3, 1.3), height=3, t=(0, 4, 0), cols=16, cap=1)
tank.parm("type").set(token(tank, "type", "poly"))
mods.append(module(C, "tank", [named(C, "tank_drum_n", tank, [("", "wood")]),
                               box(C, "tank_deck", "metal", (2.8, .15, 2.8), (0, 2.45, 0))] +
                   [box(C, "tank_leg%d" % i, "metal", (.16, 2.4, .16), (x, 1.2, z))
                    for i, (x, z) in enumerate(((-.9, -.9), (-.9, .9), (.9, -.9), (.9, .9)))]))
modules = mk(C, "merge", "modules")
for i, p in enumerate(mods):
    modules.setInput(i, p)

# ---- layout and assembly
with open(ROOT + "/src/building_layout.vex", encoding="utf-8") as fh:
    vex = fh.read()
lay = mk(C, "attribwrangle", "layout", mk(C, "add", "empty"), snippet=vex)
lay.parm("class").set(token(lay, "class", "detail"))
cp = mk(C, "copytopoints::2.0", "assemble", modules, lay, useidattrib=1, idattrib="piece")
clean = mk(C, "attribdelete", "clean", cp, ptdel="piece N up scale", primdel="piece")
ms = mk(C, "matchsize", "base_centre", clean, dotranslate=1, doscale=0)
for ax, w in (("x", "center"), ("y", "min"), ("z", "center")):
    ms.parm("justify_" + ax).set(token(ms, "justify_" + ax, w))
col = mk(C, "attribwrangle", "preview_colours", ms, snippet=(
    "// viewport colours per part (exported as displayColor; the USD materials override them)\n"
    "string n = s@name;\n"
    "v@Cd = n == \"wall\" ? chv(\"../wall_color\") : n == \"trim\" ? chv(\"../trim_color\") : n == \"awning\" ? chv(\"../awning_color\")\n"
    "     : n == \"glass\" ? {.08, .11, .15} : n == \"shop\" ? {.35, .32, .25} : n == \"sign\" ? {.9, .3, .1}\n"
    "     : n == \"roof\" ? {.25, .25, .26} : n == \"wood\" ? {.35, .22, .12} : {.2, .21, .22};"))
col.parm("class").set(token(col, "class", "prim"))
out = mk(C, "null", "OUT", col)
out.setDisplayFlag(True)
out.setRenderFlag(True)

# ---- export: Metropolaris library model (materials per part, default prim, Y-up metres)
ln = C.createNode("lopnet", "export")
si = mk(ln, "sopimport", "geo", soppath="../../OUT", primpath="/Building/geo", pathprefix="/Building/geo", enable_pathattr=1, pathattr="name")
ml = mk(ln, "materiallibrary", "materials", si)
MATS = {"wall": ('ch("../../../wall_colorr")', 'ch("../../../wall_colorg")', 'ch("../../../wall_colorb")', 0, .85),
        "trim": ('ch("../../../trim_colorr")', 'ch("../../../trim_colorg")', 'ch("../../../trim_colorb")', 0, .7),
        "awning": ('ch("../../../awning_colorr")', 'ch("../../../awning_colorg")', 'ch("../../../awning_colorb")', 0, .8),
        "glass": (.05, .07, .1, 0, .08), "frame": (.18, .19, .2, .8, .4), "metal": (.4, .42, .45, 1, .35),
        "shop": (.12, .14, .15, 0, .1), "door": (.1, .08, .07, 0, .5), "sign": (.02, .02, .02, 0, .4),
        "roof": (.22, .22, .23, 0, .9), "wood": (.35, .22, .12, 0, .8)}
ml.parm("materials").set(len(MATS))
for i, (k, (r, g, b, met, rough)) in enumerate(MATS.items(), 1):
    v = ml.createNode("mtlxstandard_surface", k)
    for p, x in zip(("base_colorr", "base_colorg", "base_colorb"), (r, g, b)):
        v.parm(p).setExpression(x, H) if isinstance(x, str) else v.parm(p).set(x)
    v.parm("metalness").set(met)
    v.parm("specular_roughness").set(rough)
    if k in ("shop", "sign"):  # lit shop windows and signs
        v.parm("emission").set(.4 if k == "shop" else 1.0)
        v.parmTuple("emission_color").set((1, .85, .6) if k == "shop" else (.1, .9, 1))
    ml.parm("matnode%d" % i).set(k)
    ml.parm("matpath%d" % i).set("/Building/materials/" + k)
    ml.parm("assign%d" % i).set(1)
    ml.parm("geopath%d" % i).set("/Building/geo/" + k)
cl = mk(ln, "configurelayer", "layer", ml, defaultprim="/Building", upaxis="y", metersperunit=1)
for p in ("setdefaultprim", "setupaxis", "setmetersperunit"):
    cl.parm(p).set(1)
rop = mk(ln, "usd_rop", "rop", cl, loppath="../layer", savestyle="flattenalllayers")  # one self-contained file per building
rop.parm("lopoutput").setExpression('chs("../../export_file")', H)
C.layoutChildren()
ln.layoutChildren()


# ---- interface
def flt(n, l, d, lo, hi, h, **kw):
    return hou.FloatParmTemplate(n, l, 1, default_value=(d,), min=lo, max=hi, help=h, **kw)


def num(n, l, d, lo, hi, h, **kw):
    return hou.IntParmTemplate(n, l, 1, default_value=(d,), min=lo, max=hi, help=h, **kw)


def tog(n, l, d, h, **kw):
    return hou.ToggleParmTemplate(n, l, default_value=d, help=h, **kw)


def rgb(n, l, d, h):
    return hou.FloatParmTemplate(n, l, 3, default_value=d, min=0, max=1, look=hou.parmLook.ColorSquare,
                                 naming_scheme=hou.parmNamingScheme.RGBA, help=h)


def folder(label, *parms):
    return hou.FolderParmTemplate("f_" + label.lower().replace(" ", ""), label, parm_templates=parms)


ptg = hou.ParmTemplateGroup((
    folder("Massing",
           flt("width", "Width", 20, 6, 80, "Street front, metres (X)."),
           flt("depth", "Depth", 16, 6, 60, "Metres from front to back (Z)."),
           num("floors", "Floors", 8, 1, 60, "Storeys including the ground floor."),
           flt("floor_h", "Floor Height", 3.2, 2.6, 5, "Metres per upper floor."),
           flt("ground_h", "Ground Floor Height", 4.5, 3, 7, "Metres; taller for shops."),
           num("tiers", "Tiers", 1, 1, 3, "Stacked volumes; each upper tier steps back by Setback."),
           flt("setback", "Setback", 2.5, 0, 8, "Metres each tier steps in on every side.", disable_when="{ tiers == 1 }"),
           num("seed", "Seed", 1, 0, 9999, "Varies balconies, blind columns, ground floor walls and roof units.")),
    folder("Facade",
           hou.MenuParmTemplate("style", "Style", ("residential", "commercial", "office"),
                                ("Residential", "Commercial", "Office (Curtain Wall)"),
                                help="Residential: punched windows, balconies, ledges every other floor. Commercial: shops, "
                                     "ledges. Office: glass curtain wall with mullions."),
           flt("bay_w", "Bay Width", 3.2, 1.5, 8, "Target window bay width; walls get a whole number of equal bays."),
           flt("win_w", "Window Width", .5, .2, .9, "Share of the bay width (Residential, Commercial)."),
           flt("win_h", "Window Height", .55, .2, .85, "Share of the floor height (Residential, Commercial)."),
           flt("recess", "Window Recess", .25, 0, .6, "Metres the glass sits behind the wall."),
           flt("balcony", "Balconies", .35, 0, 1, "Share of front columns with stacked balconies (Residential).",
               disable_when="{ style != residential }"),
           flt("blank", "Blind Columns", .15, 0, 1, "Share of side wall columns without windows.", disable_when="{ style == office }"),
           num("ledge_every", "Ledge Every", 2, 0, 10, "Floor ledge every n floors (0: none).", disable_when="{ style == office }"),
           tog("cornice", "Cornice", True, "Band under each tier's roof edge."),
           rgb("wall_color", "Wall Colour", (.62, .54, .45), "Wall and parapet colour."),
           rgb("trim_color", "Trim Colour", (.86, .83, .77), "Ledges, cornices, sills, reveals.")),
    folder("Street Level",
           tog("shopfront", "Shopfronts", True, "Shop windows with sign bands across the ground floor front (door in the middle bay)."),
           tog("awnings", "Awnings", True, "Fabric awnings over shop windows.", disable_when="{ shopfront == 0 }"),
           rgb("awning_color", "Awning Colour", (.55, .12, .08), "Awning fabric colour.")),
    folder("Roof",
           flt("parapet", "Parapet", 1.0, 0, 2, "Parapet height in metres (0: none)."),
           num("roof_units", "Roof Units", 3, 0, 12, "Air-conditioning units on the top roof."),
           tog("tank", "Water Tank", False, "Timber water tank on legs."),
           tog("penthouse", "Stair Core", True, "Stair and lift core on the top roof.")),
    folder("Export",
           hou.StringParmTemplate("export_file", "USD File", 1, default_value=("$HIP/buildings/$OS.usd",),
                                  string_type=hou.stringParmType.FileReference,
                                  help="Point Metropolaris' Model Library at this folder to use the buildings."),
           hou.ButtonParmTemplate("export", "Export USD", script_callback="render ./export/rop",
                                  script_callback_language=hou.scriptLanguage.Hscript,
                                  help="Writes the building with a material per part: Y-up, metres, base centred, front +Z.")),
    folder("Update",  # the one Python piece: a git update button, not part of the generator network
           hou.ButtonParmTemplate("update", "Update Metropolaris",
                                  script_callback="exec(kwargs['node'].type().definition().sections()['update.py'].contents(), {'kwargs': kwargs})",
                                  script_callback_language=hou.scriptLanguage.Python,
                                  help="Installed copy: download and install the latest release (checksum checked). Git clone: pull "
                                       "(fast-forward only), reload and install new HDA files. Then offers to move this scene's "
                                       "Metropolaris nodes to the newest version. Asks first.")),
))
node = sub.createDigitalAsset(name="metropolaris::building::1.39", hda_file_name=HDA, description="Metropolaris Building",
                              min_num_inputs=0, max_num_inputs=0, ignore_external_references=True, create_backup=False)
d = node.type().definition()
d.setParmTemplateGroup(ptg)
with open(ROOT + "/docs/images/metropolaris_icon.png", "rb") as fh:  # project logo, embedded so the HDA stays one file
    d.addSection("Icon.png", fh.read())  # the extension tells Houdini how to decode it
with open(ROOT + "/src/hda_update.py", encoding="utf-8") as fh:  # shared with the city HDA
    d.addSection("update.py", fh.read())
d.setIcon("opdef:/%s?Icon.png" % node.type().nameWithCategory())
d.save(HDA)
print("built", HDA)
