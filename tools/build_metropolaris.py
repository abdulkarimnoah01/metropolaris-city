"""Build otls/metropolaris_city_1.41.hda from src/, plus the demo HIP and published USD. Run with hython.

    hython tools/build_metropolaris.py
"""
import os
import re
import sys

import hou

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))) + "/src")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_atmosphere  # noqa: E402  1.28: the atmosphere layer asset (tools/build_atmosphere.py)
import metropolaris as m

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))).replace("\\", "/")
# otls/ beside the HIP: Houdini scans $HIP/otls on load, so the project folder can move
# METROPOLARIS_OTLS_DIR builds into another folder (e.g. otls/h20.5 with an older Houdini) and skips the demo files
OTLS = os.environ.get("METROPOLARIS_OTLS_DIR", "").replace("\\", "/") or ROOT + "/otls"
HDA = OTLS + "/metropolaris_city_1.41.hda"
ATMO_LAYER = "metropolaris::atmolayer::1.41"  # stored in HDA beside the city
HIP = ROOT + "/metropolaris_demo_v003.hip"
PY = hou.scriptLanguage.Python


def flt(n, l, d, lo, hi, h):
    return hou.FloatParmTemplate(n, l, 1, default_value=(d,), min=lo, max=hi, help=h)


def num(n, l, d, lo, hi, h):
    return hou.IntParmTemplate(n, l, 1, default_value=(d,), min=lo, max=hi, help=h)


def txt(n, l, d, h, **kw):
    return hou.StringParmTemplate(n, l, 1, default_value=(d,), help=h, **kw)


def folder(label, *parms, name=None):
    return hou.FolderParmTemplate(name or "f_" + re.sub("[^a-z0-9]", "", label.lower()), label, parm_templates=parms)


FILE = dict(string_type=hou.stringParmType.FileReference)


BANK_ZONES = [z for z in m.ZONES if m.ZONES[z]["keep"] > 0]  # districts that get buildings (not parks)


def off_unless(t, cond):
    t.setConditional(hou.parmCondType.DisableWhen, cond)
    return t


def hidden(t):
    t.hide(True)
    return t


def menu(n, l, items, labels, h, d=0):
    return hou.MenuParmTemplate(n, l, items, labels, default_value=d, help=h)


def group(name, label, *parms, collapsed=False):
    """A titled box inside a tab (1.20): Simple, or Collapsible for settings most scenes never open."""
    return hou.FolderParmTemplate(name, label, parm_templates=parms,
                                  folder_type=hou.folderType.Collapsible if collapsed else hou.folderType.Simple)


def hide_unless(t, *modes):
    """Show `t` only while the Interactive Mode tool is one of `modes` (1.20: one condition block, so all must hold to hide)."""
    t.setConditional(hou.parmCondType.HideWhen, "{ %s }" % " ".join("ia_mode != %s" % md for md in modes))
    return t


VL = m.VEG_LAYER  # 1.37 Vegetation: a Planting layer's defaults
VEG_MENU = dict(item_generator_script="hou.phm().veg_menu(kwargs['node'])", item_generator_script_language=PY,
                menu_type=hou.menuType.Normal)


def _vegetation():
    """1.37 Vegetation tab: the lawn texture, Default Planting and the Plantings (each a stack of scatter layers)."""
    layer = (hou.ToggleParmTemplate("vl_on#_#", "On", default_value=bool(VL["on"]), help="Off: the layer places nothing."),
             txt("vl_name#_#", "Layer", VL["name"], "The layer's name (its instancer: Dressing/Vegetation/Veg_<name>)."),
             menu("vl_type#_#", "Type", m.VEG_TYPES, tuple(x.title() for x in m.VEG_TYPES),
                  "The Library type of its plants (Park category: tree, shrub, flower, grass, rock, hedge). With Deploy on, the "
                  "Library's Park assets of this type; else the built-in plant.", d=m.VEG_TYPES.index(VL["type"])),
             flt("vl_density#_#", "Density", VL["density"], 0, 100, "Plants per 100 m2 before spacing, edge and clumping thin "
                 "them. A higher density only adds plants: the ones there stay."),
             flt("vl_spacing#_#", "Spacing", VL["spacing"], 0, 30, "Metres. No two plants of this layer closer."),
             flt("vl_clearance#_#", "Clearance", VL["clearance"], 0, 20, "Metres. The layers below keep this far from this "
                 "layer's plants (the canopy over the understory)."),
             flt("vl_edge#_#", "Edge", VL["edge"], 0, 20, "Metres. No plant nearer the area's border; fewer up to twice that."),
             flt("vl_clump#_#", "Clumping", VL["clump"], 0, 1, "0: even cover. 1: plants in groups with glades between."),
             flt("vl_clump_size#_#", "Clump Size", VL["clump_size"], 1, 200, "Metres. The size of the groups and glades."),
             flt("vl_smin#_#", "Scale Min", VL["smin"], .05, 5, "The smallest plant (1 = the asset's own size)."),
             flt("vl_smax#_#", "Scale Max", VL["smax"], .05, 5, "The largest plant."),
             flt("vl_turn#_#", "Random Turn", VL["turn"], 0, 1, "0: every plant faces the same way. 1: any turn."),
             num("vl_seed#_#", "Seed", VL["seed"], 0, 9999, "Another seed: another layout of this layer."))
    tool = txt("ia_veg_planting", "Planting", "", "The park group the Vegetation tool (G) gives the areas you click. None: a drawn "
               "area stays a plain lawn.", **VEG_MENU)
    def area_btn(name, label, what, h, join=True):
        return hou.ButtonParmTemplate(name, label, script_callback="hou.phm().veg_say(hou.phm().veg_area_button(kwargs['node'], %r))" % what,
                                      script_callback_language=PY, help=h, join_with_next=join)

    def tpl_btn(name, label, fn, h, join=True):
        return hou.ButtonParmTemplate(name, label, script_callback="hou.phm().veg_say(hou.phm().%s(kwargs['node']))" % fn,
                                      script_callback_language=PY, help=h, join_with_next=join)

    sel_menu = dict(item_generator_script="hou.phm().veg_area_menu(kwargs['node'])", item_generator_script_language=PY,
                    menu_type=hou.menuType.StringToggle)
    areas = group("g_veg_areas", "Park Areas",  # 1.38: select, name, Scatter Selected
                  txt("veg_sel", "1  Areas", "", "Pick the green areas to scatter: one park or several (or Shift + click them in the "
                      "Vegetation tool). Blueprint parks, park lots and park parcels of the last cook, with their size and group. "
                      "Empty until the city has cooked.", **sel_menu),
                  area_btn("veg_sel_all", "Select All", "all", "Select every green area."),
                  area_btn("veg_sel_none", "Select None", "none", "Clear the selection.", False),
                  area_btn("veg_scatter", "2  Scatter Selected", "scatter", "Make a new park group of the selected areas, under Park "
                           "Groups: name it there and set its layers. Only the areas in a group are scattered."),
                  area_btn("veg_reset", "Remove From Group", "reset", "Take the selected areas out of their group: they scatter nothing "
                           "(the old park trees stay).", False))
    plantings = group("g_veg_plantings", "Park Groups",
                      hou.FolderParmTemplate("plantings", "Groups", folder_type=hou.folderType.MultiparmBlock, parm_templates=(
                          txt("pl_name#", "Name", "Park Group", "The group's name: rename it as you like. Its areas stay with it."),
                          hou.ButtonParmTemplate("pl_remove#", "Remove Group", script_callback_language=PY,
                                                 script_callback="hou.phm().veg_say(hou.phm().veg_group_remove(kwargs['node'], kwargs['parm']))",
                                                 help="Delete this group and its layers. Its areas stop scattering.", join_with_next=True),
                          hou.ButtonParmTemplate("pl_promote#", "Promote To Template", script_callback_language=PY,
                                                 script_callback="hou.phm().veg_say(hou.phm().veg_template_promote(kwargs['node'], kwargs['parm']))",
                                                 help="Save this group's layers as a template file (the Templates section lists it) "
                                                      "and remember the parks it scatters as the template's source."),
                          hidden(txt("pl_id#", "Id", "", "The group's stable id (areas follow the id, so a rename keeps them).")),
                          hou.FolderParmTemplate("vl_count#", "Layers", folder_type=hou.folderType.MultiparmBlock, parm_templates=layer))))
    templates = group("g_veg_templates", "Templates",
                      txt("veg_tpl_dir", "Folder", "$HIP/templates/vegetation", "Where a group's Promote To Template saves its .json "
                          "files, and the folder the Template menu lists. Copy a file in or out to share a template between projects.",
                          **dict(string_type=hou.stringParmType.FileReference, file_type=hou.fileType.Directory)),
                      txt("veg_tpl", "Template", "", "The template Apply Template scatters parks with: its layers as a park group.",
                          item_generator_script="hou.phm().veg_template_menu(kwargs['node'])",
                          item_generator_script_language=PY, menu_type=hou.menuType.Normal),
                      tpl_btn("veg_tpl_apply", "Apply Template", "veg_template_apply",
                              "Scatter the parks selected in Areas with the template; with none selected, every other park, "
                              "everything except the template's source parks (which keep their own group).", False),
                      collapsed=True)
    ml = []  # 1.38 Master Park: the same layer parms, named ml_<key>#
    for lt in layer:
        c = lt.clone()
        c.setName(lt.name().replace("vl_", "ml_").replace("#_#", "#"))
        ml.append(c)
    master = group("g_veg_master", "Master Park",
                   hou.ToggleParmTemplate("veg_master_on", "Scatter All Other Parks", default_value=False,
                                          help="Scatter every park that is in no group of its own with the Master Park's layers below. "
                                               "Parks in a group keep that group. Off: only the parks in a group scatter."),
                   hou.FolderParmTemplate("ml_count", "Layers", folder_type=hou.folderType.MultiparmBlock, parm_templates=ml),
                   collapsed=True)
    surf = dict(string_type=hou.stringParmType.FileReference, file_type=hou.fileType.Directory)
    lawn = group("g_veg_lawn", "Lawn",
                 hou.ToggleParmTemplate("grass_tex", "Grass Texture", default_value=True,
                                        help="Green areas get the textured lawn in Karma; off: flat green. Changing it never rebuilds "
                                             "the tiles."),
                 off_unless(flt("grass_tile", "Grass Tile", 4.0, .5, 20, "Metres. One repeat of the built-in baked grass (used while "
                                "Grass Surface is empty)."), "{ grass_tex == 0 } { grass_a != \"\" }"),
                 off_unless(txt("grass_a", "Grass Surface", "", "1.38: a scanned surface folder (Quixel Bridge layout: <id>_4K_Albedo.jpg, "
                                "Roughness, Normal, AO, Displacement) for the grass. Empty: the built-in baked grass. Not shipped with "
                                "Metropolaris: the folder stays on your disk.", **surf), "{ grass_tex == 0 }"),
                 off_unless(txt("grass_b", "Moss Surface", "", "A second surface mixed into the first: moss grows in the low places of "
                                "the grass, in slow patches. Empty: the grass alone.", **surf), "{ grass_tex == 0 } { grass_a == \"\" }"),
                 off_unless(flt("grass_moss", "Moss Amount", .35, 0, 1, "Share of the lawn the moss covers (0 none, 1 nearly all)."),
                            "{ grass_tex == 0 } { grass_b == \"\" }"),
                 off_unless(flt("grass_moss_size", "Moss Patch Size", 14, 1, 100, "Metres across the larger moss patches."),
                            "{ grass_tex == 0 } { grass_b == \"\" }"),
                 off_unless(flt("grass_scan", "Surface Size", 1.0, .1, 10, "Metres one repeat of a scanned surface covers (a Quixel scan "
                                "is 1 m, so 1 gives true blade size). Each map is read twice at different scales, so no tile shows."),
                            "{ grass_tex == 0 } { grass_a == \"\" }"),
                 menu("grass_res", "Surface Resolution", ("1k", "2k", "4k"), ("1K", "2K", "4K"),
                      "The size of the surface maps read (the nearest the folder has). 4K needs a lot of texture memory; "
                      "changing it never rebuilds the tiles.", d=1))
    return (areas, plantings, templates, master, lawn, tool)


KZ_HELP = dict(
    name="The layer's name (its instancer: Dressing/KeyZones/<zone>/<name>). No colon.",
    on="Off: the layer places nothing.", kind="Asset: Library models or the built-in stand-in. Decal: a flat picture (paint, stains, cracks) laid on the ground.",
    target="The surface the layer dresses: the sidewalk or road of the streets inside the zone, the curb, building facades or rooftops, entrances, intersections, "
           "railway beds, or open terrain. A decal lies on a flat one.",
    mode="Procedural: even scatter over the surface. Surface: along the surface, on its faces. Brush: only where you painted. Mask: procedural, "
         "thinned by what you painted. Line: along the edge of the surface (a facade's base, a curb).",
    assets="What to place: Library model names, type:<target> (the Key Zone assets the Library has for that target), kind:<bin, bench, tree ...> "
           "(Street Dressing), separated by spaces or commas. Empty: the built-in stand-in.",
    density="Items per 100 m2 before spacing and noise thin them (0 with Count set). A higher density only adds items: the ones there stay.",
    count="Place this many (0: by Density). Capped by Budget.", spacing="Metres. No two items of this layer closer.",
    clump="0: even. 1: items in groups with gaps between.", clump_size="Metres. The size of the groups and gaps.",
    jitter="How far an item strays from its grid spot (share of the spacing).", smin="Smallest scale (1 = the asset's own size).",
    smax="Largest scale.", yaw="Degrees. The random turn (360: any turn, 0: all aligned).", tilt="Degrees. A random lean.",
    offset="Metres. Slide the line or the surface points along their normal (a line of items stands off the wall).",
    align="Turn items to face along the surface or the street.", slope="Degrees. No item on ground steeper than this.",
    hmin="Metres. No item below this height.", hmax="Metres. No item above this height.",
    noise="0: no noise. 1: patches of the noise thin the layer out.", noise_size="Metres. The size of the noise patches.",
    footprint="Metres. Layers of lower priority keep this far from this layer's items.", priority="Higher layers keep their items where layers clash.",
    seed="Another seed: another layout of this layer.", budget="The most items this layer can make (a safety stop).",
    decal="A decal set: a folder of maps (Quixel layout: albedo, opacity, roughness, normal), or a name inside the Decal Folder.",
    decal_size="Metres across one decal (decal layers).", solo="Show only the soloed layers of the zone.",
    lock="Regenerate and templates leave this layer as it is.")
KZ_LABEL = dict(smin="Scale Min", smax="Scale Max", noise_size="Noise Size", clump_size="Clump Size", hmin="Height Min", hmax="Height Max",
                decal_size="Decal Size", yaw="Random Turn", tilt="Random Tilt", footprint="Footprint")
KZ_MENUS = dict(kind=m.KZ_KINDS, target=m.KZ_TARGETS, mode=m.KZ_MODES)


def _kz_layer_parm(k):
    d, lbl = m.KZ_LAYER[k], KZ_LABEL.get(k, k.replace("_", " ").title())
    name = "kzl_%s#_#" % k
    if k in KZ_MENUS:
        return menu(name, lbl, KZ_MENUS[k], tuple(x.title() for x in KZ_MENUS[k]), KZ_HELP[k], d=KZ_MENUS[k].index(d))
    if isinstance(d, bool):
        return hou.ToggleParmTemplate(name, lbl, default_value=d, help=KZ_HELP[k])
    if isinstance(d, str):
        return txt(name, lbl, d, KZ_HELP[k])
    lo, hi = m.KZ_RANGE[k]
    t = (num if k in ("count", "seed", "budget", "priority") else flt)(name, lbl, d, lo, hi, KZ_HELP[k])
    t.setMinIsStrict(True)  # a typed value outside the range is refused, not cooked
    t.setMaxIsStrict(True)
    return t


