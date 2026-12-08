"""Manhattan demo plan from OpenStreetMap: the green area of the brief (the Battery to about 120th Street), in metres
with the Empire State Building at the origin. Any python 3. Network on the first run only: the Overpass snapshots are
cached in cache/osm_manhattan/ (delete the folder to fetch fresh data).

    python tools/manhattan_plan.py          # -> fixtures/manhattan.geojson

Features (docs/SCHEMA.md, crs local_m):
- boundary: Manhattan Island (OSM place=island) south of the cut line, simplified to 6 m;
- road: highways from motorway to living_street, cut to the boundary; tunnels and underground ways dropped;
- zone park: parks over 5,000 m2; water: ponds, lakes, reservoirs over 2,000 m2;
- zone skyscraper / commercial: 240 m cells along the street grid, from the OSM buildings of 40 m+ (unpainted land is
  residential with Zoning = Painted Areas Only);
- anchor: one per land cell at the 80th-percentile height of its tall buildings (35 m where it has none);
- landmark + nobuild: kit buildings placed whole at their real sites by the city HDA (1.10; the Empire State Building is the
  kit's Skyscraper C). A landmark may remove the cross street it stands on, never an avenue.
"""
import csv
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "cache", "osm_manhattan")
OUT = os.path.join(ROOT, "fixtures", "manhattan.geojson")
KIT = os.environ.get("MANHATTAN_KIT", "KitBash3D/USDs").replace("\\", "/")  # see docs/MANHATTAN.md
S, W, N, E = 40.695, -74.025, 40.825, -73.920
ORIGIN = (-73.985664, 40.748440)  # lon, lat of the Empire State Building
CUT = ((-73.9625, 40.8140), (-73.9290, 40.7985))  # about 120th Street, Hudson to Harlem River: keep the south side
GRID = math.radians(29.0)  # Manhattan's avenues run 29 degrees east of true north
AVE = (math.sin(GRID), math.cos(GRID))  # unit vectors in (east, north)
XT = (math.cos(GRID), -math.sin(GRID))  # cross-town, toward the East River
CELL = 240.0
# name, kit asset, lon, lat, scale (x, y, z), may cut a street[, turn]. Model +X runs cross-town (turn 90: along the
# avenues).
LANDMARKS = (
    ("EmpireState", "KB3D_MIM_Skyscraper_C", -73.985664, 40.748440, (1.35, 1.35, 1.35), True),
    ("NaturalHistoryMuseum", "KB3D_MIM_HistoryMuseum_A", -73.973994, 40.781324, (1.0, 1.0, 1.0), False),
    ("LincolnCenterOpera", "KB3D_MIM_Opera_A", -73.983966, 40.772464, (1.0, 1.0, 1.0), False),
    ("GrandCentral", "KB3D_MIM_CentralTrainStation_A", -73.977229, 40.752726, (1.0, 1.0, 1.0), True),
    ("MadisonSquareGarden", "KB3D_MIM_SportsArena_A", -73.993439, 40.750504, (.8, .8, .8), True),
    ("MetMuseum", "KB3D_MIM_CulturalCenter_A", -73.963244, 40.779437, (1.0, 1.0, 1.0), False, 90),
    ("JavitsCenter", "KB3D_MIM_PerformingArtsCenter_A", -74.002354, 40.757681, (1.0, 1.0, 1.0), True, 90),
)
SERVERS = ("https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter",
           "https://maps.mail.ru/osm/tools/overpass/api/interpreter", "https://overpass.kumi.systems/api/interpreter")
BB = "(%s,%s,%s,%s)" % (S, W, N, E)
TALL_H = '"height"~"^([4-9][0-9]|[1-9][0-9][0-9])([.][0-9]+)?( ?m)?$"'
TALL_L = '"building:levels"~"^(1[2-9]|[2-9][0-9]|1[0-9][0-9])$"'
QUERIES = {
    "island": '[out:json][timeout:180];rel["place"="island"]["name"~"^Manhattan( Island)?$"]%s;out geom;' % BB,
    "roads": '[out:json][timeout:300];way["highway"~"^(motorway|motorway_link|trunk|trunk_link|primary|primary_link|'
             'secondary|secondary_link|tertiary|tertiary_link|unclassified|residential|living_street)$"]%s;out geom;' % BB,
    "green": '[out:json][timeout:300];(way["leisure"="park"]{0};rel["leisure"="park"]{0};way["natural"="water"]{0};'
             'rel["natural"="water"]["water"~"^(reservoir|lake|pond|basin)$"]{0};);out geom;'.format(BB),
    "tall": '[out:json][timeout:300];(way["building"][{1}]{0};rel["building"][{1}]{0};way["building"][{2}]{0};'
            'rel["building"][{2}]{0};);out tags center;'.format(BB, TALL_H, TALL_L),
}


