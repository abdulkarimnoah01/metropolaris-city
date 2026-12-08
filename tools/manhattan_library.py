"""Import the KitBash3D Manhattan kit from its Asset Catalog into the Asset Library, with categories and tags that
place it right. Run with hython (needs hou.AssetGalleryDataSource):

    hython tools/manhattan_library.py [path/to/Manhattan.db]

library.json is backed up once as library.json.bak-manhattan. Running it again re-applies the same categories and tags.
Categories: Skyscraper (towers, tag-placed in the skyscraper core), Commercial (offices, shops, theatre), Residential
(apartment buildings, small hotels), Landmark (one-off buildings placed by hand, e.g. Skyscraper C = the Empire State
Building), and Rooftop / Signage / Infrastructure / Facade Detail for the dressing. 1.27 categories are fixed: the last
five go into Other (never placed) and keep their name as a tag; Deploy places the first three by category and type.
"""
import os
import re
import shutil
import sys

import hou

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
import metropolaris_library as ml  # noqa: E402

DB = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("MANHATTAN_KIT", "KitBash3D/USDs") + "/Manhattan.db"
BUILDINGS = {  # kit asset -> (category, tags)
    "Skyscraper_A": ("Skyscraper", ["skyscraper", "tower", "glass"]),
    "Skyscraper_B": ("Skyscraper", ["skyscraper", "tower", "art deco", "spire"]),
    "Skyscraper_D": ("Skyscraper", ["skyscraper", "tower", "glass"]),
    "Skyscraper_E": ("Skyscraper", ["skyscraper", "tower", "glass"]),
    "Skyscraper_F": ("Skyscraper", ["skyscraper", "tower", "glass"]),
    "OfficeTower_A": ("Skyscraper", ["skyscraper", "tower", "office tower"]),
    "OfficeTower_C": ("Skyscraper", ["skyscraper", "tower", "office tower", "art deco"]),
    "MediaCompanyTower_A": ("Skyscraper", ["skyscraper", "tower", "glass"]),
    "HotelTower_A": ("Skyscraper", ["skyscraper", "tower", "art deco", "hotel"]),
    "ResidentialTower_A": ("Skyscraper", ["skyscraper", "tower", "art deco"]),
    "OfficeBuilding_B": ("Skyscraper", ["skyscraper", "tower", "art deco", "office tower"]),
    "OfficeBuilding_C": ("Skyscraper", ["skyscraper", "tower", "art deco", "office tower"]),
    "OfficeTower_B": ("Commercial", ["commercial", "office block", "glass"]),
    "OfficeBuilding_A": ("Commercial", ["commercial", "office block", "pre-war"]),
    "FinancialBuilding_A": ("Commercial", ["commercial", "office block", "art deco"]),
    "OfficePlaza_A": ("Commercial", ["commercial", "office block", "pre-war"]),
    "ShoppingCenter_A": ("Commercial", ["commercial", "shop", "department store"]),
    "BroadwayTheater_A": ("Commercial", ["commercial", "theater", "times square"]),
    "MultimediaBuilding_A": ("Commercial", ["commercial", "shop", "billboards"]),
    "ApartmentBuilding_A": ("Residential", ["residential", "apartment", "pre-war", "brick"]),
    "ApartmentBuilding_B": ("Residential", ["residential", "apartment", "pre-war", "brick"]),
    "Embassy_A": ("Residential", ["residential", "townhouse", "brownstone"]),
    "UpscaleHotel_A": ("Residential", ["residential", "hotel", "pre-war", "brick"]),
    "Skyscraper_C": ("Landmark", ["landmark", "empire state building", "art deco"]),
    "CentralTrainStation_A": ("Landmark", ["landmark", "train station", "beaux arts"]),
    "CulturalCenter_A": ("Landmark", ["landmark", "cultural center"]),
    "HistoryMuseum_A": ("Landmark", ["landmark", "museum"]),
    "Opera_A": ("Landmark", ["landmark", "opera house"]),
    "PerformingArtsCenter_A": ("Landmark", ["landmark", "performing arts"]),
    "SportsArena_A": ("Landmark", ["landmark", "arena"]),
}
DRESSING = (  # name prefix -> (category, tags); none of these tags is a placement word
    ("ACunit", "Rooftop", ["rooftop", "ac unit"]), ("Antenna", "Rooftop", ["rooftop", "antenna"]),
    ("Chimney", "Rooftop", ["rooftop", "chimney"]), ("VentChimney", "Rooftop", ["rooftop", "vent"]),
    ("Vent", "Rooftop", ["rooftop", "vent"]), ("RoofMaintenanceDoor", "Rooftop", ["rooftop", "roof door"]),
    ("RooftopEntrance", "Rooftop", ["rooftop", "roof door"]), ("RooftopWindow", "Rooftop", ["rooftop", "skylight"]),
    ("WaterTower", "Rooftop", ["rooftop", "water tower"]), ("Billboard", "Signage", ["signage", "billboard"]),
    ("FireStairs", "Infrastructure", ["infrastructure", "fire escape"]), ("Fusebox", "Infrastructure", ["infrastructure", "fuse box"]),
    ("Ladder", "Infrastructure", ["infrastructure", "ladder"]), ("Wires", "Infrastructure", ["infrastructure", "wires"]),
    ("Flag", "Facade Detail", ["facade", "flag"]), ("Lamp", "Facade Detail", ["facade", "wall lamp"]),
    ("Ornament", "Facade Detail", ["facade", "ornament"]),
)


