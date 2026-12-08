"""Manhattan demo (refuses to overwrite). Run with hython after tools/manhattan_plan.py (fixtures/manhattan.geojson) and
tools/manhattan_library.py (the kit in the Asset Library):

    hython tools/build_manhattan.py --out=demos/metropolaris_manhattan.hip --nokit     (the scene in demos/, no kit needed)
    hython tools/build_manhattan.py --out=demos/metropolaris_manhattan_kit.hip [--lod=0] [--cam=Midtown_Aerial] [--merge=0]
        [--proxy=boxes|reduce|off] [--pct=P] [--cull=1] [--sizes=4,1,.12] [--behind=keep|reduce|hide] [--pcts=25,12] [--lots=WxD] [--maxh=M] [--scratch]

Houdini 20.5: run it with 20.5's hython and METROPOLARIS_OTLS_DIR=<this folder>/h20.5/otls, and --out=h20.5/<file>.hip
(a scene in h20.5/ finds its HDAs in h20.5/otls and the fixtures and buildings one folder up).

Native Solaris nodes and the Metropolaris city HDA only, no Python LOPs:
/stage/cam_aerial_south -> cam_midtown_aerial -> cam_skyline_east -> Metropolaris -> harbor_water (display flag).
- cameras (Camera LOPs with Look At): Aerial_South (up the island from the harbour), Midtown_Aerial (down on the Empire
  State Building), Skyline_East;
- Metropolaris (city 1.12): the OSM plan of the green area (the Battery to 120th Street) with painted districts and
  skyline anchors from the real tall buildings. Every lot draws from the Building Bank, whose rows are the kit's
  Skyscraper / Commercial / Residential assets of the Asset Library (Add to Bank). Fill Unfitted Lots stretches the
  closest kit model onto lots nothing fits, so there are no placeholders. The Model Library is the folder of Manhattan
  buildings made with the Building HDA (tools/manhattan_buildings.py): they take the lots no kit model fits. Footprint
  Cover widens every kit building to its lot and Build On Every Parcel builds on block interiors, so blocks are full;
  Park Trees plants the parks densely. The plan's landmark features place the kit's landmarks at their real sites
  (Empire State Building = Skyscraper C at 431 m);
- light to use (Performance tab): every building stays visible (Frustum Culling is off, Behind Camera = Keep All;
  --cull=1 turns the culling back on) and Level Of Detail switches each one by its size on screen: 25% of its
  triangles down to 1.0 of the frame height (the full model only when it is taller than 4 frames), 12% below 0.12 of
  the frame height (the lowest reduction that keeps a tower's glass: 8% and below turn facades into see-through
  skeletons), then boxes in the building's average facade colour below 0.03 (--sizes= and --pcts= change the ladder). Viewport Proxy shows the same coloured boxes for every building and
  renders the real models (Reduced Copy is the nicer, heavier viewport option). The levels are generated once into
  $HIP/cache/lod (about 10 minutes for the kit, one model per file);
- harbor_water: a Cube LOP flattened into a 60 km water plane around the island.
The Camera Prim decides the culling and the levels: change it (Performance tab) to the camera you render or look
through; --lod=0 builds the scene without any of it.
--scratch cooks and prints the census without saving (with --out it saves there anyway).
"""
import math
import os
import sys
import time

import hou

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))).replace("\\", "/")
sys.path.insert(0, ROOT + "/src")
import metropolaris_library as ml  # noqa: E402

ARGS = dict(a[2:].split("=", 1) if "=" in a else (a[2:], "1") for a in sys.argv[1:] if a.startswith("--"))
SCRATCH = "scratch" in ARGS
NOKIT = "nokit" in ARGS  # no KitBash3D kit: lots draw from the 36 generated Manhattan buildings of buildings/manhattan
LOTS = [float(v) for v in ARGS.get("lots", "42x55").split("x")]
MAXH = float(ARGS.get("maxh", 300))
PROXY = ARGS.get("proxy", "boxes")
PCT = float(ARGS.get("pct", .25))
COVER = float(ARGS.get("cover", 1))
TREES = float(ARGS.get("trees", 20))
LOD = ARGS.get("lod", "1") != "0"
CULL = ARGS.get("cull", "0") != "0"  # Frustum Culling hides what the camera cannot see: off, every building stays visible
SIZES = [float(v) for v in ARGS.get("sizes", "4,1,.12").split(",")]  # share of the frame height: below it the next level
PCTS = [int(v) for v in ARGS.get("pcts", "25,12").split(",")]  # generated levels as a share of the triangles (the second is reduced from the first)
CAM = ARGS.get("cam", "Midtown_Aerial")
MERGE = ARGS.get("merge", "1") != "0"  # 1.13 Merge Instancers: one instancer per kind, load time drops from minutes to seconds
OUT = os.path.abspath(ARGS["out"]).replace("\\", "/") if "out" in ARGS else None
if OUT and os.path.exists(OUT):
    raise SystemExit("kept existing %s (save the next version instead)" % OUT)
