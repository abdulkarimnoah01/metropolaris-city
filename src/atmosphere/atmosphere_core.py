# Copied from NIMBUS v0.1.0 (src/nimbus_core.py), extended for Metropolaris 1.28.
"""Metropolaris atmosphere layer core: the PythonModule of metropolaris::atmolayer (the NIMBUS SOP chain).

Only asset management lives here: the voxel budget, the animation toggle, the cache path and statistics. No
per-voxel work is done in Python. Dropped from NIMBUS: presets, shading presets and the diagnostics button (the city
node owns presets and shading).
"""
import math
import os

import hou

QUALITY = {"ultrafast": 4.0, "preview": 2.0, "balanced": 1.0, "production": 0.7, "hero": 0.5}
BYTES_PER_VOXEL = 8.0  # estimate: float density + float construction SDF, ignoring tree overhead

# --------------------------------------------------------------------------- helpers


def quality_mult(node):
    """Voxel-size multiplier for the active quality level. Returns (mult, token, is_render)."""
    src = node.evalParm("quality_source")  # 0 auto, 1 viewport, 2 render
    is_render = src == 2 or (src == 0 and not hou.isUIAvailable())
    tok = node.parm("quality_render" if is_render else "quality_vp").evalAsString()
    mult = node.evalParm("quality_custom") if tok == "custom" else QUALITY.get(tok, 1.0)
    return max(mult, 0.05), tok, is_render


# --------------------------------------------------------------------------- voxel budget


def _padding(node, geo, vs):
    """World-space band needed around the source so displacement/falloff never clips."""
    pad = node.evalParm("softness") + 2.0 * vs
    if node.evalParm("n0_enable"):
        pad += abs(node.evalParm("n0_amp"))
    if node.evalParm("n1_enable"):
        pad += abs(node.evalParm("n1_amp") * node.evalParm("detail"))
    src = node.evalParm("srctype")
    if src == 1 and node.evalParm("geomethod") != 0:
        pad += node.evalParm("envelope")
    if node.evalParm("atype") == 2:
        pad += abs(node.evalParm("expansion"))
    if node.evalParm("atype") == 0 and node.evalParm("puff_enable") and node.evalParm("srctype") <= 1:
        bb = geo.boundingBox()
        msize = sum(bb.sizevec()) / 3.0
        pad += 0.65 * node.evalParm("puff_max") * msize  # puff radius left outside the body
    return pad


def _max_pscale(geo):
    attr = geo.findPointAttrib("pscale")
    if attr is None:
        return 0.0
    vals = geo.pointFloatAttribValues("pscale")
    return max(vals) if vals else 0.0


def _footprint(geo, pad):
    """Metropolaris 1.28: summed padded bounding volume (m3) of each curve, or of each point's box when the source
    has no primitives: the sparse extent of plumes and puffs. pad already holds the largest pscale."""
    prims = geo.prims()
    if prims:
        return sum((s[0] + 2 * pad) * (s[1] + 2 * pad) * (s[2] + 2 * pad) for s in (p.boundingBox().sizevec() for p in prims))
    return len(geo.points()) * (2.0 * pad) ** 3


