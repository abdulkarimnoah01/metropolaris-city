"""Map import (1.31): an OpenStreetMap area -> the Metropolaris GeoJSON, for the Map window (src/map_panel.py) and
tools/osm_to_geojson.py. Pure python 3 (urllib, json, math), no hou. Network only in fetch_overpass / geocode, and both
take an `opener(url, data) -> bytes` so tests run offline.

Data (c) OpenStreetMap contributors, ODbL 1.0. Public servers: keep areas small and do not loop requests."""
import json
import math
import os
import re
import time
import urllib.parse
import urllib.request

USER_AGENT = "Metropolaris-MapImport/1.31"
OVERPASS = ("https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter",
            "https://maps.mail.ru/osm/tools/overpass/api/interpreter", "https://overpass.kumi.systems/api/interpreter")
NOMINATIM = "https://nominatim.openstreetmap.org/search"
TILE_URL = "https://tile.openstreetmap.org/%d/%d/%d.png"
MAX_SIDE_M = 3000.0  # the Map window warns above this: bigger areas are slow to download and to cook
RAIL = ("rail", "light_rail", "tram", "monorail")


def bbox_size_m(s, w, n, e):
    """(width, height) in metres of a south / west / north / east box."""
    lat = math.radians((s + n) / 2)
    return abs(e - w) * 111320.0 * math.cos(lat), abs(n - s) * 110574.0


def overpass_query(s, w, n, e):
    """Streets, rails, buildings, parks and water of the box, with their geometry."""
    b = "(%s,%s,%s,%s)" % (s, w, n, e)
    return ('[out:json][timeout:180];(way["highway"]%s;way["railway"~"^(rail|light_rail|tram|monorail)$"]%s;way["building"]%s;'
            'way["leisure"="park"]%s;way["natural"~"^(water|coastline)$"]%s;way["waterway"~"^(river|canal|stream|riverbank)$"]%s;'
            'relation["natural"="water"]%s;relation["waterway"="riverbank"]%s;);out body geom;' % ((b,) * 8))


def _open(url, data=None, timeout=200):
    req = urllib.request.Request(url, data, {"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def fetch_overpass(box, opener=None, servers=OVERPASS, tries=4, wait=3.0, query=None):
    """The Overpass answer (a dict) for box = (s, w, n, e) (1.37: or for `query`, any Overpass QL). Tries the servers in turn;
    SystemExit-free: raises RuntimeError with the last error when all fail."""
    opener = opener or _open
    body = urllib.parse.urlencode({"data": query or overpass_query(*box)}).encode()
    err = None
    for attempt in range(tries):
        try:
            osm = json.loads(opener(servers[attempt % len(servers)], body))
            if "elements" in osm:
                return osm
            err = "no elements in the answer"
        except Exception as e:  # a busy server: try the next one
            err = e
        time.sleep(wait if opener is _open else 0)
    raise RuntimeError("The map servers did not answer (%s). Wait a minute and try again." % err)


def geocode(text, opener=None, limit=5):
    """Place search (Nominatim): [(name, (s, w, n, e))] for a city or address."""
    opener = opener or _open
    url = NOMINATIM + "?" + urllib.parse.urlencode({"q": text, "format": "json", "limit": limit})
    out = []
    for r in json.loads(opener(url, None, 30) if opener is _open else opener(url, None)):
        s, n, w, e = (float(v) for v in r["boundingbox"])  # Nominatim order: south, north, west, east
        out.append((r.get("display_name", text), (s, w, n, e)))
    return out


def tile_xy(lat, lon, z):
    """Fractional OSM tile coordinates of a point at zoom z."""
    n = 2.0 ** z
    return ((lon + 180.0) / 360.0 * n,
            (1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n)


def lonlat_of(x, y, z):
    """(lon, lat) of fractional tile coordinates."""
    n = 2.0 ** z
    return x / n * 360.0 - 180.0, math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))


def clip_seg(a, b, box):
    """Liang-Barsky. box = (w, s, e, n); points are (lon, lat)."""
    t0, t1 = 0.0, 1.0
    d = (b[0] - a[0], b[1] - a[1])
    for p, q in ((-d[0], a[0] - box[0]), (d[0], box[2] - a[0]), (-d[1], a[1] - box[1]), (d[1], box[3] - a[1])):
        if p == 0:
            if q < 0:
                return None
        elif p < 0:
            t0 = max(t0, q / p)
        else:
            t1 = min(t1, q / p)
    if t0 > t1:
        return None
    at = lambda t: a if t == 0 else b if t == 1 else (a[0] + d[0] * t, a[1] + d[1] * t)
    return at(t0), at(t1)


def clip_line(pts, box):
    out, cur = [], []
    for a, b in zip(pts, pts[1:]):
        seg = clip_seg(a, b, box)
        if seg and cur and cur[-1] == seg[0]:
            cur.append(seg[1])
            continue
        if len(cur) > 1:
            out.append(cur)
        cur = list(seg) if seg else []
    if len(cur) > 1:
        out.append(cur)
    return out


def clip_poly(ring, box):
    """Sutherland-Hodgman against the bbox. ring is open (no repeated last point)."""
    for axis, lim, keep in ((0, box[0], 1), (0, box[2], -1), (1, box[1], 1), (1, box[3], -1)):
        inside = lambda p: (p[axis] - lim) * keep >= 0
        out = []
        for i, b in enumerate(ring):
            a = ring[i - 1]
            if inside(a) != inside(b):
                t = (lim - a[axis]) / (b[axis] - a[axis])
                out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            if inside(b):
                out.append(b)
        ring = out
        if len(ring) < 3:
            return []
    return ring


WATERWAYS = ("river", "canal", "stream")  # centre lines: the build buffers them into water (a width tag or a class default)


def stitch(pieces, directed=False):
    """(closed rings, open chains) from ways that share end points. A ring repeats its first point at the end.
    `directed`: only end-to-start joins (coastlines have the water on their right)."""
    chains, rings, rest = [list(p) for p in pieces if len(p) > 1], [], []
    while chains:
        cur = chains.pop()
        while cur[0] != cur[-1]:
            for k, c in enumerate(chains):
                if c[0] == cur[-1]:
                    cur = cur + c[1:]
                elif c[-1] == cur[0]:
                    cur = c + cur[1:]
                elif not directed and c[-1] == cur[-1]:
                    cur = cur + c[-2::-1]
                elif not directed and c[0] == cur[0]:
                    cur = c[:0:-1] + cur
                else:
                    continue
                chains.pop(k)
                break
            else:
                break
        (rings if len(cur) > 3 and cur[0] == cur[-1] else rest).append(cur)
    return rings, rest


def _ring_area(ring):
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1])) / 2