def _keyzones():
    """1.39 Key Zones: the zones (a multiparm, each with its layers), Master, Save, Templates, Rules. The tool's own settings are
    the Interactive tab's (ia_kz_*)."""
    def btn(name, label, call, h, join=True):
        return hou.ButtonParmTemplate(name, label, script_callback="hou.phm().veg_say(hou.phm().%s)" % call, script_callback_language=PY,
                                      help=h, join_with_next=join)
    layer = tuple(_kz_layer_parm(k) for k in m.KZ_LAYER)
    zone = (hidden(txt("kz_id#", "Id", "", "The zone's stable id (KZ_001 ...): its boundary, masks and hand edits follow it.")),
            txt("kz_name#", "Name", "", "The zone's name."),
            menu("kz_type#", "Type", tuple(m.KZ_TYPES), tuple(x.replace("_", " ").title() for x in m.KZ_TYPES),
                 "What the zone is for. Add Zone starts it with that type's layers; changing this later changes nothing."),
            hou.ToggleParmTemplate("kz_on#", "On", default_value=True, help="Off: the zone's dressing is gone from the city (its boundary and edits stay)."),
            menu("kz_detail#", "Detail", tuple(m.KZ_DETAIL), ("City", "Mid", "Hero"),
                 "Hero: full count and the Library Detail you set, 4K decal maps. Mid: 60% of the count. City: a quarter of the count, "
                 "bounding boxes, 1K decals (far zones of a wide shot).", d=2),
            menu("kz_overlap#", "Overlap", m.KZ_OVERLAP, ("Add", "Replace", "Exclude"),
                 "Add: the zone's items come on top of the city's. Replace: the city's items of the layers' targets inside the zone are taken out. "
                 "Exclude: all of the city's assets inside it are taken out. Both also clear zones of a lower priority."),
            num("kz_priority#", "Priority", 0, -100, 100, "Higher zones win where zones overlap."),
            flt("kz_falloff#", "Falloff", 1.0, 0, 100, "Metres. Inside the border the items thin out over this distance."),
            hou.ToggleParmTemplate("kz_saved#", "Saved", default_value=False,
                                   help="Load the dressing from the Key Zone cache (Save Zone writes it) instead of scattering. "
                                        "The zone says when the layers or the city changed since."),
            hou.ToggleParmTemplate("kz_lock#", "Locked", default_value=False, help="Rules and templates leave this zone alone."),
            btn("kz_save#", "Save Zone", "kz_zone_save(kwargs['node'], kwargs['parm'])", "Write the dressed layers to the cache and turn Saved on."),
            btn("kz_regen#", "Regenerate", "kz_zone_regen(kwargs['node'], kwargs['parm'])", "Another seed on every layer that is not Locked (a Locked zone stays). Stamps and pins stay; erased or moved items follow the new instance ids."),
            btn("kz_dup#", "Duplicate", "kz_zone_duplicate(kwargs['node'], kwargs['parm'])", "A new zone with these settings and layers (draw its boundary)."),
            btn("kz_remove#", "Remove Zone", "kz_zone_remove(kwargs['node'], kwargs['parm'])", "Delete the zone, its boundary, masks and hand edits.", False),
            btn("kz_pl#", "Promote Layer To Template", "kz_template_promote_button(kwargs['node'], kwargs['parm'], 'layer')",
                "Save the layer chosen in the Key Zone tool (Interactive tab) as a template file."),
            btn("kz_pz#", "Promote Zone To Template", "kz_template_promote_button(kwargs['node'], kwargs['parm'], 'zone')",
                "Save the zone's settings and layers as a template file: other zones and camera Rules dress with it.", False),
            btn("kz_ap#", "Apply Template", "kz_template_apply_button(kwargs['node'], kwargs['parm'])",
                "Dress this zone with the Template chosen under Templates, as an independent copy."),
            btn("kz_pv#", "Preview Template", "kz_template_apply_button(kwargs['node'], kwargs['parm'], True)",
                "Say what the zone would have after Apply Template, without changing it.", False),
            hou.FolderParmTemplate("kzl_count#", "Layers", folder_type=hou.folderType.MultiparmBlock, parm_templates=layer))
    zones = group("g_kz_zones", "Zones",
                  hide_label(hou.LabelParmTemplate("kz_label", "", column_labels=("Draw a zone with the Key Zone tool (K): Interactive tab.",))),
                  txt("kz_sel", "Zone", "", "The zone the Key Zone tool edits.", item_generator_script="hou.phm().kz_zone_menu(kwargs['node'])",
                      item_generator_script_language=PY, menu_type=hou.menuType.Normal),
                  hou.ButtonParmTemplate("kz_add", "Add Zone", script_callback_language=PY, help="A new zone with the layers of the preset chosen in "
                                         "the Key Zone tool (Interactive tab); then draw its boundary.",
                                         script_callback="hou.phm().veg_say('%s added' % hou.phm().kz_zone_add(kwargs['node'], kwargs['node'].parm('ia_kz_preset').evalAsString()))"),
                  hou.FolderParmTemplate("kzones", "Key Zones", folder_type=hou.folderType.MultiparmBlock, parm_templates=zone))
    master = group("g_kz_master", "Master",
                   hou.ToggleParmTemplate("kz_master_on", "Master On", default_value=False,
                                          help="Every zone takes these values unless it has its own (Inherited / Local / Locked)."),
                   flt("km_density", "Density", 1.0, 0, 5, "Multiplies every layer's density."),
                   flt("km_scale", "Scale", 1.0, .1, 5, "Multiplies every layer's scale."),
                   num("km_seed", "Seed", 0, 0, 9999, "Added to every layer's seed."), collapsed=True)
    cache = group("g_kz_files", "Files",
                  txt("kz_cache_dir", "Cache Folder", "$HIP/cache/keyzones", "Where Save Zone writes the dressed layers.",
                      string_type=hou.stringParmType.FileReference, file_type=hou.fileType.Directory),
                  txt("kz_decal_dir", "Decal Folder", "", "The folder of decal sets (one folder of maps each): a decal layer's Decal name is looked up here.",
                      string_type=hou.stringParmType.FileReference, file_type=hou.fileType.Directory), collapsed=True)
    tpls = group("g_kz_templates", "Templates",
                 txt("kz_tpl_dir", "Folder", "$HIP/templates/keyzones", "Where Promote To Template saves its .json files (name_v001.json ...).",
                     string_type=hou.stringParmType.FileReference, file_type=hou.fileType.Directory),
                 txt("kz_tpl", "Template", "", "The template Apply Template and Preview Template use.",
                     item_generator_script="hou.phm().kz_template_menu(kwargs['node'])", item_generator_script_language=PY,
                     menu_type=hou.menuType.Normal), collapsed=True)
    rules = group("g_kz_rules", "Rules",
                  hou.ButtonParmTemplate("kz_rules_go", "Apply Rules", script_callback_language=PY, script_callback="hou.phm().veg_say(hou.phm().kz_rules_button(kwargs['node']))",
                                         help="Run the rules: a template dresses the ground each Site camera sees (a zone made for it), or every zone of a type."),
                  hou.FolderParmTemplate("kz_rules", "Rules", folder_type=hou.folderType.MultiparmBlock, parm_templates=(
                      txt("kzr_scope#", "Scope", "all", "Which cameras or zones: every Site camera, one camera, or one zone type.",
                          item_generator_script="hou.phm().kz_rule_scope_menu(kwargs['node'])", item_generator_script_language=PY, menu_type=hou.menuType.Normal),
                      txt("kzr_template#", "Template", "", "The template file the rule applies.", item_generator_script="hou.phm().kz_template_menu(kwargs['node'])",
                          item_generator_script_language=PY, menu_type=hou.menuType.Normal),
                      menu("kzr_mode#", "Mode", ("update", "create"), ("Create Or Update", "Create Only"),
                           "Create Or Update refreshes the camera's zone when it has one; Create Only leaves an existing zone alone."))), collapsed=True)
    tool = (hide_label(hou.LabelParmTemplate("ia_kz_label", "", column_labels=("Key Zone (K): click a zone to select it, draw a boundary, paint a layer, stamp or erase items.",))),
            menu("ia_kz_tool", "Key Zone Tool", ("select", "polygon", "freehand", "exclude", "paint", "stamp", "erase"),
                 ("Select Zone", "Polygon Boundary", "Freehand Boundary", "Exclusion Hole", "Paint Mask", "Stamp Item", "Erase Item"),
                 "Select: click inside a zone. Polygon: click the corners, Enter closes. Freehand: drag around the area. Exclusion: the same, "
                 "cuts a hole. Paint: brush the layer's mask (Ctrl erases). Stamp: add one item. Erase: remove the item you click."),
            menu("ia_kz_preset", "New Zone Type", tuple(m.KZ_TYPES), tuple(x.replace("_", " ").title() for x in m.KZ_TYPES),
                 "The layers a new zone (Add Zone, or a boundary drawn with no zone selected) starts with."),
            txt("ia_kz_layer", "Layer", "", "The layer Paint, Stamp and Erase work on.", item_generator_script="hou.phm().kz_layer_menu(kwargs['node'])",
                item_generator_script_language=PY, menu_type=hou.menuType.Normal),
            flt("ia_kz_radius", "Brush Radius", 8.0, .5, 100, "Metres (Paint Mask; the [ and ] keys)."),
            flt("ia_kz_weight", "Brush Weight", 1.0, .05, 1, "How strongly Paint Mask marks the cells."),
            flt("ia_kz_rot", "Stamp Turn", 0.0, 0, 360, "Degrees (Stamp Item)."))
    return (zones, master, cache, tpls, rules, tool)


def hide_label(t):  # a label parm with an empty label shows its name: hide the label column
    t.hideLabel(True)
    return t


def hide_when(t, cond):
    t.setConditional(hou.parmCondType.HideWhen, cond)
    return t


# Camera Optimisation, Level Of Detail, LOD generator and proxy Display (same model as Arraytron): applied after the
# tile caches, over every PointInstancer of the city. Hidden instances go to invisibleIds; nothing is deleted.
_info = hou.StringParmTemplate("cam_info", "Read-out", 1, default_value=("",), tags={"editor": "1", "editorlines": "2-4"},
                               help="Read only. What the camera, LOD and display passes did at the last cook.")
_info.setDefaultExpression(("hou.pwd().hdaModule().optimize_info(hou.pwd())",))
_info.setDefaultExpressionLanguage((PY,))
_info.setConditional(hou.parmCondType.DisableWhen, "{ tile_size >= 0 }")  # always: read only
_ia_info = hou.StringParmTemplate("ia_info", "Authored", 1, default_value=("",), help="Read only. What the Interactive Mode authored.")
_ia_info.setDefaultExpression(("hou.pwd().hdaModule().authored_info(hou.pwd())",))
_ia_info.setDefaultExpressionLanguage((PY,))
_ia_info.setConditional(hou.parmCondType.DisableWhen, "{ tile_size >= 0 }")  # always: read only
m_IA_MODES = ("inspect", "zone", "height", "demolish", "lock", "road", "density", "district", "regen", "stamp",
              "override", "edit", "emitter", "rail", "veg", "kz", "traffic")  # src/city_state.py MODES without RETIRED (1.26: style, sculpt); 1.39 kz last
KZ = _keyzones()  # 1.39 Key Zones: (zones, master, files, templates, rules, the Interactive tab's tool settings)
ED_APPLY = "hou.phm().edit_apply(kwargs['node'])"  # 1.26 Edit Building: a field changed
_rules_loaded = txt("rules_loaded", "Loaded", "", "Read only. The preset or rules file applied last, and its version.")
_rules_loaded.setConditional(hou.parmCondType.DisableWhen, "{ tile_size >= 0 }")  # always: read only
_frame = hou.FloatParmTemplate("cam_frame", "Frame", 1, default_value=(1,), help="Internal: the current frame, read only "
                               "while Camera Optimisation or Level Of Detail is on.")
_frame.setDefaultExpression(("$FF",))
_frame.hide(True)
ATMO_OFF = "{ atmo_on == 0 }"


def layer(name, label, toggle, *parms):
    """1.28: a collapsible folder per atmosphere layer, its toggle on the folder line (sidefx::header_toggle)."""
    f = hou.FolderParmTemplate(name, label, parm_templates=(toggle,) + parms, folder_type=hou.folderType.Collapsible,
                               tags={"sidefx::header_toggle": toggle.name()})
    f.setConditional(hou.parmCondType.DisableWhen, ATMO_OFF)
    return f


ATMO_TEXT = {  # 1.28: per layer, the labels and help of Height and Thickness (m.ATMO_LAYER_SPECS has the values)
    "ground_fog": ("Height", "Metres over which the fog thins above the ground (it follows the terrain and pools in low "
                   "ground, by water and along streets).", "Thickness", "Metres above the ground where the fog has gone."),
    "sky_clouds": ("Altitude", "Height of the cloud band in metres; towers that reach it are wrapped in thicker cloud.",
                   "Thickness", "Depth of the cloud band in metres."),
    "smoke": ("Plume Length", "Metres each plume rises before it has faded into the air.", "Plume Width",
              "Radius of a plume at its top, in metres."),
    "rooftop": ("Plume Length", "Metres each roof vent's steam rises before it fades.", "Plume Width",
                "Radius of a vent plume at its top, in metres."),
    "urban_haze": ("Height", "Metres over which the haze thins above the ground.", "Thickness",
                   "Metres above the ground where the haze has gone."),
}
ATMO_COVER = {"sky_clouds": "Share of the band covered by cloud.", "smoke": "Share of the chimneys and smoke-tagged "
              "assets that smoke.", "rooftop": "Share of the roof vents and steam-tagged assets that steam."}


def atmo_layer_folder(l):
    """1.28: one volume layer's folder: its toggle on the folder line, the artistic controls, Advanced inside."""
    sp, (hl, hh, tl, thh) = m.ATMO_LAYER_SPECS[l], ATMO_TEXT[l]
    P = lambda k: m.atmo_layer_parm(l, k)  # noqa: E731
    return layer("g_" + P("layer"), sp["label"],
                 hou.ToggleParmTemplate(P("on"), sp["label"], default_value=bool(sp["on"]),
                                        help="Generate %s (a sparse volume, its own USD Volume prim)." % sp["label"].lower()),
                 flt(P("density"), "Density", sp["density"], 0, sp["density"] * 5, "Density per metre, on the material: "
                     "changing it never re-cooks the voxels. Times Intensity."),
                 flt(P("height"), hl, sp["height"], 0, sp["height"] * 4, hh),
                 flt(P("thickness"), tl, sp["thickness"], 0, sp["thickness"] * 4, thh),
                 flt(P("coverage"), "Coverage", sp["coverage"], 0, 1, ATMO_COVER.get(l, "Share of the layer that is "
                     "not broken into patches.")),
                 hou.FloatParmTemplate(P("color"), "Colour", 3, default_value=sp["color"], min=0, max=1,
                                       look=hou.parmLook.ColorSquare, naming_scheme=hou.parmNamingScheme.RGBA,
                                       help="Colour of the scattered light, on the material."),
                 flt(P("noise"), "Noise Size", sp["noise"], 0.1, sp["noise"] * 4, "Size of the largest shapes in metres."),
                 flt(P("breakup"), "Breakup", sp["breakup"], 0, 1, "How much fine noise erodes the edges."),
                 menu(P("display"), "Display", m.ATMO_DISPLAYS, ("Volume", "Bounds", "Off"),
                      "Viewport only: the volume, a box around it, or nothing. Renders always include it."),
                 hou.ToggleParmTemplate(P("disk"), "Load From Disk", default_value=False,
                                        help="Render this layer from its saved cache for the Shot Camera's shot. Off "
                                             "(Regenerate): generate it live. Without a cache it is generated live, "
                                             "with a warning."),
                 off_unless(hou.StringParmTemplate(P("cache"), "Cache", 1, default_value=("",), default_expression=(
                     "hou.pwd().hdaModule().atmo_cache_text(hou.pwd(), %r)" % l,), default_expression_language=(PY,),
                     help="State of this layer's cache for the shot: up to date, stale (saved before an edit), "
                          "missing or not cached."), "{ atmo_on >= 0 }"),
                 hou.ButtonParmTemplate(P("save"), "Save Layer", script_callback="hou.phm().atmo_save(kwargs['node'], "
                                        "[%r])" % l, script_callback_language=PY,
                                        help="Write this layer for the shot (every frame of the range when animated) "
                                             "to a new version in the Cache Folder and load it from disk."),
                 group("g_%s_adv" % P("layer"), "Advanced",
                       flt(P("voxel"), "Voxel Size", sp["voxel"], 0.05, sp["voxel"] * 8, "Production voxel size in "
                           "metres; Preview doubles it. A layer over its voxel budget coarsens."), collapsed=True))


