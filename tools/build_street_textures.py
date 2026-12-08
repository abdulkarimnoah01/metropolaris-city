"""Bakes the street textures with Copernicus (1.35). Run with hython 22; the generator needs only the PNGs, not Houdini at run time.

    hython tools/build_street_textures.py            # -> textures/street/{asphalt_color,asphalt_rough,asphalt_normal,paint_wear,arrows}.png

A copnet of VEX wrangles draws each texture procedurally, rop_image renders it (raw values, 8 bit), PIL trims the alpha channel.
asphalt_* and paint_wear tile (periodic noise) and repeat every ROAD_TILE (6 m) / 5 m on the street; arrows.png is five cells
(straight, left, right, straight + right, straight + left), a cell 1.4 m wide and 4.2 m long, the arrow tip at the top.
"""
import os
import sys

import hou
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))).replace("\\", "/")
OUT = ROOT + "/textures/street"

NOISE = """
float fbm(float a; float b; float seed; int base)
{
    float g = 0.0, amp = 1.0, tot = 0.0;
    for (int o = 0; o < 4; o++)
    {
        int n = base * int(pow(2.0, o));
        g += pnoise(set(a * n, b * n, seed + o * 3.7), set(n, n, 1)) * amp;
        tot += amp;
        amp *= 0.5;
    }
    return g / tot;
}
"""

ASPHALT = NOISE + """
int W = %(W)d;
float a = @P.x * 0.5 + 0.5, b = @P.y * 0.5 + 0.5;
float h = fbm(a, b, 1.3, 16);  // aggregate: fine bumps
float patch = fbm(a, b, 5.1, 3);  // slow dark and light patches
float r = rand(set(floor(a * W), floor(b * W), 11.0));
float speck = r > 0.985 ? 0.10 + 0.12 * rand(set(floor(a * W), floor(b * W), 12.0)) : 0.0;  // light stones
float grey = 0.255 + h * 0.06 + patch * 0.035 + speck;
@C = set(grey, grey * 1.0, grey * 1.03, 1.0);
"""

ROUGH = NOISE + """
float a = @P.x * 0.5 + 0.5, b = @P.y * 0.5 + 0.5;
float v = clamp(0.62 + fbm(a, b, 1.3, 16) * 0.22 + fbm(a, b, 8.8, 4) * 0.14, 0.0, 1.0);
@C = set(v, v, v, 1.0);
"""

NORMAL = NOISE + """
int W = %(W)d;
float a = @P.x * 0.5 + 0.5, b = @P.y * 0.5 + 0.5;
float e = 1.0 / W;
float hx0 = fbm(a - e, b, 1.3, 16), hx1 = fbm(a + e, b, 1.3, 16);
float hy0 = fbm(a, b - e, 1.3, 16), hy1 = fbm(a, b + e, 1.3, 16);
vector n = normalize(set(-(hx1 - hx0) * W * 0.012, -(hy1 - hy0) * W * 0.012, 1.0));
@C = set(n.x * 0.5 + 0.5, n.y * 0.5 + 0.5, n.z * 0.5 + 0.5, 1.0);
"""

WEAR = NOISE + """
int W = %(W)d;
float a = @P.x * 0.5 + 0.5, b = @P.y * 0.5 + 0.5;
float x = (fbm(a, b, 2.9, 3) - 0.5) * 1.1 + (fbm(a, b, 6.1, 24) - 0.5) * 0.55
        + (rand(set(floor(a * W), floor(b * W), 21.0)) - 0.5) * 0.35;  // patches, scratches, worn grains (noise is 0..1 around 0.5)
float intact = smooth(-0.22, 0.04, x);
@C = set(intact, intact, intact, 1.0);
"""