def coast_water(chains, box):
    """Sea polygons (open rings of (lon, lat)) inside box = (w, s, e, n) from coastline chains. OSM keeps the land on the
    left of a coastline, so the water is on its right: from where a chain leaves the box, walk the box edge clockwise to the
    next chain that enters it. A closed clockwise coastline is a water body of its own; a counter-clockwise one is an island."""
    w, s, e, n = box
    W, H = e - w, n - s
    per, tol = 2 * (W + H), 1e-7 * (W + H)

    def at(p):  # the walk position of a point on the box edge (clockwise from the south-west corner), None inside
        d = (abs(p[0] - w), abs(p[1] - n), abs(p[0] - e), abs(p[1] - s))
        k = d.index(min(d))
        if d[k] > tol:
            return None
        return (p[1] - s, H + p[0] - w, H + W + n - p[1], 2 * H + W + e - p[0])[k]

    corners = [(0.0, (w, s)), (H, (w, n)), (H + W, (e, n)), (2 * H + W, (e, s))]
    items, out = [], []
    for c in chains:
        if c[0] == c[-1]:
            if _ring_area(c[:-1]) < 0:  # clockwise (lon east, lat north): enclosed water
                out.append(clip_poly(c[:-1], box))
            continue
        for part in clip_line(c, box):
            a, b = at(part[0]), at(part[-1])
            if a is not None and b is not None:
                items.append((a, b, part))
    used = set()
    for i0 in range(len(items)):
        if i0 in used:
            continue
        ring, i = [], i0
        while True:
            used.add(i)
            ring += items[i][2]
            cur = items[i][1]
            j = min(range(len(items)), key=lambda k: (items[k][0] - cur) % per)
            gap = (items[j][0] - cur) % per
            ring += [pt for cs, pt in sorted(corners, key=lambda c_: (c_[0] - cur) % per) if 0 < (cs - cur) % per < gap]
            if j == i0 or j in used:
                break
            i = j
        if len(ring) >= 3:
            out.append(ring)
    return [r for r in out if len(r) >= 3]