ATMOSPHERE = (  # 1.28 the Atmosphere tab (design docs/superpowers/specs/2026-12-06-atmosphere-1.28-design.md, section 9)
    hou.ToggleParmTemplate("atmo_on", "Atmosphere", default_value=False,
                           help="Generate the city's air: global atmosphere, haze, fog, clouds, smoke. Changing anything on "
                                "this tab never rebuilds the city."),
    off_unless(flt("atmo_intensity", "Intensity", 1, 0, 5, "Multiplies the density of every layer."), ATMO_OFF),
    off_unless(hou.MenuParmTemplate("atmo_preset", "Preset", ("custom",) + tuple(k for k, _ in m.ATMO_PRESET_LABELS),
                                    ("Custom",) + tuple(v for _, v in m.ATMO_PRESET_LABELS), default_value=0,
                                    script_callback="hou.phm().atmo_apply_preset(kwargs['node'])", script_callback_language=PY,
                                    join_with_next=True,
                                    help="Writes a look for the whole air (layers, Global Atmosphere, wind); edit from "
                                         "there. Light stays on the Lookdev tab. Custom: keeps the current values."), ATMO_OFF),
    off_unless(hou.ButtonParmTemplate("atmo_preset_reset", "Reset to Preset",
                                      script_callback="hou.phm().atmo_apply_preset(kwargs['node'])",
                                      script_callback_language=PY, help="Writes the preset (and blend) again."), ATMO_OFF),
    off_unless(hou.MenuParmTemplate("atmo_blend_with", "Blend With", tuple(k for k, _ in m.ATMO_PRESET_LABELS),
                                    tuple(v for _, v in m.ATMO_PRESET_LABELS), default_value=0,
                                    script_callback="hou.phm().atmo_apply_preset(kwargs['node'])", script_callback_language=PY,
                                    join_with_next=True, help="A second preset mixed in by Blend."), "{ atmo_on == 0 } { atmo_preset == custom }"),
    off_unless(hou.FloatParmTemplate("atmo_blend", "Blend", 1, default_value=(0.0,), min=0, max=1,
                                     script_callback="hou.phm().atmo_apply_preset(kwargs['node'])", script_callback_language=PY,
                                     help="0: the Preset, 1: Blend With. Numbers and colours mix, toggles take the nearer "
                                          "preset's."), "{ atmo_on == 0 } { atmo_preset == custom }"),
    off_unless(menu("atmo_quality", "Quality", ("preview", "production", "auto"),
                    ("Preview", "Production", "Auto (Preview in the viewport, Production in batch)"),
                    "Voxel size of the volume layers. Preview is coarse and fast; render or cache with Production."), ATMO_OFF),
    off_unless(hou.ToggleParmTemplate("atmo_animate", "Animate", default_value=False,
                                      help="Drift and evolve the air over time (wind, rising smoke) and write velocity for "
                                           "motion blur. Off: the air is static and not time dependent."), ATMO_OFF),
    off_unless(flt("atmo_wind_dir", "Wind Direction", 0, 0, 360, "Degrees the wind blows towards: 0 east, 90 north."), ATMO_OFF),
    off_unless(flt("atmo_wind_speed", "Wind Speed", 3, 0, 30, "Metres per second, shared by every layer."), ATMO_OFF),
    off_unless(flt("atmo_turbulence", "Turbulence", .5, 0, 2, "Swirl of the noise, shared by every layer."), ATMO_OFF),
    off_unless(hou.StringParmTemplate("atmo_shot_cam", "Shot Camera", 1, default_value=("perf",),
                                      item_generator_script="hou.pwd().hdaModule().atmo_shot_menu(hou.pwd())",
                                      item_generator_script_language=PY, menu_type=hou.menuType.Normal,
                                      help="The shot the air is made for: voxels coarsen with distance from this "
                                           "camera's path over the shot (Near / Mid / Far), and what no frame sees is "
                                           "not generated. Performance Camera is the Performance tab's Camera Prim. "
                                           "None: every layer at its voxel size everywhere."), ATMO_OFF),
    off_unless(hou.ToggleParmTemplate("atmo_shot_range", "Shot Range", default_value=False,
                                      help="Use these frames for the shot instead of the playbar range."), ATMO_OFF),
    off_unless(hou.IntParmTemplate("atmo_frames", "Frames", 2, default_value=(1, 240), min=0, max=1000,
                                   help="First and last frame of the shot."), "{ atmo_on == 0 } { atmo_shot_range == 0 }"),
    off_unless(txt("atmo_cache_root", "Cache Folder", "$HIP/cache/atmosphere", "Layer caches go to "
                   "<folder>/<node>/<shot>/<layer>/v###.", string_type=hou.stringParmType.FileReference,
                   file_type=hou.fileType.Directory), ATMO_OFF),
    off_unless(hou.ButtonParmTemplate("atmo_save_all", "Save All", script_callback="hou.phm().atmo_save(kwargs['node'])",
                                      script_callback_language=PY, join_with_next=True,
                                      help="Save every enabled layer for the shot (Production quality recommended)."), ATMO_OFF),
    off_unless(hou.ButtonParmTemplate("atmo_load_all", "Load All", script_callback="hou.phm().atmo_load(kwargs['node'])",
                                      script_callback_language=PY, join_with_next=True,
                                      help="Load every enabled layer that has a cache for the shot from disk."), ATMO_OFF),
    off_unless(hou.ButtonParmTemplate("atmo_regen_all", "Regenerate All",
                                      script_callback="hou.phm().atmo_regenerate(kwargs['node'])", script_callback_language=PY,
                                      help="Generate every layer live again; the cache files stay on disk."), ATMO_OFF),
    group("g_atmo_emitters", "Emitters",
          off_unless(hou.ToggleParmTemplate("atmo_auto_chimney", "Chimneys", default_value=True, join_with_next=True,
                                            help="Factory chimneys smoke (Industrial Smoke)."), ATMO_OFF),
          off_unless(hou.ToggleParmTemplate("atmo_auto_vent", "Roof Vents", default_value=True, join_with_next=True,
                                            help="Roof vents and rooftop units steam (Rooftop Emissions)."), ATMO_OFF),
          off_unless(hou.ToggleParmTemplate("atmo_auto_tagged", "Tagged Assets", default_value=True,
                                            help="Library assets tagged smoke or steam emit."), ATMO_OFF),
          off_unless(hou.StringParmTemplate("atmo_em_info", "Manual", 1, default_value=("",), default_expression=(
              "hou.pwd().hdaModule().emitters_summary(hou.pwd())",), default_expression_language=(PY,),
              help="The emitters placed with the Emitter tool."), "{ atmo_on >= 0 }"),
          off_unless(hou.ButtonParmTemplate("atmo_em_place", "Place Emitters",
                                            script_callback="hou.phm().emitters_tool(kwargs['node'])",
                                            script_callback_language=PY,
                                            help="The Emitter tool (D) in the viewport: click a roof or the ground to add "
                                                 "a smoke, steam or fog emitter, drag to move, Delete to remove."), ATMO_OFF),
          hidden(txt("atmo_emitters", "Emitters", "", "The manual emitters (JSON), written by the Emitter tool."))),
    layer("g_atmo_global", "Global Atmosphere",
          hou.ToggleParmTemplate("atmo_fog", "Global Atmosphere", default_value=False,
                                 help="City-wide aerial perspective: distance fades contrast and colour (a uniform Karma "
                                      "volume, cheap at any distance)."),
          flt("fog_visibility", "Visibility", 6000, 100, 20000, "Metres at which contrast falls to 5%: clear air "
              "8000-12000, light haze 4000-8000, moderate 2000-4000, heavy fog 500-2000."),
          flt("fog_height", "Height", 250, 10, 2000, "Metres of air above the lowest ground."),
          hou.FloatParmTemplate("fog_color", "Colour", 3, default_value=(.85, .88, .92), min=0, max=1,
                                look=hou.parmLook.ColorSquare, naming_scheme=hou.parmNamingScheme.RGBA,
                                help="Colour of the air (scattering).")),
) + tuple(atmo_layer_folder(l) for l in m.ATMO_LAYERS)
CAMERA = (  # 1.20: Performance is grouped (Tiles, Camera Optimisation, Level Of Detail, Viewport)
    hou.ToggleParmTemplate("cam_on", "Camera Optimisation", default_value=False,
                           help="Hide instances (buildings, facades, street life, dressing) the camera does not need. "
                                "Hidden ids go to each PointInstancer's invisibleIds; nothing is deleted."),
    txt("cam_prim", "Camera Prim", "", "Camera that decides visibility and LOD, e.g. /World/Cameras/Street. "
        "Empty = the Render Settings camera."),
    off_unless(hou.ToggleParmTemplate("cam_frustum", "Frustum Culling", default_value=True,
                                      help="Hide instances whose bounding sphere lies completely outside the camera view."), "{ cam_on == 0 }"),
    off_unless(flt("cam_margin", "Frustum Margin", .1, 0, 2, "Opens the view sides by this share, so instances just off "
                   "screen (shadows, reflections, a moving camera) stay."), "{ cam_on == 0 } { cam_frustum == 0 }"),
    off_unless(menu("cam_behind", "Behind Camera", ("keep", "reduce", "hide"), ("Keep All", "Reduce", "Hide"),
                    "Instances completely behind the camera: keep them (shadows, reflections), keep a stable share, or hide them."),
               "{ cam_on == 0 }"),
    off_unless(flt("cam_behind_keep", "Behind Keep", .25, 0, 1, "Share kept behind the camera with Reduce."),
               "{ cam_on == 0 } { cam_behind != reduce }"),
    off_unless(hou.ToggleParmTemplate("cam_distcull", "Distance Culling", default_value=False,
                                      help="Hide instances farther than Max Distance."), "{ cam_on == 0 }"),
    off_unless(flt("cam_maxdist", "Max Distance", 3000, 10, 50000, "Metres from the camera."), "{ cam_on == 0 } { cam_distcull == 0 }"),
    off_unless(hou.ToggleParmTemplate("cam_density", "Density By Distance", default_value=False,
                                      help="Full density up to Near, falling to Minimum Density at Far. Every instance has its own "
                                           "stable random value from its id, so a nearer camera only adds instances back."),
               "{ cam_on == 0 }"),
    off_unless(flt("cam_dnear", "Near Distance", 300, 0, 20000, "Metres of full density."), "{ cam_on == 0 } { cam_density == 0 }"),
    off_unless(flt("cam_dfar", "Far Distance", 2000, 0, 50000, "Metres where Minimum Density is reached."), "{ cam_on == 0 } { cam_density == 0 }"),
    off_unless(flt("cam_dmin", "Minimum Density", .2, 0, 1, "Share kept at Far and beyond."), "{ cam_on == 0 } { cam_density == 0 }"),
    off_unless(num("cam_seed", "Seed", 1, 0, 9999, "Varies which instances Reduce and Density By Distance keep."), "{ cam_on == 0 }"),
)
LOD = (
    hou.ToggleParmTemplate("lod_on", "Level Of Detail", default_value=False,
                           help="Library buildings and kit props switch to LOD 1, LOD 2 or Proxy prototypes by camera distance or "
                                "screen size (one change of protoIndices: native instancing, hero indices unchanged). Levels: "
                                "hand-made files (CSV columns lod1_usd, lod2_usd, proxy_usd, or <asset>_lod1 / _lod2 / _proxy files "
                                "in a library folder), else generated. A missing level falls back to the next finer one."),
    off_unless(menu("lod_by", "LOD By", ("distance", "screen"), ("Distance", "Screen Size"),
                    "Distance: metres from the camera. Screen Size: share of the image height the instance covers."), "{ lod_on == 0 }"),
    off_unless(flt("lod_d1", "LOD 1 Distance", 250, 0, 20000, "Metres."), "{ lod_on == 0 } { lod_by != distance }"),
    off_unless(flt("lod_d2", "LOD 2 Distance", 600, 0, 20000, "Metres."), "{ lod_on == 0 } { lod_by != distance }"),
    off_unless(flt("lod_d3", "Proxy Distance", 1500, 0, 50000, "Metres."), "{ lod_on == 0 } { lod_by != distance }"),
    off_unless(flt("lod_s1", "LOD 1 Screen Size", .3, 0, 1, "Below this share of the image height."), "{ lod_on == 0 } { lod_by != screen }"),
    off_unless(flt("lod_s2", "LOD 2 Screen Size", .1, 0, 1, "Below this share of the image height."), "{ lod_on == 0 } { lod_by != screen }"),
    off_unless(flt("lod_s3", "Proxy Screen Size", .03, 0, 1, "Below this share of the image height."), "{ lod_on == 0 } { lod_by != screen }"),
    off_unless(hou.ToggleParmTemplate("lod_primvar", "LOD Primvar", default_value=False,
                                      help="Write primvar metropolaris_lod (0 hero, 1, 2, 3 proxy) on every instancer."), "{ lod_on == 0 }"),
    off_unless(hou.ToggleParmTemplate("lodg_on", "Generate LODs", default_value=True,
                                      help="Levels without a hand-made file are reduced copies of the model (quadric edge collapse "
                                           "over all its meshes: small parts go first, openings resist, no flipped faces), written "
                                           "once to LOD Folder and reused. Materials and textures carry over. Static meshes only."),
               "{ lod_on == 0 }"),
    off_unless(num("lodg_1", "LOD 1 Triangles (%)", 50, 0, 100, "Share of the model's triangles; 0 = no generated LOD 1."),
               "{ lod_on == 0 } { lodg_on == 0 }"),
    off_unless(num("lodg_2", "LOD 2 Triangles (%)", 20, 0, 100, "Share of the model's triangles; 0 = no generated LOD 2."),
               "{ lod_on == 0 } { lodg_on == 0 }"),
    off_unless(menu("lodg_proxy", "Proxy", ("boxes", "reduce", "none"), ("Stacked Boxes", "Reduced", "None"),
                    "Generated proxy level. Stacked Boxes: the model's outline per height band (tiers and setbacks stay) in "
                    "its main material, about 12 triangles per tier. Reduced: Proxy Triangles (%) of the model; below about "
                    "15% thin wall panels collapse into teeth."), "{ lod_on == 0 } { lodg_on == 0 }"),
    off_unless(num("lodg_3", "Proxy Triangles (%)", 5, 0, 100, "With Proxy = Reduced: share of the model's triangles."),
               "{ lod_on == 0 } { lodg_on == 0 } { lodg_proxy != reduce }"),
    off_unless(num("lodg_min", "Minimum Triangles", 12, 1, 10000, "No generated level has fewer triangles."), "{ lod_on == 0 } { lodg_on == 0 }"),
    off_unless(txt("lod_dir", "LOD Folder", "$HIP/cache/lod", "Where generated levels are written (one file per model and "
                   "percentage, named by a hash of the source; delete the folder to regenerate).", **FILE), "{ lod_on == 0 } { lodg_on == 0 }"),
)
VIEW = (
    menu("view_proxy", "Viewport Proxy", ("off", "boxes", "reduce"), ("Off", "Stacked Boxes", "Reduced Copy"),
         "What the viewport draws for library and Building Bank buildings; renders (Karma, husk) always get the full "
         "models. Stacked Boxes: the model's outline per height band in its main material (lightest). Reduced Copy: the "
         "model at View Reduce % of its triangles, with its materials. Made once per model in the LOD Folder "
         "($HIP/cache/lod). Uses the USD proxy and render purposes: keep the viewer's Display Proxy Geometry on. "
         "Library assets tagged landmark always draw at full detail.", 1),
    off_unless(flt("view_pct", "View Reduce %", 1, .05, 25, "Reduced Copy: share of the model's triangles in the viewport."),
               "{ view_proxy != reduce }"),
    hou.ToggleParmTemplate("merge_on", "Merge Instancers", default_value=True,
                           help="After the camera, LOD and proxy passes, every PointInstancer of one kind under <city>/Tiles (all "
                                "the Massing ones, all the Trees ...) becomes one instancer under <city>/Merged, with identical "
                                "models sharing a prototype; hidden instances are dropped. Karma and Hydra pay per instancer and "
                                "per prototype slot: Manhattan loads in seconds instead of minutes. Off keeps one instancer per "
                                "tile, which the tile-by-tile loading and Hero edits of old scenes expect."),
    hou.ToggleParmTemplate("aov_ids", "ID AOVs", default_value=True,
                           help="Tags every instance with four integer primvars Karma writes as AOVs (render/ids.$F4.exr, set up in "
                                "the render settings): mp_building (1 + the building's row, 0 = not a building), mp_district (1 + "
                                "the district's place in the zone list), mp_category (the Asset Library category: the districts, "
                                "Street Dressing, Other) and mp_type (tower, office, block, house, factory, barn, tree, car, person, "
                                "bench, bin, hydrant, light, props). A Blueprint publish writes the legend as aov_legend.json."),
    hou.ToggleParmTemplate("aov_light", "Lighting AOVs", default_value=True,
                           help="Adds the lighting planes to the render product (render/city.$F4.exr, with the ID AOVs): diffuse and specular "
                                "direct and indirect, transmission, emission (the lit windows), sun and sky light groups (they add up to the "
                                "beauty), and the albedo, depth, N and P data planes. Karma CPU and XPU."),
    hou.SeparatorParmTemplate("sep_disp"),
    menu("display", "Display", ("instances", "points", "boxes", "spheres"), ("Instances", "Points Only", "Boxes", "Spheres"),
         "Instances: the normal result. Points Only, Boxes, Spheres: guides under <city>/View that show the layout of every "
         "instancer without the models (boxes and spheres match each prototype's bound, coloured by prototype). The instancers "
         "are hidden, so the render shows no instances: switch back to Instances before rendering."))
