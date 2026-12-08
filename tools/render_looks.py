"""Render a Metropolaris scene with Karma CPU via husk, same cameras for every look. Run with hython.

    hython tools/render_looks.py [scene.hip] [look ...]
    Default scene: metropolaris_demo_v003.hip (renders/district_*). Default looks: day night.
    Other scenes write renders/<scene name>_<look>_<camera>.png.
"""
import os
import subprocess
import sys
import tempfile

import hou

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))).replace("\\", "/")
args = sys.argv[1:]
name = "district"
hip = ROOT + "/metropolaris_demo_v003.hip"
if args and args[0].endswith(".hip"):
    hip = args.pop(0)
    name = os.path.basename(hip).replace("metropolaris_", "").split("_v")[0]
hou.hipFile.load(hip, ignore_load_warnings=True)
node = hou.node("/stage/Metropolaris")
os.makedirs(ROOT + "/renders", exist_ok=True)
husk = os.path.join(os.environ["HFS"], "bin", "husk")
for look in args or ["day", "night"]:
    if node.parm("look"):  # scenes saved with 1.0 to 1.5; 1.6 has one daylight look
        node.parm("look").set(look)
    usd = os.path.join(tempfile.gettempdir(), "metropolaris_%s_%s.usd" % (name, look))
    node.stage().Export(usd)
    for cam in ("Skyline", "Street") + (("Plan",) if look == "plan" else ()):
        out = "%s/renders/%s_%s_%s.png" % (ROOT, name, look, cam.lower())
        subprocess.check_call([husk, "-R", "BRAY_HdKarma", "-c", "/World/Cameras/" + cam, "-r", "1280", "720",
                               "-f", "1", "-V", "1", "-o", out, usd])
        print("rendered", out)