def fetch(name):
    path = os.path.join(CACHE, name + ".json")
    if not os.path.isfile(path):
        os.makedirs(CACHE, exist_ok=True)
        body = urllib.parse.urlencode({"data": QUERIES[name]}).encode()
        err = None
        for attempt in range(8):
            url = SERVERS[attempt % len(SERVERS)]
            try:
                req = urllib.request.Request(url, body, {"User-Agent": "metropolaris-plan/1.0"})
                with urllib.request.urlopen(req, timeout=400) as r:
                    data = r.read()
                json.loads(data)
                with open(path + ".tmp", "wb") as fh:
                    fh.write(data)
                os.replace(path + ".tmp", path)
                print("fetched %s from %s (%.1f MB)" % (name, url, len(data) / 1e6))
                break
            except Exception as e:  # busy server: try the other one
                err = e
                print("  %s: %s failed: %s" % (name, url, e))
                time.sleep(5)
        else:
            raise SystemExit("could not fetch %s: %s" % (name, err))
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)["elements"]


# ---- geometry in local metres (east, north) around ORIGIN; same ellipsoid as src/metropolaris.py
_A, _E2 = 6378137.0, 0.00669437999014
_s = 1 - _E2 * math.sin(math.radians(ORIGIN[1])) ** 2
MX = math.pi / 180 * _A / math.sqrt(_s) * math.cos(math.radians(ORIGIN[1]))
MY = math.pi / 180 * _A * (1 - _E2) / _s ** 1.5


def loc(lon, lat):
    return ((lon - ORIGIN[0]) * MX, (lat - ORIGIN[1]) * MY)


def rnd(p):
    return [round(p[0], 2), round(p[1], 2)]


def area(ring):
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1]))) / 2


def centroid(ring):
    return (sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring))


def inside(p, ring):
    x, y, c = p[0], p[1], False
    for (ax, ay), (bx, by) in zip(ring, ring[1:] + ring[:1]):
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            c = not c
    return c


def simplify(pts, tol):
    """Douglas-Peucker on an open polyline."""
    if len(pts) < 3:
        return pts
    (ax, ay), (bx, by) = pts[0], pts[-1]
    L = math.hypot(bx - ax, by - ay) or 1e-9
    d = [abs((bx - ax) * (ay - p[1]) - (ax - p[0]) * (by - ay)) / L for p in pts[1:-1]]
    i = max(range(len(d)), key=d.__getitem__)
    if d[i] <= tol:
        return [pts[0], pts[-1]]
    return simplify(pts[:i + 2], tol)[:-1] + simplify(pts[i + 1:], tol)


def simplify_ring(ring, tol):
    """Douglas-Peucker on a closed ring (open list): the two halves separately, since a closed line has no chord."""
    h = len(ring) // 2
    if h < 2:
        return ring
    return simplify(ring[:h + 1], tol)[:-1] + simplify(ring[h:] + ring[:1], tol)[:-1]


def stitch(ways):
    """Outer member ways (point lists) -> closed rings."""
    ways, rings = [list(w) for w in ways if len(w) > 1], []
    while ways:
        ring = ways.pop()
        while ring[0] != ring[-1]:
            for i, w in enumerate(ways):
                if w[0] == ring[-1]:
                    ring += w[1:]
                elif w[-1] == ring[-1]:
                    ring += w[::-1][1:]
                elif w[-1] == ring[0]:
                    ring = w[:-1] + ring
                elif w[0] == ring[0]:
                    ring = w[::-1][:-1] + ring
                else:
                    continue
                ways.pop(i)
                break
            else:
                break  # open: an incomplete relation
        if ring[0] == ring[-1] and len(ring) > 3:
            rings.append(ring[:-1])
    return rings


def polygons(e):
    """Rings (local metres) of a closed way or a multipolygon relation's outer members."""
    if e["type"] == "way":
        g = [(p["lon"], p["lat"]) for p in e.get("geometry", ())]
        return [[loc(*p) for p in g[:-1]]] if len(g) > 3 and g[0] == g[-1] else []
    outer = [[(p["lon"], p["lat"]) for p in m["geometry"]] for m in e.get("members", ())
             if m.get("role") == "outer" and m.get("geometry")]
    return [[loc(*p) for p in r] for r in stitch(outer)]