_deploy_info = hou.StringParmTemplate("deploy_info", "Deployed", 1, default_value=("",),
                                     help="Read only. The assets in the scene's Deploy snapshot, and whether the Asset "
                                          "Library changed since Deploy.")
_deploy_info.setDefaultExpression(("hou.pwd().hdaModule().deploy_status(hou.pwd())",))
_deploy_info.setDefaultExpressionLanguage((PY,))
_deploy_info.setConditional(hou.parmCondType.DisableWhen, "{ tile_size >= 0 }")  # always: read only
ASSETS = folder("Assets",  # 1.20: was the first tab, "Asset Library & Bank"; 1.26: right after Plan
           # 1.27 Deploy: the Asset Library's assets replace the blocking buildings of their districts
           menu("deploy", "Deploy", ("off", "match", "refill"), ("Blocking", "Match", "Refill"),
                "Blocking: the procedural buildings. Match: each building becomes an Asset Library asset of its district "
                "and type at about its size (the closest one stretched when none is close). Refill: the lots along each "
                "street are re-cut to the assets' own footprints, unstretched. A district without assets stays blocking. "
                "Press Deploy to take the Library's current assets into the scene."),
           hou.ButtonParmTemplate("deploy_now", "Deploy", script_callback="hou.phm().deploy_press(kwargs['node'])",
                                  script_callback_language=PY,
                                  help="Snapshot the Asset Library's district and Street Dressing assets into this scene and "
                                       "place them (Match when Deploy is Blocking). The city keeps the snapshot: later Library "
                                       "edits show only after the next Deploy."),
           _deploy_info,
           txt("deploy_assets", "Deploy Snapshot", "", "The assets Deploy placed (JSON).", is_hidden=True),
           txt("deploy_key", "Deploy Key", "", "A digest of the Library at Deploy.", is_hidden=True),
           hidden(txt("library_csv", "Model Library", "", "Kit index CSV (kit, asset, width_m, height_m, depth_m, triangles, usd, scatter_role), "
               "or a folder of building USDs such as Metropolaris Building exports (the folder name is the kit). "
               "Every lot gets the building that best fits its height and footprint. Empty = placeholder boxes.", **FILE)),
           hidden(txt("library_kits", "Library Kits", "SciFi", "Space separated kit names to draw from, e.g. 'SciFi NeoShanghai'. Empty = all.",
               disable_when="{ library_csv == \"\" }")),
           num("library_max_tris", "Max Triangles", 25000, 1000, 2000000,
               "Skip buildings heavier than this. Drawn cost is triangles x instances, so this is the main speed control."),
           hou.MenuParmTemplate("library_detail", "Library Detail", ("full", "bounds"), ("Full Geometry", "Bounding Boxes"),
                                help="Bounding Boxes shows each building as its envelope: fastest viewport, same placement."),
           hidden(hou.ToggleParmTemplate("lib_fill", "Fill Unfitted Lots", default_value=False,
                                  help="Lots that no Building Bank or Model Library building fits at a uniform scale (thin "
                                       "slivers, towers taller than any model reaches on a small lot) get the model of their "
                                       "district whose proportions are closest, stretched to the lot, instead of a "
                                       "placeholder box. Off: such lots keep placeholders.")),
           flt("bank_margin", "Plinth Margin", 0, 0, 15, "Metres per side of ground (sidewalk, plinth) modelled around "
               "the Building Bank's buildings, as in many kits. The fit uses the footprint inside it, so the building fills "
               "its lot and the plinth overlaps the sidewalk. Model Library buildings are fitted by their whole bound."),
           flt("lot_cover", "Footprint Cover", 0, 0, 1, "Library and Bank buildings fit their lot at one uniform scale, "
               "which leaves ground around a narrow model. 1 widens them to the whole lot footprint, 0.5 halfway; the "
               "height keeps the uniform scale. Fills blocks for a crowded city."),
           hidden(hou.FolderParmTemplate("models", "Custom Models", folder_type=hou.folderType.MultiparmBlock, parm_templates=(
               hou.MenuParmTemplate("model_family#", "Family", ("block", "setback", "tower"), ("Block (low)", "Setback (mid)", "Tower (tall)"),
                                    help="Height family this model replaces. Several models per family are picked per building."),
               txt("model_file#", "USD File", "", "Building asset, Y-up, metres. Replaces the placeholder boxes.", **FILE),
               hou.ToggleParmTemplate("model_stretch#", "Stretch To Lot", default_value=True,
                                      help="On: fit lot width, depth and skyline height. Off: uniform fit to the lot footprint.")))),
           hidden(hou.SeparatorParmTemplate("sep_bank")),
           hidden(hou.FolderParmTemplate("bank", "Building Bank", folder_type=hou.folderType.MultiparmBlock, parm_templates=(
               hou.ToggleParmTemplate("bank_on#", "Enable", default_value=True, help="Off: the row is ignored."),
               txt("bank_file#", "USD File", "", "A building USD, a folder of them (e.g. Metropolaris Building exports) or a "
                   "pattern such as $HIP/buildings/gen_0*.usd. Y-up, metres, base centred, front +Z.", **FILE),
               menu("bank_zone#", "District", ("any",) + tuple(BANK_ZONES), ("Any",) + tuple(z.title() for z in BANK_ZONES),
                    "District whose lots draw from this row. Any: every lot of the right type, also with zoning off."),
               menu("bank_type#", "Building Type", ("any",) + m.BANK_TYPES, ("Any",) + tuple(t.title() for t in m.BANK_TYPES),
                    "Building type of the lot: Skyscraper core = Tower, Commercial = Setback or Block, Residential = Block or "
                    "Setback, Suburban = House, Industrial = Factory, Farm = Barn. With zoning off: Tower, Setback, Block."),
               flt("bank_weight#", "Weight", 1, 0, 10, "Relative chance among the models that fit a lot equally well. 0 = never."),
               txt("bank_lod1#", "LOD 1 File", "", "Optional hand-made LOD 1 (single-file rows). Otherwise Generate LODs makes it.", **FILE),
               txt("bank_lod2#", "LOD 2 File", "", "Optional hand-made LOD 2 (single-file rows).", **FILE),
               txt("bank_proxy#", "Proxy File", "", "Optional hand-made proxy (single-file rows).", **FILE)))),
           hidden(hou.LabelParmTemplate("bank_note", "", column_labels=("Lots take the best-fitting model of the Building Bank rows that "
                                 "serve their district and type; without a fit they fall back to the Model Library, then to placeholders.",))),
           hidden(hou.SeparatorParmTemplate("sep_tags")),
           hidden(hou.ToggleParmTemplate("tags_on", "Place Tagged Assets", default_value=True,
                                  help="Place assets by their tags. Buildings go to their district (skyscraper/tower, office, "
                                       "commercial/shop, residential/apartment, house, factory/warehouse, barn/farm) and fill "
                                       "the districts and building types no Building Bank row serves. Trees, cars/trucks/buses, "
                                       "people, benches, bins, hydrants, street lamps and props (crate, barrier, barrel, ...) "
                                       "replace the placeholder street items. Library assets face +Z.")),
           hidden(hou.ToggleParmTemplate("tags_library", "From The Asset Library", default_value=True,
                                  help="Use the Asset Library above (its tags and category). Press Enter on a parameter or "
                                       "Reload Geometry to pick up library changes.", disable_when="{ tags_on == 0 }")),
           hidden(txt("tags_path", "Tagged Folder Or CSV", "", "Also place the USDs of this folder (tags from the file and folder "
               "names, e.g. Trees/oak_01.usd = tree, plus an optional tags.json {\"file.usd\": [\"tag\", ...]}) or of a "
               "CSV with columns usd and tags.", disable_when="{ tags_on == 0 }", **FILE)))
_bp_info = hou.StringParmTemplate("bp_info", "Progress", 1, default_value=("",), tags={"editor": "1", "editorlines": "2-6"},
                                  help="Read only. Revision, pending proposals and the progress of each district.")
_bp_info.setDefaultExpression(("hou.pwd().hdaModule().blueprint_info(hou.pwd())",))
_bp_info.setDefaultExpressionLanguage((PY,))
_bp_info.setConditional(hou.parmCondType.DisableWhen, "{ tile_size >= 0 }")  # always: read only


def _bp_button(name, label, call, h):
    return hou.ButtonParmTemplate(name, label, script_callback="hou.phm().%s" % call, script_callback_language=PY, help=h)


BLUEPRINT = folder("Blueprint",  # 1.21: guided city creation, the first tab
    _bp_button("bp_open", "Open Blueprint", "open_blueprint(kwargs['node'])",
               "Open the Blueprint window: the paper plan of the city with its steps, beside the Scene Viewer."),
    _bp_button("bp_new", "New Blueprint City", "blueprint_start(kwargs['node'])",
               "Start an empty Blueprint city: Plan = Blueprint, no boundary yet, step Boundary. Asks first when the "
               "node already has authored data."),
    menu("bp_stage", "Step", m.BLUEPRINT_STEPS, ("1 Boundary", "2 Fill", "3 Districts", "4 Roads", "5 Lakes & Parks", "6 Cameras",
                                                 "7 Dress", "8 Lookdev", "9 Publish", "10 Demolish"),  # 1.27: four steps retired
         "The step the Blueprint window shows: make the city outline, fill it with buildings, colour them by district, draw "
         "roads, lakes and parks."),
    *[hide_when(t_, "{ plan_source != blueprint }") for t_ in (
        flt("fill_density", "Density", 40.0, 1.0, 200.0, "Buildings per hectare the fill keeps. The sizes win: above what "
            "they allow, the whole mosaic is built. The rest stays open ground."),
        flt("fill_min", "Smallest Footprint", 10.0, 4.0, 100.0, "Shortest side in metres of a filled building."),
        flt("fill_max", "Largest Footprint", 40.0, 6.0, 300.0, "Longest side in metres of a filled building."),
        flt("fill_gap", "Gap", 4.0, 0.0, 30.0, "Metres of open ground between filled buildings."),
        num("seed_fill", "Fill Seed", 1, 0, 9999, "Re-rolls the fill. District colours stay where they were painted."),
        flt("fill_shapes", "Shape Mix", 0.0, 0.0, 1.0, "Share of filled buildings that take a custom shape drawn in the "
            "Fill step (none drawn: all rectangles)."))],
    menu("bp_detail", "Detail", ("planning", "built"), ("Planning", "Built"),
         "Planning: plain massing and light streets, quick to cook while planning. Built: the city with its Look settings "
         "(facades, rooftops, street dressing and life) on the same plan."),
    menu("bp_style", "Blueprint Style", ("classic", "blueprint", "charcoal", "midnight", "neon"),
         ("Classic", "Blueprint Blue", "Charcoal", "Midnight", "Neon"),
         "The look of the Blueprint window (1.34): Classic paper, Blueprint Blue, Charcoal, Midnight or Neon. It changes the "
         "map only, never the city, and cooks nothing."),
    hou.ToggleParmTemplate("bp_live", "Live Edits", default_value=True,
                           help="On: every Blueprint edit is applied at once. Off: edits wait as dashed proposals, "
                                "previewed in the viewport, until Accept Proposals."),
    _bp_button("bp_accept", "Accept Proposals", "blueprint_button(kwargs['node'], 'accept')",
               "Apply every pending proposal to the authored data and raise the revision."),
    _bp_button("bp_reject", "Reject Proposals", "blueprint_button(kwargs['node'], 'reject')", "Drop every pending proposal."),
    _bp_info,
    hou.StringParmTemplate("bp_publish_dir", "Publish Folder", 1, default_value=("$HIP/publish",),  # 1.25
                           string_type=hou.stringParmType.FileReference, file_type=hou.fileType.Directory,
                           help="Where 13 Publish writes: <folder>/<name>/v001, v002, ... each with metropolaris_root.usda, "
                                "the tiles and manifest.json. Never cooks."),
    group("g_blueprint", "Blueprint Data",
          txt("blueprint", "Blueprint Data", "", "Workflow state of the Blueprint window (JSON): revision, pending "
              "proposals, progress per district. What the city builds is in Authored City Data.",
              tags={"editor": "1", "editorlines": "2-6"}),
          hidden(txt("bp_preview", "Blueprint Preview", "", "Pending proposals (JSON) applied over the authored data "
                     "while Live Edits is off, so the viewport previews them.")),
          collapsed=True))

# 1.33 the Variation tab: one Group menu; only the chosen district's (or scatter group's) settings show
VAR_SCATTER = m.VAR_SCATTER  # the street layers a scatter group varies
VAR_LABELS = dict(trees="Street Trees", furniture="Street Furniture", vehicles="Vehicles", people="Pedestrians", lights="Street Lights")


def _var(t, group, *also):
    """Show `t` only while the Variation tab's Group menu is on `group`; each of `also` is one more hide-when block (any hides)."""
    return hide_when(t, " ".join(["{ var_group != %s }" % group] + list(also)))