def nice(short):
    """Skyscraper_C -> Skyscraper C, ACunit_A -> AC Unit A."""
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", short.replace("ACunit", "AC Unit")).replace("_", " ")
    return "Manhattan " + s


def main():
    path = ml.library_file()
    if os.path.isfile(path) and not os.path.isfile(path + ".bak-manhattan"):
        shutil.copy2(path, path + ".bak-manhattan")
    data = ml.load_library()
    items = ml.import_gallery(data, hou.AssetGalleryDataSource(DB))
    counts, rows = {}, []
    for a in items:
        short = os.path.splitext(os.path.basename(a["file"]))[0].replace("KB3D_MIM_", "")
        if short in BUILDINGS:
            cat, tags = BUILDINGS[short]
        else:
            cat, tags = next(((c, t) for p, c, t in DRESSING if short.startswith(p)), ("Facade Detail", ["facade"]))
        ml.set_asset(data, a["id"], category=cat if ml.category_name(cat) else ml.OTHER, name=nice(short),
                     tags=tags + ["manhattan", "kitbash"])
        counts[cat] = counts.get(cat, 0) + 1
        rows.append((a["file"], short, cat, tags))
    print("saved", ml.save_library(data), "| %d kit assets:" % len(items), counts, "| library total", len(data["assets"]))
    gen = os.path.join(ROOT, "buildings", "manhattan")  # tools/manhattan_buildings.py: mh_res_* / mh_com_*
    for f in sorted(os.listdir(gen)) if os.path.isdir(gen) else ():
        if f.startswith(("mh_res_", "mh_com_")) and f.endswith(".usd"):
            cat = "Residential" if f.startswith("mh_res_") else "Commercial"
            rows.append(("../buildings/manhattan/" + f, os.path.splitext(f)[0], cat, ["generated", "pre-war"]))
    print("wrote", write_csv(rows), "(%d rows)" % len(rows))


def write_csv(rows):
    """fixtures/manhattan_tags.csv, readable by the city's Tagged Folder Or CSV: usd (relative to the CSV or absolute),
    tags = only the words that place an asset (skyscraper / commercial / residential; the dressing and landmarks get
    their category, which places nothing), labels = the descriptive tags. Tags split into words in a CSV, so 'wall
    lamp' or 'office block' there would place street lamps or setback offices."""
    import csv
    out = os.path.join(ROOT, "fixtures", "manhattan_tags.csv")
    with open(out, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(("usd", "asset", "category", "tags", "labels"))
        for usd, asset, cat, tags in rows:
            place = cat.lower() if cat in ("Skyscraper", "Commercial", "Residential") else cat.split()[0].lower()
            w.writerow((usd, asset, cat, place, ";".join(t for t in tags if t != place)))
    return out


if __name__ == "__main__":
    main()