def convert(osm, box):
    """Overpass `out body geom` dict -> (GeoJSON features, dropped counts). box = (w, s, e, n)."""
    feats, dropped = [], {"underground": 0, "outside": 0, "unsupported": 0}
    coast = []
    for e in osm["elements"]:
        t = dict(e.get("tags", {}))
        if e["type"] == "relation" and (t.get("natural") == "water" or t.get("waterway") == "riverbank"):
            # a river, lake or bay mapped as a multipolygon: the outer ways stitched into rings (inner ways = islands: ignored)
            outer = [[(g["lon"], g["lat"]) for g in m["geometry"]] for m in e.get("members", ())
                     if m.get("type") == "way" and m.get("role", "outer") in ("outer", "") and m.get("geometry")]
            rings = stitch(outer)[0]
            if not rings:
                dropped["unsupported"] += 1
                continue
            t["natural"] = "water"
            hit = False
            for k, ring in enumerate(rings):
                ring = clip_poly(ring[:-1], box)
                if ring:
                    hit = True
                    feats.append({"type": "Feature", "id": "relation/%d" % e["id"] + ("_%d" % k if len(rings) > 1 else ""), "properties": t,
                                  "geometry": {"type": "Polygon", "coordinates": [[list(p) for p in ring + ring[:1]]]}})
            if not hit:
                dropped["outside"] += 1
            continue
        if e["type"] != "way" or "geometry" not in e:
            dropped["unsupported"] += 1  # shortcut: other relations skipped; stitch members when one matters
            continue
        pts = [(g["lon"], g["lat"]) for g in e["geometry"]]
        if t.get("natural") == "coastline":
            coast.append(pts)
            continue
        layer = int(float(t.get("layer", 0) or 0))
        if t.get("tunnel") or layer < 0 or t.get("railway") == "subway":
            dropped["underground"] += 1
            continue
        closed = len(pts) > 3 and pts[0] == pts[-1]
        if closed and (t.get("building") or t.get("natural") == "water" or t.get("waterway") == "riverbank" or t.get("leisure") == "park"):
            ring = pts[:-1]
            if t.get("building"):  # footprints keep their source outline: whole if the centre is inside
                c = (sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring))
                ring = ring if box[0] <= c[0] <= box[2] and box[1] <= c[1] <= box[3] else []
            else:
                ring = clip_poly(ring, box)
                if t.get("leisure") == "park":
                    t.update(kind="zone", zone="park")  # without a kind a polygon would become a building footprint
            geom = {"type": "Polygon", "coordinates": [[list(p) for p in ring + ring[:1]]]} if ring else None
        elif t.get("highway") or t.get("railway") in RAIL or t.get("waterway") in WATERWAYS:
            if t.get("bridge") and layer > 1:
                # OSM layer is an ordering, not a height. Layer 1 bridges here sit at street grade over the
                # canal; higher layers are viaducts. Elevation = level x Level Height, an inferred value.
                t["level"] = layer - 1
            parts = clip_line(pts, box)
            geom = None if not parts else (
                {"type": "LineString", "coordinates": [list(p) for p in parts[0]]} if len(parts) == 1 else
                {"type": "MultiLineString", "coordinates": [[list(p) for p in part] for part in parts]})
        else:
            dropped["unsupported"] += 1
            continue
        if geom:
            feats.append({"type": "Feature", "id": "way/%d" % e["id"], "properties": t, "geometry": geom})
        else:
            dropped["outside"] += 1
    areas = {f["properties"].get("name") for f in feats if f["geometry"]["type"] == "Polygon"
             and (f["properties"].get("natural") == "water" or f["properties"].get("waterway") == "riverbank")}
    feats = [f for f in feats if not (f["properties"].get("waterway") in WATERWAYS and f["properties"].get("name") in areas - {None})]
    # a river mapped as an area and as a line (the usual) is the area: its centre line would paint a second strip over it
    if coast:  # the sea: the part of the box on the water side of the coastline
        rings, rest = stitch(coast, directed=True)
        for k, ring in enumerate(coast_water(rings + rest, box)):
            feats.append({"type": "Feature", "id": "coast/%d" % k, "properties": {"natural": "water", "water": "sea"},
                          "geometry": {"type": "Polygon", "coordinates": [[list(p) for p in ring + ring[:1]]]}})
    return feats, dropped


def geojson_doc(osm, box, source="OpenStreetMap", origin=None):
    """The Metropolaris GeoJSON (docs/SCHEMA.md) for an Overpass answer and box = (s, w, n, e). `origin` [lon, lat] defaults to
    the box's south-west corner; the tiles of a big map all take the whole map's."""
    s, w, n, e = box
    feats, dropped = convert(osm, (w, s, e, n))
    return {"type": "FeatureCollection",
            "metropolaris": {
                "crs": "EPSG:4326", "origin": list(origin or (w, s)), "vertical_datum": "none (2D source)",
                "dataset": "OpenStreetMap via " + osm.get("generator", "Overpass API"),
                "date": osm.get("osm3s", {}).get("timestamp_osm_base", "unknown"),
                "attribution": "(c) OpenStreetMap contributors", "license": "ODbL 1.0",
                "coverage": {"south": s, "west": w, "north": n, "east": e},
                "import": {"source_file": source, "clip": "bbox",
                           "bridge_level": "layer - 1 for bridges above layer 1", "dropped": dropped}},
            "features": feats}


def safe_name(text):
    """A file name from a place name: letters (any script), digits and underscores, at most 40 characters."""
    return (re.sub(r"[\W_]+", "_", text).strip("_")[:40]) or "map"


