"""Pack the Manhattan kit textures the materials use into one small zip for another machine.

    hython tools/pack_textures.py [--size=2048] [--out=<zip>] [--kit=<USDs folder>]

Only the PNG files that Manhattan/Looks.usda references are packed (not the .rat caches, the height and refraction
maps or any other unused file), downscaled to --size and saved with the same names, so the kit's USD files and
Looks.usda work unchanged. Normal maps are renormalised after the resize and lose an all-opaque alpha channel.
The zip holds Textures/Manhattan/<name>.png: unzip it into the kit's USDs folder (the one with Manhattan/ and Textures/).
hython is used because it ships PIL and numpy.
"""
import concurrent.futures
import io
import os
import re
import sys
import zipfile

import numpy as np
from PIL import Image

ARGS = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
KIT = ARGS.get("kit", os.environ.get("MANHATTAN_KIT", "KitBash3D/USDs")).replace("\\", "/")
SIZE = int(ARGS.get("size", 2048))
OUT = ARGS.get("out", os.path.dirname(KIT) + "/Manhattan_Textures_%dK.zip" % (SIZE // 1024 if SIZE >= 1024 else SIZE))
TEX = KIT + "/Textures/Manhattan"
looks = open(KIT + "/Manhattan/Looks.usda", encoding="utf-8").read()
names = sorted(set(re.findall(r"Textures/Manhattan/([^@\"]+?\.png)", looks)))
if not names:
    raise SystemExit("no texture references in " + KIT + "/Manhattan/Looks.usda")


def shrink(name):
    im = Image.open(TEX + "/" + name)
    im.load()
    if im.size[0] > SIZE:
        if im.mode == "I;16":  # 16-bit masks: resize through float
            a = np.asarray(im, dtype=np.float32)
            im = Image.fromarray(np.clip(np.asarray(Image.fromarray(a, "F").resize((SIZE, SIZE), Image.LANCZOS)), 0, 65535).astype(np.uint16))
        else:
            im = im.resize((SIZE, SIZE), Image.LANCZOS)
        if name.endswith("_normal.png") and im.mode in ("RGB", "RGBA"):  # unit-length vectors again
            a = np.asarray(im, dtype=np.float32)
            v = a[..., :3] / 127.5 - 1
            v /= np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-6)
            a[..., :3] = (v + 1) * 127.5
            im = Image.fromarray(np.clip(a + .5, 0, 255).astype(np.uint8), im.mode)
    if im.mode == "RGBA" and np.asarray(im)[..., 3].min() == 255:
        im = im.convert("RGB")
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True, compress_level=9)
    return name, buf.getvalue()


done = 0
with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z, concurrent.futures.ThreadPoolExecutor(8) as pool:
    for name, data in pool.map(shrink, names):
        z.writestr("Textures/Manhattan/" + name, data)
        done += 1
        if done % 40 == 0:
            print("%d / %d" % (done, len(names)), flush=True)
print("packed %d textures at %d px: %s (%.0f MB, source %.0f MB)" % (
    len(names), SIZE, OUT, os.path.getsize(OUT) / 1e6, sum(os.path.getsize(TEX + "/" + n) for n in names) / 1e6))