def half_plane_clip(ring, a, b, keep):
    side = lambda p: ((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])) * keep >= 0
    out = []
    for i, q in enumerate(ring):
        p = ring[i - 1]
        if side(p) != side(q):
            dp = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
            dq = (b[0] - a[0]) * (q[1] - a[1]) - (b[1] - a[1]) * (q[0] - a[0])
            t = dp / (dp - dq)
            out.append((p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t))
        if side(q):
            out.append(q)
    return out


def seg_cross(p, q, ring):
    """Parameter t of the first crossing of segment p-q with the ring."""
    best = None
    for a, b in zip(ring, ring[1:] + ring[:1]):
        d = (q[0] - p[0]) * (b[1] - a[1]) - (q[1] - p[1]) * (b[0] - a[0])
        if abs(d) < 1e-12:
            continue
        t = ((a[0] - p[0]) * (b[1] - a[1]) - (a[1] - p[1]) * (b[0] - a[0])) / d
        u = ((a[0] - p[0]) * (q[1] - p[1]) - (a[1] - p[1]) * (q[0] - p[0])) / d
        if 0 <= t <= 1 and 0 <= u <= 1 and (best is None or t < best):
            best = t
    return .5 if best is None else best


def clip_to(pts, ring):
    """Pieces of a polyline inside the ring (cut where it leaves)."""
    out, cur, ins = [], [], [inside(p, ring) for p in pts]
    for i, p in enumerate(pts):
        if ins[i]:
            if not cur and i:
                t = seg_cross(pts[i - 1], p, ring)
                cur.append((pts[i - 1][0] + (p[0] - pts[i - 1][0]) * t, pts[i - 1][1] + (p[1] - pts[i - 1][1]) * t))
            cur.append(p)
        elif cur:
            t = seg_cross(cur[-1], p, ring)
            cur.append((cur[-1][0] + (p[0] - cur[-1][0]) * t, cur[-1][1] + (p[1] - cur[-1][1]) * t))
            out.append(cur)
            cur = []
    if len(cur) > 1:
        out.append(cur)
    return [c for c in out if len(c) > 1]


def rect_frame(c, hx, hz):
    """Corners of a rectangle centred at c, hx along cross-town, hz along the avenues."""
    return [(c[0] + sx * hx * XT[0] + sz * hz * AVE[0], c[1] + sx * hx * XT[1] + sz * hz * AVE[1])
            for sx, sz in ((-1, -1), (1, -1), (1, 1), (-1, 1))]


def rect_cut(pts, c, hx, hz):
    """Pieces of a polyline outside the rectangle (Liang-Barsky in its frame), and whether it was cut."""
    to = lambda p: ((p[0] - c[0]) * XT[0] + (p[1] - c[1]) * XT[1], (p[0] - c[0]) * AVE[0] + (p[1] - c[1]) * AVE[1])
    out, cur, hit = [], [pts[0]], False
    for p, q in zip(pts, pts[1:]):
        a, b = to(p), to(q)
        t0, t1, d = 0.0, 1.0, (b[0] - a[0], b[1] - a[1])
        ok = True
        for pp, qq in ((-d[0], a[0] + hx), (d[0], hx - a[0]), (-d[1], a[1] + hz), (d[1], hz - a[1])):
            if pp == 0:
                ok = ok and qq >= 0
            elif pp < 0:
                t0 = max(t0, qq / pp)
            else:
                t1 = min(t1, qq / pp)
        if ok and t0 < t1:
            hit = True
            at = lambda t: (p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)
            if t0 > 0:
                cur.append(at(t0))
            if len(cur) > 1:
                out.append(cur)
            cur = [at(t1)] if t1 < 1 else []
            if t1 < 1:
                cur.append(q)
        else:
            if not cur:
                cur = [p]
            cur.append(q)
    if len(cur) > 1:
        out.append(cur)
    return out, hit