# ---------------------------------------------------------------- 1.35 big maps: a folder of tiles
MAX_MAP_M = 25000.0  # the Map window's limit on a side (1.35; MAX_SIDE_M is the old single-download warning)
TILE_M = 2000.0
WGS84_A, WGS84_E2 = 6378137.0, 0.00669437999014  # as src/metropolaris.py's projection, to give each tile's extent in metres


def check_box(box):
    """Raise ValueError when box = (s, w, n, e) is more than MAX_MAP_M on a side."""
    wm, hm = bbox_size_m(*box)
    if max(wm, hm) > MAX_MAP_M + 1:
        raise ValueError("That area is %.0f km by %.0f km. The Map window takes at most %.0f km on a side." % (wm / 1000, hm / 1000, MAX_MAP_M / 1000))


def split_box(box, tile_m=TILE_M):
    """box = (s, w, n, e) -> [{"i", "j", "box"}]: a grid of tiles no more than tile_m on a side (equal in degrees, west to east
    i, south to north j). Neighbours share their edges exactly."""
    s, w, n, e = box
    wm, hm = bbox_size_m(s, w, n, e)
    nx, ny = max(1, math.ceil(wm / tile_m - 1e-3)), max(1, math.ceil(hm / tile_m - 1e-3))
    xs = [w + (e - w) * k / nx for k in range(nx)] + [e]
    ys = [s + (n - s) * k / ny for k in range(ny)] + [n]
    return [{"i": i, "j": j, "box": (ys[j], xs[i], ys[j + 1], xs[i + 1])} for j in range(ny) for i in range(nx)]


def tile_file(tile):
    return "t_%d_%d.geojson" % (tile["i"], tile["j"])


def tiled_index(folder):
    """The index.json of a tiled map folder (a dict), or None when there is none."""
    path = os.path.join(folder, "index.json")
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _write_json(path, doc):
    tmp = path + ".part"  # written whole or not at all: a cancelled download never leaves half a tile
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def local_m(origin, lon, lat):
    """(x east, z = -north) in the generator's metres of a point, about origin [lon, lat] (src/metropolaris.py project)."""
    k = 1 - WGS84_E2 * math.sin(math.radians(origin[1])) ** 2
    ke = math.pi / 180 * WGS84_A / math.sqrt(k) * math.cos(math.radians(origin[1]))
    kn = math.pi / 180 * WGS84_A * (1 - WGS84_E2) / k ** 1.5
    return (lon - origin[0]) * ke, -(lat - origin[1]) * kn


def _bounds_m(box, origin):
    """(xmin, zmin, xmax, zmax) in the generator's metres (x east, z = -north) of box = (s, w, n, e) about origin [lon, lat]."""
    s, w, n, e = box
    (x0, z1), (x1, z0) = local_m(origin, w, s), local_m(origin, e, n)
    return [x0, z0, x1, z1]


def import_tiled(box, folder, opener=None, progress=None, cancel=None, tile_m=TILE_M, wait=1.0, sel=None, layers=None, clean=False, feather=0.0):
    """Download box = (s, w, n, e) in tiles into `folder`: one GeoJSON per tile (all with the whole map's origin, so they line up)
    and index.json (origin, tiles with their box, extent in metres, feature and building counts, done). Finished tiles are kept: a
    second call fetches only the missing ones. progress(done, total, tile file) after each tile; cancel() -> True stops after the
    current one (the index says "partial"). A building belongs to the tile that holds its centre; roads and areas are cut at the
    tile edges. 1.37: with a selection `sel` (see sel_inside) the features are masked to it and a tile outside it is not fetched;
    `layers` and `clean` as mask_doc. Returns the index."""
    check_box(box)
    s, w, n, e = box
    os.makedirs(folder, exist_ok=True)
    old = tiled_index(folder) or {}
    done = {t["file"]: t for t in old.get("tiles", ()) if t.get("done") and old.get("origin") == [w, s] and old.get("tile_m") == tile_m}
    # the same map at the same tile size: its finished tiles stand (a tile whose box differs is fetched again below)
    index = {"metropolaris_tiled": 1, "status": "partial", "origin": [w, s], "tile_m": tile_m,
             "coverage": {"south": s, "west": w, "north": n, "east": e}, "attribution": "(c) OpenStreetMap contributors",
             "license": "ODbL 1.0", "tiles": []}
    tiles = split_box(box, tile_m)
    for t in tiles:
        f = tile_file(t)
        prev = done.get(f)
        if prev is not None and os.path.isfile(os.path.join(folder, f)) and list(prev["box"]) == list(t["box"]):
            index["tiles"].append(prev)
        else:
            index["tiles"].append({"i": t["i"], "j": t["j"], "file": f, "box": list(t["box"]), "bounds_m": _bounds_m(t["box"], [w, s]),
                                   "done": False, "features": 0, "buildings": 0})
    _write_json(os.path.join(folder, "index.json"), index)
    opener = opener or _open
    for k, entry in enumerate(index["tiles"]):
        if not entry["done"]:
            if cancel is not None and cancel():
                break
            if sel and not sel_touches(sel, entry["box"]):  # 1.37: outside the selection: an empty tile, nothing asked for
                doc = geojson_doc({"elements": []}, tuple(entry["box"]), "Map window", origin=[w, s])
            else:
                doc = geojson_doc(fetch_overpass(tuple(entry["box"]), opener, wait=wait), tuple(entry["box"]), "Map window", origin=[w, s])
            if sel or layers is not None or clean:
                doc = mask_doc(doc, sel, layers, clean, feather)
            for feat in doc["features"]:  # a street or park cut at the tile edges is one piece per tile: each piece its own id
                if not feat["properties"].get("building"):
                    feat["id"] = "%s@%d_%d" % (feat["id"], entry["i"], entry["j"])
            _write_json(os.path.join(folder, entry["file"]), doc)
            entry.update(done=True, features=len(doc["features"]),
                         buildings=sum(1 for f in doc["features"] if f["properties"].get("building")))
            _write_json(os.path.join(folder, "index.json"), index)
            if opener is _open and k + 1 < len(index["tiles"]):
                time.sleep(wait)  # public servers: one request at a time, a pause between them
        if progress is not None:
            progress(sum(1 for t in index["tiles"] if t["done"]), len(index["tiles"]), entry["file"])
    index["status"] = "complete" if all(t["done"] for t in index["tiles"]) else "partial"
    _write_json(os.path.join(folder, "index.json"), index)
    return index


