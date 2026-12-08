# Copied from NIMBUS v0.1.0 (tools/build_nimbus.py), extended for Metropolaris 1.28.
"""The atmosphere layer SOP asset (metropolaris::atmolayer::<version>): the NIMBUS SOP chain and kernel, copied.
tools/build_metropolaris.py calls build_layer_asset() to store it in the city's .hda file. The LOP wrapper, presets
and diagnostics button of NIMBUS are not copied: the city node owns those.
"""
import os

import hou

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

VS = 'detail("../BUDGET", "nimbus_voxelsize", 0)'
PAD = 'detail("../BUDGET", "nimbus_pad", 0)'


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


# =========================================================================== parm helpers
PY = hou.scriptLanguage.Python


def _finish(t, help, hide=None, disable=None, callback=None, join=False):
    t.setHelp(help)
    if hide:
        t.setConditional(hou.parmCondType.HideWhen, hide)
    if disable:
        t.setConditional(hou.parmCondType.DisableWhen, disable)
    if callback:
        t.setScriptCallback(callback)
        t.setScriptCallbackLanguage(PY)
    if join:
        t.setJoinWithNext(True)
    return t


def F(name, label, default, mn=0.0, mx=1.0, help="", strict=(False, False), **kw):
    t = hou.FloatParmTemplate(name, label, 1, default_value=(default,), min=mn, max=mx,
                              min_is_strict=strict[0], max_is_strict=strict[1])
    return _finish(t, help, **kw)


def V(name, label, default, mn=0.0, mx=1.0, help="", color=False, **kw):
    t = hou.FloatParmTemplate(name, label, 3, default_value=default, min=mn, max=mx,
                              look=hou.parmLook.ColorSquare if color else hou.parmLook.Regular,
                              naming_scheme=hou.parmNamingScheme.RGBA if color else hou.parmNamingScheme.XYZW)
    return _finish(t, help, **kw)


def I(name, label, default, mn=0, mx=10, help="", strict=(False, False), **kw):
    t = hou.IntParmTemplate(name, label, 1, default_value=(default,), min=mn, max=mx,
                            min_is_strict=strict[0], max_is_strict=strict[1])
    return _finish(t, help, **kw)


def T(name, label, default, help="", **kw):
    return _finish(hou.ToggleParmTemplate(name, label, default_value=bool(default)), help, **kw)


def M(name, label, items, default=0, help="", **kw):
    toks = [i[0] for i in items]
    labs = [i[1] for i in items]
    t = hou.MenuParmTemplate(name, label, toks, menu_labels=labs, default_value=default)
    return _finish(t, help, **kw)


def S(name, label, default="", help="", stype=hou.stringParmType.Regular, **kw):
    t = hou.StringParmTemplate(name, label, 1, default_value=(default,), string_type=stype)
    return _finish(t, help, **kw)


def R(name, label, keys, help="", **kw):
    t = hou.RampParmTemplate(name, label, hou.rampParmType.Float, default_value=len(keys),
                             default_basis=hou.rampBasis.MonotoneCubic)
    spec = " ".join("%dpos ( %g ) %dvalue ( %g ) %dinterp ( monotonecubic )" % (i + 1, p, i + 1, v, i + 1)
                    for i, (p, v) in enumerate(keys))
    t.setTags({"rampfloatdefault": spec, "rampshowcontrolsdefault": "0"})
    return _finish(t, help, **kw)


def B(name, label, callback, help="", **kw):
    return _finish(hou.ButtonParmTemplate(name, label), help, callback=callback, **kw)


def SEP(name):
    return hou.SeparatorParmTemplate(name)


def LBL(name, text):
    t = hou.LabelParmTemplate(name, "Note", column_labels=(text,))
    return t


def FOLDER(name, label, parms, ftype=hou.folderType.Tabs, hide=None):
    f = hou.FolderParmTemplate(name, label, folder_type=ftype)
    for p in parms:
        f.addParmTemplate(p)
    if hide:
        f.setConditional(hou.parmCondType.HideWhen, hide)
    return f


def SUB(name, label, parms, hide=None, open=False):
    return FOLDER(name, label, parms,
                  hou.folderType.Collapsible if not open else hou.folderType.Simple, hide)


NOISE_TYPES = [("perlin", "Perlin"), ("simplex", "Simplex"), ("worley", "Worley / Cellular"),
               ("billow", "Billowy"), ("ridged", "Ridged")]
BLENDS = [("add", "Add"), ("multiply", "Multiply"), ("max", "Maximum"), ("min", "Minimum"),
          ("subtract", "Subtract / Erode")]
QUALITY = [("ultrafast", "Ultra Fast (4x voxel)"), ("preview", "Preview (2x voxel)"),
           ("balanced", "Balanced (1x)"), ("production", "Production (0.7x)"),
           ("hero", "Hero (0.5x)"), ("custom", "Custom")]


