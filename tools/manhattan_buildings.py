"""Manhattan custom buildings from the Metropolaris Building HDA: pre-war brick walk-ups and apartment blocks, limestone
and brick office blocks with setbacks, in the narrow and odd footprints the KitBash3D kit does not cover, so the
Manhattan demo's blocks fill up. Run with hython:

    hython tools/manhattan_buildings.py

Exports buildings/manhattan/mh_res_NN.usd and mh_com_NN.usd (existing files are kept) and adds them to the Asset Library
(categories Residential / Commercial, tags manhattan + generated), where tools/build_manhattan.py picks them up as
Building Bank rows.
"""
import os
import random
import sys

import hou

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))).replace("\\", "/")
sys.path.insert(0, ROOT + "/src")
import metropolaris_library as ml  # noqa: E402

OUT = ROOT + "/buildings/manhattan"
hou.hda.installFile(ROOT + "/otls/metropolaris_building_1.39.hda", change_oplibraries_file=False)
hou.hipFile.clear(suppress_save_prompt=True)
hou.hscript("set -g HIP = %s" % ROOT)
rng = random.Random(1904)
BRICK = [(.55, .3, .22), (.62, .36, .26), (.48, .28, .22), (.7, .45, .33), (.66, .55, .42), (.78, .72, .6), (.42, .3, .26)]
STONE = [(.78, .74, .66), (.7, .66, .58), (.85, .82, .76), (.6, .58, .55), (.66, .55, .42)]
jobs = []
for k in range(20):  # walk-ups and apartment blocks: 5 to 16 floors, water tanks, shops on the avenues
    jobs.append(("mh_res_%02d" % k, "Residential", dict(
        style="residential", width=rng.choice((9, 12, 15, 18, 22, 26, 32, 40)), depth=rng.choice((15, 20, 26, 32, 40)),
        floors=rng.randint(5, 16), floor_h=3.1, ground_h=rng.choice((3.6, 4.2)), tiers=rng.choice((1, 1, 2)), setback=3,
        bay_w=rng.uniform(2.8, 3.6), tank=int(rng.random() < .75), shopfront=int(rng.random() < .5), awnings=int(rng.random() < .3),
        cornice=1, balcony=rng.choice((0, 0, .15)), roof_units=rng.randint(1, 4), seed=k + 101), rng.choice(BRICK)))
for k in range(16):  # pre-war office blocks: 12 to 34 floors with setbacks
    floors = rng.randint(12, 34)
    jobs.append(("mh_com_%02d" % k, "Commercial", dict(
        style=rng.choice(("commercial", "office")), width=rng.choice((18, 24, 30, 38, 46)), depth=rng.choice((20, 28, 36, 46)),
        floors=floors, floor_h=3.6, ground_h=5.5, tiers=1 if floors < 16 else rng.choice((2, 3)), setback=rng.uniform(3, 6),
        bay_w=rng.uniform(3.2, 4.2), tank=int(rng.random() < .35), shopfront=1, awnings=int(rng.random() < .2), cornice=1,
        roof_units=rng.randint(2, 6), penthouse=1, seed=k + 301), rng.choice(STONE + BRICK[:3])))

geo = hou.node("/obj").createNode("geo", "manhattan_buildings")
b = geo.createNode("metropolaris::building::1.39", "exporter")
lib = ml.load_library()
made = 0
for name, cat, kw, wall in jobs:
    path = "%s/%s.usd" % (OUT, name)
    if not os.path.exists(path):
        for p, v in kw.items():
            if b.parm(p) is None:
                raise SystemExit("Building HDA has no parm %r" % p)
            b.parm(p).set(v)
        b.parmTuple("wall_color").set(wall)
        b.parm("export_file").set(path)
        b.parm("export").pressButton()
        if not os.path.exists(path):
            raise SystemExit("export failed: %s" % path)
        made += 1
    a = ml.add_asset(lib, path, name="Manhattan " + name.replace("mh_", "").replace("_", " ").title(), category=cat)
    ml.set_asset(lib, a["id"], tags=[cat.lower(), "manhattan", "generated", "pre-war"])
ml.save_library(lib)
print("exported %d new, %d in the Asset Library under Residential / Commercial" % (made, len(jobs)))