def merge_tiled(folder):
    """One GeoJSON document of all the finished tiles of a tiled map folder (the features of every tile, one origin)."""
    index = tiled_index(folder)
    if index is None:
        raise FileNotFoundError("%s is not a tiled map folder (no index.json)" % folder)
    feats, meta = [], None
    for t in index["tiles"]:
        if t["done"]:
            with open(os.path.join(folder, t["file"]), encoding="utf-8") as fh:
                doc = json.load(fh)
            meta = meta or doc["metropolaris"]
            feats += doc["features"]
    meta = dict(meta or {}, coverage=index["coverage"], origin=index["origin"])
    return {"type": "FeatureCollection", "metropolaris": meta, "features": feats}


DETAIL_LIMIT = 20000  # the default Detail Limit: buildings the generator builds in full (the rest of a big map is boxes)


def tile_grid(index):
    """{(i, j): tile entry} of the finished tiles of a tiled map index."""
    return {(t["i"], t["j"]): t for t in index["tiles"] if t["done"]}


def rect_buildings(index, rect):
    """Buildings in the tiles of rect = (i0, j0, i1, j1), inclusive tile numbers."""
    grid = tile_grid(index)
    return sum(grid[(i, j)]["buildings"] for i in range(rect[0], rect[2] + 1) for j in range(rect[1], rect[3] + 1) if (i, j) in grid)


def rect_m(index, rect):
    """[xmin, zmin, xmax, zmax] in the generator's metres of the tiles of rect = (i0, j0, i1, j1)."""
    grid = tile_grid(index)
    tiles = [grid[(i, j)] for i in range(rect[0], rect[2] + 1) for j in range(rect[1], rect[3] + 1) if (i, j) in grid]
    if not tiles:
        raise ValueError("No finished tile in that area.")
    return [min(t["bounds_m"][0] for t in tiles), min(t["bounds_m"][1] for t in tiles),
            max(t["bounds_m"][2] for t in tiles), max(t["bounds_m"][3] for t in tiles)]


def rect_of_m(index, box_m):
    """The (i0, j0, i1, j1) tile rectangle whose tiles' centres lie in box_m = [xmin, zmin, xmax, zmax] metres, or None."""
    hit = [k for k, t in tile_grid(index).items()
           if box_m[0] <= (t["bounds_m"][0] + t["bounds_m"][2]) / 2 <= box_m[2] and box_m[1] <= (t["bounds_m"][1] + t["bounds_m"][3]) / 2 <= box_m[3]]
    if not hit:
        return None
    return (min(i for i, _ in hit), min(j for _, j in hit), max(i for i, _ in hit), max(j for _, j in hit))