def main():
    # ---- the green area: Manhattan Island south of the cut line
    isl = [r for e in fetch("island") for r in polygons(e)]
    if not isl:
        raise SystemExit("no Manhattan island relation in the snapshot")
    ring = max(isl, key=area)
    a, b = loc(*CUT[0]), loc(*CUT[1])
    keep = 1 if ((b[0] - a[0]) * (0 - a[1]) - (b[1] - a[1]) * (0 - a[0])) >= 0 else -1  # the side of the origin
    ring = half_plane_clip(ring, a, b, keep)
    ring = simplify_ring(ring, 6.0)
    feats = [dict(type="Feature", id="boundary", properties=dict(kind="boundary", name="Manhattan (the Battery to 120th St)"),
                  geometry=dict(type="Polygon", coordinates=[[rnd(p) for p in ring + ring[:1]]]))]

    # ---- roads, cut to the boundary
    roads = []
    for e in fetch("roads"):
        t = e.get("tags", {})
        layer = int(float(t.get("layer", 0) or 0)) if str(t.get("layer", "0")).lstrip("-").replace(".", "").isdigit() else 0
        if t.get("tunnel") not in (None, "no") or layer < 0 or t.get("area") == "yes" or t.get("covered") == "yes":
            continue
        pts = [loc(p["lon"], p["lat"]) for p in e.get("geometry", ())]
        props = {k: t[k] for k in ("highway", "name", "lanes", "oneway", "bridge", "layer") if k in t}
        try:
            props["width"] = float(str(t.get("width", "")).replace("m", "").strip())
        except ValueError:
            pass
        if t.get("bridge") not in (None, "no") and layer > 1:
            props["level"] = layer - 1  # as tools/osm_to_geojson.py: OSM layer orders, it is not a height
        for k, part in enumerate(clip_to(pts, ring)):
            roads.append(["way%d_%d" % (e["id"], k), props, part])

    # ---- landmarks: free their site (the cross street under the Empire State Building goes, avenues never do)
    with open(os.path.join(KIT, "Building_Index.csv"), encoding="utf-8", newline="") as fh:
        dims = {r["asset"]: r for r in csv.DictReader(fh) if r["kit"] == "Manhattan"}
    landmarks, nobuild = [], []
    for name, asset, lon, lat, sc, may_cut, *turn in LANDMARKS:
        d = dims[asset]
        turn = turn[0] if turn else 0
        hx, hz = float(d["width_m"]) * sc[0] / 2 + 3, float(d["depth_m"]) * sc[2] / 2 + 3
        if turn:
            hx, hz = hz, hx
        c0 = loc(lon, lat)
        near = [r for r in roads if any(math.hypot(p[0] - c0[0], p[1] - c0[1]) < 400 for p in r[2])]
        best = None
        for du in range(-60, 61, 5):  # along the avenues
            for dv in range(-60, 61, 5):  # cross-town
                c = (c0[0] + du * AVE[0] + dv * XT[0], c0[1] + du * AVE[1] + dv * XT[1])
                names = {r[1].get("name", r[0]) for r in near if rect_cut(r[2], c, hx, hz)[1]}
                bad = any(not str(n).endswith("Street") for n in names) or (names and not may_cut) or len(names) > 1
                if not bad:
                    score = (len(names), math.hypot(du, dv))
                    if best is None or score < best[0]:
                        best = (score, c, names)
        if best is None:
            print("landmark %s skipped: no site without an avenue within 60 m" % name)
            continue
        c, names = best[1], best[2]
        for r in list(roads):
            if r[1].get("name", r[0]) in names:
                pieces, hit = rect_cut(r[2], c, hx, hz)
                if hit:
                    roads.remove(r)
                    roads += [[r[0] + "_lm%d" % k, r[1], p] for k, p in enumerate(pieces)]
        nobuild.append(dict(type="Feature", id="nobuild_" + name, properties=dict(kind="nobuild", name=name),
                            geometry=dict(type="Polygon", coordinates=[[rnd(p) for p in rect_frame(c, hx, hz) + rect_frame(c, hx, hz)[:1]]])))
        landmarks.append(dict(type="Feature", id="landmark_" + name, properties=dict(
            kind="landmark", name=name, model="%s/Manhattan/%s.usdc" % (KIT, asset), yaw=round(turn - math.degrees(GRID), 3),
            scale=list(sc), height=round(float(d["height_m"]) * sc[1], 1), removed=sorted(names)),
            geometry=dict(type="Point", coordinates=rnd(c))))
        print("landmark %s at %s m from its address, removes %s" % (name, round(math.hypot(c[0] - c0[0], c[1] - c0[1])), sorted(names) or "nothing"))

    # ---- parks, water
    parks, water = [], []
    for e in fetch("green"):
        t = e.get("tags", {})
        for k, r in enumerate(polygons(e)):
            if len(r) < 3 or not inside(centroid(r), ring):
                continue
            r = simplify_ring(r, 2.0)
            if t.get("leisure") == "park" and area(r) > 5000:
                parks.append(dict(type="Feature", id="park_%s%d_%d" % (e["type"][0], e["id"], k),
                                  properties=dict(kind="zone", zone="park", name=t.get("name", "")),
                                  geometry=dict(type="Polygon", coordinates=[[rnd(p) for p in r + r[:1]]])))
            elif t.get("natural") == "water" and area(r) > 2000:
                water.append(dict(type="Feature", id="water_%s%d_%d" % (e["type"][0], e["id"], k),
                                  properties=dict(kind="water", name=t.get("name", "")),
                                  geometry=dict(type="Polygon", coordinates=[[rnd(p) for p in r + r[:1]]])))

    # ---- districts and skyline from the tall buildings, per 240 m cell along the street grid
    cells = {}
    for e in fetch("tall"):
        t, c = e.get("tags", {}), e.get("center")
        if not c:
            continue
        try:
            h = float(str(t.get("height", "")).replace("m", "").strip())
        except ValueError:
            h = float(t.get("building:levels", 0) or 0) * 3.5
        p = loc(c["lon"], c["lat"])
        if h < 40 or not inside(p, ring):
            continue
        key = (math.floor((p[0] * AVE[0] + p[1] * AVE[1]) / CELL), math.floor((p[0] * XT[0] + p[1] * XT[1]) / CELL))
        cells.setdefault(key, []).append(min(h, 320.0))
    us = [p[0] * AVE[0] + p[1] * AVE[1] for p in ring]
    vs = [p[0] * XT[0] + p[1] * XT[1] for p in ring]
    zones, anchors, counts = [], [], {}
    for i in range(math.floor(min(us) / CELL), math.floor(max(us) / CELL) + 1):
        for j in range(math.floor(min(vs) / CELL), math.floor(max(vs) / CELL) + 1):
            u, v = (i + .5) * CELL, (j + .5) * CELL
            ctr = (u * AVE[0] + v * XT[0], u * AVE[1] + v * XT[1])
            corners = rect_frame(ctr, CELL / 2, CELL / 2)
            if not any(inside(q, ring) for q in corners + [ctr]):
                continue
            hs = sorted(cells.get((i, j), ()))
            z = ("skyscraper" if sum(h >= 150 for h in hs) >= 2 or any(h >= 200 for h in hs) else
                 "commercial" if any(h >= 100 for h in hs) or sum(h >= 60 for h in hs) >= 4 else "residential")
            counts[z] = counts.get(z, 0) + 1
            if z != "residential":
                zones.append(dict(type="Feature", id="zone_%d_%d" % (i, j), properties=dict(kind="zone", zone=z),
                                  geometry=dict(type="Polygon", coordinates=[[rnd(p) for p in corners + corners[:1]]])))
            peak = hs[min(len(hs) - 1, int(len(hs) * .8))] if hs else 35.0
            anchors.append(dict(type="Feature", id="anchor_%d_%d" % (i, j), properties=dict(kind="anchor", height=round(peak, 1), radius=200),
                                geometry=dict(type="Point", coordinates=rnd(ctr))))
    feats += parks + zones + water + nobuild + landmarks + anchors  # parks first: the first painted area that holds a cell wins
    feats += [dict(type="Feature", id=rid, properties=props, geometry=dict(type="LineString", coordinates=[rnd(p) for p in pts]))
              for rid, props, pts in roads]
    fc = dict(type="FeatureCollection", metropolaris=dict(
        crs="local_m", dataset="OpenStreetMap via the Overpass API", attribution="(c) OpenStreetMap contributors",
        license="ODbL 1.0", origin_lonlat=list(ORIGIN), note="metres east/north of the Empire State Building",
        landmarks=[dict(name=f["properties"]["name"], asset=os.path.splitext(os.path.basename(f["properties"]["model"]))[0],
                        usd=f["properties"]["model"], t=[f["geometry"]["coordinates"][0], 0.0, -f["geometry"]["coordinates"][1]],
                        ry=f["properties"]["yaw"], s=f["properties"]["scale"], height=f["properties"]["height"])
                   for f in landmarks]),  # read by the Python LOP of the v004-v007 scenes; 1.10 reads the features
        features=feats)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(fc, fh, ensure_ascii=False, separators=(",", ":"))
    print("wrote %s: %d roads, %d parks, %d water, %d anchors, cells %s, boundary %d points, %.1f km2"
          % (OUT, len(roads), len(parks), len(water), len(anchors), counts, len(ring), area(ring) / 1e6))


if __name__ == "__main__":
    main()