ARROWS = """
float seg(vector2 p; vector2 a; vector2 b)
{
    vector2 pa = p - a, ba = b - a;
    float h = clamp(dot(pa, ba) / dot(ba, ba), 0.0, 1.0);
    return length(pa - ba * h);
}
float edge(vector2 p; vector2 a; vector2 b; float s)  // distance outside the edge a -> b (negative inside) of a triangle wound with sign s
{
    vector2 e = b - a, v = p - a;
    return -s * (e.x * v.y - e.y * v.x) / length(e);
}
float tri(vector2 p; vector2 p0; vector2 p1; vector2 p2)  // the largest of the three edge distances: exact beside the edges
{
    float s = ((p1.x - p0.x) * (p2.y - p0.y) - (p1.y - p0.y) * (p2.x - p0.x)) > 0 ? 1.0 : -1.0;
    return max(edge(p, p0, p1, s), max(edge(p, p1, p2, s), edge(p, p2, p0, s)));
}
float shape(int kind; vector2 pin)  // metres: x across (-0.7..0.7), y along (0..4.2, the tip at the top)
{
    float hw = 0.14;
    float sx = (kind == 2 || kind == 4) ? -1.0 : 1.0;  // right-hand kinds are the mirror image
    vector2 p = set(pin.x * sx, pin.y);
    float d = 1e9;
    if (kind == 0)
    {
        d = min(seg(p, set(0, 0.15), set(0, 3.0)) - hw, tri(p, set(-0.62, 2.9), set(0.62, 2.9), set(0, 4.1)));
    }
    else if (kind == 1 || kind == 2)  // a stem that turns left
    {
        d = min(seg(p, set(0, 0.15), set(0, 2.35)) - hw, tri(p, set(0.14, 3.05), set(0.14, 1.65), set(-0.68, 2.35)));
    }
    else  // 3: straight and right, 4: straight and left (mirrored by sx)
    {
        d = min(seg(p, set(0, 0.15), set(0, 3.2)) - hw, tri(p, set(-0.45, 3.1), set(0.45, 3.1), set(0, 4.1)));
        d = min(d, min(seg(p, set(0, 1.6), set(0.1, 1.6)) - hw, tri(p, set(0.14, 2.15), set(0.14, 1.05), set(0.68, 1.6))));
    }
    return d;
}
int W = %(W)d, H = %(H)d;
float px = (@P.x * 0.5 + 0.5) * W;
float py = (@P.y * 0.5 + 0.5 * H / W) * W;  // from the bottom
int cell = int(floor(px / 200.0));
float X = (px - cell * 200.0) / 200.0 * 1.4 - 0.7;
float Y = py / 600.0 * 4.2;
int kind = cell == 0 ? 0 : cell == 1 ? 1 : cell == 2 ? 2 : cell == 3 ? 3 : 4;
// kind 2 is the mirror of 1 and kind 4 of 3: shape() mirrors them, kinds 3 / 4 use the right-hand shape in their own frame
float d = shape(kind, set(X, Y));
float a = clamp(0.5 - d / 0.008, 0.0, 1.0);
@C = set(a, a, a, 1.0);
"""


def bake(net, rop, name, snippet, w, h, mode, **fmt):
    """Render one texture: a wrangle over a constant at w x h."""
    for n in net.children():
        if n not in (rop,):
            n.destroy()
    net.parm("setres").set(1)
    net.parm("res1").set(w)
    net.parm("res2").set(h)
    c = net.createNode("constant")
    wr = net.createNode("wrangle")
    wr.setInput(0, c)
    wr.parm("vexsnippet").set(snippet % dict(W=w, H=h, **fmt))
    rop.parm("coppath").set(wr.path())
    tmp = os.path.join(os.environ.get("TEMP", "."), "street_bake_%s.png" % name).replace("\\", "/")
    rop.parm("copoutput").set(tmp)
    rop.parm("colorconversion").set("raw")
    rop.parm("execute").pressButton()
    errs = [e for n in net.children() for e in n.errors()]
    if errs or not os.path.isfile(tmp):
        raise RuntimeError("%s: %s" % (name, errs or "no image written"))
    im = Image.open(tmp)
    im = im.convert("L") if mode == "L" else im.convert("RGB")
    os.makedirs(OUT, exist_ok=True)
    im.save("%s/%s.png" % (OUT, name), optimize=True)
    os.remove(tmp)
    return im


def main():
    net = hou.node("/obj").createNode("copnet", "street_bake")
    rop = net.createNode("rop_image")
    made = [bake(net, rop, "asphalt_color", ASPHALT, 512, 512, "RGB"),
            bake(net, rop, "asphalt_rough", ROUGH, 512, 512, "L"),
            bake(net, rop, "asphalt_normal", NORMAL, 512, 512, "RGB"),
            bake(net, rop, "paint_wear", WEAR, 512, 512, "L"),
            bake(net, rop, "arrows", ARROWS, 1000, 600, "L")]
    for n, im in zip(("asphalt_color", "asphalt_rough", "asphalt_normal", "paint_wear", "arrows"), made):
        ex = im.getextrema()
        print("%-15s %dx%d %s %s" % (n, im.size[0], im.size[1], im.mode, ex))
    net.destroy()


if __name__ == "__main__":
    sys.exit(main())