def detail_default(index, limit=DETAIL_LIMIT):
    """The tile rectangle (i0, j0, i1, j1) the generator builds in full: grown from the tile at the middle of the map, one row or
    column at a time (the side that keeps it most square first, then the cheaper one), while it holds at most `limit` buildings.
    Never empty: the middle tile alone may be above the limit (a city centre), it is then the whole area."""
    grid = tile_grid(index)
    if not grid:
        raise ValueError("The map has no finished tile.")
    ni, nj = max(i for i, _ in grid) + 1, max(j for _, j in grid) + 1
    rect = [ni // 2, nj // 2, ni // 2, nj // 2]
    while True:
        best = None
        for side in range(4):
            cand = list(rect)
            cand[side] += -1 if side < 2 else 1
            if cand[0] < 0 or cand[1] < 0 or cand[2] >= ni or cand[3] >= nj:
                continue
            n = rect_buildings(index, cand)
            skew = abs((cand[2] - cand[0]) - (cand[3] - cand[1]))
            if n <= limit and (best is None or (skew, n) < best[0]):
                best = ((skew, n), cand)
        if best is None:
            return tuple(rect)
        rect = best[1]


def snap_rect(index, a, b):
    """The (i0, j0, i1, j1) tile rectangle between the tiles that hold the points a and b (x east, z = -north, metres), or None."""
    def tile_at(p):
        for k, t in tile_grid(index).items():
            if t["bounds_m"][0] <= p[0] <= t["bounds_m"][2] and t["bounds_m"][1] <= p[1] <= t["bounds_m"][3]:
                return k
        return None
    ta, tb = tile_at(a), tile_at(b)
    if ta is None or tb is None:
        return None
    return (min(ta[0], tb[0]), min(ta[1], tb[1]), max(ta[0], tb[0]), max(ta[1], tb[1]))


def import_area(box, dst, opener=None, sel=None, layers=None, clean=False, feather=0.0):
    """Download box = (s, w, n, e), convert and write the GeoJSON to dst. Returns (feature count, dropped). 1.37: masked to the
    selection `sel`, the `layers` kept and `clean` as mask_doc."""
    doc = geojson_doc(fetch_overpass(box, opener), box, "Map window")
    if sel or layers is not None or clean:
        doc = mask_doc(doc, sel, layers, clean, feather)
    if not doc["features"]:
        raise RuntimeError("OpenStreetMap has no streets or buildings in that area. Pick another place.")
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    with open(dst, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, separators=(",", ":"))
    return len(doc["features"]), doc["metropolaris"]["import"]["dropped"]


# ---------------------------------------------------------------- 1.37 OSM Terminal: free selections, layers, admin areas
MAP_LAYERS = ("roads", "buildings", "landuse", "water")
CLEAN_MIN_M2, CLEAN_MIN_M = 12.0, 5.0  # Process Clean: drops buildings smaller and street pieces shorter than this


def _pip(p, ring):
    """Even-odd: is p (lon, lat) inside the ring [(lon, lat)]?"""
    inside, x, y = False, p[0], p[1]
    for i in range(len(ring)):
        (x1, y1), (x2, y2) = ring[i - 1], ring[i]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def sel_inside(sel, lon, lat):
    """The selection is a list of shapes [(op, ring[, tag])], op "+" adds, "-" erases, in order (a later shape wins where they
    overlap); rings are [(lon, lat)]. True when the point is selected."""
    v = False
    for sh in sel:
        if _pip((lon, lat), sh[1]):
            v = sh[0] == "+"
    return v


def sel_box(sel):
    """(s, w, n, e) around the added shapes, or None."""
    pts = [p for sh in sel if sh[0] == "+" for p in sh[1]]
    if not pts:
        return None
    return min(p[1] for p in pts), min(p[0] for p in pts), max(p[1] for p in pts), max(p[0] for p in pts)


def sel_touches(sel, box):
    """Does an added shape reach into box = (s, w, n, e)? (box tests: a cheap filter, never a false no)"""
    s, w, n, e = box
    for sh in sel:
        if sh[0] == "+":
            xs, ys = [p[0] for p in sh[1]], [p[1] for p in sh[1]]
            if min(xs) <= e and max(xs) >= w and min(ys) <= n and max(ys) >= s:
                return True
    return False


def box_ring(box):
    s, w, n, e = box
    return [(w, s), (e, s), (e, n), (w, n)]


def disc_ring(lon, lat, radius_m, n=20):
    """A brush dab: an n-gon of radius_m metres around (lon, lat)."""
    kx, ky = 111320.0 * math.cos(math.radians(lat)), 110574.0
    return [(lon + radius_m * math.cos(2 * math.pi * k / n) / kx, lat + radius_m * math.sin(2 * math.pi * k / n) / ky) for k in range(n)]


def smooth_ring(ring, passes=2):
    """Chaikin corner cutting (Smooth Boundary)."""
    for _ in range(passes):
        out = []
        for i in range(len(ring)):
            a, b = ring[i], ring[(i + 1) % len(ring)]
            out += [(.75 * a[0] + .25 * b[0], .75 * a[1] + .25 * b[1]), (.25 * a[0] + .75 * b[0], .25 * a[1] + .75 * b[1])]
        ring = out
    return ring


def sel_mask(sel, box, nx, ny):
    """The selection on an nx x ny raster of box = (s, w, n, e) (rows south to north): a numpy bool array."""
    import numpy as np
    s, w, n, e = box
    X, Y = np.meshgrid(w + (e - w) * (np.arange(nx) + .5) / nx, s + (n - s) * (np.arange(ny) + .5) / ny)
    v = np.zeros(X.shape, bool)
    for sh in sel:
        q = np.asarray(sh[1], np.float64)
        hit = np.zeros(X.shape, bool)
        for (x1, y1), (x2, y2) in zip(q, np.roll(q, -1, axis=0)):
            if y1 == y2:
                continue
            m = (y1 > Y) != (y2 > Y)
            hit ^= m & (X < (x2 - x1) * (Y - y1) / (y2 - y1) + x1)
        v = np.where(hit, sh[0] == "+", v)
    return v


def sel_stats(sel, res=200):
    """(area m2, perimeter m) of the selection, counted on a raster of its box, res cells on the long side (Selection Info)."""
    import numpy as np
    box = sel_box(sel)
    if box is None:
        return 0.0, 0.0
    wm, hm = bbox_size_m(*box)
    if wm <= 0 or hm <= 0:
        return 0.0, 0.0
    nx, ny = (res, max(1, int(res * hm / wm))) if wm >= hm else (max(1, int(res * wm / hm)), res)
    g = np.pad(sel_mask(sel, box, nx, ny), 1)
    cw, ch = wm / nx, hm / ny
    per = np.count_nonzero(g[1:-1, 1:] != g[1:-1, :-1]) * ch + np.count_nonzero(g[1:, 1:-1] != g[:-1, 1:-1]) * cw
    return float(g.sum() * cw * ch), float(per)


def feature_layer(props, geom_type):
    """The Layers check box a converted feature belongs to: roads, buildings, landuse or water."""
    if props.get("building"):
        return "buildings"
    if props.get("natural") == "water" or props.get("waterway") or props.get("water"):
        return "water"
    if geom_type in ("LineString", "MultiLineString"):
        return "roads"
    return "landuse"


def _feather_in(sel, lon, lat, feather_m):
    if sel_inside(sel, lon, lat):
        return True
    if feather_m <= 0:
        return False
    return any(sel_inside(sel, x, y) for x, y in disc_ring(lon, lat, feather_m, 8))


def _inside_runs(pts, sel, feather_m=0.0, step_m=15.0):
    """The pieces of a polyline [(lon, lat)] inside the selection: each segment cut into steps of about step_m, runs of selected
    points kept (a street crossing the border ends at the last step inside)."""
    runs, cur = [], []
    for a, b in zip(pts, pts[1:]):
        wm, hm = bbox_size_m(min(a[1], b[1]), min(a[0], b[0]), max(a[1], b[1]), max(a[0], b[0]))
        k = max(1, int(math.hypot(wm, hm) / step_m))
        for q in range(k + (1 if b is pts[-1] else 0)):
            p = (a[0] + (b[0] - a[0]) * q / k, a[1] + (b[1] - a[1]) * q / k)
            if _feather_in(sel, p[0], p[1], feather_m):
                cur.append(p)
            else:
                if len(cur) > 1:
                    runs.append(cur)
                cur = []
    if len(cur) > 1:
        runs.append(cur)
    return [[r[0]] + [p for p, q in zip(r[1:], r) if p != q] for r in runs]


def _ring_m2(ring):
    if len(ring) < 3:
        return 0.0
    lat = sum(p[1] for p in ring) / len(ring)
    kx, ky = 111320.0 * math.cos(math.radians(lat)), 110574.0
    return abs(sum(a[0] * kx * b[1] * ky - b[0] * kx * a[1] * ky for a, b in zip(ring, ring[1:] + ring[:1]))) / 2


def _line_m(pts):
    return sum(math.hypot(*bbox_size_m(min(a[1], b[1]), min(a[0], b[0]), max(a[1], b[1]), max(a[0], b[0]))) for a, b in zip(pts, pts[1:]))


def mask_doc(doc, sel=None, layers=None, clean=False, feather_m=0.0):
    """A Metropolaris GeoJSON doc masked to the selection `sel` (None: all of it): buildings and areas by their centre, streets
    and waterways cut to their pieces inside (feather_m: a margin around the selection); only the features of `layers`
    (MAP_LAYERS; None: all); with `clean`, buildings under CLEAN_MIN_M2 and street pieces under CLEAN_MIN_M dropped. The
    selection is kept in the doc's metropolaris block."""
    keep = set(MAP_LAYERS if layers is None else layers)
    out, cut = [], 0
    for f in doc["features"]:
        g, props = f["geometry"], f["properties"]
        if feature_layer(props, g["type"]) not in keep:
            cut += 1
            continue
        if g["type"] == "Polygon":
            ring = [tuple(p) for p in g["coordinates"][0][:-1]]
            if clean and props.get("building") and _ring_m2(ring) < CLEAN_MIN_M2:
                cut += 1
                continue
            if sel:
                c = (sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring))
                if not _feather_in(sel, c[0], c[1], feather_m):
                    cut += 1
                    continue
            out.append(f)
        elif g["type"] in ("LineString", "MultiLineString"):
            parts = [g["coordinates"]] if g["type"] == "LineString" else g["coordinates"]
            parts = [[tuple(p) for p in part] for part in parts]
            if sel:
                parts = [r for part in parts for r in _inside_runs(part, sel, feather_m)]
            if clean:
                parts = [part for part in parts if _line_m(part) >= CLEAN_MIN_M]
            if not parts:
                cut += 1
                continue
            geom = ({"type": "LineString", "coordinates": [list(p) for p in parts[0]]} if len(parts) == 1 else
                    {"type": "MultiLineString", "coordinates": [[list(p) for p in part] for part in parts]})
            out.append(dict(f, geometry=geom))
        else:
            out.append(f)
    meta = dict(doc.get("metropolaris", {}))
    imp = dict(meta.get("import", {}), clip="selection" if sel else meta.get("import", {}).get("clip", "bbox"),
               layers=sorted(keep), process="clean" if clean else "raw", masked_out=cut)
    meta["import"] = imp
    if sel:
        meta["selection"] = [[sh[0], [list(p) for p in sh[1]]] for sh in sel]
    return dict(doc, metropolaris=meta, features=out)