if not OUT and not SCRATCH:
    raise SystemExit("--out=<new file> (or --scratch)")
HOME = os.path.dirname(OUT) if OUT else ROOT  # where the scene lives: $HIP
PRE = "$HIP" if os.path.normcase(HOME) == os.path.normcase(ROOT) else "$HIP/" + os.path.relpath(ROOT, HOME).replace("\\", "/")
OTLS = os.environ.get("METROPOLARIS_OTLS_DIR", "").replace("\\", "/") or ROOT + "/otls"
for f in ("metropolaris_city_1.33.hda", "metropolaris_building_1.33.hda"):
    hou.hda.installFile(OTLS + "/" + f, change_oplibraries_file=False)
hou.hipFile.clear(suppress_save_prompt=True)
hou.hscript("set -g HIP = %s" % HOME)

# cameras in metres around the Empire State Building (the plan's origin); uptown is 29 degrees east of north
a = math.radians(29)
UPTOWN, EAST = (math.sin(a), -math.cos(a)), (math.cos(a), math.sin(a))  # stage (x, z)


def at(u, v, y):  # u metres uptown, v metres toward the East River
    return (u * UPTOWN[0] + v * EAST[0], y, u * UPTOWN[1] + v * EAST[1])


net = hou.node("/stage")
prev = None
for name, eye, target, focal in (("Aerial_South", at(-10500, -600, 2600), at(-1500, 0, 0), 24.0),
                                 ("Midtown_Aerial", at(-950, -650, 620), at(0, 0, 160), 30.0),
                                 ("Skyline_East", at(900, 2600, 260), at(-300, 0, 230), 35.0)):
    cam = net.createNode("camera", "cam_" + name.lower())
    cam.parm("primpath").set("/World/Cameras/" + name)
    cam.parmTuple("t").set(eye)
    cam.parm("lookatenable").set(1)
    cam.parmTuple("lookatposition").set(target)
    cam.parm("focalLength").set(focal)
    cam.parm("clippingRange2").set(60000)
    if prev:
        cam.setInput(0, prev)
    prev = cam

city = net.createNode("metropolaris::city::1.33", "Metropolaris")
city.setInput(0, prev)
city.setParms({"plan_source": "none", "gis_file": PRE + "/fixtures/manhattan.geojson", "zone_mode": "painted",
               "region": "generic", "lot_frontage": LOTS[0], "lot_depth": LOTS[1], "max_height": MAXH, "min_height": 12,
               "library_max_tris": 2000000, "library_detail": "full", "tags_on": 0, "zone_tint": 0, "lib_fill": 1,
               "lot_cover": COVER, "bank_margin": 4, "parcel_fill": 1, "park_density": TREES,
               "library_csv": PRE + "/buildings/manhattan", "library_kits": "",  # second tier: tools/manhattan_buildings.py
               "view_proxy": PROXY, "view_pct": PCT, "merge_on": int(MERGE), "lod_camera": "/World/Cameras/" + CAM})
if LOD:
    city.setParms({"cam_on": 1, "cam_prim": "/World/Cameras/" + CAM, "cam_frustum": int(CULL), "cam_margin": .3,
                   "cam_behind": ARGS.get("behind", "keep"),  # keep: behind the camera still shows (the cheapest level), nothing is hidden
                   "lod_on": 1, "lod_by": "screen", "lod_s1": SIZES[0], "lod_s2": SIZES[1], "lod_s3": SIZES[2],
                   "lodg_on": 1, "lodg_1": PCTS[0], "lodg_2": PCTS[1], "lodg_proxy": "boxes"})
city.parmTuple("zone_cell").set((60, 60))
if NOKIT:  # the repository's own scene: only the Building HDA's Manhattan buildings (buildings/manhattan), no licensed kit
    rows = []
else:
    lib = ml.load_library()
    rows = [a for a in lib["assets"] if "manhattan" in a.get("tags", ()) and "generated" not in a.get("tags", ())
            and a.get("category") in ("Skyscraper", "Commercial", "Residential")]
    if not rows:
        raise SystemExit("no Manhattan kit buildings in the Asset Library: run tools/manhattan_library.py first "
                         "(or --nokit for the scene made from the buildings/manhattan models only)")