def _varf(n, l, d, lo, hi, h, group, *also, strict=False):
    return _var(hou.FloatParmTemplate(n, l, 1, default_value=(d,), min=lo, max=hi, min_is_strict=strict, max_is_strict=strict, help=h),
                group, *also)


def _variation():
    D = m.DEFAULTS
    out = [menu("var_group", "Group", tuple(m.VAR_DISTRICTS) + VAR_SCATTER,
                tuple(z.title() for z in m.VAR_DISTRICTS) + tuple(VAR_LABELS[g] for g in VAR_SCATTER),
                "Which district or scatter group's variation settings show below. Never cooks.", d=2)]
    for z in m.VAR_DISTRICTS:
        v = "var_%s_" % z
        out += [_varf(v + "density", "Density", D[v + "density"], 0, 3,
                      "The share of this district's lots that get a building (the Density on the Arch / Density tab multiplies it). "
                      "1 or more builds every lot. Default: this district's share in 1.32.", z),
                _var(menu(v + "hmode", "Height", ("zone", "fixed", "random"), ("Zone Default", "Fixed", "Random"),
                          "Zone Default: the district's heights as before (Min / Max Height, skyline anchors). Fixed: every building "
                          "is Min Height. Random: a height between Min and Max for each building, from the district's seed. "
                          "Buildings you locked, edited or replaced keep their own."), z),
                _varf(v + "hmin", "Min Height", D[v + "hmin"], 1, 600, "Metres. Fixed: the height of every building.", z,
                      "{ %shmode == zone }" % v),
                _varf(v + "hmax", "Max Height", D[v + "hmax"], 1, 600, "Metres. Random: the tallest building.", z,
                      "{ %shmode != random }" % v),
                _varf(v + "yaw", "Turn", 0, 0, 45, "Degrees. Each building is turned by a random angle up to this value about its "
                      "lot centre, then shrunk just enough to stay inside its lot (and off the street); its front keeps facing the "
                      "street side. 0 = square to the street.", z, strict=True),
                _var(num(v + "seed", "Seed", 1, 0, 9999, "Varies this district's random heights and turns only."), z)]
    for g in VAR_SCATTER:
        v, off = "var_%s_" % g, "{ var_%s_rand == 0 }" % g

        def rng(name, label, d, lo, hi, help_, *also):
            return off_unless(_varf(v + name, label, d, lo, hi, help_, g, *also), off)
        out += [_var(hou.ToggleParmTemplate(v + "rand", "Randomize", default_value=False,
                                            help="Vary every %s instance by the scale and rotation below, from this group's own seed. "
                                                 "Off: the instances are placed as before." % VAR_LABELS[g].lower()), g),
                off_unless(_var(hou.ToggleParmTemplate(v + "uniform", "Uniform Scale", default_value=True,
                                                       help="One scale on every axis; off sets X, Y and Z on their own."), g), off),
                rng("smin", "Scale Min", 1, .01, 20, "Smallest scale factor (a multiplier on the instance's own scale).", "{ %suniform == 0 }" % v),
                rng("smax", "Scale Max", 1, .01, 20, "Largest scale factor.", "{ %suniform == 0 }" % v)]
        for ax in "xyz":
            out += [rng("s%smin" % ax, "Scale %s Min" % ax.upper(), 1, .01, 20, "Smallest scale factor on this axis.", "{ %suniform == 1 }" % v),
                    rng("s%smax" % ax, "Scale %s Max" % ax.upper(), 1, .01, 20, "Largest scale factor on this axis.", "{ %suniform == 1 }" % v)]
        for ax, name in (("yaw", "Yaw"), ("pitch", "Pitch"), ("roll", "Roll")):
            out += [rng(ax + "min", name + " Min", 0, -180, 180, "Degrees added to the %s of every instance (lowest)." % name.lower()),
                    rng(ax + "max", name + " Max", 0, -180, 180, "Degrees added to the %s of every instance (highest)." % name.lower())]
        out.append(off_unless(_var(num(v + "seed", "Seed", 1, 0, 9999, "Varies this group's random scale and rotation only."), g), off))
    return out


