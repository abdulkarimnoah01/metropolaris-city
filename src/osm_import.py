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


def fetch_overpass(box, opener=None, servers=OVERPASS, tries=4, wait=3.0):
    """The Overpass answer (a dict) for box = (s, w, n, e). Tries the servers in turn; SystemExit-free: raises
    RuntimeError with the last error when all fail."""
    opener = opener or _open
    body = urllib.parse.urlencode({"data": overpass_query(*box)}).encode()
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


def geojson_doc(osm, box, source="OpenStreetMap"):
    """The Metropolaris GeoJSON (docs/SCHEMA.md) for an Overpass answer and box = (s, w, n, e)."""
    s, w, n, e = box
    feats, dropped = convert(osm, (w, s, e, n))
    return {"type": "FeatureCollection",
            "metropolaris": {
                "crs": "EPSG:4326", "origin": [w, s], "vertical_datum": "none (2D source)",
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


def import_area(box, dst, opener=None):
    """Download box = (s, w, n, e), convert and write the GeoJSON to dst. Returns (feature count, dropped)."""
    doc = geojson_doc(fetch_overpass(box, opener), box, "Map window")
    if not doc["features"]:
        raise RuntimeError("OpenStreetMap has no streets or buildings in that area. Pick another place.")
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    with open(dst, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, separators=(",", ":"))
    return len(doc["features"]), doc["metropolaris"]["import"]["dropped"]
