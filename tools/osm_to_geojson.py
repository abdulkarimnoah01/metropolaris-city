"""Convert an Overpass API JSON snapshot (`out body geom`) to the Metropolaris GeoJSON schema. Any python 3.

    python tools/osm_to_geojson.py fixtures/dotonbori_osm.json fixtures/dotonbori.geojson S W N E

Offline step, kept out of the HDA cook. Clips to the bbox, keeps every OSM tag, drops what is underground.
The conversion lives in src/osm_import.py (also behind the Map window of the city HDA).
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from osm_import import convert, geojson_doc  # noqa: E402,F401

if __name__ == "__main__":
    src, dst = sys.argv[1:3]
    box = tuple(float(v) for v in sys.argv[3:7])  # S W N E
    with open(src, encoding="utf-8") as fh:
        osm = json.load(fh)
    doc = geojson_doc(osm, box, src.replace("\\", "/").split("/")[-1])
    with open(dst, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, separators=(",", ":"))
    print("wrote %s: %d features, dropped %s" % (dst, len(doc["features"]), doc["metropolaris"]["import"]["dropped"]))