for a in sorted(rows, key=lambda a: (a["category"], a["name"])):  # the (1.27 hidden) Building Bank, one row each
    row = city.evalParm("bank") + 1
    city.parm("bank").set(row)
    types = city.parm("bank_type%d" % row).menuItems()
    city.setParms({"bank_on%d" % row: 1, "bank_file%d" % row: a["file"], "bank_zone%d" % row: a["category"].lower(),
                   "bank_type%d" % row: next((t for t in a.get("tags", ()) if t in types and t != "any"), "any")})

water = net.createNode("cube", "harbor_water")
water.setInput(0, city)
water.parm("primpath").set("/World/Harbor/Water")
water.parm("size").set(1)
water.parmTuple("t").set((0, -1.1, 0))  # top face 0.6 m under the streets
water.parmTuple("s").set((60000, 1, 60000))
water.parm("xn__primvarsdisplayColor_control_qmb").set("set")
water.parmTuple("xn__primvarsdisplayColor_p8a").set((0.07, 0.18, 0.25))
water.setDisplayFlag(True)
net.layoutChildren()

t0 = time.time()
water.cook(force=True)
cook_s = time.time() - t0
st = water.stage()
cd = st.GetPrimAtPath("/World/City")
errs = [e for n in net.children() for e in n.errors()]
print("errors", errs, "| warnings", city.warnings()[:3])
g = lambda k: cd.GetCustomDataByKey("metropolaris:" + k)
nb, nf = g("buildings"), g("filledBuildings")
print("cook %.0f s | bank rows %d | buildings %s | filled %s | landmarks %s | zones %s"
      % (cook_s, city.evalParm("bank"), nb, nf, g("landmarks"), g("zoneCounts")))
print("viewport proxy", dict(g("viewProxy") or {}))
cam_info = g("camera")
if cam_info:
    print("camera pass", {k: (list(v) if k == "lod" else v) for k, v in dict(cam_info).items()})

# what is drawn: triangles x visible instances, in the viewport (proxy children) and in a render (render children)
from pxr import Usd, UsdGeom  # noqa: E402
tri_cache = {}


def tris(prim):
    refs = [str(r.assetPath) for spec in prim.GetPrimStack() for r in spec.referenceList.GetAddedOrExplicitItems()]
    key = refs[0] if refs else str(prim.GetPath())
    if key not in tri_cache:
        n = 0
        for p in Usd.PrimRange(prim, Usd.TraverseInstanceProxies()):
            if p.IsA(UsdGeom.Mesh):
                c = UsdGeom.Mesh(p).GetFaceVertexCountsAttr().Get() or []
                n += int(sum(c) - 2 * len(c))
        tri_cache[key] = n
    return tri_cache[key]


view = full = inst = 0
kinds = {}
for prim in st.Traverse():
    if prim.IsA(UsdGeom.PointInstancer) and prim.GetName() == "Massing":
        pi = UsdGeom.PointInstancer(prim)
        targets = [st.GetPrimAtPath(t) for t in pi.GetPrototypesRel().GetTargets()]
        hidden = set(pi.GetInvisibleIdsAttr().Get() or ())
        ids = pi.GetIdsAttr().Get() or range(len(pi.GetProtoIndicesAttr().Get()))
        counts = {}
        for k, i in zip(pi.GetProtoIndicesAttr().Get(), ids):
            if i not in hidden:
                counts[k] = counts.get(k, 0) + 1
        for k, n in counts.items():
            pr = targets[k]
            px, rd = pr.GetChild("proxy"), pr.GetChild("render")
            inst += n
            src = (pr.GetCustomDataByKey("metropolaris:asset") or pr.GetName()).replace("\\", "/")  # merged prototypes are named p0, p1 ...
            kind = "kit" if "KB3D" in src else "generated (Building HDA)" if "/buildings/" in src or "_mh_" in src else "placeholder"
            kinds[kind] = kinds.get(kind, 0) + n
            view += n * tris(px if px else pr)
            full += n * tris(rd if rd else pr)
ntree = sum(len(UsdGeom.PointInstancer(p_).GetProtoIndicesAttr().Get() or ()) for p_ in st.Traverse()
            if p_.IsA(UsdGeom.PointInstancer) and p_.GetName() == "Trees" and p_.GetParent().GetName() in ("Dressing", "Merged"))
print("visible buildings %d of %s | park trees %d | viewport triangles %.1f M (buildings) | render triangles %.0f M"
      % (inst, nb, ntree, view / 1e6, full / 1e6))
print("buildings by source", kinds)
assert not errs and not kinds.get("placeholder"), "every building should be a kit or generated building"
assert LOD or inst == nb, (inst, nb)
if OUT:
    hou.hipFile.save(OUT)
    print("saved", OUT)