def noise_band(i, label, on, ntype, amp, size, oct, blend, amp_help):
    p = "n%d_" % i
    off = "{ %senable == 0 }" % p
    parms = [
        T(p + "enable", "Enable", on, "Evaluate this frequency band. Disabled bands cost nothing."),
        M(p + "type", "Noise Type", NOISE_TYPES, ntype,
          "Basis noise. Billowy gives puffy cloud forms, Ridged gives wispy filaments, "
          "Worley gives cellular puffs.", disable=off),
        F(p + "amp", "Amplitude", amp, 0, 10 if i < 2 else 1, amp_help, disable=off),
        F(p + "size", "Feature Size (m)", size, 0.01, 100, "Size of the largest feature in metres "
          "(1/frequency). Octaves finer than 2 voxels are skipped automatically.",
          strict=(True, False), disable=off),
        I(p + "oct", "Octaves", oct, 1, 8, "Maximum fractal octaves; clamped by voxel resolution.",
          strict=(True, False), disable=off),
        F(p + "rough", "Roughness", 0.5, 0, 1, "Amplitude falloff per octave (gain).", disable=off),
        F(p + "lac", "Lacunarity", 2.1, 1.1, 4, "Frequency multiplier per octave.", strict=(True, False), disable=off),
        F(p + "contrast", "Contrast", 1.0, 0, 3, "Scales the noise before clamping to [-1, 1].", disable=off),
        I(p + "seed", "Seed Offset", i, 0, 100, "Per-band seed, combined with the global seed.", disable=off),
        V(p + "dir", "Directional Scale", (1, 1, 1), 0.1, 5,
          "Anisotropic stretch of features per axis. Values above 1 elongate features along that axis.",
          disable=off),
        V(p + "offset", "Offset", (0, 0, 0), -10, 10, "Noise space offset.", disable=off),
        F(p + "warp", "Domain Warp", 0.0, 0, 2, "Warps the noise domain for curling, turbulent shapes. "
          "Costs one extra noise lookup.", disable=off),
        F(p + "speed", "Evolution Speed", 0.1, 0, 2, "Rate at which the noise evolves in time "
          "(continuous 4D noise, no per-frame reseeding).", disable=off),
    ]
    if i > 0:
        parms.append(M(p + "blend", "Blend", BLENDS, blend,
                       "How this band combines with the coarser result.", disable=off))
    return SUB("fold_n%d" % i, label, parms, open=(i == 0))