TABS = (  # 1.38: the tabs in build order; the three sections below sort them (Vegetation is a section of its own)
    BLUEPRINT,
    folder("Plan",
           hou.MenuParmTemplate("plan_source", "Plan", ("demo", "sop", "none", "grid", "blueprint"),
                                ("Built-in Demo Plan", "SOP Curves", "None", "Street Grid", "Blueprint"), default_value=3,
                                help="Plan that feeds the generator. Street Grid: sized by City Size. "
                                     "SOP Curves: your drawn streets, from Plan Curves and/or a SOP Create LOP wired "
                                     "into the input. Blueprint: the Blueprint window's boundary, filled with "
                                     "buildings (plain massing while planning)."),
           hou.FloatParmTemplate("grid_size", "City Size", 2, default_value=(1000, 1000), min=100, max=10000,
                                 help="Metres east-west and north-south covered by the street grid.",
                                 disable_when="{ plan_source != grid }"),
           hou.MenuParmTemplate("street_pattern", "Street Pattern", ("grid", "diagonal", "central", "circular", "organic"),
                                ("Grid", "Diagonal Avenues", "Central (Radial Core)", "Circular (Rings + Spokes)", "Organic (Freestyle)"),
                                help="Layout of the street network. Every crossing becomes a junction.",
                                disable_when="{ plan_source != grid }"),
           hou.MenuParmTemplate("city_shape", "City Shape", ("rect", "circle", "polygon"), ("Rectangle", "Circle", "Polygon"),
                                help="Outline of the city; a perimeter road runs along it. Polygon: a regular polygon with "
                                     "Sides corners; Central and Circular rings follow it.", disable_when="{ plan_source != grid }"),
           hou.IntParmTemplate("city_sides", "Sides", 1, default_value=(6,), min=3, max=24, min_is_strict=True,
                               help="Corners of the Polygon city shape. Central and Circular ring roads become polygons "
                                    "with the same corners; Spokes is rounded to a multiple of Sides so spokes meet the corners.",
                               disable_when="{ plan_source != grid } { city_shape != polygon }"),
           num("rings", "Rings", 3, 1, 12, "Ring roads for Central and Circular patterns."),
           num("spokes", "Spokes", 8, 3, 32, "Radial avenues for Central and Circular patterns."),
           num("diagonals", "Diagonals", 2, 0, 6, "Avenues through the centre for the Diagonal pattern."),
           flt("street_warp", "Street Warp", 0, 0, 120, "Metres of smooth bending applied to every street. Organic uses at least 30% of a block."),
           flt("block_merge", "Block Merge", 0, 0, .6, "Share of minor street pieces removed to join blocks into irregular ones "
               "(never leaves dead ends). Organic uses at least 0.25."),
           hou.FloatParmTemplate("grid_block", "Block Size", 2, default_value=(120, 80), min=40, max=500,
                                 help="Metres between streets, east-west and north-south.",
                                 disable_when="{ plan_source != grid }"),
           txt("soppath", "Plan Curves", "", "SOP with drawn curves. Prim attribs: kind (road, walkway, rail, boundary, "
               "water, footprint, nobuild, zone, anchor), name, width, level, height, radius, zone. P.y is elevation in "
               "metres. Optional: a SOP Create / SOP Import LOP on the input is read too (curves always, meshes and "
               "points when they have a kind primvar), and its plan prims are deactivated.",
               string_type=hou.stringParmType.NodeReference, disable_when="{ plan_source != sop }"),
           _bp_button("map_open", "Get Map From OpenStreetMap...", "open_map(kwargs['node'])",
                      "Open the Map window: search a place, drag a rectangle over the part you want and press one button. "
                      "The streets, buildings, parks and water are downloaded and set below (Plan = None, GIS File)."),
           _bp_button("convert_bp", "Convert To Blueprint", "convert_press(kwargs['node'])",
                      "Freeze the layout of this city (street grid, curves, GIS File) into the node and open it in the Blueprint: every "
                      "building and street stays exactly as it is, and all Blueprint steps work on it. Plan back to the source "
                      "restores the original layout; Blueprint edits made since (roads, lakes, building edits) stay in the node and keep applying."),
           txt("gis_file", "GIS File", "", "Optional GeoJSON (EPSG:4326 or local_m) merged with the plan. See docs/SCHEMA.md. "
               "Get Map From OpenStreetMap makes one without any setup. A map of tiles (a big area: index.json of its folder) is read "
               "tile by tile.", **FILE),
           hou.ToggleParmTemplate("detail_on", "Detail Area", default_value=False,
                                  help="1.35, big maps: build only the Detail Area rectangle in full; every building outside it is a "
                                       "proxy box and its streets are flat ribbons. The Map window sets and moves the rectangle after it "
                                       "downloads a big map (green box). Off: the whole map is built, which a big map refuses (Detail Limit)."),
           num("detail_limit", "Detail Limit", 20000, 1000, 100000,
               "Most buildings the Detail Area may hold. The Map window keeps the rectangle under it; a map above the limit "
               "needs the Detail Area."),
           flt("detail_x0", "Detail West", 0, -1e6, 1e6, "West edge (metres, x east) of the Detail Area; the Map window sets it."),
           flt("detail_z0", "Detail North", 0, -1e6, 1e6, "North edge (metres, z = -north) of the Detail Area; the Map window sets it."),
           flt("detail_x1", "Detail East", 0, -1e6, 1e6, "East edge (metres) of the Detail Area; the Map window sets it."),
           flt("detail_z1", "Detail South", 0, -1e6, 1e6, "South edge (metres) of the Detail Area; the Map window sets it.")),
    ASSETS,
    folder("Terrain",
           flt("terrain_relief", "Relief", 0, 0, 300, "Metres from the lowest to the highest ground. 0 = flat. Streets, "
               "sidewalks and street life follow the ground; buildings stand on the lowest corner of their lot."),
           flt("terrain_scale", "Hill Size", 900, 100, 10000, "Metres across the largest hills."),
           num("seed_terrain", "Terrain Seed", 1, 0, 9999, "Varies the hills."),
           hou.ToggleParmTemplate("lay_water", "Water Level", default_value=False,
                                  help="Flood the ground below Water Level: lakes and coasts form in the valleys (and in "
                                       "sculpted basins), no building stands in water, streets cross as causeways 1.2 m "
                                       "above it."),
           flt("water_level", "Level", 8, -100, 300, "Metres above y = 0, the lowest generated ground. Below 0 it fills only sculpted basins."),
           hidden(group("g_sculpt", "Terrain Sculpt",  # 1.26: no Terrain Sculpt tool; sculpted ground keeps building
                 menu("ia_sculpt_op", "Sculpt", m.SCULPT_OPS, tuple(o.title() for o in m.SCULPT_OPS),
                      "Terrain Sculpt (T; 1 - 5 in the viewport): Raise and Lower move the ground by Sculpt Amount in the middle "
                      "of the brush; Flatten levels it to the height where the stroke starts; Smooth evens it out; Terrace cuts "
                      "it into steps of Terrace Step. Ctrl swaps Raise and Lower, Shift resets to the generated terrain."),
                 flt("ia_sculpt_amount", "Sculpt Amount", 5, .1, 100, "Metres a Raise or Lower stroke moves the ground in the middle "
                     "of the brush (each cell once per stroke; Ctrl + mousewheel)."),
                 flt("ia_sculpt_step", "Terrace Step", 6, .5, 50, "Metres between the levels Terrace cuts.")))),
    folder("Roads / Streets",
           flt("road_width", "Default Road Width", 11, 2, 40, "Metres. Used when a road has no width or class."),
           flt("sidewalk", "Sidewalk", 3, 0, 10, "Metres between road edge and lots."),
           flt("level_height", "Level Height", 8, 3, 40, "Metres per level for features with a level but no elevation."),
           flt("deck_thickness", "Deck Thickness", 1, .1, 5, "Metres. Slab thickness of elevated roads and walkways."),
           flt("support_spacing", "Support Spacing", 30, 5, 100, "Metres between pillars under elevated features.")),
    folder("Districts",
           hou.MenuParmTemplate("zone_mode", "Zoning", ("auto", "painted", "off"),
                                ("Automatic + Painted Areas", "Painted Areas Only", "Off"),
                                help="Automatic: rings around the core with noise, parks and industry. Painted areas "
                                     "(polygons with kind=zone and zone=<type>) always win. Off: no area types."),
           flt("core_size", "Skyscraper Core", .2, 0, .6, "Radius of the skyscraper core as a share of the city radius. "
               "Commercial reaches twice as far."),
           flt("suburb_ring", "Suburban Ring", .15, 0, .5, "Thickness of the suburban ring, share of the city radius."),
           flt("farm_ring", "Farm Ring", .15, 0, .5, "Thickness of the outer farmland, share of the city radius."),
           flt("park_amount", "Parks", .12, 0, .5, "Share of cells that become parks and gardens."),
           flt("park_density", "Park Trees", 0, 0, 60, "Trees per 1,000 m2 in parks, over each whole park parcel "
               "(Lots = Parcels), lakes kept clear. 0: the zone's 3 to 6 trees per lot. 20 is a dense wood."),
           flt("industrial_amount", "Industry", .12, 0, .5, "How much of the mid city becomes factories."),
           flt("zone_noise", "Irregularity", .35, 0, 1, "Breaks the rings up so districts do not look like a target."),
           hou.FloatParmTemplate("zone_cell", "Zone Cell", 2, default_value=(200, 160), min=40, max=1000,
                                 help="Metres per zone cell for non-grid plans. A street grid uses its Block Size."),
           num("seed_zone", "Zone Seed", 1, 0, 9999, "Varies which cells become parks and industry and how rings wobble."),
           hou.ToggleParmTemplate("show_legend", "Show Legend", default_value=True,
                                  help="The colour legend: each district's colour, its buildings and the Asset Library "
                                       "assets ready for it, in the bottom-left corner of the viewport and under the "
                                       "parameters. Never cooks."),
           hou.ToggleParmTemplate("zone_tint", "Zone Colors", default_value=True,
                                  help="Colour-code ground and placeholder buildings by area type."),
           group("g_zone_colors", "Zone Color Codes",
                 *[hou.FloatParmTemplate("zone_color_" + z, z.title() + " Color", 3, default_value=d["color"], min=0, max=1,
                                         look=hou.parmLook.ColorSquare, naming_scheme=hou.parmNamingScheme.RGBA,
                                         help="Colour code for %s areas." % z) for z, d in m.ZONES.items()], collapsed=True),
           group("g_district_paint", "District Paint",
                 menu("dp_zone", "Paint Zone", tuple(m.ZONES), tuple(z.title() for z in m.ZONES),
                      "The zone District Paint gives the buildings you pick (1 - 7 in the viewport). Never cooks.",
                      d=list(m.ZONES).index("commercial")),
                 menu("dp_pick", "Pick", ("block", "building"), ("Whole Street Block", "Single Building"),
                      "Whole Street Block: one click or drag paints every building of the laid-out block under the mouse, "
                      "up to the surrounding streets. Single Building: only the building under the mouse. Ctrl clears. Never cooks."),
                 hou.ButtonParmTemplate("dp_start", "Start District Paint",
                                        script_callback="hou.phm().interactive_tool(kwargs['node'], 'district')",
                                        script_callback_language=PY,
                                        help="Enters the viewport Interactive Mode with the District Paint tool: click or drag on "
                                             "buildings to give them the Paint Zone; Ctrl clears.")),
           hou.ButtonParmTemplate("randomize", "Randomize Seeds", script_callback="hou.phm().randomize(kwargs['node'])",
                                  script_callback_language=PY,
                                  help="New layout, massing, dressing and zone seeds in one click.")),
    folder("Arch / Density",  # 1.33: the tab's name stays f_architecture (name= at the end); Density first
           flt("density", "Density", 1, 0, 3, "How full the city is. 1 = today's city: each district builds its own share of its "
               "lots (Variation tab). Below 1 thins every district; above 1 builds every lot on a denser grid (Lot Frontage / "
               "Density, never under 8 m) and builds the yards of the parcels too: an overpopulated city. This multiplies each "
               "district's own Density. Type a value up to 10."),
           hou.ToggleParmTemplate("infill", "Infill Lots", default_value=True,
                                  help="Generate placeholder buildings along streets where no footprint exists. "
                                       "Off = strict: only source footprints."),
           hou.MenuParmTemplate("lot_method", "Lots", ("parcels", "frontage"), ("Parcels (Subdivide Blocks)", "Frontage Rows"),
                                help="Parcels: every block is cut into parcels with street frontage, one building each, "
                                     "built to the street line; leftover land becomes yards, fields and courtyards. "
                                     "Frontage Rows: lots in rows along each street. Streets that close no block always use rows."),
           hidden(hou.MenuParmTemplate("region", "Region", tuple(m.REGIONS),
                                ("Generic", "Manhattan (Pre-war Brick)", "Tokyo (Dense Mixed-use)", "Paris (Haussmann)",
                                 "Gulf (Glass and Stone)"),
                                help="Regional identity for placeholder buildings: wall colours (shot looks; Zone Plan keeps "
                                     "the colour code), lot size, heights, facade style and regional pieces: water tanks and "
                                     "fire escapes (Manhattan), narrow lots, blade signs and wall AC units (Tokyo), uniform "
                                     "cornice line, balcony rows and zinc mansards (Paris), wide lots and glass towers (Gulf).")),
           # 1.33: Region and Build On Every Parcel are retired: hidden, still read, so a scene that stores one looks as before
           hidden(hou.ToggleParmTemplate("parcel_fill", "Build On Every Parcel", default_value=False, disable_when="{ lot_method != parcels }",
                                         help="Parcels: parcels without a usable street frontage (deep block interiors, awkward "
                                              "corners) get a lot in their middle instead of staying yards. Fills blocks.")),
           flt("lot_frontage", "Lot Frontage", 26, 8, 100, "Metres of street frontage per lot. Parcels are split until "
               "shorter than 1.5 frontages."),
           flt("lot_depth", "Lot Depth", 28, 8, 100, "Metres from front to back of a building lot."),
           hou.IntParmTemplate("lot_rows", "Max Lot Rows", 1, default_value=(6,), min=1, max=12, disable_when="{ lot_method == parcels }",
                               help="Frontage Rows: rows of lots worked inward from every street. Rows stop early once "
                                    "a block is full, so a high value only matters for very deep blocks."),
           flt("min_height", "Min Height", 12, 3, 100, "Metres. Building height far from skyline anchors."),
           flt("max_height", "Max Height", 120, 10, 600, "Metres. Peak height when an anchor has no height."),
           flt("skyline_radius", "Skyline Radius", 180, 10, 2000, "Metres. Falloff radius when an anchor has no radius."),
           num("seed_massing", "Massing Seed", 1, 0, 9999, "Varies building heights only."),
           txt("suppress_ids", "Suppress IDs", "", "Space separated stable IDs (features or buildings) to leave out."), name="f_architecture"),
    folder("Variation", *_variation()),  # 1.33
    folder("Lookdev",  # 1.26: the light and lit windows, from Architecture and Dressing
           hou.ToggleParmTemplate("look_on", "Lookdev", default_value=True,
                                  help="Master switch (1.33). Off: the city authors no sun, sky or glowing signs and windows, so "
                                       "your own lights and materials rule the shot; building and ground colours stay. "
                                       "Changing it never rebuilds the tiles."),
           off_unless(menu("look", "Light", ("day", "dusk", "night", "haze", "clay", "plan"),
                           ("Day", "Dusk", "Night", "Haze", "Clay", "Zone Plan"),
                           "Sun, sky and the emission of signs and windows. Day: physical sky. Dusk: low warm sun, blue sky, signs "
                           "and lit windows on. Night: dark sky, lit windows (Window Occupancy, Lookdev per district or building). "
                           "Haze: hazy low sun. Clay: grey materials. Zone Plan: the district colour code. Changing it never "
                           "rebuilds the tiles."), "{ look_on == 0 }"),
           off_unless(flt("window_occupancy", "Window Occupancy", .5, 0, 1, "Share of windows lit at night (Facades on), or of "
                          "window bands present (Facades off)."), "{ look_on == 0 }")),
    folder("Atmosphere", *ATMOSPHERE),  # 1.28: read by the atmosphere node only (m.atmo_only), never by generate
    hidden(folder("Rules",  # 1.18 rule presets; 1.36: retired (the tab is hidden; the parameters stay for old scenes and tools)
           menu("rules_preset", "Preset", tuple(m.RULE_PRESETS), tuple(n.replace("_", " ").title() for n in m.RULE_PRESETS),
                "A built-in rule preset: Defaults (the node's defaults), Downtown (large core, tall commercial blocks), "
                "Garden Suburb (wide suburban ring, low homes, many trees), Haussmann (Paris region, no towers)."),
           hou.ButtonParmTemplate("rules_apply", "Apply Preset", script_callback="hou.phm().rules_button(kwargs['node'], 'preset')",
                                  script_callback_language=PY,
                                  help="Set the rule parameters (zoning, lots, heights, streets) and the Zone Rules from the "
                                       "preset. Parameters the preset leaves out go back to their defaults. Undoable."),
           txt("rules_file", "Rules File", "$HIP/rules/city_rules.json", "A rules file (JSON) to save or load. Saving over a "
               "file of the same name raises its version by one.", **FILE),
           hou.ButtonParmTemplate("rules_load", "Load Rules", script_callback="hou.phm().rules_button(kwargs['node'], 'load')",
                                  script_callback_language=PY, help="Set the rules from the Rules File. Undoable."),
           hou.ButtonParmTemplate("rules_save", "Save Rules", script_callback="hou.phm().rules_button(kwargs['node'], 'save')",
                                  script_callback_language=PY,
                                  help="Write this node's rules to the Rules File: Zoning, the Districts amounts, Region, "
                                       "the Lots settings, Min / Max Height, Skyline Radius, Road Width, Sidewalk and the Zone "
                                       "Rules. Seeds, plan, dressing and authored edits are not rules."),
           _rules_loaded,
           txt("rules_zones", "Zone Rules", "", "JSON over the built-in area types, applied when Zoning is on; it wins over the "
               "Region and painted styles. Per zone: keep (share of lots built, 0-1), fp (footprint share of the lot), "
               "h ([low, high] metres; with \"rel\": true shares of Max Height), fam (building types: block, setback, tower, "
               "house, factory, barn), trees ([min, max] on empty lots). Example: "
               "{\"commercial\": {\"h\": [30, 60], \"fam\": [\"tower\"]}, \"suburban\": {\"keep\": 0.9}}",
               tags={"editor": "1", "editorlines": "3-10"}))),
    folder("Dressing",
           hou.ToggleParmTemplate("lay_roads", "Sidewalks & Markings", default_value=True,
                                  help="Curbed sidewalks trimmed at junctions, and the street paint (lane lines, stop lines, crosswalks, "
                                       "arrows) drawn by the road material."),
           txt("road_scan", "Asphalt Surface", "", "Quixel surface folder with albedo, roughness, AO and normal maps. Empty uses the built-in asphalt.",
               string_type=hou.stringParmType.FileReference, file_type=hou.fileType.Directory),
           flt("road_damage", "Cracks and Stains", .42, 0, 1, "Strength of fine asphalt fractures and oil stains."),
           flt("road_tracks", "Wheel Tracks", .48, 0, 1, "Tyre darkening and extra paint abrasion along driving lanes."),
           flt("road_wet", "Wetness", 0, 0, 1, "From dry asphalt through damp patches to reflective pools in low spots."),
           flt("road_wear", "Paint Wear", .45, 0, 1, "How worn the street paint is: 0 is fresh, 1 is mostly faded and cracked."),
           hou.ToggleParmTemplate("view_paint", "Viewport Paint", default_value=True,
                                  help="Houdini's viewport (GL, VK, Storm) cannot draw the MaterialX street paint: this adds flat stripes "
                                       "(lane dashes, centre and edge lines, stop lines, crosswalks) that only the viewport draws (proxy "
                                       "purpose; Karma and husk never see them and paint with the road material). Off: no stripes."),
           hou.ToggleParmTemplate("lay_rails", "Railways", default_value=True,
                                  help="A railway (a plan's rail line, or one drawn as a Railway in the Blueprint or the Road tool) is a ballast bed with two "
                                       "rails and sleepers. Off: a flat grey strip. The rails and the bed are light; the sleepers are one instancer per tile "
                                       "and, with a Detail Camera, only exist near it."),
           flt("rail_spacing", "Sleeper Spacing", .6, .3, 2, "Metres between sleepers (60 cm is a main line; wider is lighter)."),
           hou.ToggleParmTemplate("lay_lights", "Street Lights", default_value=True, help="Poles along both curbs, staggered; lit at night."),
           flt("light_spacing", "Light Spacing", 35, 10, 120, "Metres between street lights on one side (doubled in farmland)."),
           hou.ToggleParmTemplate("lay_furniture", "Street Furniture", default_value=True, help="Hydrants, bins, benches; kit props when a library is set."),
           flt("dens_furniture", "Furniture Density", 1, 0, 4, "Multiplier on the per-area-type furniture rate."),
           hou.ToggleParmTemplate("lay_trees", "Street Trees", default_value=True, help="Trees in curb pits, kept clear of lights."),
           flt("dens_trees", "Tree Density", 1, 0, 4, "Multiplier on the per-area-type tree rate."),
           hou.ToggleParmTemplate("lay_vehicles", "Vehicles", default_value=True, help="Traffic in lanes (drive on the right) and parked cars on minor streets."),
           flt("dens_vehicles", "Vehicle Density", 1, 0, 4, "Multiplier on traffic and parking."),
           hou.ToggleParmTemplate("lay_people", "Pedestrians", default_value=True, help="People on sidewalks, denser downtown and near crossings."),
           flt("dens_people", "Pedestrian Density", 1, 0, 4, "Multiplier on the per-area-type pedestrian rate."),
           flt("dress_curb", "Curb Offset", 0, 0, 5, "Metres the street lights, trees, hydrants and bins step back from the "
               "curb (kept inside the sidewalk)."),
           hou.ToggleParmTemplate("lay_promenade", "Promenade", default_value=True,
                                  help="Along water edges: a railing at the water, lamps and benches facing the water."),
           flt("promenade_spacing", "Promenade Spacing", 25, 5, 100, "Metres between promenade lamps (benches sit between)."),
           flt("dress_ads", "Ads, Signs & Panels", 1, 0, 1, "Share of the shop signs and facade signs kept (1.33). 1 is every sign "
               "as before, 0 none; a lower value only removes signs, the others stay where they were."),
           hou.ToggleParmTemplate("lay_rooftop", "Rooftop Units", default_value=True, help="Units on placeholder roofs; kit rooftop pieces when a library is set."),
           hou.ToggleParmTemplate("lay_props", "Urban Props", default_value=True, help="Crates, bags, barriers in front of shops and factories."),
           hou.ToggleParmTemplate("lay_roaddetail", "Road Details", default_value=True,
                                  help="Stop lines before junctions, tactile paving at crossings, manholes in the lanes, "
                                       "storm drains along the curb."),
           hou.ToggleParmTemplate("lay_utilities", "Utilities", default_value=True,
                                  help="Traffic signals on wide streets at junctions, utility cabinets, overhead lines on "
                                       "poles in suburbs, industry and farmland (everywhere but towers and parks in Tokyo), "
                                       "substations on spare industrial lots."),
           num("prop_max_tris", "Prop Max Triangles", 8000, 100, 200000, "Kit props heavier than this use proxies instead."),
           txt("lod_camera", "Detail Camera", "", "Camera prim; street-level layers are generated only within their detail "
               "distance of it (e.g. /World/Cameras/Street). Empty = everywhere."),
           flt("lod_scale", "Detail Distance", 1, .1, 10, "Multiplier on every layer's detail distance."),
           # Dressing used to hold only these four. Since 1.12 they are hidden (no longer on the interface) and keep their
           # defaults; scenes and tools that set them keep working.
           hidden(hou.ToggleParmTemplate("lay_facades", "Facades", default_value=True,
                                         help="Facade modules on placeholder buildings, styled by area type: a glass band per floor, "
                                              "ledges, fins, cornices, balconies, and shopfronts with awnings and fascia signs. "
                                              "Details beyond the Detail Camera's facade distance keep only their windows. "
                                              "Off: the older random window bands.")),
           hidden(hou.ToggleParmTemplate("signs", "Signs", default_value=True, help="Emissive sign boxes on street-front buildings.")),
           hidden(num("seed_dressing", "Dressing Seed", 1, 0, 9999, "Varies signs, facades and window bands only."))),
    folder("Interactive",  # 1.20: the viewport tools on their own tab; only the active tool's settings show
           hide_label(hou.LabelParmTemplate("ia_label", "", column_labels=("Press Enter in the viewport; the HUD lists the keys.",))),
           menu("ia_mode", "Tool", m_IA_MODES, ("Inspect", "Zone Paint", "Height Paint", "Demolish", "Lock", "Road Draw",
                                                "Density Paint", "District Paint", "Regional Regenerate", "Building Stamp",
                                                "Override", "Edit Building", "Emitter", "Railway", "Vegetation", "Key Zone", "Traffic"),
                "The tool of the viewport Interactive Mode (the HUD lists the keys, Q W E R T Y U I O P A S D F in its order, while it is active)."),
           hide_unless(flt("ia_radius", "Brush Radius", 40, 1, 500, "Radius in metres of the Zone, Height, Density and Regenerate "
                           "brushes (Shift + mousewheel)."),
                       "zone", "height", "density", "regen"),
           hide_unless(flt("ia_strength", "Brush Strength", .25, .05, 1, "Height and Density Paint: a stroke multiplies the height "
                           "(or the share of lots built) of the cells under it by 1 + strength (Ctrl: divides; Shift: resets). "
                           "Ctrl + mousewheel."), "height", "density"),
           hide_unless(menu("ia_zone", "Paint Zone", tuple(m.ZONES), tuple(z.title() for z in m.ZONES),
                            "The zone Zone Paint paints (1 - 7 in the viewport).",
                            d=list(m.ZONES).index("commercial")), "zone"),
           hidden(menu("ia_style", "Paint Style", tuple(m.REGIONS), tuple(r.title() for r in m.REGIONS),
                            "The architectural style Architecture Paint paints (1 - %d in the viewport): a Region preset's wall "
                            "colours, facade grammar, zone heights and families, roofs, rooftop pieces and weathering. Unpainted "
                            "areas follow Region." % len(m.REGIONS), d=list(m.REGIONS).index("paris"))),
           hide_unless(menu("ia_road_class", "Road Class", m.ROAD_CLASSES,
                            tuple("%s (%g m)" % (c.title(), m.ROAD_WIDTHS[c]) for c in m.ROAD_CLASSES),
                            "The class (and width) of the roads Road Draw builds.", d=1), "road"),
           hide_unless(flt("ia_snap", "Snap Distance", 10, 0, 100, "Road Draw: a click this close to a street "
                           "end or junction lands on it, else this close to a street lands on the street (a T-junction). 0: no "
                           "snapping."), "road"),
           hide_unless(menu("ia_road_type", "Draw", ("road", "bridge", "interchange", "shore", "rail"),
                            ("Road", "Bridge", "Interchange", "Shore", "Railway"),
                            "What the Road tool draws (1.36): a road of the Road Class; a bridge (the deck climbs at 6 % from both "
                            "ends to Height, on pillars); a multi-level interchange (a click places it, drag to turn it); a shore "
                            "(a coast with a sand beach and the sea on one side, or all round); 1.37: a railway (a ballast bed 4.4 m wide "
                            "with two rails and sleepers)."), "road"),
           hide_when(menu("ia_road_mode", "Line Mode", ("points", "freehand", "bezier"), ("Points", "Freehand", "Bezier"),
                          "How a road, bridge or shore is drawn (1.36): Points (click, Enter finishes), Freehand (drag a stroke; it "
                          "is simplified and smoothed) or Bezier (click an anchor, drag to pull its handle, Enter finishes)."),
                     "{ ia_mode != road ia_mode != rail } { ia_mode == road ia_road_type == interchange }"),
           hide_unless(hou.ToggleParmTemplate("ia_grid_snap", "Grid Snap", default_value=False,
                                              help="Snap each point to the cell grid of the Blueprint boundary (100 m by default), "
                                                   "for roads, bridges, shores and railways."), "road", "rail"),
           hide_when(flt("ia_rail_w", "Bed Width", 4.4, 3, 12, "Metres across the ballast bed of the railway the Railway tool (or the Road tool's "
                         "Railway type) draws; the two rails run 1.435 m apart in the middle of it."),
                     "{ ia_mode != road ia_mode != rail } { ia_mode == road ia_road_type != rail }"),
           hide_when(flt("ia_road_h", "Height", 9, 4, 12, "Metres a bridge deck, or an interchange's upper highway, stands above the "
                         "ground."), "{ ia_mode != road } { ia_road_type != bridge ia_road_type != interchange }"),
           hide_when(menu("ia_ikind", "Interchange", ("cloverleaf", "stack"), ("Cloverleaf", "Stack"),
                          "Cloverleaf: four loops from the upper highway down to the lower. Stack: four short diagonal ramps."),
                     "{ ia_mode != road } { ia_road_type != interchange }"),
           hide_when(menu("ia_shore_side", "Water Side", ("right", "left"), ("Right", "Left"),
                          "The side of the coast line the sea lies on, looking along the way you draw it."),
                     "{ ia_mode != road } { ia_road_type != shore } { ia_shore_island == 1 }"),
           hide_when(hou.ToggleParmTemplate("ia_shore_island", "Island", default_value=False,
                                            help="Close the line into a ring: the sea lies all round it, outside."),
                     "{ ia_mode != road } { ia_road_type != shore }"),
           hide_when(flt("ia_shore_beach", "Beach", 30, 0, 200, "Metres of sand on the land side of a shore."),
                     "{ ia_mode != road } { ia_road_type != shore }"),
           hide_unless(group("g_veg", "Vegetation", _vegetation()[-1]), "veg"),  # 1.37
           hide_unless(group("g_kz", "Key Zone", *KZ[-1]), "kz"),  # 1.39
           hide_unless(group("g_inspect", "Inspect",  # 1.37: the full card of the building or asset clicked last
                             txt("ia_inspect", "Details", "", "Read only. Everything the city knows about the building, street asset "
                                 "or plant you clicked with Inspect: district, Library category and type, the asset and its Library "
                                 "entry, how it was chosen, edits and ID AOV codes.", tags={"editor": "1", "editorlines": "8-14"})), "inspect"),
           hide_unless(group("g_stamp", "Building Stamp",
                             menu("ia_stamp_src", "Stamp Source", ("procedural", "model"), ("Procedural Building", "USD Model"),
                                  "Building Stamp: a procedural building of the type below, or a USD model (a Building HDA "
                                  "export, a library prototype, a landmark)."),
                             hide_when(menu("ia_stamp_fam", "Stamp Type", m.STAMP_FAMS, tuple(f.title() for f in m.STAMP_FAMS),
                                            "The procedural building type a stamp is (its zone follows the type).",
                                            d=list(m.STAMP_FAMS).index("tower")), "{ ia_stamp_src != procedural }"),
                             hide_when(flt("ia_stamp_w", "Stamp Width", 30, 4, 200, "Frontage in metres of a procedural stamp "
                                           "(Shift + mousewheel scales it)."), "{ ia_stamp_src != procedural }"),
                             hide_when(flt("ia_stamp_d", "Stamp Depth", 30, 4, 200, "Depth in metres of a procedural stamp."),
                                       "{ ia_stamp_src != procedural }"),
                             hide_when(flt("ia_stamp_h", "Stamp Height", 90, 3, 600, "Height in metres of a procedural stamp."),
                                       "{ ia_stamp_src != procedural }"),
                             hide_when(txt("ia_stamp_file", "Stamp Models", "$HIP/buildings", "A USD file, a folder of them, or a "
                                           "pattern (e.g. $HIP/buildings/gen_*.usd). A folder or pattern gives several models to "
                                           "pick from.", **FILE), "{ ia_stamp_src != model }"),
                             hide_when(menu("ia_stamp_pick", "Model Pick", ("random", "sequential"), ("Random", "Sequential"),
                                            "With several models: each stamp takes a random one, or the next in name order."),
                                       "{ ia_stamp_src != model }"),
                             hide_when(flt("ia_stamp_size", "Model Size", 30, 4, 300, "Footprint in metres (the longer side) of a "
                                           "model stamp; its height keeps the model's proportions (Shift + mousewheel)."),
                                       "{ ia_stamp_src != model }"),
                             flt("ia_stamp_rot", "Stamp Rotation", 0, -180, 180, "Degrees added to the stamp's orientation "
                                 "(Ctrl + mousewheel: 15 degree steps)."),
                             hou.ToggleParmTemplate("ia_stamp_align", "Align To Street", default_value=True,
                                                    help="Turn a stamp to face the nearest street and set it back to the sidewalk edge."),
                             hou.ToggleParmTemplate("ia_stamp_overlap", "Allow Overlap", default_value=False,
                                                    help="Place a stamp even where it crosses a street, another stamp or a locked "
                                                         "building.")), "stamp"),
           hide_unless(group("g_override", "Override",
                             hou.ToggleParmTemplate("ia_ov_h_on", "Override Height", default_value=True,
                                                    help="Override (I): a click gives the building Height. Off: its height stays generated."),
                             off_unless(flt("ia_ov_h", "Height", 60, 3, 600, "Override: the height in metres a click gives (Shift "
                                            "click copies a building's values here)."), "{ ia_ov_h_on == 0 }"),
                             menu("ia_ov_fam", "Override Type", ("keep",) + m.STAMP_FAMS,
                                  ("Keep Generated",) + tuple(f.title() for f in m.STAMP_FAMS),
                                  "Override: the building type a click gives (its massing: tiers, setbacks, chimney)."),
                             menu("ia_ov_style", "Override Style", ("keep",) + tuple(m.REGIONS),
                                  ("Keep Generated",) + tuple(r.title() for r in m.REGIONS),
                                  "Override: the architectural style a click gives (wall colours, facades, roof), as "
                                  "Region does for the whole city.")), "override"),
           hide_unless(group("g_edit", "Edit Building",  # 1.26: one building, also with the viewport handle
                             off_unless(txt("ia_ed_id", "Building", "", "Read only. The building being edited: click one "
                                            "in the viewport (or select it in the Blueprint)."), "{ tile_size >= 0 }"),
                             hou.FloatParmTemplate("ia_ed_t", "Move", 3, default_value=(0, 0, 0), script_callback=ED_APPLY,
                                                   script_callback_language=PY,
                                                   help="Metres from the generated position (the handle's translate)."),
                             hou.FloatParmTemplate("ia_ed_ry", "Rotate Y", 1, default_value=(0,), min=-180, max=180,
                                                   script_callback=ED_APPLY, script_callback_language=PY,
                                                   help="Degrees added to the generated orientation (the handle's rotate)."),
                             hou.FloatParmTemplate("ia_ed_s", "Scale", 1, default_value=(1,), min=.1, max=5, min_is_strict=True,
                                                   script_callback=ED_APPLY, script_callback_language=PY,
                                                   help="Uniform multiplier on the generated size (the handle's scale)."),
                             hou.StringParmTemplate("ia_ed_model", "Replace Model", 1, default_value=("",),
                                                    string_type=hou.stringParmType.FileReference, script_callback=ED_APPLY,
                                                    script_callback_language=PY,
                                                    help="A USD file drawn for this building only, fitted to its lot and "
                                                         "height. Empty: the generated building."),
                             hou.ButtonParmTemplate("ia_ed_reset", "Reset Building",
                                                    script_callback="hou.phm().edit_button(kwargs['node'], 'reset')",
                                                    script_callback_language=PY,
                                                    help="Back to the generated position, size and model (undoable)."),
                             hou.ButtonParmTemplate("ia_ed_delete", "Delete Building",
                                                    script_callback="hou.phm().edit_button(kwargs['node'], 'delete')",
                                                    script_callback_language=PY,
                                                    help="Demolish the building (undoable; Demolish (A) or the Blueprint "
                                                         "restores it). A locked building stays.")), "edit"),
           hide_unless(group("g_emitter", "Emitter",  # 1.28: manual atmosphere emitters (Atmosphere tab, Emitters)
                             hou.MenuParmTemplate("ia_em_kind", "Kind", m.ATMO_EMITTER_KINDS, ("Smoke", "Steam", "Fog Pocket"),
                                                  default_value=0, script_callback="hou.phm().emitter_apply(kwargs['node'])",
                                                  script_callback_language=PY,
                                                  help="What a click adds: a smoke plume (Industrial Smoke), steam (Rooftop "
                                                       "Emissions) or a pocket of thicker Ground Fog. Changes the selected "
                                                       "emitter too."),
                             hou.FloatParmTemplate("ia_em_strength", "Strength", 1, default_value=(1.0,), min=0, max=4,
                                                   script_callback="hou.phm().emitter_apply(kwargs['node'])",
                                                   script_callback_language=PY,
                                                   help="Plume length (smoke, steam) or pocket size and thickness (fog), "
                                                        "times 1. Changes the selected emitter too."),
                             off_unless(txt("ia_em_sel", "Selected", "", "Read only. The emitter selected in the viewport "
                                            "(Delete removes it)."), "{ tile_size >= 0 }")), "emitter"),
           hidden(hide_label(hou.LabelParmTemplate("ia_sculpt_note", "", column_labels=("Sculpt settings: Terrain tab.",)))),
           # 1.26: the Edits tab merged here. Hero rows are converted to authored edits on load; the rows stay, hidden.
           hou.ToggleParmTemplate("edits_enable", "Enable Edits", default_value=True,
                                  help="Off: buildings changed with Edit Building go back to their generated position, "
                                       "size and model."),
           hidden(hou.ButtonParmTemplate("promote", "Promote Selection", script_callback="hou.phm().promote_selection(kwargs['node'])",
                                  script_callback_language=PY,
                                  help="Turn the building instances selected in the viewport into hero rows.")),
           hidden(hou.FolderParmTemplate("heroes", "Hero Buildings", folder_type=hou.folderType.MultiparmBlock, parm_templates=(
               txt("hero_id#", "Building ID", "", "Stable ID from metropolaris:instanceIds. The building becomes its own prim "
                   "at <tile>/Blocks/<id> and leaves the instancer."),
               hou.FloatParmTemplate("hero_t#", "Move", 3, default_value=(0, 0, 0), help="Offset in metres from the generated position."),
               flt("hero_ry#", "Rotate Y", 0, -180, 180, "Degrees added to the generated orientation."),
               flt("hero_s#", "Scale", 1, .1, 5, "Uniform multiplier on the generated size."),
               txt("hero_model#", "Replace Model", "", "USD file used for this building only, fitted to its lot and height.", **FILE),
               hou.ToggleParmTemplate("hero_hide#", "Hide", default_value=False, help="Remove this building, its windows and sign.")))),
           txt("override_layer", "Override Layer", "", "Optional USD layer composed above everything this node generates, "
               "e.g. a shot layer. A missing file is ignored.", **FILE),
           group("g_authored", "Authored City Data",  # what the Interactive Mode wrote
                 _ia_info,
                 txt("authored", "Authored City Data", "", "What the Interactive Mode painted (JSON): zones, density and height "
                     "factors, architectural styles and regenerated variations per 10 m cell, districts, demolished and locked "
                     "building IDs, drawn roads, deleted streets, stamped buildings, per-building overrides and sculpted ground. "
                     "Saved with the scene; edit it with the viewport tools.",
                     tags={"editor": "1", "editorlines": "2-6"}),
                 hou.ButtonParmTemplate("ia_clear", "Clear Authored Data", script_callback="kwargs['node'].parm('authored').set('')",
                                        script_callback_language=PY,
                                        help="Forget everything the Interactive Mode painted (undoable)."), collapsed=True)),
    folder("Performance",
           group("g_tiles", "Tiles",
                 txt("city_root", "City Root", "/World/City", "USD prim path of the city. Lights, Cameras and Render go beside it."),
                 flt("tile_size", "Tile Size", 500, 50, 2000, "Tile edge length in metres. Tiles are the unit of loading; "
                     "fewer, larger tiles cook and draw faster."),
                 num("seed_layout", "Layout Seed", 1, 0, 9999, "Varies lot widths. Streets and lot positions stay put."),
                 txt("tiles_loaded", "Loaded Tiles", "*", "Space separated tile name patterns, e.g. 'T_000_000' or 'T_001_*'. "
                     "Other tiles are deactivated and not generated.")),
           group("g_camera", "Camera Optimisation", *CAMERA, collapsed=True),
           group("g_lod", "Level Of Detail", *LOD, collapsed=True),
           group("g_view", "Viewport And Instancers", *VIEW),
           _info, _frame),
    folder("Publish",
           txt("publish_dir", "Publish Directory", "$HIP/usd", "Folder for metropolaris_root.usda and tiles/*.usda.", **FILE),
           hou.ButtonParmTemplate("publish", "Publish USD", script_callback="hou.phm().publish(kwargs['node'])",
                                  script_callback_language=PY, help="Write the root layer and one payload layer per tile."),
           hou.SeparatorParmTemplate("sep_update"),  # 1.20: the Update tab's one button lives here
           hou.ButtonParmTemplate("update", "Update Metropolaris",
                                  script_callback="exec(kwargs['node'].type().definition().sections()['update.py'].contents(), {'kwargs': kwargs})",
                                  script_callback_language=PY,
                                  help="Installed copy: download and install the latest release (checksum checked). Git clone: pull "
                                       "(fast-forward only), reload and install new HDA files. Then offers to move this scene's "
                                       "Metropolaris nodes to the newest version. Asks first.")),
)