def budget_cook(sop):
    """Python SOP body: decide the effective voxel size before any VDB is allocated."""
    node = sop.parent()
    geo = sop.geometry()
    src = node.evalParm("srctype")
    mult, qtok, is_render = quality_mult(node)
    vs = max(node.evalParm("voxelsize"), 1e-5) * mult
    warnings = []

    if src == 4:  # existing VDB: keep its resolution unless resampling was requested
        vdbs = [p for p in geo.prims() if isinstance(p, hou.VDB)]
        if vdbs and not node.evalParm("vdb_resample"):
            vs = vdbs[0].voxelSize()[0]
        if not vdbs:
            warnings.append("No VDB named '%s' on input 1." % node.evalParm("vdb_field"))

    empty = geo.intrinsicValue("pointcount") == 0 and len(geo.prims()) == 0
    if empty:
        warnings.append("Source is empty: nothing to generate.")
    if src == 1 and node.evalParm("unsigned") and node.evalParm("geomethod") == 0:
        warnings.append("Unsigned distance cannot fill interiors: use Shell or Envelope methods.")

    pad = _padding(node, geo, vs)
    if src in (2, 3):
        pad += _max_pscale(geo)

    dense = 0
    if not empty:
        bb = geo.boundingBox()
        size = [s + 2.0 * pad for s in bb.sizevec()]
        max_vox = node.evalParm("max_voxels") * 1e6
        max_mem = node.evalParm("max_mem") * 1024.0 * 1024.0
        limit = min(max_vox, max_mem / BYTES_PER_VOXEL)
        max_dim = node.evalParm("max_dim")

        # Metropolaris 1.28: curves and points (plumes, puffs) spread over a city fill little of their joint bounds:
        # estimate their own padded footprints (VDB topology is sparse; the per-axis limit does not apply to them)
        foot = _footprint(geo, pad) if src in (2, 3) else None

        def dims(v):
            return [max(1, int(math.ceil(s / v))) for s in size]

        def est(v):
            d = dims(v)
            return d, min(d[0] * d[1] * d[2], foot / v ** 3) if foot is not None else d[0] * d[1] * d[2]

        d, dense = est(vs)
        over = dense > limit or (max(d) > max_dim and foot is None)
        if over:
            if node.evalParm("auto_budget"):
                scale = max((dense / limit) ** (1.0 / 3.0), max(d) / float(max_dim) if foot is None else 1.0, 1.0)
                vs *= scale * 1.01
                d, dense = est(vs)
                warnings.append("Budget: voxel size raised to %.4g (x%.2f)." % (vs, scale * 1.01))
            else:
                raise hou.NodeError(
                    "NIMBUS budget exceeded: estimated %.1fM dense-equivalent voxels "
                    "(~%.0f MB) at voxel size %.4g, limit %.1fM voxels / %.0f MB / %d per axis. "
                    "Enable Auto Resolution, raise the budget or increase Voxel Size."
                    % (dense / 1e6, dense * BYTES_PER_VOXEL / 2**20, vs, max_vox / 1e6,
                       max_mem / 2**20, max_dim))

    ig = node.node("IN_SOURCE").geometry()  # Metropolaris 1.28: the camera path of an LOD tier, for the kernel
    if ig is not None and ig.findGlobalAttrib("atmo_campath") and not geo.findGlobalAttrib("atmo_campath"):
        geo.addArrayAttrib(hou.attribType.Global, "atmo_campath", hou.attribData.Float)
        geo.setGlobalAttribValue("atmo_campath", ig.attribValue("atmo_campath"))
    for name, val in (("nimbus_voxelsize", vs), ("nimbus_pad", pad),
                      ("nimbus_dense_est", float(dense)),
                      ("nimbus_mem_est", dense * BYTES_PER_VOXEL)):
        geo.addAttrib(hou.attribType.Global, name, 0.0)
        geo.setGlobalAttribValue(name, val)
    for name, val in (("nimbus_quality", qtok + (" (render)" if is_render else " (viewport)")),
                      ("nimbus_warning", " ".join(warnings))):
        geo.addAttrib(hou.attribType.Global, name, "")
        geo.setGlobalAttribValue(name, val)
    if warnings:
        raise hou.NodeWarning(" ".join(warnings))


# --------------------------------------------------------------------------- animation


ANIM_EXPR = '(($FF - ch("anim_start")) / $FPS) * ch("time_scale") + ch("time_offset")'


def on_anim_toggle(kwargs):
    """Static mode keeps anim_time a constant so the asset never becomes time dependent."""
    node = kwargs["node"]
    parm = node.parm("anim_time")
    if node.evalParm("anim_enable"):
        parm.setExpression(ANIM_EXPR, hou.exprLanguage.Hscript)
    else:
        parm.deleteAllKeyframes()
        parm.set(0.0)


# --------------------------------------------------------------------------- cache


def cache_path(node, frame=None):
    base = node.evalParm("cache_dir").rstrip("/\\")
    name = node.evalParm("cache_name") or "atmosphere"
    path = "%s/%s_v%03d" % (base, name, node.evalParm("cache_ver"))
    if node.evalParm("cache_anim"):
        path += ".%04d" % int(round(hou.frame() if frame is None else frame))
    return path + ".vdb"


def save_cache(kwargs):
    node = kwargs["node"]
    path = cache_path(node)
    d = os.path.dirname(hou.text.expandString(path))
    if d and not os.path.isdir(d):
        os.makedirs(d)
    node.node("CACHE").parm("execute").pressButton()


# --------------------------------------------------------------------------- diagnostics


def collect_stats(sop, force=False):
    """Measured stats of the render output plus the budget estimates. Returns a dict."""
    out = sop.node("OUT_RENDER")
    out.cook(force=force)
    # last measured cook of every internal node; forcing the output null alone recooks nothing upstream
    cook_s = sum(n.lastCookTime() for n in sop.allSubChildren() if hasattr(n, "lastCookTime")) / 1000.0
    geo = out.geometry()
    budget = sop.node("BUDGET").geometry()
    grids = []
    for prim in geo.prims():
        if not isinstance(prim, hou.VDB):
            continue
        dims = prim.intrinsicValue("activevoxeldimensions")
        grids.append(dict(
            name=prim.attribValue("name") if geo.findPrimAttrib("name") else "",
            active=prim.activeVoxelCount(),
            voxelsize=prim.voxelSize()[0],
            dense=int(dims[0]) * int(dims[1]) * int(dims[2]),
            bbox=prim.activeVoxelBoundingBox(),
            mem=int(prim.intrinsicValue("memoryusage"))))

    def g(name, default=0.0):
        a = budget.findGlobalAttrib(name)
        return budget.attribValue(name) if a else default

    return dict(grids=grids, cook_s=cook_s, forced=force,
                est_voxelsize=g("nimbus_voxelsize"), est_dense=g("nimbus_dense_est"),
                est_mem=g("nimbus_mem_est"), quality=g("nimbus_quality", ""),
                warning=g("nimbus_warning", ""))