def geocode_places(text, opener=None, limit=5):
    """1.37 place search with outlines: [{"name", "box" (s, w, n, e), "osm_type", "osm_id", "rings"}]; rings are the outer rings
    [(lon, lat)] of the place's polygon (a city's border), [] for a point."""
    opener = opener or _open
    url = NOMINATIM + "?" + urllib.parse.urlencode({"q": text, "format": "json", "limit": limit, "polygon_geojson": 1,
                                                    "polygon_threshold": 0.0005})
    out = []
    for r in json.loads(opener(url, None, 30) if opener is _open else opener(url, None)):
        s, n, w, e = (float(v) for v in r["boundingbox"])
        g = r.get("geojson") or {}
        polys = [g["coordinates"]] if g.get("type") == "Polygon" else g.get("coordinates", []) if g.get("type") == "MultiPolygon" else []
        rings = [[tuple(p[:2]) for p in poly[0][:-1]] for poly in polys if poly and len(poly[0]) > 3]
        out.append(dict(name=r.get("display_name", text), box=(s, w, n, e), osm_type=r.get("osm_type", ""),
                        osm_id=int(r.get("osm_id", 0) or 0), rings=rings))
    return out


def admin_query(osm_type, osm_id, levels=(7, 8, 9, 10)):
    """Overpass QL: the administrative areas (admin_level in `levels`) inside an OSM relation or way (a city), with geometry."""
    area = osm_id + (3600000000 if osm_type == "relation" else 2400000000)
    return ('[out:json][timeout:120];area(%d)->.a;rel(area.a)["boundary"="administrative"]["admin_level"~"^(%s)$"];out body geom;'
            % (area, "|".join(str(l) for l in levels)))