# =========================================================================== SOP interface
def sop_interface():
    g = hou.ParmTemplateGroup()
    src_prim = "{ srctype != primitive }"

    main = FOLDER("tab_main", "01 Main", [
        M("atype", "Atmosphere", [("cloud", "Cloud"), ("fog", "Fog"), ("smoke", "Smoke"), ("haze", "Haze")], 0,
          "Atmosphere formation model. Each type uses the same engine with different formation rules."),
        M("srctype", "Source", [("primitive", "Procedural Primitive"), ("geometry", "Geometry to Volume"),
                                ("curve", "Curves"), ("points", "Points"), ("vdb", "Existing VDB")], 0,
          "Where the formation comes from. Geometry, Curves, Points and VDB read input 1."),
        V("size", "Size (m)", (20, 10, 20), 0.1, 100, "Primitive dimensions in metres.", hide=src_prim),
        F("density", "Density", 1.0, 0, 5, "Geometric density multiplier written into the VDB. "
          "Shading density lives on the LOP / material and does not recook the volume."),
        F("softness", "Edge Softness (m)", 1.5, 0, 10, "Width of the density falloff at the formation edge."),
        F("detail", "Detail", 1.0, 0, 2, "Global multiplier for meso and micro detail."),
        I("seed", "Seed", 0, 0, 1000, "Global deterministic seed."),
        M("quality_vp", "Viewport Quality", QUALITY, 1, "Voxel size multiplier used in interactive sessions."),
        M("quality_render", "Render Quality", QUALITY, 3,
          "Voxel size multiplier used in batch sessions (hython, hbatch, farm) or when Quality Source is Render."),
        T("anim_enable", "Animate", 0, "Enable procedural animation. When off the asset is not time dependent.",
          callback="hou.phm().on_anim_toggle(kwargs)"),
    ])

    source = FOLDER("tab_source", "02 Source", [
        SUB("fold_prim", "Procedural Primitive", [
            M("primshape", "Shape", [("box", "Box"), ("sphere", "Sphere"), ("ellipsoid", "Ellipsoid"),
                                     ("cylinder", "Cylinder"), ("capsule", "Capsule"),
                                     ("layer", "Atmospheric Layer (ground slab)"), ("hemisphere", "Hemisphere"),
                                     ("bounds", "Input Bounds")], 2,
              "Analytic-free source shape. Layer and Hemisphere sit on the ground (base at Y = translate)."),
            V("t", "Translate", (0, 0, 0), -100, 100, "Primitive position."),
            V("r", "Rotate", (0, 0, 0), -180, 180, "Primitive rotation in degrees."),
            V("bend", "Bend (m)", (0, 0, 0), -50, 50, "Offset of the top of the shape; the shape curves "
              "parabolically (drifting plumes). Tessellated shapes only (not Box/Layer)."),
            F("taper", "Taper", 0.0, -2, 1, "Scales the top of the shape relative to the base. "
              "Negative values widen the top (plumes)."),
        ], hide=src_prim, open=True),
        SUB("fold_geo", "Geometry to Volume", [
            M("geomethod", "Conversion", [("solid", "Solid Interior Fill"), ("shell", "Surface Shell"),
                                          ("exterior", "Exterior Envelope"), ("interior", "Interior Envelope"),
                                          ("distance", "Distance Ramp")], 0,
              "How signed distance becomes density. Exterior Envelope wraps fog around objects."),
            F("envelope", "Envelope Distance (m)", 2.0, 0.01, 50,
              "Shell thickness / envelope reach / distance-ramp half range.",
              hide="{ geomethod == solid }"),
            R("distramp", "Distance Ramp", [(0, 0), (0.45, 1), (0.6, 0.4), (1, 0)],
              "Density over signed distance: left = -envelope (inside), middle = surface, right = +envelope.",
              hide="{ geomethod != distance }"),
            T("unsigned", "Non-Watertight (Unsigned)", 0, "Use unsigned distance for open meshes. "
              "Interiors cannot be filled: use Shell or Envelope."),
        ], hide="{ srctype != geometry }", open=True),
        SUB("fold_curve", "Curves", [
            F("curve_radius", "Radius (m)", 1.0, 0.01, 20, "Tube radius along the curve."),
            R("curve_radiusramp", "Radius Along Curve", [(0, 0.3), (0.2, 1), (1, 1)],
              "Radius multiplier over curve length (taper and endpoint falloff)."),
            F("curve_var", "Per-Curve Variation", 0.2, 0, 1, "Random radius variation per curve."),
            F("curve_spacing", "Sample Spacing (m)", 0.5, 0.01, 5,
              "Distance between spheres along the curve. Keep below the radius.", strict=(True, False)),
        ], hide="{ srctype != curve }", open=True),
        SUB("fold_pts", "Points", [
            F("pt_radius", "Radius Scale", 1.0, 0.01, 10, "Multiplies point pscale (1 m when pscale is missing)."),
        ], hide="{ srctype != points }", open=True),
        SUB("fold_vdb", "Existing VDB", [
            S("vdb_field", "Field", "density", "Name of the input density grid. Other grids are dropped."),
            T("vdb_resample", "Resample to Voxel Size", 0, "Resample to the NIMBUS voxel size / quality. "
              "Off keeps the original resolution."),
        ], hide="{ srctype != vdb }", open=True),
    ])

    formation = FOLDER("tab_formation", "03 Formation", [
        R("profile", "Vertical Profile", [(0, 1), (1, 1)],
          "Density over normalised height (rise axis for smoke) across the source bounds."),
        SUB("fold_cloud", "Cloud", [
            F("coverage", "Coverage", 1.0, 0, 1, "Fraction of the source covered by cloud (macro-noise threshold)."),
            F("base_flatten", "Base Flattening", 0.3, 0, 1, "Cuts the lower part of the formation into a flat cloud base."),
            F("variation", "Density Variation", 0.15, 0, 1, "Internal density variation from the meso band."),
            F("cavities", "Internal Cavities", 0.0, 0, 1, "Hollows driven by meso-noise peaks."),
            T("puff_enable", "Puffs", 1, "Adds large cauliflower domes: spheres scattered on the upper surface "
              "and unioned with the source (primitive and geometry sources)."),
            I("puff_count", "Puff Count", 40, 1, 400, "Number of puff spheres before top-bias culling.",
              disable="{ puff_enable == 0 }"),
            F("puff_min", "Puff Min Size", 0.1, 0.01, 1, "Smallest puff radius as a fraction of the source's mean size.",
              disable="{ puff_enable == 0 }"),
            F("puff_max", "Puff Max Size", 0.28, 0.01, 1, "Largest puff radius as a fraction of the source's mean size.",
              disable="{ puff_enable == 0 }"),
            F("puff_top", "Top Bias", 0.75, 0, 1, "Keeps puffs on the upper part of the formation (cumulus towers).",
              disable="{ puff_enable == 0 }"),
        ], hide="{ atype != cloud }", open=True),
        SUB("fold_fog", "Fog / Haze", [
            F("ground_y", "Ground Level", 0.0, -100, 100, "Height where the vertical falloff starts."),
            F("falloff_h", "Height Falloff (m)", 10.0, 0.01, 200, "Exponential density falloff height above ground."),
            F("patchiness", "Patchiness", 0.0, 0, 1, "Breaks the layer into pockets using the macro band."),
            F("layering", "Layering", 0.0, 0, 1, "Horizontal atmospheric layers."),
            F("layer_spacing", "Layer Spacing (m)", 5.0, 0.1, 100, "Vertical distance between layers.",
              hide="{ layering == 0 }"),
        ], hide="{ atype != fog atype != haze }", open=True),
        SUB("fold_smoke", "Smoke", [
            V("rise_dir", "Rise Direction", (0, 1, 0), -1, 1, "Direction the smoke rises and drifts along."),
            F("rise_speed", "Rise Speed (m/s)", 1.0, 0, 10, "Noise advection along the rise direction when animated."),
            F("expansion", "Expansion (m)", 2.0, 0, 20, "Extra radius gained from base to top."),
            F("dissipation", "Dissipation", 0.5, 0, 3, "Exponential density decay along the rise axis."),
            F("curl", "Curl", 0.5, 0, 2, "Extra domain warp on macro and meso bands."),
            F("stretch", "Vertical Stretch", 2.0, 0.1, 5, "Elongates noise features along the rise axis.",
              strict=(True, False)),
        ], hide="{ atype != smoke }", open=True),
    ])

    noise = FOLDER("tab_noise", "04 Noise", [
        LBL("lbl_noise", "Macro and meso displace the formation surface (metres). Micro erodes edges (0-1)."),
        noise_band(0, "Macro Structure", 1, 0, 2.5, 12.0, 3, 0, "Surface displacement in metres."),
        noise_band(1, "Meso Structure", 1, 3, 1.2, 4.0, 3, 0, "Surface displacement in metres (scaled by Detail)."),
        noise_band(2, "Micro Detail", 1, 0, 0.6, 1.0, 2, 4, "Erosion strength 0-1, applied only near edges."),
    ])

    density = FOLDER("tab_density", "05 Density", [
        F("gamma", "Density Contrast (Gamma)", 1.0, 0.1, 4, "Power applied to density before the multiplier.",
          strict=(True, False)),
        F("dmax", "Maximum Density", 10.0, 0, 50, "Clamp for the final density."),
        F("threshold", "Deactivate Below", 0.001, 0, 0.1,
          "Voxels at or below this fraction of Density are deactivated; empty topology is pruned. "
          "Relative so thin world-scale haze (density ~0.001/m) is not culled."),
        F("prune_tol", "Prune Tolerance", 0.0, 0, 0.1, "Tolerance for collapsing near-constant tiles."),
    ])

    masks = FOLDER("tab_masks", "06 Masks", [
        SUB("fold_hmask", "Height Mask", [
            T("hmask_enable", "Enable", 0, "Restrict density to a height range."),
            F("hmask_min", "Min Height", 0.0, -100, 100, "Bottom of the band.", disable="{ hmask_enable == 0 }"),
            F("hmask_max", "Max Height", 20.0, -100, 100, "Top of the band.", disable="{ hmask_enable == 0 }"),
            F("hmask_soft", "Softness (m)", 2.0, 0, 20, "Falloff at both ends.", disable="{ hmask_enable == 0 }"),
        ], open=True),
        SUB("fold_bmask", "Bounding Region", [
            T("bmask_enable", "Enable", 0, "Restrict density to a soft box region."),
            V("bmask_center", "Center", (0, 0, 0), -100, 100, "Region centre.", disable="{ bmask_enable == 0 }"),
            V("bmask_size", "Size", (50, 50, 50), 0, 200, "Region size.", disable="{ bmask_enable == 0 }"),
            F("bmask_soft", "Softness (m)", 5.0, 0, 50, "Inner falloff width.", disable="{ bmask_enable == 0 }"),
        ], open=True),
        SUB("fold_city", "City (Metropolaris 1.28)", [
            T("terrain_on", "Follow Terrain", 0, "Height falloff above the atmo_ground raster on input 3 instead of "
              "Ground Level; density below the ground is removed."),
            F("terrain_h", "Layer Thickness (m)", 50.0, 0.1, 500, "Height above the ground where the layer has faded "
              "out (with Follow Terrain).", disable="{ terrain_on == 0 }"),
            F("pool", "Pooling", 0.0, 0, 5, "Extra density where the atmo_pool raster on input 3 is high (low ground, "
              "water, streets).", disable="{ terrain_on == 0 }"),
            T("mask_on", "City Density Mask", 0, "Multiply density by the atmo_mask raster on input 3."),
            F("plume_fade", "Plume Fade", 0.0, 0, 4, "Density fades along each source curve (curveu) to nothing at "
              "its end; noise grows as it fades. 0: off."),
            T("lod_on", "LOD Band", 0, "Keep density between Band Near and Band Far metres from the camera path (the "
              "atmo_campath detail array on input 1), crossfaded over Band Overlap: one level-of-detail tier."),
            F("lod_near", "Band Near (m)", 0.0, 0, 5000, "Inner distance of the band (0: from the camera).",
              disable="{ lod_on == 0 }"),
            F("lod_far", "Band Far (m)", 300.0, 0, 5000, "Outer distance of the band.", disable="{ lod_on == 0 }"),
            F("lod_overlap", "Band Overlap (m)", 80.0, 0, 500, "Crossfade width at both ends.", disable="{ lod_on == 0 }"),
        ], open=True),
        SUB("fold_carve", "Carve (Input 2)", [
            T("carve_enable", "Enable", 1, "Soft-subtract density inside the geometry on input 2 (buildings, "
              "interiors, hero objects). No solver required."),
            F("carve_soft", "Carve Softness (m)", 1.0, 0.01, 20, "Distance over which density returns "
              "outside the carve geometry.", disable="{ carve_enable == 0 }"),
            T("carve_invert", "Invert (Inclusion)", 0, "Keep density only inside the carve geometry.",
              disable="{ carve_enable == 0 }"),
        ], open=True),
    ])

    anim_off = "{ anim_enable == 0 }"
    anim = FOLDER("tab_anim", "07 Animation", [
        I("anim_start", "Start Frame", 1, 1, 240, "Frame where animation time is zero.", disable=anim_off),
        F("time_scale", "Time Scale", 1.0, 0, 4, "Global animation speed.", disable=anim_off),
        F("time_offset", "Time Offset (s)", 0.0, -10, 10, "Shifts the animation in seconds.", disable=anim_off),
        V("wind_dir", "Wind Direction", (1, 0, 0), -1, 1, "Direction the formation drifts.", disable=anim_off),
        F("wind_speed", "Wind Speed (m/s)", 0.0, 0, 20, "Coherent translation of all noise bands.", disable=anim_off),
        T("out_vel", "Output Velocity (vel)", 0, "Adds a vel grid matching the procedural motion, for "
          "volume motion blur.", disable=anim_off),
        F("anim_time", "Animation Time", 0.0, 0, 10, "Internal. Driven by the Animate toggle."),
    ])
    ptl = list(anim.parmTemplates())
    ptl[-1].hide(True)
    anim = FOLDER("tab_anim", "07 Animation", ptl)

    opt = FOLDER("tab_opt", "08 Optimization", [
        F("voxelsize", "Voxel Size (m)", 0.25, 0.005, 10, "Base voxel size before the quality multiplier.",
          strict=(True, False)),
        M("quality_source", "Quality Source", [("auto", "Auto (viewport in UI, render in batch)"),
                                               ("viewport", "Viewport"), ("render", "Render")], 0,
          "Which quality level drives this cook. Set to Render before writing caches from the GUI."),
        F("quality_custom", "Custom Multiplier", 1.0, 0.1, 8, "Voxel size multiplier for Custom quality.",
          hide="{ quality_vp != custom quality_render != custom }"),
        SEP("sep_budget"),
        T("auto_budget", "Auto Resolution", 1, "If the estimate exceeds the budget, raise the voxel size "
          "instead of failing. Off: the cook stops with an error before allocating."),
        F("max_voxels", "Max Voxels (millions)", 50.0, 1, 500, "Dense-equivalent voxel budget (estimate)."),
        F("max_mem", "Max Memory (MB)", 2048.0, 64, 32768, "Upper-bound memory budget for the build grids."),
        I("max_dim", "Max Grid Dimension", 4096, 64, 16384, "Maximum voxels along any axis."),
    ])

    cache = FOLDER("tab_cache", "11 Cache", [
        M("cache_mode", "Mode", [("off", "Off (cook live)"), ("write", "Write (pass-through)"),
                                 ("read", "Read from Disk")], 0,
          "Read from Disk skips all generation and loads the VDB file."),
        S("cache_dir", "Directory", "$HIP/cache/nimbus", "Cache directory.", stype=hou.stringParmType.FileReference),
        S("cache_name", "Name", "$OS", "Cache file base name."),
        I("cache_ver", "Version", 1, 1, 20, "Cache version; bump instead of overwriting.", strict=(True, False)),
        T("cache_anim", "Animated Sequence", 0, "Write one VDB per frame."),
        I("cache_f1", "Start", 1, 1, 240, "First frame.", hide="{ cache_anim == 0 }", join=True),
        I("cache_f2", "End", 240, 1, 240, "Last frame.", hide="{ cache_anim == 0 }"),
        B("cache_save", "Save to Disk", "hou.phm().save_cache(kwargs)", "Write the render-quality output."),
        S("cache_file", "Resolved File", "", "Resolved cache file for the current frame."),
    ])
    cl = list(cache.parmTemplates())
    cf = cl[-1]
    cf.setDefaultExpression(("hou.phm().cache_path(hou.pwd())",))
    cf.setDefaultExpressionLanguage((PY,))
    cache = FOLDER("tab_cache", "11 Cache", cl)

    diag = FOLDER("tab_diag", "12 Diagnostics", [
        M("display", "Viewport Display", [("final", "Final VDB"), ("bbox", "Bounding Box"),
                                          ("source", "Source Geometry"), ("sdf", "Construction SDF"),
                                          ("topology", "Active Topology")], 0,
          "What the SOP displays. The render output (OUT_RENDER, used by the LOP) is always the final VDB."),
    ])

    for f in (main, source, formation, noise, density, masks, anim, opt, cache, diag):
        g.append(f)
    return g