def section(label, name, *parms, open_=False):
    """1.38: a section of the parameter pane, a collapsible folder that opens and closes (its tabs, groups and parameters inside).
    It starts closed (a collapsible's value is 1 while it is open; the asset keeps no default, OnCreated opens s_plan)."""
    return hou.FolderParmTemplate(name, label, parm_templates=parms, folder_type=hou.folderType.Collapsible)


SEC_LOOK = ("Lookdev", "Atmosphere")  # the tabs of the Lookdev & Atmosphere section; every other tab is in Plan & Layout
ptg = hou.ParmTemplateGroup((
    section("Plan & Layout", "s_plan", *[t for t in TABS if t.label() not in SEC_LOOK]),
    section("Key Zones", "s_keyzones", *KZ[:-1]),  # 1.39 high-detail dressing zones, before Vegetation
    section("Vegetation & Parks", "s_vegetation", *_vegetation()[:-1]),  # 1.37 the Vegetation tab, 1.38 a section of its own
    section("Traffic", "s_traffic",
            menu("traffic_mode", "Simulation", ("off", "lite", "standard"), ("Off", "Lite", "Standard"),
                 "Off keeps the static street dressing. Lite follows lanes. Standard adds queues, signals and merging."),
            flt("traffic_speed", "Cruise Speed (km/h)", 35, 1, 130, "Desired free-flow speed before following and signal constraints."),
            flt("traffic_phase", "Signal Phase (s)", 12, 5, 90, "Length of each approach phase including amber and all-red clearance."),
            num("traffic_seed", "Route Seed", 1, 0, 9999, "Changes route choices and cruise speeds."),
            num("traffic_start", "First Frame", 1, -1000, 2400, "First sample of the traffic shot."),
            num("traffic_end", "Last Frame", 120, 1, 2400, "Last sample. Outside the shot, cars hold their endpoint poses."),
            num("traffic_stride", "Sample Every (frames)", 2, 1, 12, "Sample spacing for USD playback. Use one frame for close turns."),
            txt("traffic_cache", "Shot Cache Folder", "", "Optional folder for reusable USD traffic layers. Empty keeps the latest shot in memory.",
                string_type=hou.stringParmType.FileReference, file_type=hou.fileType.Directory)),
    section("Lookdev & Atmosphere", "s_look", *[t for t in TABS if t.label() in SEC_LOOK])))