def admin_areas(osm):
    """[{"id", "name", "level", "rings"}] of the administrative relations of an Overpass answer: outer member ways stitched into
    rings [(lon, lat)]; a relation without a closed ring is left out. Sorted by level, then name."""
    out = []
    for e in osm.get("elements", ()):
        t = e.get("tags", {})
        if e.get("type") != "relation" or t.get("boundary") != "administrative":
            continue
        outer = [[(g["lon"], g["lat"]) for g in m["geometry"]] for m in e.get("members", ())
                 if m.get("type") == "way" and m.get("role", "outer") in ("outer", "") and m.get("geometry")]
        rings = [r[:-1] for r in stitch(outer)[0] if len(r) > 3]
        if rings:
            out.append(dict(id="relation/%d" % e["id"], name=t.get("name:en") or t.get("name") or "relation %d" % e["id"],
                            level=int(t.get("admin_level", 0) or 0), rings=rings))
    return sorted(out, key=lambda a: (a["level"], a["name"]))


def fetch_admin(osm_type, osm_id, opener=None, levels=(7, 8, 9, 10)):
    """The admin areas inside a place (admin_areas of the Overpass answer)."""
    return admin_areas(fetch_overpass(None, opener, query=admin_query(osm_type, osm_id, levels)))


def estimate_mb(area_m2, layers=MAP_LAYERS):
    """A rough download size (MB) for Selection Info: about 2 MB per km2 of dense city with every layer, split by layer."""
    share = {"roads": .3, "buildings": .55, "landuse": .05, "water": .1}
    return area_m2 / 1e6 * 2.0 * sum(share[l] for l in layers)