# =========================================================================== SOP network
def wrangle(parent, name, code, cls=2, inputs=()):
    n = parent.createNode("attribwrangle", name)
    n.parm("class").set(cls)
    n.parm("snippet").set(code)
    for i, src in enumerate(inputs):
        n.setInput(i, src)
    return n


def switch(parent, name, inputs, expr):
    n = parent.createNode("switch", name)
    for i, src in enumerate(inputs):
        n.setInput(i, src)
    n.parm("input").setExpression(expr)
    return n


def build_sop_network(sub):
    ind = sub.indirectInputs()
    IN_SOURCE = sub.createNode("null", "IN_SOURCE")
    IN_SOURCE.setInput(0, ind[0])
    IN_CARVE = sub.createNode("null", "IN_CARVE")
    IN_CARVE.setInput(0, ind[1])
    IN_MASK = sub.createNode("null", "IN_MASK")  # 1.28: the city's 2D rasters (atmo_ground, atmo_mask, atmo_pool)
    IN_MASK.setInput(0, ind[2])
    EMPTY = sub.createNode("null", "EMPTY")

    # ---- procedural primitives (unit size, centred) ----
    box = sub.createNode("box", "P_BOX")
    sph = sub.createNode("sphere", "P_SPHERE")
    sph.parm("type").set("poly")
    sph.parm("freq").set(10)
    for c in "xyz":
        sph.parm("rad" + c).set(0.5)
    tube = sub.createNode("tube", "P_CYLINDER")
    tube.parm("type").set("poly")
    tube.parm("cap").set(1)
    tube.parm("rad1").set(0.5)
    tube.parm("rad2").set(0.5)
    tube.parm("height").set(1)
    tube.parm("cols").set(32)
    layer = sub.createNode("box", "P_LAYER")
    layer.parm("ty").set(0.5)
    hemi = wrangle(sub, "P_HEMISPHERE", "@P.y = max(@P.y, 0.0) * 2.0;", inputs=(sph,))
    scaled = switch(sub, "SCALED_SW", (box, sph, tube, layer, hemi),
                    'if(ch("../primshape")==0, 0, if(ch("../primshape")<=2, 1, '
                    'if(ch("../primshape")==3, 2, if(ch("../primshape")==5, 3, 4))))')
    xs = sub.createNode("xform", "XF_SCALE")
    xs.setInput(0, scaled)
    xs.parm("sx").setExpression('ch("../sizex")')
    xs.parm("sy").setExpression('if(ch("../primshape")==1, ch("../sizex"), ch("../sizey"))')
    xs.parm("sz").setExpression('if(ch("../primshape")==1, ch("../sizex"), ch("../sizez"))')
    # capsule from a unit polymesh sphere: rows spread evenly along the length so Bend can curve it
    cap_s = sub.createNode("sphere", "P_CAPSULE_SPHERE")
    cap_s.parm("type").set("polymesh")
    cap_s.parm("rows").set(48)
    cap_s.parm("cols").set(32)
    capsule = wrangle(sub, "P_CAPSULE", """
float r = min(chf("../sizex"), chf("../sizez")) * 0.5;
float half = max(chf("../sizey") * 0.5 - r, 0.0);
float ring = length(set(@P.x, 0.0, @P.z));
float yy = @P.y * 2.0 * (half + r);
float a = abs(yy) <= half ? 1.0 : sqrt(max(1.0 - pow((abs(yy) - half) / r, 2.0), 0.0));
if (ring > 1e-6) { @P.x *= r * a / ring; @P.z *= r * a / ring; }
@P.y = yy;
""", inputs=(cap_s,))
    bounds = sub.createNode("bound", "P_BOUNDS")
    bounds.setInput(0, IN_SOURCE)
    allsw = switch(sub, "PRIM_SW", (xs, capsule, bounds),
                   'if(ch("../primshape")==4, 1, if(ch("../primshape")==7, 2, 0))')
    taper = wrangle(sub, "TAPER", """
float tp = chf("../taper");
vector bend = chv("../bend");
if (tp != 0 || length(bend) > 0) {
    vector mn, mx; getbbox(0, mn, mx);
    vector c = (mn + mx) * 0.5;
    float h = (mx.y > mn.y) ? (@P.y - mn.y) / (mx.y - mn.y) : 0.0;
    float s = max(1.0 - tp * h, 0.01);
    @P.x = c.x + (@P.x - c.x) * s;
    @P.z = c.z + (@P.z - c.z) * s;
    @P += bend * h * h;  // parabolic bend: offset in metres at the top
}
""", inputs=(allsw,))
    place = sub.createNode("xform", "XF_PLACE")
    place.setInput(0, taper)
    for c in "xyz":
        place.parm("t" + c).setExpression('ch("../t%s")' % c)
        place.parm("r" + c).setExpression('ch("../r%s")' % c)

    # ---- geometry, curves, points, vdb ----
    unpack = sub.createNode("unpack", "G_UNPACK")
    unpack.setInput(0, IN_SOURCE)
    conv = sub.createNode("convert", "G_CONVERT")
    conv.setInput(0, unpack)
    res = sub.createNode("resample", "C_RESAMPLE")
    res.setInput(0, IN_SOURCE)
    res.parm("dolength").set(1)
    res.parm("length").setExpression('ch("../curve_spacing")')
    res.parm("docurveuattr").set(1)
    cps = wrangle(sub, "C_PSCALE", (
        'float v = rand(@primnum * 13.17 + chi("../seed") * 0.731);\n'
        'f@pscale = max(chf("../curve_radius") * chramp("../curve_radiusramp", f@curveu)\n'
        '         * (1.0 + chf("../curve_var") * (2.0 * v - 1.0)), 0.0);'), inputs=(res,))
    pts = wrangle(sub, "PT_PREP", (
        'float ps = haspointattrib(0, "pscale") ? point(0, "pscale", @ptnum) : 1.0;\n'
        'f@pscale = ps * chf("../pt_radius");'), inputs=(IN_SOURCE,))
    vconv = sub.createNode("convertvdb", "V_CONVERT")
    vconv.setInput(0, IN_SOURCE)
    vconv.parm("conversion").set("vdb")
    vblast = sub.createNode("blast", "V_KEEP")
    vblast.setInput(0, vconv)
    vblast.parm("group").set('@name=`chs("../vdb_field")`')
    vblast.parm("grouptype").set("prims")
    vblast.parm("negate").set(1)
    vname = wrangle(sub, "V_NAME", 's@name = "density";', cls=1, inputs=(vblast,))

    src_sw = switch(sub, "SRC_SW", (place, conv, cps, pts, vname), 'ch("../srctype")')

    # ---- budget: decides voxel size before any allocation ----
    budget = sub.createNode("python", "BUDGET")
    budget.setInput(0, src_sw)
    budget.parm("python").set("node = hou.pwd()\nnode.parent().hdaModule().budget_cook(node)\n")

    # ---- construction SDF per source type ----
    spoly = sub.createNode("vdbfrompolygons", "S_POLY")
    spoly.setInput(0, budget)
    spoly.parm("voxelsize").setExpression(VS)
    spoly.parm("builddistance").set(1)
    spoly.parm("distancename").set("surface")
    spoly.parm("buildfog").set(0)
    spoly.parm("useworldspaceunits").set(1)
    spoly.parm("exteriorband").setExpression(PAD)
    spoly.parm("interiorband").setExpression(PAD)
    spoly.parm("fillinterior").setExpression('ch("../geomethod")==0 || ch("../srctype")==0')
    spoly.parm("unsigneddist").setExpression('ch("../unsigned") && ch("../srctype")==1')
    spart = sub.createNode("vdbfromparticles", "S_PARTICLES")
    spart.setInput(0, budget)
    spart.parm("voxelsize").setExpression(VS)
    spart.parm("builddistance").set(1)
    spart.parm("distancename").set("surface")
    spart.parm("buildfog").set(0)
    spart.parm("useworldspaceunits").set(1)
    spart.parm("bandwidth").setExpression(PAD)
    sfill = sub.createNode("vdbactivate", "S_PARTICLES_FILL")
    sfill.setInput(0, spart)
    sfill.parm("regiontype1").set(5)
    vres = sub.createNode("vdbresample", "V_RESAMPLE")
    vres.setInput(0, budget)
    vres.parm("mode").set("voxelsizeonly")
    vres.parm("voxelsize").setExpression(VS)
    vres_sw = switch(sub, "V_RES_SW", (budget, vres), 'ch("../vdb_resample")')
    # cloud puffs: sphere SDFs on the upper surface, unioned with the base SDF
    scat = sub.createNode("scatter::2.0", "PUFF_SCATTER")
    scat.setInput(0, budget)
    scat.parm("npts").setExpression('ch("../puff_count")')
    scat.parm("seed").setExpression('ch("../seed")')
    ppts = wrangle(sub, "PUFF_PSCALE", """
vector mn, mx; getbbox(0, mn, mx);
vector c = (mn + mx) * 0.5;
float msize = (mx.x - mn.x + mx.y - mn.y + mx.z - mn.z) / 3.0;
float h = (mx.y > mn.y) ? (@P.y - mn.y) / (mx.y - mn.y) : 1.0;
float r = rand(@ptnum * 3.17 + chi("../seed") * 0.37);
if (rand(@ptnum * 7.31 + 1.3) > lerp(1.0, smooth(0.2, 0.9, h), chf("../puff_top"))) removepoint(0, @ptnum);
f@pscale = fit01(r * r, chf("../puff_min"), chf("../puff_max")) * msize;
@P -= normalize(@P - c) * f@pscale * 0.35;  // embed so domes grow out of the body
""", inputs=(scat,))
    psdf = sub.createNode("vdbfromparticles", "PUFF_SDF")
    psdf.setInput(0, ppts)
    psdf.parm("voxelsize").setExpression(VS)
    psdf.parm("builddistance").set(1)
    psdf.parm("distancename").set("surface")
    psdf.parm("buildfog").set(0)
    psdf.parm("useworldspaceunits").set(1)
    psdf.parm("bandwidth").setExpression(PAD)
    pfill = sub.createNode("vdbactivate", "PUFF_FILL")
    pfill.setInput(0, psdf)
    pfill.parm("regiontype1").set(5)
    punion = sub.createNode("vdbcombine", "PUFF_UNION")
    punion.setInput(0, spoly)
    punion.setInput(1, pfill)
    punion.parm("operation").set("sdfunion")
    poly_sw = switch(sub, "PUFF_SW", (spoly, punion),
                     'ch("../puff_enable") && ch("../atype")==0 && ch("../srctype")<=1 && npoints("../BUDGET") > 0')
    sdf_sw = switch(sub, "SDF_SW", (poly_sw, sfill, vres_sw),
                    'if(ch("../srctype")<=1, 0, if(ch("../srctype")<=3, 1, 2))')

    # ---- sparse fog carrier: tight SDF topology, background 0 ----
    grid = sub.createNode("vdb", "C_GRID")
    grid.parm("voxelsize").setExpression(VS)
    grid.parm("name1").set("density")
    grid.parm("class1").set("fog volume")
    grid.parm("vdbvis1").set("smoke")
    act = sub.createNode("vdbactivate", "C_ACTIVATE")
    act.setInput(0, grid)
    act.setInput(1, sdf_sw)
    act.parm("regiontype1").set(3)
    act.parm("usevdb").set(1)
    carrier = switch(sub, "CARRIER_SW", (act, sdf_sw), 'ch("../srctype")==4')

    # ---- carve SDF ----
    cun = sub.createNode("unpack", "K_UNPACK")
    cun.setInput(0, IN_CARVE)
    ccv = sub.createNode("convert", "K_CONVERT")
    ccv.setInput(0, cun)
    csdf = sub.createNode("vdbfrompolygons", "K_SDF")
    csdf.setInput(0, ccv)
    csdf.parm("voxelsize").setExpression(VS)
    csdf.parm("distancename").set("carve")
    csdf.parm("useworldspaceunits").set(1)
    csdf.parm("exteriorband").setExpression('ch("../carve_soft") + 2 * ' + VS)
    csdf.parm("interiorband").setExpression('2 * ' + VS)
    carve_sw = switch(sub, "CARVE_SW", (EMPTY, csdf),
                      'ch("../carve_enable") && npoints("../IN_CARVE") > 0')

    # ---- shaping kernel ----
    shape = sub.createNode("volumewrangle", "SHAPE")
    shape.setInput(0, carrier)
    shape.setInput(1, sdf_sw)
    k_merge = sub.createNode("merge", "CARVE_MASK")
    k_merge.setInput(0, carve_sw)
    k_merge.setInput(1, IN_MASK)
    shape.setInput(2, k_merge)
    shape.setInput(3, budget)
    shape.parm("group").set("@name=density")
    shape.parm("snippet").set(read("src", "atmosphere", "atmosphere_shape.vfl"))

    clean = sub.createNode("vdbactivate", "CLEAN")
    clean.setInput(0, shape)
    clean.parm("regiontype1").set(4)
    clean.parm("bgtolerance").setExpression('ch("../threshold") * ch("../density")')
    clean.parm("prune").set(1)
    clean.parm("tolerance").setExpression('ch("../prune_tol")')

    # ---- optional velocity ----
    vgrid = sub.createNode("vdb", "VEL_GRID")
    vgrid.parm("voxelsize").setExpression(VS)
    vgrid.parm("name1").set("vel")
    vgrid.parm("type1").set("vecfloat")
    vgrid.parm("class1").set("unknown")
    vact = sub.createNode("vdbactivate", "VEL_ACTIVATE")
    vact.setInput(0, vgrid)
    vact.setInput(1, clean)
    vact.parm("regiontype1").set(3)
    vact.parm("usevdb").set(1)
    vw = sub.createNode("volumewrangle", "VEL_SET")
    vw.setInput(0, vact)
    vw.parm("group").set("@name=vel")
    vw.parm("snippet").set(
        'vector wind = normalize(chv("../wind_dir") + {1e-6, 0, 0}) * chf("../wind_speed");\n'
        'vector axis = normalize(chv("../rise_dir") + {0, 1e-6, 0});\n'
        'v@vel = (wind + (chi("../atype") == 2 ? axis * chf("../rise_speed") : {0, 0, 0}))\n'
        '      * chf("../time_scale") * chi("../anim_enable");')
    vmerge = sub.createNode("merge", "VEL_MERGE")
    vmerge.setInput(0, clean)
    vmerge.setInput(1, vw)
    vel_sw = switch(sub, "VEL_SW", (clean, vmerge), 'ch("../out_vel")')


    cache = sub.createNode("filecache::2.0", "CACHE")
    cache.setInput(0, vel_sw)
    cache.parm("filemethod").set("explicit")
    cache.parm("loadfromdiskonsave").set(0)  # the asset owns load mode (cache_mode); it is locked
    cache.parm("file").set('`chs("../cache_file")`')
    cache.parm("loadfromdisk").setExpression('ch("../cache_mode")==2')
    cache.parm("timedependent").setExpression('ch("../cache_anim")')
    cache.parm("trange").setExpression('ch("../cache_anim")')
    cache.parm("f1").setExpression('ch("../cache_f1")')
    cache.parm("f2").setExpression('ch("../cache_f2")')
    out_sw = switch(sub, "CACHE_SW", (vel_sw, cache), 'ch("../cache_mode") > 0')
    out_render = sub.createNode("null", "OUT_RENDER")
    out_render.setInput(0, out_sw)
    # diagnostics branch: kept off the render chain so its detail attribs never reach USD
    diag = wrangle(sub, "DIAG", (
        'float act = 0, mem = 0;\n'
        'for (int i = 0; i < nprimitives(0); i++) {\n'
        '    act += float(primintrinsic(0, "activevoxelcount", i));\n'
        '    mem += float(primintrinsic(0, "memoryusage", i));\n'
        '}\n'
        'f@nimbus_active_voxels = act;\n'
        'f@nimbus_memory_bytes = mem;\n'
        'f@nimbus_voxelsize = detail(1, "nimbus_voxelsize", 0);\n'
        'f@nimbus_dense_est = detail(1, "nimbus_dense_est", 0);\n'
        's@nimbus_quality = detail(1, "nimbus_quality", 0);'), cls=0, inputs=(out_render, budget))

    # ---- viewport display variants ----
    bbox = wrangle(sub, "VIS_BBOX", (
        'vector mn, mx; getbbox(0, mn, mx);\n'
        'int p[];\n'
        'for (int i = 0; i < 8; i++)\n'
        '    append(p, addpoint(0, set(i & 1 ? mx.x : mn.x, i & 2 ? mx.y : mn.y, i & 4 ? mx.z : mn.z)));\n'
        'int e[] = {0,1, 2,3, 4,5, 6,7, 0,2, 1,3, 4,6, 5,7, 0,4, 1,5, 2,6, 3,7};\n'
        'for (int i = 0; i < 24; i += 2) addprim(0, "polyline", p[e[i]], p[e[i + 1]]);\n'
        'for (int i = 0; i < nprimitives(0); i++) removeprim(0, i, 1);'), cls=0, inputs=(out_render,))
    topo = sub.createNode("vdbvisualizetree", "VIS_TOPOLOGY")
    topo.setInput(0, out_render)
    display = switch(sub, "DISPLAY", (out_render, bbox, src_sw, sdf_sw, topo), 'ch("../display")')
    output = sub.createNode("output", "OUTPUT")
    output.setInput(0, display)
    output.setDisplayFlag(True)
    output.setRenderFlag(True)
    sub.layoutChildren()