hou.hipFile.clear(suppress_save_prompt=True)
os.makedirs(OTLS, exist_ok=True)
if os.path.exists(HDA):
    os.remove(HDA)  # 1.0 is not released yet; after release, bump the version instead
# 1.28: the atmosphere layer SOP (the NIMBUS chain, copied) goes into the same file, first: the city's network uses it
build_atmosphere.build_layer_asset(HDA, ATMO_LAYER)
sub = hou.node("/stage").createNode("subnet", "Metropolaris")
gen = sub.createNode("pythonscript", "generate")
gen.setInput(0, sub.indirectInputs()[0])
gen.parm("python").set("hou.pwd().parent().hdaModule().cook(hou.pwd())")
opt = sub.createNode("pythonscript", "optimize")  # 1.12: camera, LOD, display and viewport proxy; reads only its own parms
opt.setInput(0, gen)
opt.parm("python").set("hou.pwd().parent().hdaModule().cook_optimize(hou.pwd())")
# 1.28 the volume layers: atmo_net reads the city's Sources and Field from generate (never optimize, which is time
# dependent with a camera), cooks one copied NIMBUS layer asset per layer and names each its Volume prim
net = sub.createNode("sopnet", "atmo_net")
imp = net.createNode("lopimport", "IMPORT")
imp.parm("loppath").set("../../generate")
imp.parm("primpattern").setExpression("hou.pwd().parent().parent().hdaModule().atmo_import_pattern(hou.pwd())",
                                      hou.exprLanguage.Python)
imp.parm("purpose").set("default render proxy guide")
imp.parm("timesample").set("static")  # the city is static: an animated import ($FF) makes every layer time dependent
unp = net.createNode("unpackusd", "UNPACK")
unp.setInput(0, imp)
unp.parm("output").set("polygons")
fld = net.createNode("python", "FIELD")
fld.setInput(0, unp)
fld.parm("python").set("node = hou.pwd()\nnode.parent().parent().hdaModule().atmo_field_sop(node)\n")
pool = net.createNode("python", "POOL")  # Ground Fog's field: fog emitters pool it (no other layer reads them)
pool.setInput(0, fld)
pool.parm("python").set("node = hou.pwd()\nnode.parent().parent().hdaModule().atmo_pool_sop(node)\n")
empty = net.createNode("null", "EMPTY")
mrg = net.createNode("merge", "MERGE")
TIERS = [(l, t) for l in m.ATMO_LAYERS for t in range(3 if l in m.ATMO_TIERED else 1)]  # LOD over the shot
for i, (l, t) in enumerate(TIERS):
    nm = l + ("", "_mid", "_far")[t]
    srcn = net.createNode("python", "SRC_" + nm)
    srcn.setInput(0, unp)
    srcn.parm("python").set("node = hou.pwd()\nnode.parent().parent().hdaModule().atmo_source_sop(node, %r, %d)\n" % (l, t))
    lay = net.createNode(ATMO_LAYER, "L_" + nm)
    lay.setInput(0, srcn)
    lay.setInput(2, pool if l == "ground_fog" else fld)
    for k, v in m.ATMO_RECIPE_BASE.items():  # the recipe the SRC node wrote
        pt = lay.parmTuple(k)
        for j, p in enumerate(pt):
            p.setExpression('detail("../SRC_%s", "%s", %d)' % (nm, k, j if isinstance(v, tuple) else 0))
    # Animate: seconds since frame 1; a Python expression is time dependent only while Animate is on
    lay.parm("anim_time").setExpression("(hou.frame() - 1.0) / hou.fps() if hou.pwd().parent().parent()"
                                        ".evalParm('atmo_animate') else 0.0", hou.exprLanguage.Python)
    pathw = net.createNode("attribwrangle", "PATH_" + nm)
    pathw.parm("class").set(1)  # primitives
    pathw.parm("snippet").set('s@usdvolumepath = detail(1, "atmo_path", 0);')
    pathw.setInput(0, lay)
    pathw.setInput(1, srcn)
    on = net.createNode("switch", "ON_" + nm)
    on.setInput(0, empty)
    on.setInput(1, pathw)
    on.parm("input").setExpression('ch("../../atmo_on") && ch("../../%s") && detail("../SRC_%s", "atmo_count", 0) > 0'
                                   % (m.atmo_layer_parm(l, "on"), nm))
    mrg.setInput(i, on)
outn = net.createNode("null", "OUT")
outn.setInput(0, mrg)
outn.setDisplayFlag(True)
outn.setRenderFlag(True)
net.layoutChildren()
vimp = sub.createNode("sopimport", "atmo_import")  # no input: optimize (time dependent with a camera) never re-imports it
vimp.parm("soppath").set("../atmo_net/OUT")
matlib = sub.createNode("materiallibrary", "atmo_looks")  # its own branch: a layer edit never re-cooks the shaders
matlib.parm("referencerendervars").set(0)  # never author /Render prims from the material
matlib.parm("materials").set(len(m.ATMO_LAYERS))
LOOK = "hou.pwd().parent().hdaModule().atmo_top(hou.pwd().parent()) + '/Atmosphere/%s%s'"
for i, l in enumerate(m.ATMO_LAYERS, 1):  # NIMBUS LOP tab 09 shading: Karma Pyro, density and colour on the material
    sh = matlib.createNode("kma_pyroshader", l)
    sh.setMaterialFlag(True)
    sh.parm("densityscale").setExpression('ch("../../%s") * ch("../../atmo_intensity")' % m.atmo_layer_parm(l, "density"))
    for c in "rgb":
        sh.parm("smokecolor" + c).setExpression('ch("../../%s%s")' % (m.atmo_layer_parm(l, "color"), c))
    for srcp in ("smokecolorsource_volume", "absorpcolorsource_volume", "shadowcolorsource_volume"):
        sh.parm(srcp).set(0)  # constant colours: the layers write no Cd field
    matlib.parm("matnode%d" % i).set(l)
    matlib.parm("matpath%d" % i).setExpression(LOOK % ("Looks/", m.ATMO_PRIMS[l]), hou.exprLanguage.Python)
    matlib.parm("assign%d" % i).set(0)
matlib.layoutChildren()
asw = sub.createNode("switch", "atmo_switch")  # Atmosphere off: no SOP cooks at all
asw.setInput(0, opt)
amrg = sub.createNode("merge", "atmo_merge")  # the city, the volumes, the looks (cook_atmosphere binds them)
amrg.setInput(0, opt)
amrg.setInput(1, vimp)
amrg.setInput(2, matlib)
amrg.parm("mergestyle").set("separate")  # the default flattens every LOP layer of the city (0.8 s per layer edit)
asw.setInput(1, amrg)
asw.parm("input").setExpression('ch("../atmo_on")')
atmo = sub.createNode("pythonscript", "atmosphere")  # 1.28: Global Atmosphere and the layers' Display; reads only its own parms
atmo.setInput(0, asw)
atmo.parm("python").set("hou.pwd().parent().hdaModule().cook_atmosphere(hou.pwd())")
over = sub.createNode("sublayer", "overrides")  # strongest: shot/override layer above generated + edits
traffic = sub.createNode("pythonscript", "traffic")
traffic.setInput(0, atmo)
traffic.parm("python").set("hou.pwd().parent().hdaModule().cook_traffic(hou.pwd())")
over.setInput(0, traffic)
over.parm("filepath1").setExpression('chs("../override_layer")')
over.parm("enable1").setExpression('strlen(chs("../override_layer")) > 0')
print("handlemissingfiles options:", over.parm("handlemissingfiles").menuItems())
over.parm("handlemissingfiles").set("ignore")
out = sub.node("output0") or sub.createNode("output", "output0")
out.setInput(0, over)
sub.layoutChildren()

node = sub.createDigitalAsset(name="metropolaris::city::1.41", hda_file_name=HDA, description="Metropolaris",
                              min_num_inputs=0, max_num_inputs=1, ignore_external_references=True, create_backup=False)
d = node.type().definition()
d.setParmTemplateGroup(ptg)
with open(ROOT + "/src/metropolaris.py", encoding="utf-8") as fh, open(ROOT + "/src/metropolaris_library.py", encoding="utf-8") as fa:
    # 1.27: the Library module rides along as a string; metropolaris.library_module() makes it its own module
    with open(ROOT + "/src/osm_import.py", encoding="utf-8") as fo:  # 1.35: the tiled-map reader (the cook and the Map window share it)
        with open(ROOT + "/src/traffic.py", encoding="utf-8") as ft:
            d.addSection("PythonModule", "_LIBRARY_SRC = %r\n_OSM_SRC = %r\n" % (fa.read(), fo.read()) + fh.read() + "\n" + ft.read())
d.setExtraFileOption("PythonModule/IsPython", True)
with open(ROOT + "/fixtures/plan_drawn.geojson", encoding="utf-8") as fh:
    d.addSection("demo_plan.geojson", fh.read())
with open(ROOT + "/docs/images/metropolaris_icon.png", "rb") as fh:  # project logo, embedded so the HDA stays one file
    d.addSection("Icon.png", fh.read())  # the extension tells Houdini how to decode it
with open(ROOT + "/src/hda_update.py", encoding="utf-8") as fh:  # shared with the building HDA
    d.addSection("update.py", fh.read())
PANEL_HEADER = """import os
import hou
try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # Houdini 20.5
    from PySide2 import QtCore, QtGui, QtWidgets
"""
with open(ROOT + "/src/metropolaris_library.py", encoding="utf-8") as fa, open(ROOT + "/src/library_panel.py", encoding="utf-8") as fb:
    d.addSection("LibraryPanel.py", PANEL_HEADER + fa.read() + "\n" + fb.read())  # the Asset Library above the parameters
with open(ROOT + "/src/metropolaris_library.py", encoding="utf-8") as fa, open(ROOT + "/src/blueprint_panel.py", encoding="utf-8") as fh:
    d.addSection("BlueprintPanel.py", PANEL_HEADER + fa.read() + "\n" + fh.read())  # 1.21 the Blueprint window; 1.23 8 Assets edits the library
with open(ROOT + "/src/legend_overlay.py", encoding="utf-8") as fh:
    d.addSection("LegendOverlay.py", PANEL_HEADER + fh.read())  # 1.27 the colour legend in the Scene Viewer
with open(ROOT + "/src/osm_import.py", encoding="utf-8") as fa, open(ROOT + "/src/map_panel.py", encoding="utf-8") as fh:
    d.addSection("MapPanel.py", PANEL_HEADER + fa.read() + "\n" + fh.read())  # 1.31 the Map window (OpenStreetMap download)
hook = ("try:\n    t = kwargs['node'].type() if 'node' in kwargs else kwargs['type']\n    t.hdaModule().install_parm_panel(t)\n"
        "    t.hdaModule().install_blueprint_panel(t)\n    t.hdaModule().install_legend(t)\n"
        "except Exception as error:\n    print('Metropolaris: the Asset Library panel is not available (%s)' % error)\n"
        "try:  # 1.28: a playbar range change remakes the atmosphere's level of detail\n"
        "    (kwargs['node'].type() if 'node' in kwargs else kwargs['type']).hdaModule().atmo_watch_range()\n"
        "except Exception as error:\n    print('Metropolaris: the playbar range is not watched (%s)' % error)\n"
        "try:  # 1.26: old hero rows become Edit Building edits\n    if 'node' in kwargs:\n"
        "        kwargs['node'].hdaModule().heroes_to_authored(kwargs['node'])\n"
        "except Exception as error:\n    print('Metropolaris: the hero rows of %s were not converted (%s)' % (kwargs['node'].path(), error))\n")
for s in ("OnCreated", "OnLoaded"):
    d.addSection(s, hook + ("try:  # 1.27: a new city shows blocking until Deploy (Place Tagged Assets is retired)\n"
                            "    kwargs['node'].parm('tags_on').set(0)\nexcept Exception:\n    pass\n"
                            "try:  # 1.38: a collapsible's default is not kept in the asset, so a new city opens Plan & Layout here\n"
                            "    kwargs['node'].parm('s_plan').set(1)\nexcept Exception:\n    pass\n"
                            "try:  # 1.38: the Master Park starts with one tree layer\n"
                            "    kwargs['node'].parm('ml_count').set(1)\nexcept Exception:\n    pass\n" if s == "OnCreated" else ""))
    d.setExtraFileOption(s + "/IsPython", True)
with open(ROOT + "/src/city_state.py", encoding="utf-8") as fh, open(ROOT + "/src/hud_overlay.py", encoding="utf-8") as fo, \
        open(ROOT + "/src/section_huds.py", encoding="utf-8") as fs, open(ROOT + "/src/section_hud_overlay.py", encoding="utf-8") as fq:
    # 1.14 Interactive Mode: the viewer state (Enter in the viewport); 1.35 the Qt HUD overlay and 1.39 the section HUDs ride along in the same module
    d.addSection("ViewerStateModule", fh.read() + "\n" + fo.read() + "\n" + fs.read() + "\n" + fq.read())
# one state name per version: Houdini keeps the first state registered under a name, so a scene with 1.14 and 1.15
# nodes would run the 1.14 code on both (1.14 itself, frozen, uses "metropolaris_city")
STATE = "metropolaris_city_" + node.type().name().rsplit("::", 1)[1].replace(".", "_")
d.addSection("DefaultState", STATE)
d.addSection("ViewerStateName.orig", STATE)
d.addSection("ViewerStateInstall", "__import__('viewerstate.utils', fromlist=[None]).register_pystate_embedded(kwargs['type'])")
d.addSection("ViewerStateUninstall", "__import__('viewerstate.utils', fromlist=[None]).unregister_pystate_embedded(kwargs['type'])")
for s in ("ViewerStateModule", "ViewerStateInstall", "ViewerStateUninstall"):
    d.setExtraFileOption(s + "/IsPython", True)
    d.setExtraFileOption(s + "/IsScript", True)
for s in ("ViewerStateInstall", "ViewerStateUninstall"):
    d.setExtraFileOption(s + "/IsViewerState", True)
d.setExtraFileOption("ViewerStateName.orig/IsPython", True)
d.setExtraFileOption("ViewerStateName.orig/IsExpr", False)
d.setIcon("opdef:/%s?Icon.png" % node.type().nameWithCategory())
d.save(HDA)
print("built", HDA)
if OTLS != ROOT + "/otls":
    raise SystemExit(0)  # another Houdini's build: the demo scene and the published USD stay as they are

# demo scene + published USD
node.matchCurrentDefinition()
node.setParms({"plan_source": "demo", "tile_size": 250, "gis_file": "$HIP/fixtures/district_gis.geojson"})
node.setDisplayFlag(True)
if os.path.exists(HIP):
    print("kept existing", HIP)
else:
    hou.hipFile.save(HIP)
    print("saved", HIP)
hou.hscript("set -g HIP = %s" % ROOT)
node.cook(force=True)
print("published", node.hdaModule().publish_stage(node.stage(), ROOT + "/usd", "/World/City"))