def build_layer_asset(hda_path, type_name):
    """Build the layer SOP asset into hda_path (beside the definitions already in it) and install it."""
    geo = hou.node("/obj").createNode("geo", "atmolayer_build")
    sub = geo.createNode("subnet", "atmolayer")
    build_sop_network(sub)
    hda = sub.createDigitalAsset(name=type_name, hda_file_name=hda_path, description="Metropolaris Atmosphere Layer",
                                 min_num_inputs=0, max_num_inputs=3)
    d = hda.type().definition()
    d.setParmTemplateGroup(sop_interface())
    d.addSection("PythonModule", read("src", "atmosphere", "atmosphere_core.py"))
    d.setExtraFileOption("PythonModule/IsPython", True)
    # internal: a shelf tool without a network context keeps it out of the Tab menu (the city node instances it)
    d.addSection("Tools.shelf", '<?xml version="1.0" encoding="UTF-8"?>\n<shelfDocument>\n'
                 '  <tool name="$HDA_DEFAULT_TOOL" label="$HDA_LABEL" icon="$HDA_ICON">\n'
                 '    <script scriptType="python"><![CDATA[import soptoolutils\n'
                 'soptoolutils.genericTool(kwargs, \'$HDA_NAME\')]]></script>\n  </tool>\n</shelfDocument>\n')
    d.setIcon("SOP_cloud")
    d.setComment("Metropolaris atmosphere layer (NIMBUS v0.1.0 chain)")
    d.save(hda_path)
    geo.destroy()
    hou.hda.installFile(hda_path, change_oplibraries_file=False)
    return hou.nodeType(hou.sopNodeTypeCategory(), type_name).definition()
