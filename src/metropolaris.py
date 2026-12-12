"""Metropolaris city generator. Embedded as the HDA PythonModule.

Everything except cook(), publish() and features_from_sop() is pure pxr and
runs in any hython/usd python. Stage space: metres, Y up, east = +X, north = -Z.
"""
import bisect
import collections
import csv
import heapq
import fnmatch
import hashlib
import json
import math
import os
import random
import re
import time
import zlib

import numpy as np

from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdRender, UsdShade, UsdUtils, UsdVol, Vt

WGS84_A, WGS84_E2 = 6378137.0, 0.00669437999014
LANE_WIDTH = 3.25
PARKING_WIDTH = 2.25
PARKING_PITCH = 6.5
PARKING_START = 10.0
PARKING_CLASSES = {"secondary", "tertiary", "residential"}
ROAD_WIDTHS = {"motorway": 14, "trunk": 14, "primary": 13, "secondary": 11, "tertiary": 11,
               "residential": 11, "unclassified": 6.5, "living_street": 6.5, "motorway_link": 6.5,
               "trunk_link": 6.5, "cycleway": 2, "service": 6.5, "footway": 3, "pedestrian": 4, "steps": 2, "path": 2}
ROAD_CLASSES = ("primary", "secondary", "tertiary", "residential", "service")  # 1.15 Road Draw menu, widest first
ROAD_KINDS = ("street", "bridge", "underpass", "highway", "rail")  # 1.21 Blueprint: stored and drawn; decks still come from level; 1.37 rail: a railway, built as a rail feature
SITE_KEYS = ("boundary", "water", "protected", "entries", "cameras")  # 1.21 Blueprint Site stage (authored["site"])
SITE_FILL_KEYS = ("cell", "cells", "areas", "shapes", "lakes", "parks", "plan", "cuts")  # 1.21 Blueprint: boundary, custom shapes; 1.22 lakes, parks; 1.34 cuts
FILL_CELL = 100.0  # metres: default size of a boundary cell (and of the Grid Snap grid)
FAMILIES = ["block", "setback", "tower"]
# unit-space tiers per family: (width fraction, y0, y1)
TIERS = {"block": [(1, 0, 1)],
         "setback": [(1, 0, .45), (.8, .45, .8), (.55, .8, 1)],
         "tower": [(1, 0, .12), (.6, .12, .92), (.7, .92, .96), (.08, .96, 1)],
         "house": [(1, 0, .62), (.74, .62, 1)],
         "factory": [(1, 0, .7), (.16, .7, 1, .3, .3)],  # chimney: (width, y0, y1, offset x, offset z)
         "barn": [(1, 0, .75), (.6, .75, 1)]}
# window bands per family: (width fraction, y0, y1)
# Area types. color: plan/ground code. keep: share of lots built. fp: building footprint share of the lot.
# h: height range, as a fraction of Max Height when rel else metres. fam: box families. lib: kit buildings allowed.
# win: window bands. trees: (min, max) trees on lots left empty.
ZONES = {
    "skyscraper": dict(color=(.85, .15, .35), keep=1.0, fp=1.0, h=(.55, 1.0), rel=True, fam=("tower",), lib=True, win=True, trees=(0, 0)),
    "commercial": dict(color=(.2, .5, .95), keep=1.0, fp=1.0, h=(.2, .5), rel=True, fam=("setback", "block"), lib=True, win=True, trees=(0, 0)),
    "residential": dict(color=(.95, .85, .3), keep=1.0, fp=.95, h=(.1, .28), rel=True, fam=("block", "setback"), lib=True, win=True, trees=(0, 0)),
    "suburban": dict(color=(.95, .7, .45), keep=.6, fp=.55, h=(7, 10), rel=False, fam=("house",), lib=False, win=False, trees=(1, 3)),
    "industrial": dict(color=(.55, .35, .75), keep=.85, fp=1.0, h=(10, 20), rel=False, fam=("factory",), lib=False, win=False, trees=(0, 0)),
    "park": dict(color=(.15, .65, .25), keep=0.0, fp=1.0, h=(0, 0), rel=False, fam=("block",), lib=False, win=False, trees=(3, 6)),
    "farm": dict(color=(.7, .6, .3), keep=.12, fp=.6, h=(5, 9), rel=False, fam=("barn",), lib=False, win=False, trees=(0, 0)),
}
BANDS = {"block": (1, .05, .95), "setback": (1, .05, .42), "tower": (.6, .15, .9)}
# look: sun intensity, sun colour, sun elevation, sky intensity, sky colour, sign emission, window emission
LOOKS = {"day": (4.0, (1, .95, .86), 50, .9, (.55, .72, 1), .3, 0.0),
         "dusk": (1.0, (1, .5, .25), 4, .25, (.35, .42, .75), 6.0, 3.0),  # 1.24: low warm sun, blue sky, lights on
         "night": (.04, (.6, .7, 1), 35, .04, (.08, .12, .3), 10.0, 5.0),
         "haze": (3.0, (1, .6, .3), 10, .7, (1, .62, .35), 1.0, .5),
         "clay": (4.0, (1, 1, 1), 50, .9, (.8, .85, 1), 0.0, 0.0),
         "plan": (4.0, (1, 1, 1), 50, 1.1, (.9, .92, 1), 0.0, 0.0)}
# material: base colour, roughness, metalness, emission colour, emission source (None/"sign"/"window")
MATS = {"concrete": ((.55, .54, .52), .8, 0, None, None), "grass": ((.16, .36, .12), .95, 0, None, None),
        "sand": ((.76, .68, .48), .95, 0, None, None),  # 1.36 a shore's beach
        "ballast": ((.36, .34, .32), .98, 0, None, None),  # 1.37 a railway's stone bed
        "metal": ((.4, .42, .45), .35, 1, None, None),
        "glass": ((.05, .07, .1), .1, 0, (1, .78, .45), "window"),
        "road": ((.08, .08, .09), .7, 0, None, None),
        "ground": ((.2, .2, .19), .9, 0, None, None),
        "water": ((.02, .05, .07), .05, 0, None, None),
        "sign_a": ((.02, .02, .02), .4, 0, (.1, .9, 1), "sign"),
        "sign_b": ((.02, .02, .02), .4, 0, (1, .1, .7), "sign"),
        "foliage": ((.08, .35, .1), .9, 0, None, None),
        "paint": ((.85, .85, .8), .5, 0, None, None),
        "lamp": ((.9, .9, .85), .3, 0, (1, .82, .55), "window"),
        "car_0": ((.55, .04, .04), .25, .6, None, None), "car_1": ((.85, .85, .85), .25, .6, None, None),
        "car_2": ((.04, .04, .05), .25, .6, None, None), "car_3": ((.08, .18, .5), .25, .6, None, None),
        "tyre": ((.02, .02, .02), .8, 0, None, None),
        "cloth_0": ((.12, .14, .25), .8, 0, None, None), "cloth_1": ((.45, .08, .08), .8, 0, None, None),
        "cloth_2": ((.28, .28, .28), .8, 0, None, None), "skin": ((.6, .45, .35), .6, 0, None, None),
        "hydrant": ((.7, .05, .05), .5, 0, None, None), "bin": ((.05, .2, .1), .6, 0, None, None),
        "wood": ((.35, .22, .12), .8, 0, None, None), "trashbag": ((.02, .02, .02), .4, 0, None, None),
        "iron": ((.1, .1, .1), .6, .8, None, None), "tactile": ((.85, .68, .1), .7, 0, None, None),
        "cabinet": ((.33, .38, .36), .5, .3, None, None), "signal": ((.02, .02, .02), .4, 0, (1, .25, .1), "sign"),
        "glass_dark": ((.05, .07, .1), .1, 0, None, None), "stone": ((.66, .62, .56), .75, 0, None, None),
        "flower": ((.82, .3, .45), .6, 0, None, None),  # 1.37 Vegetation proxies
        "shop": ((.12, .14, .15), .1, 0, (1, .85, .6), "window"),
        "awning_0": ((.55, .08, .06), .8, 0, None, None), "awning_1": ((.08, .32, .18), .8, 0, None, None),
        "awning_2": ((.1, .12, .32), .8, 0, None, None),
        "grime": ((.2, .18, .14), .95, 0, None, None), "patch": ((.14, .14, .15), .8, 0, None, None),
        "oil": ((.02, .02, .02), .15, 0, None, None), "puddle": ((.03, .04, .05), .02, 0, None, None),
        "poster_0": ((.85, .45, .1), .6, 0, None, None), "poster_1": ((.15, .55, .75), .6, 0, None, None),
        "signplate": ((.05, .3, .15), .4, 0, None, None)}
# facade modules per style: floor height, glass share of a floor, fin spacing (0: none), fin material,
# ledge every n floors (0: none), share of balcony columns, shopfront chance on street-front buildings
FACADE = {"skyscraper": dict(fh=4.0, glass=.72, fin=3.0, fin_mat="metal", ledge=0, balc=0, shop=.4),
          "commercial": dict(fh=4.0, glass=.55, fin=6.0, fin_mat="trim", ledge=1, balc=0, shop=.9),
          "residential": dict(fh=3.2, glass=.42, fin=0, fin_mat="trim", ledge=2, balc=.5, shop=.35)}
FAMILY_STYLE = {"tower": "skyscraper", "setback": "commercial", "block": "residential"}
# Regional identity. walls: placeholder wall colours in shot looks (Zone Plan keeps the zone code); trim, roof:
# colours of trim pieces and roofs; front, depth: lot size multipliers; zones: ZONES overrides; facade: FACADE
# overrides per style; extras: regional pieces (tanks: rooftop water tanks; escapes: fire escapes; mansard: zinc
# roof with dormers; blades: vertical blade signs; ac: wall-hung air conditioners); roof_units: rooftop units on;
# age: multiplier on Weathering (grime, streaks, road patches).
REGIONS = {
    "generic": dict(),
    "manhattan": dict(
        walls=[(.42, .2, .15), (.52, .28, .2), (.62, .56, .47), (.34, .3, .28)], trim=(.72, .68, .6),
        zones=dict(skyscraper=dict(fam=("setback", "tower")), commercial=dict(fam=("setback", "block"))),
        facade=dict(residential=dict(glass=.35, fin=4.5, ledge=1, balc=0, shop=.6),
                    commercial=dict(glass=.45, fin=3.5), skyscraper=dict(glass=.55, fin=2.5, fin_mat="trim")),
        extras=("tanks", "escapes"), age=1.3),
    "tokyo": dict(
        walls=[(.82, .82, .8), (.72, .74, .76), (.86, .83, .76), (.6, .62, .66)], trim=(.55, .57, .6), front=.55, depth=.85,
        facade=dict(residential=dict(fh=3.0, glass=.4, balc=.8, shop=.7), commercial=dict(fh=3.6, glass=.6, fin=0, ledge=0, shop=1.0),
                    skyscraper=dict(fin=4.0)),
        extras=("blades", "ac", "overhead"), age=.8),
    "paris": dict(
        walls=[(.86, .8, .68), (.82, .76, .63), (.88, .84, .74), (.8, .74, .6)], trim=(.9, .87, .78), roof=(.3, .33, .38), front=.75,
        zones=dict(commercial=dict(h=(20, 24), rel=False, fam=("block",)), residential=dict(h=(17, 22), rel=False, fam=("block",))),
        facade=dict(residential=dict(fh=3.4, glass=.5, fin=3.0, fin_mat="trim", ledge=1, balc=0, shop=.6, rows=(1, 4)),
                    commercial=dict(fh=3.6, glass=.5, fin=3.0, fin_mat="trim", ledge=1, shop=1.0, rows=(1, 4))),
        extras=("mansard",), roof_units=False, age=1.2),
    "gulf": dict(
        walls=[(.9, .9, .88), (.84, .8, .7), (.78, .74, .66)], trim=(.85, .85, .85), front=1.3, depth=1.2,
        zones=dict(skyscraper=dict(h=(.6, 1.0))),
        facade=dict(skyscraper=dict(glass=.88, fin=2.0), commercial=dict(glass=.75, fin=3.0, fin_mat="metal", ledge=0),
                    residential=dict(glass=.5, balc=.3)), age=.35),
}
# street life per area type, per 100 m of sidewalk (parked: per 100 m of curb, props: chance per shopfront).
# wear: multiplier on Weathering; litter: pieces per 100 m of sidewalk (Micro-Details).
STREET = {
    "skyscraper": dict(furn=4, trees=4, parked=0, people=14, props=.3, poles=0, boxes=1.0, wear=.5, litter=4),
    "commercial": dict(furn=5, trees=5, parked=6, people=10, props=.6, poles=0, boxes=1.2, wear=1.0, litter=8),
    "residential": dict(furn=2, trees=7, parked=8, people=3, props=.2, poles=0, boxes=1.5, wear=1.0, litter=3),
    "suburban": dict(furn=.5, trees=6, parked=3, people=.6, props=0, poles=1, boxes=.3, wear=.6, litter=.5),
    "industrial": dict(furn=1, trees=1, parked=4, people=.5, props=.8, poles=1, boxes=.8, wear=1.6, litter=6),
    "park": dict(furn=3, trees=8, parked=0, people=2, props=0, poles=0, boxes=0, wear=.6, litter=2),
    "farm": dict(furn=0, trees=2, parked=0, people=0, props=0, poles=1, boxes=0, wear=.8, litter=0),
}
VAR_DISTRICTS = tuple(z for z, d in ZONES.items() if d["keep"] > 0)  # 1.33 Variation: the districts that get buildings (not parks)


def density_of(P, zone, zn):
    """1.33: the share of a district's lots that are built: its own Density (Variation tab) once it differs from the district's
    built-in value, else the zone's `keep` (Zone Rules, presets), times the overall Density. 1 or more builds every lot."""
    own = P.get("var_%s_density" % zone)
    own = zn["keep"] if own is None or abs(float(own) - ZONES[zone]["keep"]) < 1e-9 else float(own)
    return own * float(P["density"])


def scatter_variation(P, group, iid):
    """1.33 Variation: (scale (x, y, z), yaw, pitch, roll in radians) of one street instance of `group`. One stream per instance
    with a fixed number of draws, so a range never moves another channel."""
    k = "var_%s_" % group
    rng = random.Random("%s:var:%s:%s" % (P[k + "seed"], group, iid))
    u = [rng.random() for _ in range(7)]
    lerp = lambda lo, hi, x: float(P[k + lo]) + (float(P[k + hi]) - float(P[k + lo])) * x
    if P[k + "uniform"]:
        s = lerp("smin", "smax", u[0])
        scale = (s, s, s)
    else:
        scale = (lerp("sxmin", "sxmax", u[1]), lerp("symin", "symax", u[2]), lerp("szmin", "szmax", u[3]))
    return (scale, *(math.radians(lerp(a + "min", a + "max", x)) for a, x in (("yaw", u[4]), ("pitch", u[5]), ("roll", u[6]))))


def vary_scatter(out, P):
    """1.33 Variation: scale and rotate the instances of every Randomize-d group of the street layers `out` in place. An item gets
    a sixth element (pitch, roll) when it leans (_instancer composes it)."""
    for g in VAR_SCATTER:
        if not P["var_%s_rand" % g]:
            continue
        items = []
        for it in out[g]:
            (sx, sy, sz), yaw, pitch, roll = scatter_variation(P, g, it[0])
            new = (it[0], it[1], it[2], it[3] + yaw, (it[4][0] * sx, it[4][1] * sy, it[4][2] * sz))
            items.append(new + ((pitch, roll),) if pitch or roll else new)
        out[g] = items


def lot_yaw_fit(lot_w, lot_d, bw, bd, theta):
    """1.33 Variation: the largest scale (at most 1) at which a bw x bd building, turned by theta radians about the centre of a
    lot_w x lot_d lot, keeps all four corners inside the lot rectangle."""
    c, s = abs(math.cos(theta)), abs(math.sin(theta))
    ex, ez = bw / 2 * c + bd / 2 * s, bw / 2 * s + bd / 2 * c  # half extents of the turned building in the lot's own axes
    return min(1.0, (lot_w / 2) / ex if ex > 1e-9 else 1.0, (lot_d / 2) / ez if ez > 1e-9 else 1.0)


def turn_lot(l, lot_w, lot_d, theta):
    """1.33 Variation: lot `l` (c, t, n, w, d) turned by theta radians about its centre, front still towards its street side,
    then shrunk by lot_yaw_fit so the building stays inside its lot_w x lot_d lot. A custom shape (poly) is not turned."""
    if "poly" in l or not theta:
        return l
    c, s = math.cos(theta), math.sin(theta)
    k = lot_yaw_fit(lot_w, lot_d, l["w"], l["d"], theta)
    return dict(l, t=(l["t"][0] * c - l["t"][1] * s, l["t"][0] * s + l["t"][1] * c),
                n=(l["n"][0] * c - l["n"][1] * s, l["n"][0] * s + l["n"][1] * c), w=l["w"] * k, d=l["d"] * k)


def vary_lot(P, zone, rid, l, l0):
    """1.33 Variation: the district's height mode (Zone default keeps the lot's height; Fixed = Min; Random between Min and Max)
    and turn for lot `l` of the lot `l0`, each from the district's own seed and the lot's own draw."""
    seed = P["var_%s_seed" % zone]
    mode = P["var_%s_hmode" % zone]
    lo, hi = sorted((float(P["var_%s_hmin" % zone]), float(P["var_%s_hmax" % zone])))
    if mode == "fixed":
        l["h"] = float(P["var_%s_hmin" % zone])
    elif mode == "random":
        l["h"] = lo + (hi - lo) * _rand(seed, "varh" + rid)
    yaw = float(P["var_%s_yaw" % zone])
    return turn_lot(l, l0["w"], l0["d"], math.radians(yaw) * (2 * _rand(seed, "vary" + rid) - 1)) if yaw > 0 else l


# camera distance (m) beyond which a layer is not generated, when a detail camera is set
LOD_DIST = dict(lights=2500, furniture=400, trees=1800, vehicles=900, people=350, rooftop=1000, props=300,
                facade=1200, roaddetail=300, utilities=1500, signals=1200, cables=800, weathering=900, micro=300,
                promenade=1500, paint=700, rails=800, vegetation=900, keyzones=1200)  # 1.39 keyzones: every Key Zone layer (decals too); 1.37 vegetation: every Planting layer; 1.23 11 Dress: lamps, benches and a railing along the water; 1.36 paint: the viewport stripes; 1.37 rails: a railway's sleepers
DEFAULTS = dict(city_root="/World/City", tile_size=250.0, seed_layout=1, level_height=8.0, road_width=11.0,
                sidewalk=3.0, deck_thickness=1.0, support_spacing=30.0, lot_frontage=26.0, lot_depth=28.0,
                lot_rows=6, lot_method="frontage", lay_facades=0, region="generic", min_height=12.0, max_height=120.0, skyline_radius=180.0, seed_massing=1,
                infill=1, lay_roads=1, road_wear=.25, road_damage=0., road_tracks=0., road_wet=0., road_scan="", view_paint=0, lay_rails=0, rail_spacing=.6, lay_lights=1, lay_furniture=1, lay_trees=1, lay_vehicles=1, lay_people=1,
                lay_rooftop=1, lay_props=1, dens_vehicles=1.0, dens_people=1.0, dens_trees=1.0, dens_furniture=1.0,
                terrain_relief=0.0, terrain_scale=900.0, seed_terrain=1, lay_water=0, water_level=8.0,
                lay_utilities=0, lay_roaddetail=0, lay_weathering=0, weather_amount=.5, seed_weather=1, lay_micro=0, atmo_sky=0, atmo_fog=0, fog_visibility=6000.0, fog_height=250.0, fog_color=(.85, .88, .92),
                light_spacing=35.0, lod_camera="", lod_scale=1.0, props_lib=(), roof_lib=(), zone_mode="off", zone_tint=1, zone_colors={}, zone_cell=(200.0, 160.0), core_size=.2,
                suburb_ring=.15, farm_ring=.15, park_amount=.12, industrial_amount=.12, zone_noise=.35, seed_zone=1, library=(), bank=(), library_detail="full", heroes=(), edits_enable=1, suppress_ids="", signs=1, seed_dressing=1, window_occupancy=0.5, look="day",
                sign_intensity=1.0, look_on=1, dress_ads=1.0, tiles_loaded="*", models=(), street_lib={},
                cam_on=0, cam_prim="", cam_frame=None, cam_frustum=1, cam_margin=.1, cam_behind="keep", cam_behind_keep=.25,
                cam_distcull=0, cam_maxdist=3000.0, cam_density=0, cam_dnear=300.0, cam_dfar=2000.0, cam_dmin=.2, cam_seed=1,
                lod_on=0, lod_by="distance", lod_d1=250.0, lod_d2=600.0, lod_d3=1500.0, lod_s1=.3, lod_s2=.1, lod_s3=.03,
                lodg_on=1, lodg_1=50, lodg_2=20, lodg_proxy="boxes", lodg_3=5, lodg_min=12, lod_dir="", lod_primvar=0, display="instances",
                lib_fill=0, view_proxy="off", view_pct=1.0, merge_on=0, aov_ids=0, aov_light=0, lot_cover=0.0, parcel_fill=0, park_density=0.0, bank_margin=0.0,
                authored="", rules_zones="", bp_preview="",
                fill_on=0, fill_density=40.0, fill_min=10.0, fill_max=40.0, fill_gap=4.0, seed_fill=1, fill_shapes=0.0,
                lay_promenade=0, promenade_spacing=25.0, dress_curb=0.0,  # 1.23 11 Dress
                grass_tex=0, grass_tile=4.0, plantings=[], kzones=[], kz_decal_dir="",  # 1.37 Vegetation, 1.39 Key Zones (zone dicts: KZ_ZONE keys + id + layers): off in the pure API
                grass_a="", grass_b="", grass_res="2k", grass_scan=1.0, grass_moss=.35, grass_moss_size=14.0,  # 1.38 scanned lawn
                veg_m_density=1.0, veg_m_scale=1.0, veg_m_seed=0,  # 1.38 master defaults of every green area (an area's own values win)
                deploy="off", deploy_assets=[],  # 1.27 Deploy: off = the blocking city
                # 1.28 Atmosphere (read by the atmosphere node, ATMO_ONLY): off in the pure API
                atmo_on=0, atmo_intensity=1.0, atmo_quality="preview", atmo_animate=0, atmo_wind_dir=0.0,
                atmo_wind_speed=3.0, atmo_turbulence=.5,
                density=1.0)  # 1.33: the overall Density (Arch / Density tab); each district's own is var_<district>_density
DEFAULTS.update({"var_%s_density" % z: ZONES[z]["keep"] for z in VAR_DISTRICTS})
for _z in VAR_DISTRICTS:  # 1.33 Variation: height mode (zone = the district's own heights), Min / Max, turn in degrees, seed
    _lo, _hi = (v * DEFAULTS["max_height"] for v in ZONES[_z]["h"]) if ZONES[_z]["rel"] else ZONES[_z]["h"]
    DEFAULTS.update({"var_%s_hmode" % _z: "zone", "var_%s_hmin" % _z: float(_lo), "var_%s_hmax" % _z: float(_hi),
                     "var_%s_yaw" % _z: 0.0, "var_%s_seed" % _z: 1})
VAR_SCATTER = ("trees", "furniture", "vehicles", "people", "lights")  # 1.33 Variation: the street layers with scale and rotation settings
VAR_SCATTER_KEYS = ("rand", "uniform", "smin", "smax", "sxmin", "sxmax", "symin", "symax", "szmin", "szmax", "yawmin", "yawmax",
                    "pitchmin", "pitchmax", "rollmin", "rollmax", "seed")
for _g in VAR_SCATTER:  # Randomize off, scale 1, rotation 0: the pure API places the street layers as before
    DEFAULTS.update({"var_%s_%s" % (_g, k): 0 if k == "rand" else 1 if k in ("uniform", "seed") else 1.0 if k[0] == "s" else 0.0
                     for k in VAR_SCATTER_KEYS})  # k[0] == "s": the scale ranges (seed and uniform are matched first)

# ---------------------------------------------------------------- sources
def _m_per_deg(lat0):
    """Metres per degree of (longitude, latitude) on the WGS84 ellipsoid at lat0."""
    s = 1 - WGS84_E2 * math.sin(math.radians(lat0)) ** 2
    k = math.pi / 180 * WGS84_A
    return k / math.sqrt(s) * math.cos(math.radians(lat0)), k * (1 - WGS84_E2) / s ** 1.5


def project(lon, lat, origin):
    # shortcut: local tangent scaling about the origin, mm-level over ~1 km; use PROJ/UTM for city-scale extents
    ke, kn = _m_per_deg(origin[1])
    return (lon - origin[0]) * ke, (lat - origin[1]) * kn


def unproject(e, n, origin):
    ke, kn = _m_per_deg(origin[1])
    return origin[0] + e / ke, origin[1] + n / kn


def _num(v):
    """OSM-style number: 12, "12", "12 m". None when it does not parse."""
    try:
        return float(str(v).split()[0])
    except (ValueError, IndexError):
        return None


def _rand(seed, key):
    """Stable 0..1 value for (seed, id). Much cheaper than seeding a random.Random per lot."""
    return int.from_bytes(hashlib.blake2b(("%s:%s" % (seed, key)).encode(), digest_size=4).digest(), "big") / 4294967296.0


_LIB_CACHE, _FIT_CACHE = {}, {}


def load_library(csv_path, kits, max_tris, role="Building", min_size=.5):
    """Buildings from a kit index CSV (kit, asset, width_m, height_m, depth_m, triangles, usd, scatter_role).

    Assets are Y-up, metres, pivot bottom-centre of the world-aligned envelope, so the CSV dimensions are enough
    to place them without opening any USD file. csv_path may also be a folder of building USDs (e.g. exported by the
    Metropolaris Building SOP): each file is opened once to measure it, and the folder name is the kit."""
    folder = os.path.isdir(csv_path)
    if not folder and not os.path.isfile(csv_path):
        raise ValueError("Model library: CSV or folder not found: %r" % csv_path)
    usds = sorted(f for f in os.listdir(csv_path) if f.lower().endswith((".usd", ".usda", ".usdc"))) if folder else ()
    key = (csv_path, max([os.path.getmtime(os.path.join(csv_path, f)) for f in usds] + [os.path.getmtime(csv_path)]), kits, max_tris, role,
           min_size)
    if key in _LIB_CACHE:
        return _LIB_CACHE[key]
    stems = {os.path.splitext(f)[0].lower(): f for f in usds}
    usds = [f for f in usds if not os.path.splitext(f)[0].lower().endswith(LOD_SUFFIX)]  # levels, not models
    base, want, out, missing = csv_path if folder else os.path.dirname(csv_path), set() if folder else set(kits.split()), [], 0
    with (open(os.devnull) if folder else open(csv_path, encoding="utf-8", newline="")) as fh:
        for r in (_index_folder(csv_path, usds) if folder else csv.DictReader(fh)):
            if r.get("scatter_role") != role or (want and r["kit"] not in want) or float(r["triangles"]) > max_tris:
                continue
            f = os.path.join(base, r["usd"]).replace("\\", "/")
            w, h, d = float(r["width_m"]), float(r["height_m"]), float(r["depth_m"])
            if min(w, h, d) < min_size:
                continue
            if not os.path.isfile(f):
                missing += 1
                continue
            lods = ([stems.get(os.path.splitext(r["usd"])[0].lower() + s) for s in LOD_SUFFIX] if folder else
                    [r.get(c) for c in ("lod1_usd", "lod2_usd", "proxy_usd")])  # hand-made levels, optional
            out.append(dict(name=_legal(r["kit"] + "_" + r["asset"]), file=f, w=w, h=h, d=d,
                            lw=math.log(w), lh=math.log(h), ld=math.log(d), tris=int(float(r["triangles"])),
                            lods=tuple(os.path.join(base, x).replace("\\", "/") if x else "" for x in lods)))
    if not out and role == "Building":
        raise ValueError("Model library: no buildings for kits %r under %d triangles (%d files missing)" % (kits, max_tris, missing))
    out.sort(key=lambda m: m["name"])
    if len(_LIB_CACHE) > 8:
        _LIB_CACHE.clear()
    _LIB_CACHE[key] = out
    return out


BANK_TYPES = ("tower", "setback", "block", "house", "factory", "barn")  # building types of the districts (ZONES fam)


def load_bank(rows, max_tris=10 ** 9):
    """Building Bank: library models tagged with the district and building type they serve.
    rows: dict(file, zone="any", type="any", weight=1.0, lods=(lod1, lod2, proxy)). file is a USD file, a folder of them
    or a file pattern such as $HIP/buildings/gen_0*.usd (folders are indexed once, as by load_library). Row LOD files
    apply to a single-file row; folders use the <asset>_lod1 / _lod2 / _proxy files."""
    out = []
    for n, row in enumerate(rows, 1):
        zone, typ = row.get("zone", "any"), row.get("type", "any")
        if zone != "any" and zone not in ZONES or typ != "any" and typ not in BANK_TYPES:
            raise ValueError("Building Bank row %d: unknown district %r or building type %r" % (n, zone, typ))
        src = os.path.normpath(row["file"])
        folder, pat = (src, "*") if os.path.isdir(src) else os.path.split(src)
        if not os.path.isdir(folder):
            raise ValueError("Building Bank row %d: folder not found: %r" % (n, folder))
        ms = [m for m in load_library(folder, "", max_tris) if fnmatch.fnmatch(os.path.basename(m["file"]).lower(), pat.lower())]
        if not ms:
            raise ValueError("Building Bank row %d: no building matches %r (under %d triangles)" % (n, row["file"], max_tris))
        lods = (tuple(row.get("lods", ())) + ("", "", ""))[:3]
        for m in ms:
            out.append(dict(m, name="bank%d_%s" % (n, m["name"]), zone=zone, type=typ, weight=float(row.get("weight", 1.0)),
                            lods=tuple(a or b for a, b in zip(lods, m["lods"])) if len(ms) == 1 else m["lods"]))
    return out


# ---- tagged assets: an asset's tags say what it is, and so where the city places it (1.8)
# Each rule: tag words -> ("building", district, building type) or ("street", prototype kind). The first rule that
# matches an asset's tags wins, so "tower office" is a skyscraper. The first word of a rule is its canonical tag.
TAG_RULES = (
    (("skyscraper", "tower", "highrise", "skyline"), ("building", "skyscraper", "tower")),
    (("office", "offices"), ("building", "commercial", "setback")),
    (("commercial", "shop", "store", "retail", "mall", "market"), ("building", "commercial", "any")),
    (("residential", "apartment", "apartments", "flat", "flats", "condo", "tenement"), ("building", "residential", "any")),
    (("house", "houses", "home", "villa", "cottage", "bungalow", "suburban"), ("building", "suburban", "house")),
    (("factory", "warehouse", "industrial", "workshop", "hangar", "depot"), ("building", "industrial", "factory")),
    (("barn", "farm", "silo", "farmhouse", "stable"), ("building", "farm", "barn")),
    (("tree", "trees", "palm", "bush", "shrub", "conifer", "pine", "oak", "birch", "vegetation", "plant"), ("street", "tree")),
    (("car", "cars", "truck", "bus", "van", "taxi", "vehicle", "vehicles", "suv", "sedan"), ("street", "car")),
    (("person", "people", "pedestrian", "human", "character", "man", "woman", "crowd"), ("street", "person")),
    (("bench", "benches"), ("street", "bench")),
    (("bin", "trashcan", "garbage", "dumpster", "litterbin"), ("street", "bin")),
    (("hydrant",), ("street", "hydrant")),
    (("streetlight", "lamppost", "streetlamp", "lamp"), ("street", "light")),
    (("props", "prop", "crate", "barrier", "bag", "trashbag", "tyre", "tire", "barrel", "pallet", "cone", "box"), ("street", "props")),
)
STREET_KINDS = ("tree", "car", "person", "bench", "bin", "hydrant", "light", "props")
LIB_YAW = math.pi / 2  # library assets face +Z; the placeholder cars and light arms point along +X


def tag_words(text):
    """Lower-case words of a name or path: split on non-letters and camelCase, digits dropped."""
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", str(text))
    return [w for w in re.split(r"[^a-zA-Z]+", text.lower()) if w]


def asset_role(tags):
    """What tags make an asset: ("building", district, type), ("street", kind) or None."""
    tags = set(tags)
    return next((role for words, role in TAG_RULES if tags & set(words)), None)


def suggest_tags(path, name=""):
    """Canonical tags read from an asset's name, file name and its two parent folders (e.g. Trees/oak_02.usd -> tree)."""
    parts = os.path.normpath(str(path)).replace("\\", "/").split("/")
    words = set(tag_words(name) + [w for p in parts[-3:] for w in tag_words(os.path.splitext(p)[0])])
    return sorted(ws[0] for ws, _ in TAG_RULES if words & set(ws))


def tagged_entries(library_json="", path=""):
    """(file, tags) of tagged assets: the Asset Library file (tags + category) and/or a folder (tags from the file and
    folder names, plus an optional tags.json {relative file: [tags]}) or a CSV with columns usd (or file) and tags."""
    out = []
    if library_json and os.path.isfile(library_json):
        try:
            with open(library_json, encoding="utf-8") as fh:
                data = json.load(fh)
            for a in data.get("assets", ()):
                tags = [str(t).lower() for t in a.get("tags", ())] + tag_words(a.get("category", ""))
                extra = {k: a[k] for k in ("frontage", "corner", "entrance") if a.get(k)}  # 1.23 Blueprint Assets
                out.append((a["file"], tags, extra) if extra else (a["file"], tags))
        except (ValueError, KeyError, TypeError, OSError):
            pass  # a broken library places nothing; the panel moves it aside when it opens
    if path and os.path.isdir(path):
        extra = {}
        if os.path.isfile(os.path.join(path, "tags.json")):
            with open(os.path.join(path, "tags.json"), encoding="utf-8") as fh:
                extra = {k.replace("\\", "/").lower(): v for k, v in json.load(fh).items()}
        for root_, dirs, files in os.walk(path):
            dirs.sort()
            for f in sorted(files):
                if f.lower().endswith((".usd", ".usda", ".usdc")) and not os.path.splitext(f)[0].lower().endswith(LOD_SUFFIX):
                    full = os.path.join(root_, f).replace("\\", "/")
                    rel = os.path.relpath(full, path).replace("\\", "/").lower()
                    out.append((full, suggest_tags(rel) + [str(t).lower() for t in extra.get(rel, extra.get(f.lower(), ()))]))
    elif path and os.path.isfile(path):
        with open(path, encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                f = r.get("usd") or r.get("file")
                if f:
                    full = os.path.join(os.path.dirname(path), f).replace("\\", "/")
                    tags = tag_words(r.get("tags", "")) or suggest_tags(f, r.get("asset", ""))
                    out.append((full, tags))
    elif path:
        raise ValueError("Tagged assets: folder or CSV not found: %r" % path)
    return out


def load_tagged(entries, max_tris=10 ** 9, prop_max_tris=10 ** 9):
    """Tagged entries (file, tags[, extra]) -> (bank models with tag=True for the districts, {street kind: [models]}).
    Files that are missing, too heavy or untagged are skipped. extra (1.23): frontage, corner, entrance of the Asset
    Library, kept on the building models."""
    bank, street, seen = [], {}, set()
    for n, e in enumerate(entries, 1):
        f, tags, extra = e[0], e[1], (e[2] if len(e) > 2 else {})
        role = asset_role(tags)
        f = os.path.normpath(f)
        if role is None or f.lower() in seen or not os.path.isfile(f):
            continue
        seen.add(f.lower())
        try:
            ms = [m for m in load_library(os.path.dirname(f), "", max_tris if role[0] == "building" else prop_max_tris,
                                          min_size=.5 if role[0] == "building" else .01)
                  if os.path.normcase(os.path.normpath(m["file"])) == os.path.normcase(f)]
        except ValueError:
            continue
        for m in ms:
            if role[0] == "building":
                bank.append(dict(m, name="tag%d_%s" % (n, m["name"]), zone=role[1], type=role[2], weight=1.0, tag=True,
                                 tags=sorted({str(t).lower() for t in tags}),  # 1.23: palettes pick by tag
                                 **{k: (float(v) if k == "frontage" else v) for k, v in extra.items()}))
            else:
                street.setdefault(role[1], []).append(dict(m, name="tag%d_%s" % (n, m["name"])))
    return bank, street


# ---- 1.27 Deploy: the Asset Library's assets placed in their districts, from a snapshot of the Library kept in the scene
_LIBMOD = []


def library_module():
    """src/metropolaris_library.py as its own module: imported beside this file, or (in the HDA) made from the source
    the build embeds as _LIBRARY_SRC. Both define load_library, so they never share one namespace."""
    if not _LIBMOD:
        src = globals().get("_LIBRARY_SRC")
        if src is None:
            import metropolaris_library as mod
        else:
            import types
            mod = types.ModuleType("metropolaris_library")
            exec(compile(src, "metropolaris_library.py", "exec"), mod.__dict__)
        _LIBMOD.append(mod)
    return _LIBMOD[0]


def deploy_snapshot(data, max_tris=10 ** 9, prop_max_tris=10 ** 9):
    """The placeable assets of a Library (its dict) with what placing them needs: file, name, district ('street' for
    Street Dressing), type (a district's type, a street kind, 'tree' for park; None for a building without a type),
    w, h, d, tris, lods, and frontage / corner / entrance when set. Other, older categories, Street Dressing without a
    kind and files that do not load are left out."""
    ml = library_module()
    out = []
    for a in data.get("assets", ()):
        where, typ = ml.asset_placement(a)
        building = where not in (None, "street", "park", "keyzone")
        f = os.path.normpath(str(a.get("file", "")))
        if where is None or (typ is None and not building) or not os.path.isfile(f):
            continue
        try:
            ms = [m for m in load_library(os.path.dirname(f), "", max_tris if building else prop_max_tris,
                                          min_size=.5 if building else .01)
                  if os.path.normcase(os.path.normpath(m["file"])) == os.path.normcase(f)]
        except ValueError:
            continue
        tags = {str(t).lower() for t in a.get("tags", ())}
        atmo = {"atmo": "smoke"} if "smoke" in tags else {"atmo": "steam"} if "steam" in tags else {}  # 1.28 emitters
        if "landmark" in tags:
            atmo["landmark"] = True  # 1.30: a landmark asset is never proxied in the viewport
        for m in ms:
            out.append(dict({k: a[k] for k in ("frontage", "corner", "entrance") if a.get(k)}, **atmo, asset=str(a.get("name") or ""), file=m["file"], name=m["name"],
                            district=where, type=typ, w=m["w"], h=m["h"], d=m["d"], tris=m["tris"], lods=list(m["lods"])))
    return out


def snapshot_key(data):
    """A digest of where a Library's assets go (file, placement, frontage, corner, entrance): it differs from the
    scene's deploy_key once the Library changed since Deploy."""
    ml = library_module()
    rows = sorted(json.dumps([a.get("file"), ml.asset_placement(a)] + [a.get(k) for k in ("frontage", "corner", "entrance")])
                  for a in data.get("assets", ()))
    return hashlib.sha1("\n".join(rows).encode("utf-8")).hexdigest()


def deploy_models(snapshot):
    """A Deploy snapshot -> (bank: building models of their district and family (office = setback; a building without
    a type serves any), street: {kind: [models]} plus 'park_tree' for park assets, missing: files not on this PC)."""
    ml = library_module()
    bank, street, missing = [], {}, []
    for n, e in enumerate(snapshot, 1):
        if not os.path.isfile(e["file"]):
            missing.append(e["file"])
            continue
        m = dict(name=_legal("dep%d_%s" % (n, e["name"])), lib=_legal(e.get("asset") or e["name"]), file=e["file"], w=e["w"], h=e["h"], d=e["d"], lw=math.log(e["w"]),
                 lh=math.log(e["h"]), ld=math.log(e["d"]), tris=e["tris"], lods=tuple(e["lods"]))
        if e.get("atmo"):
            m["atmo"] = e["atmo"]  # 1.28: an asset tagged smoke or steam emits (atmo_sources)
        if e.get("landmark"):
            m["landmark"] = True
        if e["district"] == "street":
            street.setdefault(e["type"], []).append(m)
        elif e["district"] == "park":  # 1.37: park_<type>: the Vegetation layers of that type (park_tree: also the old park trees)
            street.setdefault("park_" + (e.get("type") or "tree"), []).append(m)
        elif e["district"] == "keyzone":  # 1.39: kz_<target>: what a Key Zone layer's `type:<target>` token draws from
            street.setdefault("kz_" + (e.get("type") or "terrain"), []).append(m)
        else:
            m.update({k: (float(e[k]) if k == "frontage" else e[k]) for k in ("frontage", "corner", "entrance") if e.get(k)})
            bank.append(dict(m, zone=e["district"], type=ml.FAMILY_OF_TYPE.get(e["type"], e["type"]) if e["type"] else "any",
                             weight=1.0, tag=True))
    return bank, street, missing


def deploy_press(node, mode=None):
    """The Deploy button: snapshots the Asset Library into the node (deploy_assets, deploy_key) and sets Deploy to
    `mode` (Match when it was Blocking), in one undo step. Returns the number of assets deployed."""
    import hou
    data = library_module().load_library()
    snap = deploy_snapshot(data)  # 1.29: no triangle limit: an asset the artist put in the Library is deployed (Max Triangles only filters the older CSV / tagged paths)
    mode = mode or (node.parm("deploy").evalAsString() if node.parm("deploy").evalAsString() != "off" else "match")
    with hou.undos.group("Metropolaris Deploy"):
        node.parm("deploy_assets").set(json.dumps(snap))
        node.parm("deploy_key").set(snapshot_key(data))
        node.parm("deploy").set(mode)
    return len(snap)


def edited_ids(A):
    """1.27: ids of the buildings an artist edited one by one (Edit Building, Demolish, Lock or Pin, a building's own
    Lookdev, an override): Refill never re-cuts their street span. Stamps are not lots: refill_lots skips the spans
    under their footprints."""
    return (set(A.get("edit", {})) | set(A.get("demolished", ())) | set(A.get("locked", {})) | set(A.get("overrides", {}))
            | {k[4:] for k in A.get("lookdev", {}) if k.startswith("lot:")})


def refill_span(lots, pool, seed, span):
    """1.27 Refill: the lots of one street span (consecutive, one district) re-cut to the assets' own footprints.
    pool: [(index, model)] with fit_view sizes. Assets are drawn by the span's own random stream and packed along the
    front line of the lots, 2 m apart, from 1 m before the first lot's edge to 1 m beyond the last; when the drawn one
    would overrun, the narrowest that fits, else the span ends. New lots: id <span>_fNN, the asset's w, d, h, refill =
    its index (placed at scale 1)."""
    # shortcut: one straight front line along the first lot's tangent; curved streets would need the line's arc length
    t, n = lots[0]["t"], lots[0]["n"]
    o = (lots[0]["c"][0] - n[0] * lots[0]["d"] / 2, lots[0]["c"][1] - n[1] * lots[0]["d"] / 2)
    us = [((l["c"][0] - o[0]) * t[0] + (l["c"][1] - o[1]) * t[1], l["w"]) for l in lots]
    u, hi = min(a - w / 2 for a, w in us) - 1.0, max(a + w / 2 for a, w in us) + 1.0
    rng = random.Random("%s:refill:%s" % (seed, span))
    out = []
    while True:
        i, m = pool[rng.randrange(len(pool))]
        if u + m["w"] > hi:
            fits = [(mm["w"], ii, mm) for ii, mm in pool if u + mm["w"] <= hi]
            if not fits:
                break
            _, i, m = min(fits, key=lambda f: (f[0], f[1]))
        cu = u + m["w"] / 2
        c = (o[0] + t[0] * cu + n[0] * m["d"] / 2, o[1] + t[1] * cu + n[1] * m["d"] / 2)
        fam = m["type"] if m["type"] in FAMILIES or m["type"] in BANK_TYPES else "block"
        out.append(dict(id="%s_f%02d" % (span, len(out)), c=c, t=t, n=n, w=m["w"], d=m["d"], h=m["h"],
                        box=_corners(c, t, m["w"], m["d"]), row=lots[0]["row"], side=lots[0]["side"], road=lots[0].get("road"),
                        span=span, zone=lots[0]["zone"], fam=fam, family=fam if fam in FAMILIES else "block", refill=i))
        u += m["w"] + 2.0
    return out


def refill_lots(lots, rpool, edited, stamp_boxes, seed):
    """1.27 Refill of a city's lots: each street span (lots with `span`, of a district in rpool {district: [(index,
    model)]}) is re-cut by refill_span, part by part (consecutive lots of one district, each its own stream; new ids
    count along the span). A span holding an edited id or under a stamp footprint (stamp_boxes) keeps its lots, and so
    does a part no asset fits, so no edit is lost or moved and no building disappears. Other lots pass through."""
    runs, drop, recut = {}, set(), []
    for l in lots:  # Blueprint fill and parcel lots have no span: they get Match
        if l.get("span") and l.get("zone") in rpool:
            runs.setdefault(l["span"], []).append(l)
    for span, ls in sorted(runs.items()):
        if any(l["id"] in edited for l in ls) or any(_overlap(l["box"], b) for l in ls for b in stamp_boxes):
            continue
        ls.sort(key=lambda l: int(l["id"].rsplit("_", 1)[1]))
        parts = [[ls[0]]]  # a yard or a district border splits a span
        for a_, b_ in zip(ls, ls[1:]):
            if b_["zone"] == a_["zone"] and int(b_["id"].rsplit("_", 1)[1]) == int(a_["id"].rsplit("_", 1)[1]) + 1:
                parts[-1].append(b_)
            else:
                parts.append([b_])
        made = []
        for pi, part in enumerate(parts):
            new = refill_span(part, rpool[part[0]["zone"]], seed, span if pi == 0 else "%s/%d" % (span, pi))
            if new:
                made += [dict(l_, id="%s_f%02d" % (span, len(made) + k_), span=span) for k_, l_ in enumerate(new)]
                drop |= {l["id"] for l in part}
        recut += made
    return [l for l in lots if l["id"] not in drop] + recut


_SUMMARY = {}


def library_summary():
    """1.27: the live Asset Library's snapshot key and its placeable assets per district ({district: n}; park counts
    the park trees), read again only when library.json changes (its mtime). For the Deploy info line and the legend."""
    ml = library_module()
    path = ml.library_file()
    stamp = (path, os.path.getmtime(path) if os.path.isfile(path) else None)
    if _SUMMARY.get("stamp") != stamp:
        data = ml.load_library() if stamp[1] else ml.empty_library()
        counts = {}
        for where, _ in map(ml.asset_placement, data["assets"]):
            if where in ZONES:
                counts[where] = counts.get(where, 0) + 1
        _SUMMARY.update(stamp=stamp, key=snapshot_key(data) if stamp[1] else "", counts=counts)
    return _SUMMARY


def deploy_status(node):
    """The Deploy info line: the assets in the scene's snapshot and whether the Library changed since Deploy."""
    try:
        snap = json.loads(node.evalParm("deploy_assets") or "[]")
        n, gone = len(snap), sum(not os.path.isfile(e["file"]) for e in snap)
        mode = node.parm("deploy").evalAsString()
        changed = node.evalParm("deploy_key") and library_summary()["key"] != node.evalParm("deploy_key")
        head = "Blocking (%d assets deployed, not shown)" % n if mode == "off" and n else (
            "Not deployed: the city shows blocking" if mode == "off" else "%d assets deployed (%s)" % (n, mode.title()))
        ix = lot_index(node.evalParm("city_root"))
        bare = mode != "off" and ix and len(ix["zone"]) and not any(ix["zone"])
        return head + (", %d not found on this computer" % gone if gone else "") + (
            ", Library changed since Deploy" if changed else "") + (
            ", no districts in this city: nothing placed (Districts > Zoning)" if bare else "")
    except Exception as e:  # an info line never breaks the parameter pane
        return "Deploy info unavailable: %s" % e


def legend_rows(zones, colors, library_counts):
    """1.27 colour legend: one row per district present in `zones` (the lot index's zone list, one entry per building),
    in ZONES order: dict(zone, color (r, g, b) from `colors` or ZONES, buildings, assets (library_counts {district: n}))."""
    n = {}
    for z in zones:
        n[z] = n.get(z, 0) + 1
    return [dict(zone=z, color=tuple(colors.get(z, ZONES[z]["color"])), buildings=n[z], assets=int(library_counts.get(z, 0)))
            for z in ZONES if n.get(z)]


_LEGEND_HTML = {}


def legend_html(node):
    """1.27: the colour legend of a city node (mockup B): swatch, district, tag, buildings, Library assets (green when
    there are some, amber at 0: those buildings stay blocking). Colours from the node's zone_color_*; '' before the
    first build. Rebuilt only when the build (lot index serial), the colours or the Library change."""
    root = node.evalParm("city_root").rstrip("/")
    ix = lot_index(root)
    if not ix:
        return ""
    colors = {z: tuple(node.parmTuple("zone_color_" + z).eval()) for z in ZONES if node.parmTuple("zone_color_" + z)}
    lib, mode, snap = library_summary(), node.parm("deploy").evalAsString(), node.evalParm("deploy_assets")
    key = (root, ix["serial"], id(ix), tuple(sorted(colors.items())), lib["stamp"], mode, snap)
    if _LEGEND_HTML.get(node.path(), (None,))[0] != key:
        zones = [z for z, g in zip(ix["zone"], ix["gone"]) if not g and z in ZONES]
        counts = lib["counts"]
        if mode != "off":  # deployed: the snapshot's assets this computer has
            counts = {}
            for e in json.loads(snap or "[]"):
                if e.get("district") in ZONES and os.path.isfile(e["file"]):
                    counts[e["district"]] = counts.get(e["district"], 0) + 1
        rows = []
        for r in legend_rows(zones, colors, counts):
            hexc = "#%02x%02x%02x" % tuple(int(round(min(max(c, 0.0), 1.0) * 255)) for c in r["color"])
            rows.append('<tr><td bgcolor="%s">&nbsp;&nbsp;&nbsp;&nbsp;</td><td>%s</td><td><i>%s</i></td>'
                        '<td align="right">%d</td><td align="right"><font color="%s">%d</font></td></tr>'
                        % (hexc, r["zone"].title(), r["zone"], r["buildings"], "#5fd35f" if r["assets"] else "#e0a030",
                           r["assets"]))
        html = ('<table cellspacing="2" cellpadding="1" style="color:#e6e6e6; background-color:#222222">'
                '<tr><th></th><th align="left">District</th><th align="left">Tag</th><th align="right">Buildings</th>'
                '<th align="right">Assets</th></tr>%s</table>' % "".join(rows)) if rows else ""
        _LEGEND_HTML[node.path()] = (key, html)
    return _LEGEND_HTML[node.path()][1]


def _index_folder(folder, usds):
    """Library rows for a folder of building USDs: bounds and triangles measured from each file."""
    bc = UsdGeom.BBoxCache(Usd.TimeCode.Default(), ["default", "render"])
    for f in usds:
        s = Usd.Stage.Open(os.path.join(folder, f))
        if not s:
            continue
        sz = bc.ComputeWorldBound(s.GetPseudoRoot()).ComputeAlignedRange().GetSize()
        tris = sum(int(sum(c) - 2 * len(c)) for c in (UsdGeom.Mesh(p).GetFaceVertexCountsAttr().Get() for p in s.Traverse()
                                                      if p.IsA(UsdGeom.Mesh)) if c)
        bc.Clear()
        yield dict(kit=os.path.basename(folder.rstrip("/\\")), asset=os.path.splitext(f)[0], width_m=sz[0], height_m=sz[1],
                   depth_m=sz[2], triangles=tris, usd=f, scatter_role="Building")


def _fit(lib, libkey, l, seed):
    """Index of the library building that best fits lot l, or None. Matches the target height and the lot
    footprint with a uniform scale kept near 1; ties are broken by a stable per-lot hash for variety, in proportion to
    each model's weight (Building Bank rows; library models weigh 1, weight 0 is never picked)."""
    k = (libkey, l["id"], round(l["h"], 2), round(l["w"], 2), round(l["d"], 2), seed)
    if k in _FIT_CACHE:
        return _FIT_CACHE[k]
    lh, lw, ld = math.log(l["h"]), math.log(l["w"]), math.log(l["d"])
    best = []
    for i, m in enumerate(lib):
        ls = min(lw - m["lw"], ld - m["ld"])  # log of the uniform scale that fits the lot
        err = abs(m["lh"] + ls - lh)  # log height error
        if err < .8 and -1.2 < ls < 1.1 and m.get("weight", 1.0) > 0:
            best.append((err + .35 * abs(ls), i))
    pick = heapq.nsmallest(3, best)
    res = None
    if pick:  # equal weights give the same pick as before: index = floor(u * n)
        wt = [lib[i].get("weight", 1.0) for _, i in pick]
        u, acc = _rand(seed, l["id"]) * sum(wt), 0.0
        res = pick[-1][1]
        for w_, (_, i) in zip(wt, pick):
            acc += w_
            if u < acc:
                res = i
                break
    if len(_FIT_CACHE) > 200000:
        _FIT_CACHE.clear()
    _FIT_CACHE[k] = res
    return res


def _vnoise(x, z, seed):
    """Smooth 0..1 value noise."""
    ix, iz = math.floor(x), math.floor(z)
    fx, fz = x - ix, z - iz
    fx, fz = fx * fx * (3 - 2 * fx), fz * fz * (3 - 2 * fz)
    a, b, c, d = (_rand(seed, "n%d,%d" % (ix + i, iz + j)) for i, j in ((0, 0), (1, 0), (0, 1), (1, 1)))
    return (a + (b - a) * fx) * (1 - fz) + (c + (d - c) * fx) * fz


def _terrain(P):
    """Ground height h(x, z) in metres, 0..Terrain Relief: a sum of seeded plane waves (smooth, so a linear mesh
    and 10 m road pieces follow it within centimetres). Works on floats and numpy arrays. None when flat."""
    relief, scale = P["terrain_relief"], max(P["terrain_scale"], 1.0)
    if relief <= 0:
        return None
    rnd = random.Random("terrain:%s" % P["seed_terrain"])
    waves = []
    for f in (1.0, 1.7, 2.9, 4.3, 6.1):
        a = rnd.uniform(0, math.pi)
        waves.append((math.cos(a) * f * 2 * math.pi / scale, math.sin(a) * f * 2 * math.pi / scale, rnd.uniform(0, 6.283), 1 / f))
    norm = sum(w[3] for w in waves)

    def h(x, z):
        sin = np.sin if isinstance(x, np.ndarray) else math.sin  # per-vertex calls: math is ~20x faster on floats
        s = sum(amp * sin(kx * x + kz * z + ph) for kx, kz, ph, amp in waves)
        return relief * (.5 + .5 * s / norm)
    return h


def _pip(xs, zs, ring):
    """Vectorized point in polygon: boolean array for numpy coordinates xs, zs."""
    inside = np.zeros(xs.shape, bool)
    for i in range(len(ring)):
        (ax, az), (bx, bz) = ring[i - 1], ring[i]
        if az == bz:
            continue
        hit = ((az > zs) != (bz > zs)) & (xs < (bx - ax) * (zs - az) / (bz - az) + ax)
        inside ^= hit
    return inside


def _legal(s):
    s = "".join(c if c.isascii() and (c.isalnum() or c == "_") else "_" for c in str(s))
    return "f" + s if not s or s[0].isdigit() else s


WATERWAY_WIDTH = {"river": 40.0, "canal": 18.0, "stream": 5.0}  # metres across, when the source has no width tag


def river_rings(pts, width, smooth=0):
    """1.32: the water of a river centre line [(x, z), ...]: closed rings [(x, z), ...] `width` metres across (mitred corners,
    at most 1.8 half-widths out). A bend that would make a ring cross itself splits the river at a shared cross
    section, so the pieces meet without a gap. `smooth` passes of corner cutting round the line first."""
    q = _smooth_line([(float(x), float(z)) for x, z in pts], smooth)
    line = [q[0]]
    for p in q[1:]:
        if math.hypot(p[0] - line[-1][0], p[1] - line[-1][1]) > 0.5:
            line.append(p)
    n = len(line)
    if n < 2:
        return []
    L, R = [], []
    for i, p in enumerate(line):
        t1 = _unit(line[i - 1], p) if i else _unit(p, line[1])
        t2 = _unit(p, line[i + 1]) if i < n - 1 else t1
        tx, tz = t1[0] + t2[0], t1[1] + t2[1]
        m = math.hypot(tx, tz)
        if m < 1e-6:  # a U turn: keep the first segment's direction
            tx, tz, m = t1[0] * 2, t1[1] * 2, 2.0
        k = width / 2 * min(2.0 / m, 1.8) / m
        L.append((p[0] - tz * k, p[1] + tx * k))
        R.append((p[0] + tz * k, p[1] - tx * k))

    def piece(i0, i1):
        ring = L[i0:i1 + 1] + R[i0:i1 + 1][::-1]
        try:
            _simple_ring(ring, "river")
        except ValueError:
            if i1 - i0 > 1:
                mid = (i0 + i1) // 2
                return piece(i0, mid) + piece(mid, i1)
        return [ring]
    return piece(0, n - 1)


def _kind(p, base):
    if p.get("kind"):
        return p["kind"]
    if base == "Point":
        return "anchor"
    if base == "LineString":
        if p.get("railway"):
            return "rail"
        if p.get("waterway"):  # 1.32: a river, canal or stream line is water of `width` metres (see river_rings)
            return "river" if p["waterway"] in WATERWAY_WIDTH and not p.get("tunnel") else "ignore"
        return "walkway" if p.get("highway") in ("footway", "pedestrian", "steps", "path") else "road"
    return "water" if p.get("natural") == "water" or p.get("water") or p.get("waterway") else "footprint"


def load_features(fc, prefix):
    """GeoJSON FeatureCollection -> normalized features. See docs/SCHEMA.md."""
    meta = fc.get("metropolaris", {})
    crs = meta.get("crs", "EPSG:4326")
    if crs not in ("EPSG:4326", "local_m"):
        raise ValueError("%s: unsupported CRS %r; reproject to EPSG:4326 or local_m" % (prefix, crs))
    origin = [meta.get("origin")]

    def fwd(c):
        if crs == "local_m":
            e, n = c[0], c[1]
        else:
            origin[0] = origin[0] or c[:2]
            e, n = project(c[0], c[1], origin[0])
        return (e, c[2] if len(c) > 2 else None, -n)

    out = []
    for i, f in enumerate(fc.get("features", [])):
        g = f.get("geometry") or {}
        props = dict(f.get("properties") or {})
        base = g.get("type", "").replace("Multi", "")
        parts = g.get("coordinates") if g.get("type", "").startswith("Multi") else [g.get("coordinates")]
        sid = props.get("id") or f.get("id") or "%04d" % i
        for j, part in enumerate(parts):
            if base == "Point":
                pts = [fwd(part)]
            elif base == "LineString":
                pts = [fwd(c) for c in part]
            elif base == "Polygon":
                pts = [fwd(c) for c in part[0][:-1]]  # shortcut: holes ignored, add when a courtyard matters
            else:
                continue
            out.append(dict(id="%s_%s" % (prefix, _legal(sid)) + ("_p%d" % j if len(parts) > 1 else ""),
                            kind=_kind(props, base), props=props, pts=pts, src="%s:%s" % (prefix, sid)))
    water = []
    for f in out:  # 1.32: a river line is water: one polygon per piece of its banks
        if f["kind"] != "river":
            water.append(f)
            continue
        w = _num(f["props"].get("width")) or WATERWAY_WIDTH[f["props"]["waterway"]]
        for k, ring in enumerate(river_rings([(x, z) for x, _, z in f["pts"]], w)):
            water.append(dict(f, id="%s_w%d" % (f["id"], k), kind="water", pts=[(x, None, z) for x, z in ring]))
    return water


def grid_plan(size_x, size_z, block_x, block_z):
    """Street grid over size_x by size_z metres. Every 4th street is a wide avenue; all crossings share a vertex."""
    # far edge stops just short of the size so edge streets stay in the last tile instead of opening a new one
    xs = [min(i * block_x, size_x - .01) for i in range(int(math.ceil(size_x / block_x)) + 1)]
    zs = [min(i * block_z, size_z - .01) for i in range(int(math.ceil(size_z / block_z)) + 1)]
    out = [dict(id="grid_boundary", kind="boundary", props={}, src="grid:boundary",
                pts=[(0, None, 0), (size_x, None, 0), (size_x, None, -size_z), (0, None, -size_z)])]
    for axis, here, across in (("ns", xs, zs), ("ew", zs, xs)):
        for i, v in enumerate(here):
            pts = [(v, None, -a) if axis == "ns" else (a, None, -v) for a in across]
            out.append(dict(id="grid_%s_%03d" % (axis, i), kind="road", pts=pts, src="grid:%s%d" % (axis, i),
                            props={"class": "primary" if i % 4 == 0 else "secondary"}))
    return out


_PLAN_CACHE = {}


def street_plan(pattern, size_x, size_z, block_x, block_z, shape="rect", rings=3, spokes=8, diagonals=2,
                warp=0.0, merge=0.0, seed=1, sides=6):
    """Street network over size_x by size_z metres (x east, z = -north), as road features plus a boundary.

    pattern: grid | diagonal (grid + avenues through the centre) | central (radial core rings into a grid) |
    circular (rings and spokes) | organic (jittered, warped grid with merged blocks).
    shape: rect | circle | polygon (regular, `sides` corners; Central and Circular rings become concentric polygons and
    the spokes, rounded to a multiple of `sides`, start at the corners).
    Every crossing becomes a shared vertex (junction); roads are split into junction-to-junction pieces.
    warp bends every street with one smooth noise field, so junctions stay joined. merge removes that share of
    secondary pieces whose ends are both real junctions, which joins blocks without leaving dead ends."""
    if pattern == "grid" and shape == "rect" and not warp and not merge:
        return grid_plan(size_x, size_z, block_x, block_z)  # unchanged IDs for existing grid scenes
    key = (pattern, size_x, size_z, block_x, block_z, shape, rings, spokes, diagonals, warp, merge, seed,
           sides if shape == "polygon" else None)
    if key in _PLAN_CACHE:
        return _PLAN_CACHE[key]
    W, H = float(size_x), float(size_z)
    cx, cz = W / 2, -H / 2
    R = min(W, H) / 2
    poly = shape == "polygon"
    n_s = max(3, int(sides))
    a0 = math.pi / 2 + math.pi / n_s  # a flat edge facing south (+Z); 4 sides = an axis-aligned square
    ngon = lambda r: [(cx + r * math.cos(a0 + 2 * math.pi * k / n_s), cz + r * math.sin(a0 + 2 * math.pi * k / n_s))
                      for k in range(n_s)]
    core_ring = None  # Central: the grid starts outside this polygon instead of outside a circle
    if shape == "circle":
        per = [(cx + R * math.cos(a * math.pi / 48), cz + R * math.sin(a * math.pi / 48)) for a in range(96)]
    elif poly:
        per = ngon(R)
    else:
        per = [(0, 0), (W, 0), (W, -H), (0, -H)]
    inside = lambda q: _in_poly(q, per)
    lines = [("perimeter", "primary", per + per[:1])]
    if pattern == "organic":
        warp = max(warp, .3 * min(block_x, block_z))
        merge = merge or .25

    def grid(lo_r=0.0):  # grid lines, optionally only outside a core radius
        out = []
        for axis, span, step in (("ns", W, block_x), ("ew", H, block_z)):
            n = int(math.ceil(span / step))
            for i in range(1, n):
                v = i * step
                if pattern == "organic":  # irregular block sizes
                    v += (_rand(seed, "j%s%d" % (axis, i)) - .5) * step * .45
                pts = [(v, 0), (v, -H)] if axis == "ns" else [(0, -v), (W, -v)]
                out.append(("grid_%s_%03d" % (axis, i), "primary" if i % 4 == 0 else "secondary", pts, lo_r))
        return out

    raw = []  # (id, class, pts, core radius to stay outside of)
    if pattern in ("grid", "organic", "diagonal"):
        raw += grid()
    if pattern == "diagonal":
        for k, ang in enumerate((45, 135, 22.5, 112.5, 67.5, 157.5)[:max(0, int(diagonals))]):
            a = math.radians(ang)
            raw.append(("diag_%d" % k, "primary", [(cx - math.cos(a) * 3 * R, cz - math.sin(a) * 3 * R),
                                                   (cx + math.cos(a) * 3 * R, cz + math.sin(a) * 3 * R)], 0.0))
    if pattern in ("central", "circular"):
        core = R * (.45 if pattern == "central" else 1.0)
        nr = max(1, int(rings))
        radii = [R * .07] + [core * (i + 1) / (nr + (0 if pattern == "central" else 1)) for i in range(nr)]
        rot = a0 if poly else _rand(seed, "rot") * math.pi
        for i, r in enumerate(radii):
            n = max(24, int(2 * math.pi * r / 15))
            ring = ngon(r) if poly else [(cx + r * math.cos(rot + 2 * math.pi * k / n), cz + r * math.sin(rot + 2 * math.pi * k / n))
                                         for k in range(n)]
            lines.append(("ring_%02d" % i, "primary" if i in (0, len(radii) - 1) else "secondary", ring + ring[:1]))
        ns = max(3, int(spokes))
        # distance from the centre to a ring of radius r in direction a (a polygon ring is nearer between its corners)
        reach = lambda r, a: (r * math.cos(math.pi / n_s) / math.cos((a - a0) % (2 * math.pi / n_s) - math.pi / n_s)
                              if poly else r)
        if poly:
            ns = n_s * max(1, int(round(ns / float(n_s))))
            core_ring = ngon(radii[-1] * .985)
        for k in range(ns):
            a = rot + 2 * math.pi * k / ns
            r_in = reach(radii[0], a) * .9
            raw.append(("spoke_%02d" % k, "primary", [(cx + r_in * math.cos(a), cz + r_in * math.sin(a)),
                                                      (cx + 3 * R * math.cos(a), cz + 3 * R * math.sin(a))], 0.0))
        if pattern == "circular" and nr > 1:  # outer bands get twice the spokes, so outer blocks stay city-sized
            for k in range(ns):
                a = rot + 2 * math.pi * (k + .5) / ns
                r0 = reach(radii[1 + nr // 2], a) * .97  # start just inside the ring so the crossing is found
                raw.append(("spoke2_%02d" % k, "secondary", [(cx + r0 * math.cos(a), cz + r0 * math.sin(a)),
                                                             (cx + 3 * R * math.cos(a), cz + 3 * R * math.sin(a))], 0.0))
        if pattern == "central":
            raw += grid(radii[-1] * .985)

    def clip(pts, lo_r):
        """Densify to 10 m and keep the runs inside the city (and outside lo_r), ends cut exactly on the edge."""
        ok = lambda q: inside(q) and (not lo_r or (not _in_poly(q, core_ring) if core_ring else
                                                    math.hypot(q[0] - cx, q[1] - cz) >= lo_r))
        runs, cur = [], []
        for a, b in zip(pts, pts[1:]):
            n = max(1, int(math.ceil(math.hypot(b[0] - a[0], b[1] - a[1]) / 10)))
            for k in range(n):
                p0 = (a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n)
                p1 = (a[0] + (b[0] - a[0]) * (k + 1) / n, a[1] + (b[1] - a[1]) * (k + 1) / n)
                i0, i1 = ok(p0), ok(p1)
                if i0 != i1:  # bisect the crossing
                    u, v = (p0, p1) if i0 else (p1, p0)
                    for _ in range(14):
                        m = ((u[0] + v[0]) / 2, (u[1] + v[1]) / 2)
                        u, v = (m, v) if ok(m) else (u, m)
                    edge = u
                if i0 and not cur:
                    cur = [p0]
                if i0 and i1:
                    cur.append(p1)
                elif i0 and not i1:
                    cur.append(edge)
                    runs.append(cur)
                    cur = []
                elif i1 and not i0:
                    cur = [edge, p1]
        if len(cur) > 1:
            runs.append(cur)
        return [r for r in runs if sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(r, r[1:])) > 5]

    for lid, cls, pts, lo_r in raw:
        for k, run in enumerate(clip(pts, lo_r)):
            lines.append((lid if k == 0 else "%s_%d" % (lid, k), cls, run))
    lines = [(lid, cls, _densify(pts, 10)) for lid, cls, pts in lines]
    lines = _planarize(lines)
    # pieces between junctions
    deg = {}
    for lid, cls, pts in lines:
        for q in set(pts):
            deg[q] = deg.get(q, 0) + 1
    pieces = []
    for lid, cls, pts in lines:
        cut, k = [0], 0
        cut += [i for i in range(1, len(pts) - 1) if deg[pts[i]] > 1] + [len(pts) - 1]
        for k, (i, j) in enumerate(zip(cut, cut[1:])):
            pieces.append(["%s_p%02d" % (lid, k), cls, pts[i:j + 1]])
    for _ in range(3):  # stubs left where a street overshoots a ring or the edge
        ends = {}
        for pc in pieces:
            for q in (pc[2][0], pc[2][-1]):
                ends[q] = ends.get(q, 0) + 1
        pieces = [pc for pc in pieces if not ((ends[pc[2][0]] == 1 or ends[pc[2][-1]] == 1) and pc[2][0] != pc[2][-1]
                                              and sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pc[2], pc[2][1:])) < 30)]
    if merge:
        ends = {}
        for pc in pieces:
            for q in (pc[2][0], pc[2][-1]):
                ends[q] = ends.get(q, 0) + 1
        keep = []
        for pc in pieces:
            a, b = pc[2][0], pc[2][-1]
            if pc[1] == "secondary" and ends[a] >= 3 and ends[b] >= 3 and _rand(seed, "m" + pc[0]) < merge:
                ends[a] -= 1
                ends[b] -= 1
                continue
            keep.append(pc)
        pieces = keep
    if warp:
        L = 1.5 * max(block_x, block_z)

        def bend(q):
            return (q[0] + (_vnoise(q[0] / L, q[1] / L, seed) - .5) * 2 * warp,
                    q[1] + (_vnoise(q[0] / L + 31.7, q[1] / L - 17.3, seed) - .5) * 2 * warp)
        pieces = [[i, c, [bend(q) for q in pts]] for i, c, pts in pieces]
        per = [bend(q) for q in _densify(per + per[:1], 10)][:-1]
    out = [dict(id="grid_boundary", kind="boundary", props={}, src="plan:boundary", pts=[(x, None, z) for x, z in per])]
    out += [dict(id=i, kind="road", props={"class": c}, src="plan:" + i, pts=[(x, None, z) for x, z in pts]) for i, c, pts in pieces]
    if len(_PLAN_CACHE) > 16:
        _PLAN_CACHE.clear()
    _PLAN_CACHE[key] = out
    return out


def _blocks(roads):
    """City blocks: the faces enclosed by ground streets. roads: features with 3D pts. Returns
    [(block id, ring [(x, z)], area)] for interior faces only. Streets are split at vertices shared with
    another street; a dead end is walked around, so it stays inside its block."""
    key = lambda q: (round(q[0], 2), round(q[2], 2))
    deg = {}
    for g in roads:
        for q in set(key(q) for q in g["pts"]):
            deg[q] = deg.get(q, 0) + 1
    half, out = {}, {}
    for g in roads:
        ks = [key(q) for q in g["pts"]]
        cut = [0] + [i for i in range(1, len(ks) - 1) if deg[ks[i]] > 1] + [len(ks) - 1]
        for n, (i, j) in enumerate(zip(cut, cut[1:])):
            seg = ks[i:j + 1]
            if len(seg) < 2 or seg[0] == seg[-1] and len(seg) < 4:
                continue
            for hid, s in (("%s_%d_f" % (g["id"], n), seg), ("%s_%d_r" % (g["id"], n), seg[::-1])):
                ang = math.atan2(s[1][1] - s[0][1], s[1][0] - s[0][0])
                half[hid] = (s, ang)
                out.setdefault(s[0], []).append(hid)
    for v in out:
        out[v].sort(key=lambda h: half[h][1])
    twin = lambda h: h[:-1] + ("r" if h.endswith("f") else "f")
    used, faces = set(), []
    for h0 in sorted(half):
        if h0 in used:
            continue
        ring, h, ids = [], h0, []
        for _ in range(100000):
            used.add(h)
            ids.append(h)
            s = half[h][0]
            ring += s[:-1]
            lst = out[s[-1]]
            h = lst[(lst.index(twin(h)) - 1) % len(lst)]  # sharpest turn: walk the face on one side
            if h == h0:
                break
        area = sum(ring[i - 1][0] * ring[i][1] - ring[i][0] * ring[i - 1][1] for i in range(len(ring))) / 2
        faces.append(("blk_" + min(ids), ring, area))
    if not faces:
        return []
    sign = math.copysign(1, max(faces, key=lambda f: abs(f[2]))[2])  # the outer face winds the other way
    return [(i, r, abs(a)) for i, r, a in faces if math.copysign(1, a) != sign and abs(a) > 50]


def _densify(pts, step):
    out = [pts[0]]
    for a, b in zip(pts, pts[1:]):
        n = max(1, int(math.ceil(math.hypot(b[0] - a[0], b[1] - a[1]) / step)))
        out += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(1, n + 1)]
    return out


def _densify3(pts, step):
    """3D points with extra points so no piece is longer than step in plan."""
    out = [pts[0]]
    for a, b in zip(pts, pts[1:]):
        n = max(1, int(math.ceil(math.hypot(b[0] - a[0], b[2] - a[2]) / step)))
        out += [tuple(a[i] + (b[i] - a[i]) * k / n for i in range(3)) for k in range(1, n + 1)]
    return out


def _planarize(lines, only=None):
    """Insert a shared vertex at every crossing between different lines (2D points, rounded to 1 mm). only: indices of
    lines whose crossings count (1.15 authored roads); crossings between two other lines are left as they are."""
    cell, grid_, segs = 40.0, {}, []
    for li, (_, _, pts) in enumerate(lines):
        for si, (a, b) in enumerate(zip(pts, pts[1:])):
            segs.append((li, si, a, b))
            # padded by the snap distance, so a street ending a millimetre short of another still meets it
            for i in range(math.floor((min(a[0], b[0]) - .1) / cell), math.floor((max(a[0], b[0]) + .1) / cell) + 1):
                for j in range(math.floor((min(a[1], b[1]) - .1) / cell), math.floor((max(a[1], b[1]) + .1) / cell) + 1):
                    grid_.setdefault((i, j), []).append(len(segs) - 1)
    hits, seen = {}, set()
    for bucket in grid_.values():
        for x in range(len(bucket)):
            for y in range(x + 1, len(bucket)):
                s1, s2 = segs[bucket[x]], segs[bucket[y]]
                if s1[0] == s2[0] or (bucket[x], bucket[y]) in seen or (only is not None and s1[0] not in only and s2[0] not in only):
                    continue
                seen.add((bucket[x], bucket[y]))
                (a, b), (c, d) = s1[2:], s2[2:]
                rx, rz, sx, sz = b[0] - a[0], b[1] - a[1], d[0] - c[0], d[1] - c[1]
                den = rx * sz - rz * sx
                if abs(den) < 1e-9:
                    continue
                tt = ((c[0] - a[0]) * sz - (c[1] - a[1]) * sx) / den
                uu = ((c[0] - a[0]) * rz - (c[1] - a[1]) * rx) / den
                e1, e2 = .02 / (math.hypot(rx, rz) or 1), .02 / (math.hypot(sx, sz) or 1)  # 2 cm snap
                if -e1 <= tt <= 1 + e1 and -e2 <= uu <= 1 + e2:
                    q = (round(a[0] + rx * tt, 3), round(a[1] + rz * tt, 3))
                    hits.setdefault((s1[0], s1[1]), []).append((tt, q))
                    hits.setdefault((s2[0], s2[1]), []).append((uu, q))
    rep_, cells = {}, {}  # crossings within 5 cm of each other become one point, so 3+ streets meet exactly
    for lst in hits.values():
        for _, q in lst:
            if q in rep_:
                continue
            k = (math.floor(q[0] / .1), math.floor(q[1] / .1))
            near = next((r for i in (-1, 0, 1) for j in (-1, 0, 1) for r in cells.get((k[0] + i, k[1] + j), ())
                         if math.hypot(r[0] - q[0], r[1] - q[1]) < .05), None)
            rep_[q] = near or q
            if not near:
                cells.setdefault(k, []).append(q)
    hits = {key: [(tt, rep_[q]) for tt, q in lst] for key, lst in hits.items()}
    out = []
    for li, (lid, cls, pts) in enumerate(lines):
        new = []
        for si, (a, b) in enumerate(zip(pts, pts[1:])):
            hs = sorted(hits.get((li, si), []))
            seq = [(0.0, (round(a[0], 3), round(a[1], 3)))] + hs + [(1.0, (round(b[0], 3), round(b[1], 3)))]
            for tt, q in seq:
                if new and math.hypot(q[0] - new[-1][0], q[1] - new[-1][1]) < .05:
                    if tt not in (0.0, 1.0):
                        new[-1] = q  # a junction replaces the plain vertex it sits on
                    continue
                new.append(q)
        out.append((lid, cls, new))
    return out


def features_from_sop(geo):
    """Drawn curves. Prim attribs: kind, name, width, level, height, radius. P.y is elevation."""
    out, seen = [], {}
    names = [a.name() for a in geo.primAttribs()]
    for prim in geo.prims():
        pts = [tuple(v.point().position()) for v in prim.vertices()]
        if not pts:
            continue
        props = {n: prim.attribValue(n) for n in names if prim.attribValue(n)}
        closed = getattr(prim, "isClosed", lambda: False)()
        props.setdefault("kind", "anchor" if len(pts) == 1 else "boundary" if closed else "road")
        fid = "sop_%s" % _legal(props.get("name") or prim.number())
        seen[fid] = seen.get(fid, 0) + 1  # a curve split at junctions keeps its name; ids must stay unique
        fid = fid if seen[fid] == 1 else "%s_%d" % (fid, seen[fid] - 1)
        out.append(dict(id=fid, kind=props["kind"],
                        props=props, pts=pts, src="sop:%d" % prim.number()))
    return out


def features_from_stage(stage, skip=()):
    """Plan from a LOP input (SOP Create, SOP Import): the same roles as features_from_sop, read from USD.
    BasisCurves: one feature per curve (closed when wrap is periodic), width from `widths`. Mesh faces (closed) and
    Points (anchors) are read only when they carry a `kind` primvar, so other geometry on the input is left alone.
    Primvars (constant, uniform or per point) stand in for the SOP prim attributes. Returns (features, prim paths)."""
    out, seen, used = [], {}, []
    xc = UsdGeom.XformCache()
    for prim in stage.Traverse():
        path = str(prim.GetPath())
        if any(path == s or path.startswith(s.rstrip("/") + "/") for s in skip if s):
            continue
        api = UsdGeom.PrimvarsAPI(prim)
        if prim.IsA(UsdGeom.BasisCurves):
            g = UsdGeom.BasisCurves(prim)
            counts, idx, closed = g.GetCurveVertexCountsAttr().Get() or [], None, g.GetWrapAttr().Get() == "periodic"
        elif prim.IsA(UsdGeom.Mesh) and api.HasPrimvar("kind"):
            g = UsdGeom.Mesh(prim)
            counts, idx, closed = g.GetFaceVertexCountsAttr().Get() or [], g.GetFaceVertexIndicesAttr().Get(), True
        elif prim.IsA(UsdGeom.Points) and api.HasPrimvar("kind"):
            g = UsdGeom.Points(prim)
            counts, idx, closed = [1] * len(g.GetPointsAttr().Get() or []), None, False
        else:
            continue
        m = xc.GetLocalToWorldTransform(prim)
        P = [m.Transform(p) for p in g.GetPointsAttr().Get() or []]
        pv = {}
        for v in api.GetPrimvars():
            if not v.GetPrimvarName().startswith("display"):
                val = v.ComputeFlattened()
                if val is not None:
                    pv[str(v.GetPrimvarName())] = (v.GetInterpolation(), val)
        if prim.IsA(UsdGeom.BasisCurves) and g.GetWidthsAttr().Get():
            pv.setdefault("width", (g.GetWidthsInterpolation(), g.GetWidthsAttr().Get()))
        start = 0
        for i, c in enumerate(counts):
            ids = list(idx[start:start + c]) if idx is not None else list(range(start, start + c))
            start += c
            props = {}
            for n, (interp, val) in pv.items():
                if interp == "constant":
                    x = val[0] if hasattr(val, "__len__") and not isinstance(val, str) and len(val) == 1 else val
                elif interp == "uniform" and i < len(val):
                    x = val[i]
                elif interp in ("vertex", "varying") and ids and ids[0] < len(val):
                    x = val[ids[0]]
                else:
                    continue
                x = x if isinstance(x, str) else float(x) if isinstance(x, (int, float)) else None
                if x:
                    props[n] = x
            pts = [tuple(P[j]) for j in ids]
            props.setdefault("kind", "anchor" if len(pts) == 1 else "boundary" if closed else "road")
            fid = "sop_%s" % _legal(props.get("name") or prim.GetName())
            seen[fid] = seen.get(fid, 0) + 1  # several curves in one prim share its name
            fid = fid if seen[fid] == 1 else "%s_%d" % (fid, seen[fid] - 1)
            out.append(dict(id=fid, kind=props["kind"], props=props, pts=pts, src="usd:%s[%d]" % (path, i)))
        used.append(path)
    return out, used


# ---------------------------------------------------------------- 2D helpers (x, z)
def _seg_dist(p, a, b):
    dx, dz = b[0] - a[0], b[1] - a[1]
    u = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dz) / ((dx * dx + dz * dz) or 1.0)))
    return math.hypot(p[0] - a[0] - u * dx, p[1] - a[1] - u * dz)


def _line_dist(p, pts):
    return min(_seg_dist(p, (a[0], a[2]), (b[0], b[2])) for a, b in zip(pts, pts[1:]))


def _road_lift(w):
    """1.22: a wider ground street sits a little higher (up to 2 cm), so where streets overlap at a junction or a
    crossing the wider surface shows instead of the two fighting. Its markings, wear and vehicles rise with it."""
    return min(w, 40.0) * 5e-4


ROAD_JOIN = 2.0  # m past a road's curb within which a drawn road's end joins it (the same reach road_closing uses)


def join_road_ends(ground, mine):
    """1.22: a drawn road whose end touches another ground road (within its width / 2 + ROAD_JOIN of that road's centre
    line) ends on that centre line, so _planarize joins the two at a junction instead of leaving them overlapping.
    ground: road features (pts (x, y, z), width); mine: indices of the drawn ones. Changes pts in place."""
    for i in sorted(mine):
        pts = list(ground[i]["pts"])
        if math.hypot(pts[0][0] - pts[-1][0], pts[0][2] - pts[-1][2]) < .01:  # a ring (a park's edge road) has no ends
            continue
        for end in (0, -1):
            p, best = (pts[end][0], pts[end][2]), None
            for j, g in enumerate(ground):
                for a, b in zip(g["pts"], g["pts"][1:]) if j != i else ():
                    dx, dz = b[0] - a[0], b[2] - a[2]
                    u = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[2]) * dz) / ((dx * dx + dz * dz) or 1.0)))
                    q = (a[0] + u * dx, a[2] + u * dz)
                    d = math.hypot(p[0] - q[0], p[1] - q[1])
                    if d <= g["width"] / 2 + ROAD_JOIN and (best is None or d < best[0]):
                        best = (d, q)
            if best:
                pts[end] = (best[1][0], pts[end][1], best[1][1])
        if sum(math.hypot(b[0] - a[0], b[2] - a[2]) for a, b in zip(pts, pts[1:])) > 1.0:  # never collapse a road
            ground[i]["pts"] = pts


def _in_poly(p, ring):
    inside = False
    for i in range(len(ring)):
        a, b = ring[i - 1], ring[i]
        if (a[1] > p[1]) != (b[1] > p[1]) and p[0] < (b[0] - a[0]) * (p[1] - a[1]) / (b[1] - a[1]) + a[0]:
            inside = not inside
    return inside


def _corners(c, t, w, d):
    n = (-t[1], t[0])
    return [(c[0] + sx * t[0] * w / 2 + sz * n[0] * d / 2, c[1] + sx * t[1] * w / 2 + sz * n[1] * d / 2)
            for sx, sz in ((1, 1), (1, -1), (-1, -1), (-1, 1))]


def _obb(ring):
    """1.32: the smallest bounding rectangle of a polygon ring [(x, z)]: (centre, unit vector of its long side, long, short)."""
    pts = np.asarray(ring, np.float64).reshape(-1, 2)
    best = None
    for a, b in zip(pts, np.roll(pts, -1, 0)):
        l = float(np.hypot(*(b - a)))
        if l < 1e-6:
            continue
        u = (b - a) / l
        n = np.array([-u[1], u[0]])
        pu, pn = pts @ u, pts @ n
        w, d = float(pu.max() - pu.min()), float(pn.max() - pn.min())
        if best is None or w * d < best[0]:
            best = (w * d, u, n, (pu.max() + pu.min()) / 2, (pn.max() + pn.min()) / 2, w, d)
    if best is None:
        c = pts.mean(0)
        return (float(c[0]), float(c[1])), (1.0, 0.0), 1.0, 1.0
    _, u, n, mu, mn, w, d = best
    c = u * mu + n * mn
    if d > w:
        u, w, d = n, d, w
    return (float(c[0]), float(c[1])), (float(u[0]), float(u[1])), max(w, .5), max(d, .5)


def footprint_height(f, skyline):
    """A footprint's height and where it came from: the source height, the levels, or the skyline falling off from the anchors."""
    p = f["props"]
    cx, cz = (sum(q[0] for q in f["ring"]) / len(f["ring"]), sum(q[1] for q in f["ring"]) / len(f["ring"]))
    if _num(p.get("height")):
        return _num(p["height"]), "source"
    if _num(p.get("building:levels")):
        return _num(p["building:levels"]) * 3.2, "inferred:levels"
    return skyline(cx, cz, f["id"]), "inferred:skyline"


def footprint_lots(polys, lines, skyline, overrides, locked, hfun=None, zone_at=None):
    """1.32: the plan's footprint buildings (GIS / GeoJSON) as lot-index rows, so the Blueprint draws them and the
    Interactive tools can pick, demolish, lock, override, paint and replace them: {id, c, t, w, d, h, y0, zone, fam,
    side, ring, footprint}. c / t / w / d are the smallest bounding rectangle; the side is the one of the nearest street
    (an asset's +Z front faces it); a locked building keeps its recorded height, an override gives the rest theirs."""
    roads = [g["pts"] for g in lines if g["kind"] == "road" and not g["elevated"]]
    seg = np.array([(a[0], a[2], b[0], b[2]) for pts in roads for a, b in zip(pts, pts[1:])], np.float64).reshape(-1, 4)
    out = []
    for f in polys:
        if f["kind"] != "footprint":
            continue
        c, t, w, d = _obb(f["ring"])
        h = footprint_height(f, skyline)[0]
        o = overrides.get(f["id"], {}) if f["id"] not in locked else {}
        if "h" in o:
            h = float(o["h"])
        side = 1
        if len(seg):  # the street on the -normal side (side 1) or the +normal side (-1)
            p0, v = seg[:, :2], seg[:, 2:] - seg[:, :2]
            s = np.clip(((np.array(c) - p0) * v).sum(1) / np.maximum((v * v).sum(1), 1e-9), 0, 1)
            near = p0 + v * s[:, None] - np.array(c)
            k = int(np.argmin((near * near).sum(1)))
            side = 1 if near[k][0] * -t[1] + near[k][1] * t[0] < 0 else -1
        out.append(dict(id=f["id"], c=c, t=t, w=w, d=d, box=_corners(c, t, w, d), row=0, side=side, h=h, family="footprint",
                        fam="footprint", zone=(zone_at(c) if zone_at else "") or "", ring=f["ring"], footprint=True,
                        y0=min(float(hfun(x, z)) for x, z in f["ring"]) if hfun else 0.0))
    return out


def _overlap(A, B):
    """Separating-axis test for two convex polygons."""
    for poly in (A, B):
        for i in range(len(poly)):
            ex, ez = poly[i][0] - poly[i - 1][0], poly[i][1] - poly[i - 1][1]
            pa = [ex * p[1] - ez * p[0] for p in A]
            pb = [ex * p[1] - ez * p[0] for p in B]
            if max(pa) <= min(pb) or max(pb) <= min(pa):
                return False
    return True


def _walk(pts, step, start):
    """Yield (point, unit xz tangent) every `step` metres of plan length."""
    s, acc = start, 0.0
    for a, b in zip(pts, pts[1:]):
        l = math.hypot(b[0] - a[0], b[2] - a[2])
        if l < 1e-6:
            continue
        t = ((b[0] - a[0]) / l, (b[2] - a[2]) / l)
        while s <= acc + l:
            u = (s - acc) / l
            yield tuple(a[i] + (b[i] - a[i]) * u for i in range(3)), t
            s += step
        acc += l


def _earclip(r):
    n = len(r)
    idx = list(range(n))
    if sum(r[i - 1][0] * r[i][1] - r[i][0] * r[i - 1][1] for i in range(n)) < 0:
        idx.reverse()

    def cross(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    R = np.asarray(r, np.float64) if n > 12 else None  # 1.12: big rings test all vertices at once (same arithmetic)
    tris = []
    while len(idx) > 3:
        ia = np.asarray(idx, np.int64) if R is not None and len(idx) > 12 else None
        if ia is not None:
            PX, PY = R[ia, 0], R[ia, 1]
        for k in range(len(idx)):
            i, j, l = idx[k - 1], idx[k], idx[(k + 1) % len(idx)]
            a, b, c = r[i], r[j], r[l]
            if cross(a, b, c) <= 0:
                continue
            if ia is not None:
                inside = (((b[0] - a[0]) * (PY - a[1]) - (b[1] - a[1]) * (PX - a[0])) >= 0) & \
                         (((c[0] - b[0]) * (PY - b[1]) - (c[1] - b[1]) * (PX - b[0])) >= 0) & \
                         (((a[0] - c[0]) * (PY - c[1]) - (a[1] - c[1]) * (PX - c[0])) >= 0) & (ia != i) & (ia != j) & (ia != l)
                blocked = bool(inside.any())
            else:
                blocked = any(m not in (i, j, l) and cross(a, b, r[m]) >= 0 and cross(b, c, r[m]) >= 0
                              and cross(c, a, r[m]) >= 0 for m in idx)
            if not blocked:
                tris.append((i, j, l))
                idx.pop(k)
                break
        else:
            break  # degenerate ring: fan what is left
    tris += [(idx[0], idx[k], idx[k + 1]) for k in range(1, len(idx) - 1)]
    return tris


# ---------------------------------------------------------------- mesh builders
def _face_normals(a, counts, idx):
    """Unit normal per polygon (Newell's method), following the winding: (0, 1, 0) for a degenerate face."""
    c, i = np.asarray(counts, np.int64), np.asarray(idx, np.int64)
    start = np.repeat(np.cumsum(c) - c, c)
    p, q = a[i].astype(np.float64), a[i[start + (np.arange(len(i)) - start + 1) % np.repeat(c, c)]].astype(np.float64)
    e = np.stack([(p[:, 1] - q[:, 1]) * (p[:, 2] + q[:, 2]), (p[:, 2] - q[:, 2]) * (p[:, 0] + q[:, 0]),
                  (p[:, 0] - q[:, 0]) * (p[:, 1] + q[:, 1])], 1)
    n = np.zeros((len(c), 3))
    np.add.at(n, np.repeat(np.arange(len(c)), c), e)
    ln = np.linalg.norm(n, axis=1)
    bad = ln < 1e-12
    n[bad], ln[bad] = (0, 1, 0), 1.0
    return n / ln[:, None]


def _mesh(stage, path, pts, counts, idx, smooth=False):
    """smooth=False: a flat normal per face. Without authored normals the viewport averages them over shared corners,
    which shaded boxes like pillows (Houdini VK); only the terrain grid is meant to look smooth."""
    m = UsdGeom.Mesh.Define(stage, path)
    a = np.asarray(pts, np.float32).reshape(-1, 3)  # bulk conversion: much faster than one Gf.Vec3f per point
    m.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(a))
    m.CreateFaceVertexCountsAttr(Vt.IntArray.FromNumpy(np.asarray(counts, np.int32)))
    m.CreateFaceVertexIndicesAttr(Vt.IntArray.FromNumpy(np.asarray(idx, np.int32)))
    m.CreateSubdivisionSchemeAttr("none")
    m.CreateDoubleSidedAttr(True)
    m.CreateExtentAttr(Vt.Vec3fArray.FromNumpy(np.stack([a.min(0), a.max(0)])))
    if not smooth and len(counts):
        m.CreateNormalsAttr(Vt.Vec3fArray.FromNumpy(_face_normals(a, counts, idx).astype(np.float32)))
        m.SetNormalsInterpolation("uniform")
    return m.GetPrim()


def _ribbon(pts, width, thick, drape=None):
    """drape(x, z) -> y: edge heights follow the ground across the ribbon instead of the centreline."""
    L, R = [], []
    for i, p in enumerate(pts):
        a, b = pts[max(i - 1, 0)], pts[min(i + 1, len(pts) - 1)]
        tx, tz = b[0] - a[0], b[2] - a[2]
        l = math.hypot(tx, tz) or 1.0
        nx, nz = -tz / l * width / 2, tx / l * width / 2  # shortcut: no miter, corners pinch on sharp bends
        L.append((p[0] + nx, drape(p[0] + nx, p[2] + nz) if drape else p[1], p[2] + nz))
        R.append((p[0] - nx, drape(p[0] - nx, p[2] - nz) if drape else p[1], p[2] - nz))
    n, P, idx = len(pts), L + R, []
    for i in range(n - 1):
        idx += [i, i + 1, n + i + 1, n + i]
    if thick > 0:
        P = P + [(x, y - thick, z) for x, y, z in P]
        o = 2 * n
        for i in range(n - 1):
            idx += [o + i, o + n + i, o + n + i + 1, o + i + 1, i, o + i, o + i + 1, i + 1,
                    n + i, n + i + 1, o + n + i + 1, o + n + i]
        idx += [0, n, o + n, o, n - 1, o + n - 1, o + 2 * n - 1, 2 * n - 1]
    return P, [4] * (len(idx) // 4), idx


RAIL_GAUGE, RAIL_HEAD, RAIL_H = 1.435, .1, .18  # 1.37 Railways, metres: standard gauge, rail head width, rail height (the Rail Flow cross section, boxed)
RAIL_SLEEPER = (.26, .14, 2.6)  # sleeper width along the track, height, length across it


def rail_parts(pts, width, spacing):
    """1.37 Railways: what stands on a rail bed (the ballast ribbon is the street ribbon). `pts` [(x, y, z), ...] are the centre line at the
    bed's surface, `width` the bed's. Returns (rails, sleepers): `rails` is one boxed mesh (points, counts, indices) of the two rails
    (a box a rail head wide, RAIL_H high, on the sleepers); `sleepers` are PointInstancer rows (id, 0, position, yaw, scale) of unit
    cubes, one every `spacing` metres, as long as the bed allows. Rail Flow's fasteners, bank and noise are left out: a city sees none."""
    top = RAIL_SLEEPER[1] + RAIL_H  # rail tops above the bed
    rails, o = ([], [], []), 0
    for s in (1, -1):
        off = []
        for i, p in enumerate(pts):
            a, b = pts[max(i - 1, 0)], pts[min(i + 1, len(pts) - 1)]
            tx, tz = b[0] - a[0], b[2] - a[2]
            l = math.hypot(tx, tz) or 1.0
            off.append((p[0] - tz / l * s * RAIL_GAUGE / 2, p[1] + top, p[2] + tx / l * s * RAIL_GAUGE / 2))
        P, c, ix = _ribbon(off, RAIL_HEAD, RAIL_H)
        rails[0].extend(P)
        rails[1].extend(c)
        rails[2].extend(i + o for i in ix)
        o += len(P)
    ln = min(RAIL_SLEEPER[2], width * .85)
    sleepers = [("s%d" % k, 0, (p[0], p[1], p[2]), math.atan2(-t[1], t[0]), (RAIL_SLEEPER[0], RAIL_SLEEPER[1], ln))
                for k, (p, t) in enumerate(_walk(pts, spacing, spacing / 2))]
    return rails, sleepers


def ribbon_uv(pts, width):
    """1.35: texture coordinates of a street ribbon (_ribbon's L then R vertices). Returns (u, v): u = metres along the centre line at
    each point (a doubled point repeats it, it never goes back), v = (left edge, right edge) = (+width / 2, -width / 2)."""
    u = [0.0]
    for a, b in zip(pts, pts[1:]):
        u.append(u[-1] + math.hypot(b[0] - a[0], b[2] - a[2]))
    return u, (width / 2, -width / 2)


def _street_primvars(prim, g, cuts, spans):
    """1.35: what the road material paints a ground street from (a flat ribbon of quads i -> i + 1, face-vertices L_i L_i+1 R_i+1 R_i):
    st (vertex) = (u, v) in metres; mk_d (faceVarying) = (metres from the start of its stretch between two junction vertices, metres to
    its end), both after the crossing streets' trim, so a crosswalk lies at a negative value; mk_f = (start is a junction, end is a
    junction, street width), all 0 where nothing is painted (no stretch, or Sidewalks & Markings off: spans is then empty)."""
    u, v = ribbon_uv(g["pts"], g["width"])
    pv = UsdGeom.PrimvarsAPI(prim)
    back, forward, pitch, split, parking = road_lanes(g)
    pv.CreatePrimvar("mk_lane", Sdf.ValueTypeNames.Float3, UsdGeom.Tokens.constant).Set(
        Gf.Vec3f(pitch, split, parking))
    pv.CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray, UsdGeom.Tokens.vertex).Set(
        Vt.Vec2fArray.FromNumpy(np.asarray([(x, v[0]) for x in u] + [(x, v[1]) for x in u], np.float32)))
    d, f = [], []
    for i in range(len(u) - 1):
        sp = spans.get(max(k for k, c in enumerate(cuts) if c <= i))
        for x in (u[i], u[i + 1], u[i + 1], u[i]):
            d.append((x - sp[3], sp[4] - x) if sp else (0.0, 0.0))
        f += [(float(sp[5]), float(sp[6]), float(g["width"])) if sp else (0.0, 0.0, 0.0)] * 4
    pv.CreatePrimvar("mk_d", Sdf.ValueTypeNames.Float2Array, UsdGeom.Tokens.faceVarying).Set(Vt.Vec2fArray.FromNumpy(np.asarray(d, np.float32)))
    pv.CreatePrimvar("mk_f", Sdf.ValueTypeNames.Float3Array, UsdGeom.Tokens.faceVarying).Set(Vt.Vec3fArray.FromNumpy(np.asarray(f, np.float32)))


def _road_width(f, default):
    """(width in metres, where it came from) of a road, rail or walkway feature: the source width, 3.25 m a lane, the class's
    width (ROAD_WIDTHS), else `default` (3 m for a walkway, 4 m for rail)."""
    p = f["props"]
    w, lanes, cls = _num(p.get("width")), _num(p.get("lanes")), ROAD_WIDTHS.get(p.get("highway") or p.get("class"))
    parking = 2 * PARKING_WIDTH if _road_parking(p) else 0.
    return ((w, "source") if w and w > 0 else (lanes * LANE_WIDTH + parking, "inferred:lanes") if lanes and lanes > 0 else (float(cls), "inferred:class") if cls else
            ({"walkway": 3.0, "rail": 4.0}.get(f["kind"], default), "inferred:default"))


def _road_parking(props):
    return (props.get("highway") or props.get("class", "residential")) in PARKING_CLASSES and (
        props.get("parking:both", props.get("parking:lane:both", "")) not in ("no", "none", "no_parking"))


def road_lanes(g):
    """Backward and forward lane counts, travel-lane width, signed divider offset and parking width per curb."""
    p, width = g.get("props", {}), g["width"]
    direction = str(p.get("oneway", "")).lower()
    one = direction in ("yes", "true", "1", "-1") or width < 5.
    tagged = max(0, min(32, int(_num(p.get("lanes")) or 0)))
    minimum = tagged or (1 if one else 2)
    park = PARKING_WIDTH if _road_parking(p) and width >= minimum * 3.0 + 2 * PARKING_WIDTH else 0.
    travel = width - 2 * park
    count = tagged or max(minimum, int(travel / LANE_WIDTH + .02))
    if one:
        forward = 0 if direction == "-1" else count
    else:
        count = max(2, count)
        forward = max(1, min(count - 1, int(_num(p.get("lanes:forward")) or ((count + 1) // 2))))
    back = count - forward
    pitch = travel / count
    return back, forward, pitch, (back - forward) * pitch / 2, park


def _boxes(tiers):
    P, idx = [], []
    for w, y0, y1, *off in tiers:
        o, h = len(P), w / 2.0
        ox, oz = off or (0, 0)
        P += [(x + ox, y, z + oz) for y in (y0, y1) for x, z in ((-h, -h), (h, -h), (h, h), (-h, h))]
        for f in ((0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)):
            idx += [o + i for i in f]
    return P, [4] * (len(idx) // 4), idx


def _extrude(ring, h):
    n = len(ring)
    P = list(ring) + [(x, y + h, z) for x, y, z in ring]
    counts, idx = [], []
    for i in range(n):
        j = (i + 1) % n
        counts.append(4)
        idx += [i, j, n + j, n + i]
    for t in _earclip([(x, z) for x, _, z in ring]):
        counts.append(3)
        idx += [n + i for i in t]
    return P, counts, idx


def _qmul(a, b):
    """Hamilton product of quaternion arrays (n, 4) in USD memory order (x, y, z, w)."""
    ax, ay, az, aw = a.T
    bx, by, bz, bw = b.T
    return np.stack([aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
                     aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz], axis=1)


def _instancer(stage, path, protos, inst, pad=None):
    """inst: (id, proto index, position, yaw radians, scale[, (pitch, roll) radians: 1.33, a lean applied in the instance's own axes])."""
    pi = UsdGeom.PointInstancer.Define(stage, path)
    pi.CreatePrototypesRel().SetTargets(protos)
    n = len(inst)
    pos = np.array([i[2] for i in inst], np.float32).reshape(n, 3)
    sc = np.array([i[4] for i in inst], np.float32).reshape(n, 3)
    half = np.array([i[3] for i in inst], np.float64) / 2
    q = np.zeros((n, 4), np.float16)  # Vt quaternion memory order is (i, j, k, real): a turn about Y
    q[:, 1], q[:, 3] = np.sin(half), np.cos(half)
    if any(len(i) > 5 for i in inst):  # 1.33 Variation: yaw, then pitch about the instance's X, then roll about its Z
        lean = np.array([i[5] if len(i) > 5 else (0.0, 0.0) for i in inst], np.float64).reshape(n, 2) / 2
        qy = q.astype(np.float64)
        qx, qz = np.zeros((n, 4)), np.zeros((n, 4))
        qx[:, 0], qx[:, 3], qz[:, 2], qz[:, 3] = np.sin(lean[:, 0]), np.cos(lean[:, 0]), np.sin(lean[:, 1]), np.cos(lean[:, 1])
        q = _qmul(_qmul(qy, qx), qz).astype(np.float16)
    pi.CreateProtoIndicesAttr(Vt.IntArray.FromNumpy(np.array([i[1] for i in inst], np.int32)))
    pi.CreatePositionsAttr(Vt.Vec3fArray.FromNumpy(pos))
    pi.CreateOrientationsAttr(Vt.QuathArray.FromNumpy(q))
    pi.CreateScalesAttr(Vt.Vec3fArray.FromNumpy(sc))
    pi.CreateIdsAttr(Vt.Int64Array.FromNumpy(np.array([zlib.crc32(i[0].encode()) for i in inst], np.int64)))
    pi.GetPrim().CreateAttribute("metropolaris:instanceIds", Sdf.ValueTypeNames.StringArray).Set([i[0] for i in inst])
    if pad is not None and n:  # cheap bound for small props: positions grown by pad x the largest scale
        r = pad * float(sc.max())
        pi.CreateExtentAttr(Vt.Vec3fArray.FromNumpy(np.stack([pos.min(0) - r, pos.max(0) + r])))
    else:
        ext = UsdGeom.Boundable.ComputeExtentFromPlugins(pi, Usd.TimeCode.Default())
        if ext:
            pi.CreateExtentAttr(ext)
    return pi.GetPrim()


def _prism(boxes):
    """Mesh from axis-aligned boxes (x0, x1, y0, y1, z0, z1)."""
    P, idx = [], []
    for x0, x1, y0, y1, z0, z1 in boxes:
        o = len(P)
        P += [(x, y, z) for y in (y0, y1) for x, z in ((x0, z0), (x1, z0), (x1, z1), (x0, z1))]
        for f in ((0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)):
            idx += [o + i for i in f]
    return P, [4] * (len(idx) // 4), idx


def _tree_mesh():
    P = [(x, y, z) for y in (0, .35) for x, z in ((-.05, -.05), (.05, -.05), (.05, .05), (-.05, .05))]
    P += [(x, .3, z) for x, z in ((-.28, -.28), (.28, -.28), (.28, .28), (-.28, .28))] + [(0, 1, 0)]
    counts = [4] * 4 + [3] * 4 + [4]
    idx = [0, 1, 5, 4, 1, 2, 6, 5, 2, 3, 7, 6, 3, 0, 4, 7, 8, 9, 12, 9, 10, 12, 10, 11, 12, 11, 8, 12, 11, 10, 9, 8]
    idx = [v for f in range(len(counts)) for v in reversed(idx[sum(counts[:f]):sum(counts[:f + 1])])]  # outward winding
    return P, counts, idx


def _tree_instancer(stage, path, inst):
    """Unit-height tree (trunk box + pyramid crown). inst: (id, 0, position, yaw, scale)."""
    _mesh(stage, path + "/Prototypes/tree", *_tree_mesh())
    return _instancer(stage, path, [path + "/Prototypes/tree"], inst)


# proxy prototypes: [(mesh, material)], metres, +X forward (vehicles, light arms), Y up
PROXY = {
    "light": [(_prism([(-.09, .09, 0, 8, -.09, .09), (0, 1.8, 7.8, 7.95, -.06, .06)]), "metal"),
              (_prism([(1.3, 1.95, 7.62, 7.8, -.18, .18)]), "lamp")],
    "stripe": [(_prism([(-.5, .5, 0, 1, -.5, .5)]), "paint")],  # 1.36: a unit box, scaled per stripe (viewport paint)
    "hydrant": [(_prism([(-.15, .15, 0, .7, -.15, .15), (-.22, .22, .45, .55, -.08, .08)]), "hydrant")],
    "bin": [(_prism([(-.3, .3, 0, .9, -.25, .25)]), "bin")],
    "bench": [(_prism([(-.9, .9, .4, .5, -.25, .2), (-.9, .9, .5, .95, .15, .25), (-.85, -.75, 0, .4, -.2, .2), (.75, .85, 0, .4, -.2, .2)]), "wood")],
    "tree": [(_tree_mesh(), "foliage")],
    # 1.37 Vegetation: the built-in plants (a Planting layer of a type the Library has no Park asset for)
    "shrub": [(_prism([(-.6, .6, 0, .9, -.6, .6), (-.4, .4, .9, 1.2, -.4, .4)]), "foliage")],
    "flower": [(_prism([(-.02, .02, 0, .35, -.02, .02)]), "foliage"), (_prism([(-.12, .12, .35, .45, -.12, .12)]), "flower")],
    "grasstuft": [(_prism([(-.15, .15, 0, .45, -.15, .15)]), "foliage")],
    "rock": [(_prism([(-.5, .5, 0, .45, -.4, .4), (-.3, .3, .45, .65, -.25, .25)]), "stone")],
    "hedge": [(_prism([(-1, 1, 0, 1.2, -.4, .4)]), "foliage")],
    "ac": [(_prism([(-1, 1, 0, 1.4, -1.5, 1.5), (-.6, .6, 1.4, 1.6, -.6, .6)]), "metal")],
    "crate": [(_prism([(-.45, .45, 0, .9, -.45, .45)]), "wood")],
    "bag": [(_prism([(-.3, .3, 0, .6, -.3, .3)]), "trashbag")],
    "pole": [(_prism([(-.13, .13, 0, 10, -.13, .13), (-.08, .08, 9.15, 9.35, -1.15, 1.15)]), "wood"),
             (_prism([(-.15, .15, 7.2, 8.3, -.5, -.1)]), "cabinet")],  # cross-arm across the street, a transformer
    "signal": [(_prism([(-.1, .1, 0, 6.2, -.1, .1), (0, 4.2, 5.9, 6.05, -.06, .06)]), "metal"),
               (_prism([(3.4, 3.75, 4.9, 5.9, -.18, .18)]), "signal")],
    "cabinet": [(_prism([(-.45, .45, 0, 1.3, -.25, .25)]), "cabinet")],
    "manhole": [(_prism([(-.33, .33, 0, .02, -.33, .33)]), "iron")],
    "drain": [(_prism([(-.45, .45, 0, .02, -.2, .2)]), "iron")],
    "tactile": [(_prism([(-.6, .6, 0, .03, -.45, .45)]), "tactile")],
    # weathering and micro-details: flat pieces are unit squares, sized per item by its scale
    "patch": [(_prism([(-.5, .5, 0, .01, -.5, .5)]), "patch")],
    "oil": [(_prism([(-.5, .5, 0, .005, -.5, .5)]), "oil")],
    "puddle": [(_prism([(-.5, .5, 0, .006, -.5, .5)]), "puddle")],
    "litter": [(_prism([(-.12, .12, 0, .02, -.16, .16)]), "paint")],
    "bollard": [(_prism([(-.1, .1, 0, .9, -.1, .1)]), "metal")],
    "streetsign": [(_prism([(-.04, .04, 0, 2.8, -.04, .04)]), "metal"), (_prism([(-.05, .85, 2.5, 2.75, -.02, .02)]), "signplate")],
    "rail": [(_prism([(-1, 1, .98, 1.06, -.04, .04), (-1, 1, .5, .55, -.025, .025), (-.04, .04, 0, 1, -.04, .04)]), "metal")],
    "tank": [(_prism([(x - .08, x + .08, 0, 2.6, z - .08, z + .08) for x in (-1, 1) for z in (-1, 1)]), "metal"),
             (_prism([(-1.3, 1.3, 2.5, 5.6, -1.3, 1.3)]), "wood"), (_prism([(-.9, .9, 5.6, 6.3, -.9, .9)]), "metal")],
}
def _traffic_car(length, height, roof_front, roof_back, paint):
    """Shared bodywork, glazed cabin, four low-poly tyres and lamp lenses. Forward is +X."""
    half = length / 2
    wheels, faces, indices = [], [], []
    for axle in (-half + .83, half - .83):
        for side in (-1, 1):
            base = len(wheels)
            for z in (.72, .93):
                for k in range(10):
                    angle = 2 * math.pi * k / 10
                    wheels.append((axle + .32 * math.cos(angle), .32 + .32 * math.sin(angle), side * z))
            rings = [[k, (k+1)%10, 10+(k+1)%10, 10+k] for k in range(10)]
            rings.append(list(range(10, 20)))
            for ring in rings:
                faces.append(len(ring))
                indices.extend(base + i for i in (ring if side == 1 else reversed(ring)))
    body = _prism([(-half, half, .34, .92, -.88, .88), (roof_back, roof_front, height-.05, height, -.69, .69)])
    cabin = _prism([(roof_back-.30, roof_front+.48, .92, height-.045, -.8, .8)])
    # Rake the windscreens and narrow the glass toward the roof.
    cabin = ([(x if y < 1 else roof_back if x < 0 else roof_front, y, z if y < 1 else z*.87)
              for x,y,z in cabin[0]], cabin[1], cabin[2])
    lenses = _prism([(half, half+.015, .65, .82, side*.67-.13, side*.67+.13) for side in (-1,1)])
    return [(body, paint), (cabin, "glass_dark"), ((wheels, faces, indices), "tyre"), (lenses, "lamp")]


for _k, _profile in enumerate(((4.4,1.48,.48,-.94), (3.9,1.52,.36,-1.12),
                               (4.7,1.63,.50,-1.40), (4.6,1.78,.58,-1.58))):
    PROXY["car%d" % _k] = _traffic_car(*_profile, "car_%d" % _k)
for _k in range(3):
    PROXY["person%d" % _k] = [(_prism([(-.2, .2, 0, 1.45, -.13, .13), (-.11, .11, 1.45, 1.7, -.11, .11)]), "cloth_%d" % _k)]


def _asset_tags(m):
    d = {"asset": m["file"]}  # customData keys with a colon are nested dictionaries
    if m.get("tris"):
        d["tris"] = int(m["tris"])  # Viewport Proxy picks boxes for light models
    if any(m.get("lods", ())):
        d["lods"] = Vt.StringArray(list(m["lods"]))
    if m.get("landmark"):
        d["landmark"] = True  # Viewport Proxy leaves it at full detail
    return {"metropolaris": d}


def _tag_asset(prim, m):
    """Library prototype: its source file and hand-made LOD files, for the Level Of Detail pass."""
    for k, v in _asset_tags(m)["metropolaris"].items():
        prim.SetCustomDataByKey("metropolaris:" + k, v)


def _author_scatter(stage, path, items, specs, bind, detail):
    """PointInstancer at path. items: (id, kind, position, yaw, scale); specs: kind -> proxy list or kit entry."""
    index, protos = {}, []
    for kind in sorted({it[1] for it in items}):
        pp = "%s/Prototypes/%s" % (path, _legal(kind))
        spec = specs[kind]
        if isinstance(spec, dict):  # kit asset: shared instanceable reference
            pr = stage.DefinePrim(pp, "Xform")
            pr.GetReferences().AddReference(spec["file"])
            pr.GetVariantSets().GetVariantSet("representation").SetVariantSelection(detail)
            pr.SetInstanceable(True)
            _tag_asset(pr, spec)
        else:
            UsdGeom.Xform.Define(stage, pp)
            for i, (mesh, mat) in enumerate(spec):
                _mesh(stage, "%s/m%d" % (pp, i), *mesh)
                bind("%s/m%d" % (pp, i), mat)
        index[kind] = len(protos)
        protos.append(pp)
    return _instancer(stage, path, protos, [(i, index[k], q, y, s, *lean) for i, k, q, y, s, *lean in items], pad=10.0)


def _promenade(rings, P, gy=None, roads=()):
    """1.23 11 Dress: the Promenade along water edges. rings: [(id, [(x, z), ...])] of water polygons. On the land side of
    each ring: a railing at the water (pieces of at most 4 m, 0.6 m out), lamps every Promenade Spacing metres (2 m out,
    the arm over the water) and benches between them (3.2 m out, facing the water). Nothing stands on a ground road
    (roads: features with 3D pts and width). Each ring has its own random stream. Items: (id, kind, (x, y, z), yaw,
    scale), as _street_scatter's."""
    out, sp = [], max(5.0, float(P["promenade_spacing"]))
    segs = [((a[0], a[2]), (b[0], b[2]), g["width"] / 2 + 1.0) for g in roads for a, b in zip(g["pts"], g["pts"][1:])]

    def free(q):
        return not any(_seg_dist(q, a, b) < r for a, b, r in segs)

    def put(iid, kind, x, z, yaw, scale=(1, 1, 1)):
        if free((x, z)):
            out.append((iid, kind, (x, gy(x, z) if gy else 0.0, z), yaw, scale))
    for rid, ring in rings:
        ring = [tuple(q) for q in ring]
        if len(ring) > 3 and ring[0] == ring[-1]:
            ring = ring[:-1]
        if len(ring) < 3:
            continue
        rng = random.Random("%s:promenade:%s" % (P["seed_dressing"], rid))
        sgn = 1.0 if sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1])) > 0 else -1.0
        lamp, bench, s = rng.random() * sp, (rng.random() + .5) * sp * .5, 0.0
        for k, (a, b) in enumerate(zip(ring, ring[1:] + ring[:1])):
            L = math.hypot(b[0] - a[0], b[1] - a[1])
            if L < 1e-6:
                continue
            tx, tz = (b[0] - a[0]) / L, (b[1] - a[1]) / L
            ox, oz = sgn * tz, -sgn * tx  # outward: away from the water
            n = max(1, int(math.ceil(L / 4.0)))
            for j in range(n):  # the railing at the water's edge
                u = (j + .5) * L / n
                put("%s_pr%d_%d" % (rid, k, j), "rail", a[0] + tx * u + ox * .6, a[1] + tz * u + oz * .6,
                    math.atan2(-tz, tx), (L / n / 2, 1, 1))
            while lamp < s + L:  # lamps: the arm (+x) points over the water
                u = lamp - s
                put("%s_pl%d" % (rid, int(lamp)), "light", a[0] + tx * u + ox * 2.0, a[1] + tz * u + oz * 2.0, math.atan2(oz, -ox))
                lamp += sp
            while bench < s + L:  # benches: their front (-z) faces the water
                u = bench - s
                put("%s_pb%d" % (rid, int(bench)), "bench", a[0] + tx * u + ox * 3.2, a[1] + tz * u + oz * 3.2, math.atan2(ox, oz))
                bench += sp * (.8 + .4 * rng.random())
            s += L
    return out


def _paint_stripes(sid, at, yaw_of, s0, s1, j0, j1, w, sw, layout):
    """1.36 viewport paint: the stripes of one street stretch as flat boxes (id, 'stripe', position, yaw, (along, thick, across)), the rules the
    road material paints with (_road_material): lane dashes, a dashed centre line on streets 8 m+ or a solid double one from 12 m, edge lines
    on 8 m+, stop lines before a junction (6 m+), zebra crossings in the crossing street's sidewalk band. Houdini's viewport cannot draw the
    MaterialX paint, so these show it there (proxy purpose); lane arrows are left to the render."""
    half, out = w / 2, []
    back, forward, lw, split, park = layout
    a, b = s0 + 1.8, s1 - 1.8

    def put(tag, s, off, along, across, y=.07):
        q, tg = at(s, off, y)
        out.append(("%s_%s" % (sid, tag), "stripe", q, yaw_of(tg), (along, .02, across)))

    def run(tag, off, step, on, width):  # dashes `on` m long every `step` m between the stop lines (solid: on == step)
        s, k = a, 0
        while s < b - .5:
            ln = min(on, b - s)
            put("%s_%d" % (tag, k), s + ln / 2, off, ln, width)
            s, k = s + step, k + 1
    if b - a > 1.0:
        if w >= 12 and back and forward:
            for sd in (1, -1):
                run("c%d" % (sd > 0), split + sd * .16, 8.0, 8.0, .12)
        elif w >= 8 and back and forward:
            run("c0", split, 9.0, 3.0, .15)
        for sd, lanes in ((1, forward), (-1, back)):
            for rk in range(1, lanes):
                run("d%d_%d" % (sd > 0, rk), split + sd * rk * lw, 6.0, 2.0, .15)
            if park:
                boundary = s0 + PARKING_START - PARKING_PITCH / 2
                index = 0
                while boundary < s1 - PARKING_START + PARKING_PITCH / 2 and s1-s0 > 2*PARKING_START:
                    put("bay%d_%d" % (sd > 0,index), boundary, sd*(half-(park+.35)/2), .105, park-.35)
                    put("park%d_%d" % (sd > 0,index), boundary, sd*(half-park), .82, .12)
                    boundary += PARKING_PITCH
                    index += 1
        if w >= 8:
            for sd in (1, -1):
                run("e%d" % (sd > 0), sd * (half - .35), 8.0, 8.0, .15)
    if w >= 6:
        for end, s, sd in ((j1, s1 - 1.2, 1), (j0, s0 + 1.2, -1)):  # the lanes that run toward the junction, on the right of travel
            span = half - park - .3 - sd * split
            if end and span > 0:
                put("stop%d" % (sd > 0), s, split + sd * span / 2, .4, span)
    if sw > 0:
        for end, s, tag in ((j1, s1 + sw / 2, "x1"), (j0, s0 - sw / 2, "x0")):
            if end:
                off = -half + .75
                k = 0
                while off < half - .5:
                    put("%s_%d" % (tag, k), s, off, sw * .8, .5)
                    off, k = off + 1.0, k + 1
    return out


def _street_scatter(spans, P, zone_at, choice, gy=None):
    """Street-level layers from street spans: sidewalks, markings, lights, furniture, trees, vehicles, people.
    Everything is placed relative to the span (curb offsets, junction clearances) and the area type on each side."""
    out = {k: [] for k in ("sidewalks", "paint", "lights", "furniture", "trees", "vehicles", "people",
                           "roaddetail", "utilities", "signals", "cables", "weathering", "micro")}
    age = P["weather_amount"] * REGIONS[P["region"]].get("age", 1.0)
    overhead = "overhead" in REGIONS[P["region"]].get("extras", ())
    segs = {}  # ground street segments bucketed on a 50 m grid
    for g in {id(sp[0]): sp[0] for sp in spans}.values():
        for a, b in zip(g["pts"], g["pts"][1:]):
            for i in range(math.floor((min(a[0], b[0]) - 10) / 50), math.floor((max(a[0], b[0]) + 10) / 50) + 1):  # padded:
                for j in range(math.floor((min(a[2], b[2]) - 10) / 50), math.floor((max(a[2], b[2]) + 10) / 50) + 1):  # one-cell lookup
                    segs.setdefault((i, j), []).append(((a[0], a[2]), (b[0], b[2]), g))

    def in_road(q, own):
        return any(g is not own and _seg_dist(q, a, b) < g["width"] / 2 + .3
                   for a, b, g in segs.get((math.floor(q[0] / 50), math.floor(q[1] / 50)), ()))

    def off_curb(q, own, lim):  # an offset point that swung across its own street at a sharp bend
        return any(g is own and _seg_dist(q, a, b) < lim for a, b, g in segs.get((math.floor(q[0] / 50), math.floor(q[1] / 50)), ()))
    sw, seed = P["sidewalk"], P["seed_dressing"]
    cb = max(0.0, min(float(P["dress_curb"]), sw - 1.2))  # 1.23 Dress: Curb Offset, inside the sidewalk
    for g, n, cum, s0, s1, j0, j1 in spans:
        L, w, sid = s1 - s0, g["width"], "%s_%d" % (g["id"], n)
        if L < 4:
            continue
        rng = random.Random("%s:%s" % (seed, sid))

        def at(s, off, y):  # point at arc length s, off metres to the right of the direction of travel, y above ground
            q, tg = _at(g["pts"], cum, s)
            x, z = q[0] - tg[1] * off, q[1] + tg[0] * off
            lift = _road_lift(w) if y < .1 else 0.0  # on the carriageway: up with its surface; the sidewalk stays
            return (x, y + lift + (gy(x, z) if gy else 0.0), z), tg

        yaw_of = lambda tg: math.atan2(-tg[1], tg[0])
        car = lambda: rng.choice(choice["car"]) if choice.get("car") else "car%d" % rng.randrange(4)
        car_yaw = LIB_YAW if choice.get("car") else 0.0
        mid = s0 + L / 2
        zone = {side: (zone_at(at(mid, side * (w / 2 + sw + 12), 0)[0][::2]) if zone_at else "residential") for side in (1, -1)}  # (x, z)
        main = g["props"].get("class") in ("primary", "motorway", "trunk") or w >= 12
        layout = road_lanes(g)
        back, forward, pitch, split, parking = layout
        sidewalk_start = {layer: len(out[layer]) for layer in ("people", "lights", "furniture", "trees")}
        if P["lay_roads"]:
            if sw > 0:
                for side in (1, -1):
                    steps = max(1, int(L / 5))
                    out["sidewalks"].append((sid, [at(s0 + L * k / steps, side * (w / 2 + sw / 2), .2)[0] for k in range(steps + 1)]))
            if P["view_paint"]:  # 1.36: the stripes the viewport draws instead of the MaterialX paint
                out["paint"] += _paint_stripes(sid, at, yaw_of, s0, s1, j0, j1, w, sw, layout)
        lights = []  # 1.35: the lane lines, crosswalks and stop lines are the road material's (_street_primvars), not geometry
        if P["lay_lights"]:
            for side in (1, -1):
                sp = max(1.0, P["light_spacing"]) * (2 if zone[side] == "farm" else 1)
                s = s0 + 4 + (sp / 2 if side == -1 else 0)
                while s < s1 - 4:
                    q, tg = at(s, side * (w / 2 + .5 + cb), .2)
                    lights.append((side, s))
                    yl = math.atan2(-(-side * tg[0]), side * tg[1])
                    out["lights"].append(("%s_l%d_%d" % (sid, side, int(s)), *((rng.choice(choice["light"]), q, yl + LIB_YAW)
                                          if choice.get("light") else ("light", q, yl)), (1, 1, 1)))
                    s += sp
        for side in (1, -1):
            rules = STREET[zone[side]]
            if P["lay_trees"] and sw >= 2.5 and rules["trees"]:
                sp = 100 / (rules["trees"] * P["dens_trees"]) if P["dens_trees"] else 1e9
                s = s0 + 6 + rng.random() * sp
                while s < s1 - 6:
                    if all(abs(s - ls) > 3 for sd, ls in lights if sd == side):
                        h = 5 + rng.random() * 4
                        q, _ = at(s, side * (w / 2 + 1.0 + cb), .2)
                        out["trees"].append(("%s_t%d_%d" % (sid, side, int(s)), *((rng.choice(choice["tree"]), q, rng.random() * 6.28,
                                             (h / 7, h / 7, h / 7)) if choice.get("tree") else ("tree", q, rng.random() * 6.28, (h * .7, h, h * .7)))))
                    s += sp * (.8 + .4 * rng.random())
            if P["lay_furniture"] and L > 14:
                for k in range(int(L * rules["furn"] * P["dens_furniture"] / 100 + rng.random())):
                    s, r = s0 + 7 + rng.random() * (L - 14), rng.random()
                    kind, off = (("hydrant", w / 2 + .4 + cb) if r < .25 else ("bin", w / 2 + .6 + cb) if r < .7
                                 else ("bench", w / 2 + sw - .4))
                    kind = rng.choice(choice.get(kind) or [kind])
                    q, tg = at(s, side * off, .2)
                    out["furniture"].append(("%s_f%d_%d" % (sid, side, k), kind, q, yaw_of(tg) + (math.pi if side == 1 else 0), (1, 1, 1)))
            if P["lay_people"] and rules["people"]:
                for k in range(int(L * rules["people"] * P["dens_people"] / 100 + rng.random())):
                    r = rng.random()  # people gather near crossings
                    s = s0 + rng.random() * min(12, L) if r < .2 else s1 - rng.random() * min(12, L) if r < .4 else s0 + rng.random() * L
                    q, _ = at(s, side * (w / 2 + .4 + rng.random() * max(sw - .8, .1)), .2)
                    out["people"].append(("%s_p%d_%d" % (sid, side, k), rng.choice(choice["person"]) if choice.get("person") else
                                          "person%d" % rng.randrange(3), q, rng.random() * 6.28, (1, 1, 1)))
            if P["lay_vehicles"] and rules["parked"] and parking and L > 20:
                s = s0 + PARKING_START
                while s < s1 - PARKING_START:
                    if rng.random() < rules["parked"] * P["dens_vehicles"] * PARKING_PITCH / 100:
                        q, tg = at(s, side * (w / 2 - parking / 2), .06)
                        out["vehicles"].append(("%s_k%d_%d" % (sid, side, int(s)), car(), q, yaw_of(tg) + car_yaw, (1, 1, 1)))
                    s += PARKING_PITCH
        if P["lay_vehicles"] and L > 16:
            for d, lanes in ((1, forward), (-1, back)):
                for k in range(lanes):
                    off = split + d * pitch * (k + .5)
                    ss = sorted(s0 + 8 + rng.random() * (L - 16) for _ in range(int(L * (3 if main else 1.5) * P["dens_vehicles"] / 100 + rng.random())))
                    last = -1e9
                    for s in ss:
                        if s - last < 8:
                            continue
                        last = s
                        q, tg = at(s, off, .06)
                        out["vehicles"].append(("%s_v%d_%d_%d" % (sid, d, k, int(s)), car(), q,
                                                yaw_of(tg) + (0 if d == 1 else math.pi) + car_yaw, (1, 1, 1)))
        # road details and utilities: their own random stream, so the layers above stay as they were
        ru = random.Random("%s:ut:%s" % (seed, sid))
        if P["lay_roaddetail"]:
            for end, d in ((j1, 1), (j0, -1)):  # stop line across the approaching lanes, before the zebra
                if end and w >= 6 and sw > 0:
                    for side in (1, -1):  # tactile paving where the crossing meets each curb
                        q, tg = at(s1 + sw / 2 if d == 1 else s0 - sw / 2, side * (w / 2 + .6), .2)
                        out["roaddetail"].append(("%s_tp%d_%d" % (sid, d, side), "tactile", q, yaw_of(tg), (1, 1, 1)))
            if L > 20:
                for k in range(int(L / 60 + ru.random())):  # manholes in the lanes
                    q, tg = at(s0 + 8 + ru.random() * (L - 16), (ru.random() - .5) * w * .6, .065)
                    out["roaddetail"].append(("%s_mh%d" % (sid, k), "manhole", q, ru.random() * 6.28, (1, 1, 1)))
                for side in (1, -1):  # storm drains at the curb, between crossings
                    s = s0 + 10 + ru.random() * 10
                    while s < s1 - 6:
                        q, tg = at(s, side * (w / 2 - .3), .065)
                        if not off_curb((q[0], q[2]), g, w / 2 - .6):
                            out["roaddetail"].append(("%s_dr%d_%d" % (sid, side, int(s)), "drain", q, yaw_of(tg), (1, 1, 1)))
                        s += 30
        if P["lay_utilities"]:
            n_util = (len(out["signals"]), len(out["utilities"]))
            if w >= 9 or main:  # traffic signals on the right curb where the street meets a junction
                for end, d in ((j1, 1), (j0, -1)):
                    if end:
                        q, tg = at(s1 - .5 if d == 1 else s0 + .5, d * (w / 2 + .5), .2)
                        out["signals"].append(("%s_sig%d" % (sid, d), "signal", q, math.atan2(-(-d * tg[0]), d * tg[1]), (1, 1, 1)))
            for side in (1, -1):
                rules = STREET[zone[side]]
                if rules["boxes"] and L > 12:  # utility cabinets at the back of the sidewalk
                    for k in range(int(L * rules["boxes"] / 100 + ru.random())):
                        q, tg = at(s0 + 6 + ru.random() * (L - 12), side * (w / 2 + sw - .5), .2)
                        out["utilities"].append(("%s_cb%d_%d" % (sid, side, k), "cabinet", q, yaw_of(tg), (1, 1, 1)))
            side = -1  # one overhead line per street, on the left curb, where the area type has one
            if (rules_ := STREET[zone[side]])["poles"] or (overhead and zone[side] not in ("skyscraper", "park")):
                poles, s = [], s0 + 3
                while s < s1 - 3:
                    q, tg = at(s, side * (w / 2 + max(sw - .4, .3)), .2)
                    poles.append((q, tg))
                    out["utilities"].append(("%s_pl%d" % (sid, int(s)), "pole", q, yaw_of(tg), (1, 1, 1)))
                    s += 38 + ru.random() * 6
                for wire in (-1, 1):  # two wires from the cross-arm ends, sagging between poles
                    pts = []
                    for i, (q, tg) in enumerate(poles):
                        a = (q[0] - tg[1] * wire * .95, q[1] + 9.25, q[2] + tg[0] * wire * .95)
                        if pts:
                            b = pts[-1]
                            pts.append(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2 - .7, (a[2] + b[2]) / 2))
                        pts.append(a)
                    if len(pts) > 2:
                        out["cables"].append(("%s_w%d" % (sid, wire), pts))
            for layer, n0 in (("signals", n_util[0]), ("utilities", n_util[1])):  # never in another street's carriageway
                out[layer][n0:] = [it for it in out[layer][n0:] if not in_road((it[2][0], it[2][2]), g)]
        # weathering and micro-details: their own random streams as well
        wear = age * (STREET[zone[1]]["wear"] + STREET[zone[-1]]["wear"]) / 2
        if P["lay_weathering"] and wear > 0 and L > 12:
            rw = random.Random("%s:wx:%s" % (P["seed_weather"], sid))
            for k in range(int(L * wear / 40 + rw.random())):  # asphalt repairs, inside the carriageway
                q, tg = at(s0 + 6 + rw.random() * (L - 12), (rw.random() - .5) * w * .6, .062)
                out["weathering"].append(("%s_pa%d" % (sid, k), "patch", q, yaw_of(tg), (1.5 + rw.random() * 4, 1, 1 + rw.random() * w * .2)))
            lanes_ = [split + d * pitch * (k + .5) for d, lanes in ((1, forward), (-1, back)) for k in range(lanes)]
            for k in range(int(L * wear / 25 + rw.random())):  # oil drips down the middle of the lanes
                q, tg = at(s0 + 6 + rw.random() * (L - 12), rw.choice(lanes_) + (rw.random() - .5) * .4, .061)
                out["weathering"].append(("%s_oil%d" % (sid, k), "oil", q, yaw_of(tg), (.8 + rw.random() * 1.2, 1, .5 + rw.random() * .5)))
        if P["lay_micro"]:
            rm = random.Random("%s:mc:%s" % (seed, sid))
            n_mic = len(out["micro"])
            for side in (1, -1):
                for k in range(int(L * STREET[zone[side]]["litter"] / 100 + rm.random())):  # litter in the gutter and on the sidewalk
                    gutter = rm.random() < .4 or sw <= 0
                    off = w / 2 - .25 if gutter else w / 2 + .3 + rm.random() * max(sw - .6, .1)
                    q, _ = at(s0 + 2 + rm.random() * max(L - 4, 0), side * off, .065 if gutter else .2)
                    out["micro"].append(("%s_lt%d_%d" % (sid, side, k), "litter", q, rm.random() * 6.28, (1, 1, 1)))
                if L > 16 and rm.random() < .5:  # a puddle in the gutter
                    q, tg = at(s0 + 6 + rm.random() * (L - 12), side * (w / 2 - .6), .063)
                    out["micro"].append(("%s_pd%d" % (sid, side), "puddle", q, yaw_of(tg), (1.5 + rm.random() * 3, 1, .6 + rm.random() * .5)))
                if sw > 0 and zone[side] in ("skyscraper", "commercial"):  # bollards at the curb by each crossing
                    for end, s in ((j0, s0), (j1, s1)):
                        if end:
                            for k in (1, 2):
                                q, tg = at(s + (k * 1.4 if s == s0 else -k * 1.4), side * (w / 2 + .35), .2)
                                out["micro"].append(("%s_bo%d_%d_%d" % (sid, side, int(s), k), "bollard", q, yaw_of(tg), (1, 1, 1)))
            if j1 and sw > 0:  # street name sign on the left corner (signals stand on the right)
                q, tg = at(s1 - .6, -(w / 2 + .4), .2)
                out["micro"].append(("%s_ss" % sid, "streetsign", q, yaw_of(tg) + math.pi, (1, 1, 1)))
            out["micro"][n_mic:] = [it for it in out["micro"][n_mic:] if not in_road((it[2][0], it[2][2]), g)]
        # At an acute junction or tight bend the new curb can swing into another carriageway.
        # Cull after generating the span so rejection consumes no extra random draws.
        for layer, start in sidewalk_start.items():
            out[layer][start:] = [item for item in out[layer][start:]
                                  if not in_road(item[2][::2], g) and not off_curb(item[2][::2], g, w / 2 - .04)]
    vary_scatter(out, P)  # 1.33 Variation: scale and rotation of the Randomize-d groups, after every other layer drew its own stream
    return out


def _facade(l, S, rng, out, xf, yaw, es, occupancy, detail, seed, extras=()):
    """Facade modules on a placeholder building, tier by tier: a glass band per floor (lit or dark), floor ledges,
    vertical fins, a cornice, stacked balconies on the street face, and a shopfront with awning and fascia sign.
    S: facade style (FACADE entry merged with the region's overrides). extras: regional pieces (mansard, blades, ac,
    escapes). out: kind -> [(id, 0, position, yaw, scale)] unit-cube instances. Bands, storefronts, blade signs and
    mansards are always made; the rest only when `detail` (inside the facade detail distance). Details draw from
    their own random stream, so moving the detail camera never changes which windows are lit."""
    (t0, t1), (cx, cz), w, d, h = l["t"], l["c"], l["w"], l["d"], l["h"]
    zf = -l["side"]  # local z of the street face
    rd = random.Random("%s:fd:%s" % (seed, l["id"]))

    def put(kind, key, lx, y, lz, sx, sy, sz):
        q = (cx + t0 * lx - t1 * lz, y, cz + t1 * lx + t0 * lz)
        out.setdefault(kind, []).append(("%s_%s" % (l["id"], key), 0, xf(q), yaw, (sx * es, sy * es, sz * es)))

    shop = l["row"] == 0 and h > 8 and rd.random() < S["shop"]
    for ti, (wf, y0, y1, *_) in enumerate(TIERS[l["family"]]):
        if wf < .3:
            continue  # spire
        tw, td, ya, yb = w * wf, d * wf, h * y0, h * y1
        floors = int((yb - ya) / S["fh"])
        if floors < 1:
            continue
        fh = (yb - ya) / floors
        for f in range(floors):
            y = ya + f * fh
            lit = rng.random() < occupancy
            if not (ti == 0 and f == 0 and shop):
                put("lit" if lit else "dark", "w%d_%d" % (ti, f), 0, y + fh * (1 - S["glass"]) / 2, 0, tw + .3, fh * S["glass"], td + .3)
            if detail and S["ledge"] and f and f % S["ledge"] == 0:
                put("trim", "l%d_%d" % (ti, f), 0, y - .15, 0, tw + .6, .3, td + .6)
        if ti == 0 and shop:
            put("shop", "sf", 0, .2, zf * (td / 2 + .1), tw * .92, fh - 1.2, .3)
            if detail:
                put("awning_%d" % rd.randrange(3), "aw", 0, fh - 1.0, zf * (td / 2 + .9), tw * .85, .15, 1.6)
                put(rd.choice(("sign_a", "sign_b")), "fascia", 0, fh - .85, zf * (td / 2 + .2), tw * .7, .75, .25)
        if not detail:
            continue
        put("trim", "c%d" % ti, 0, yb - 1.2, 0, tw + .8, 1.0, td + .8)  # cornice band just under the roof edge
        if S["fin"]:
            for span, along in (("x", tw), ("z", td)):
                nfin = int(along / S["fin"])
                for k in range(1, nfin):
                    a = -along / 2 + k * along / nfin
                    for s in (1, -1):
                        if span == "x":
                            put(S["fin_mat"], "f%dx%d_%d" % (ti, k, s), a, ya, s * (td / 2 + .2), .35, yb - ya, .5)
                        else:
                            put(S["fin_mat"], "f%dz%d_%d" % (ti, k, s), s * (tw / 2 + .2), ya, a, .5, yb - ya, .35)
        if ti == 0 and S["balc"]:  # balconies stack in columns, as built
            cols = max(1, int(tw / 7))
            for k in range(cols):
                if rd.random() < S["balc"]:
                    a = -tw / 2 + (k + .5) * tw / cols
                    for f in range(1, floors):
                        put("trim", "b%d_%d" % (k, f), a, ya + f * fh, zf * (td / 2 + .7), 3.0, .2, 1.4)
                        put("metal", "r%d_%d" % (k, f), a, ya + f * fh + .2, zf * (td / 2 + 1.35), 3.0, 1.0, .08)
        if ti == 0:
            for f in S.get("rows", ()):  # full-width balconies on chosen floors (Haussmann: 2nd and 5th)
                if 0 < f < floors:
                    put("trim", "rw%d" % f, 0, ya + f * fh, zf * (td / 2 + .5), tw, .2, 1.0)
                    put("metal", "rr%d" % f, 0, ya + f * fh + .2, zf * (td / 2 + .95), tw, 1.0, .06)
            if "ac" in extras:  # wall-hung air conditioners
                cols = max(1, int(tw / 4))
                for f in range(1, floors):
                    for k in range(cols):
                        if rd.random() < .3:
                            put("metal", "ac%d_%d" % (k, f), -tw / 2 + (k + .5) * tw / cols, ya + f * fh + .3, zf * (td / 2 + .4), .9, .6, .5)
            if "escapes" in extras and floors > 2:  # fire escape: a platform per floor between two stringers
                a = (rd.random() - .5) * max(tw - 4, 0)
                for f in range(1, floors):
                    put("metal", "fe%d" % f, a, ya + f * fh, zf * (td / 2 + .7), 3.2, .12, 1.3)
                for s in (-1, 1):
                    put("metal", "fs%d" % s, a + s * 1.6, ya + fh, zf * (td / 2 + 1.3), .08, (floors - 1) * fh + 1.0, .08)
    tiers = [tr for tr in TIERS[l["family"]] if tr[0] >= .3]
    if "mansard" in extras and tiers:  # zinc mansard roof with dormers on the street side
        wf = tiers[-1][0]
        tw, td, yb = w * wf, d * wf, h * tiers[-1][2]
        put("roof", "mz", 0, yb, 0, tw - 1.2, 3.2, td - 1.2)
        put("roof", "mz2", 0, yb + 3.2, 0, tw - 4.0, .9, td - 4.0)
        if detail:
            for k in range(max(1, int(tw / 4))):
                put("trim", "dm%d" % k, -tw / 2 + (k + .5) * tw / max(1, int(tw / 4)), yb + .6, zf * (td / 2 - .9), 1.3, 1.7, 1.2)
    if "blades" in extras and l["row"] == 0 and h > 10:  # vertical blade signs on the street face
        for k in range(1 + (rd.random() < .5)):
            s = 1 if k else -1
            tw = w * tiers[0][0] if tiers else w
            sh = min(h - 5, 4 + rd.random() * 10)
            put(rd.choice(("sign_a", "sign_b")), "bl%d" % k, s * (tw / 2 - 1.2), 4.5, zf * (d * (tiers[0][0] if tiers else 1) / 2 + .9), .3, sh, 1.4)


def _wear(l, fam, wout, mout, xf, yaw, es, wear, micro, seed):
    """Weathering and micro-details on a placeholder building. wear: grime amount for this building (0: none);
    wout gets a grime band at the foot of the walls and streaks running down from each roof edge; with micro, mout
    gets downspouts at the front corners, wall vents, satellite dishes and posters. Own random streams, so neither
    changes facades, windows or signs."""
    (t0, t1), (cx, cz), w, d, h = l["t"], l["c"], l["w"], l["d"], l["h"]
    zf = -l["side"]  # local z of the street face

    def put(out, kind, key, lx, y, lz, sx, sy, sz):
        q = (cx + t0 * lx - t1 * lz, y, cz + t1 * lx + t0 * lz)
        out.setdefault(kind, []).append(("%s_%s" % (l["id"], key), 0, xf(q), yaw, (sx * es, sy * es, sz * es)))
    tiers = [tr for tr in TIERS[fam] if tr[0] >= .3 and len(tr) == 3]  # no spires or chimneys
    if wear > 0:
        rw = random.Random("%s:wb:%s" % (seed, l["id"]))
        for ti, (wf, y0, y1) in enumerate(tiers):
            tw, td, ya, yb = w * wf, d * wf, h * y0, h * y1
            if ti == 0:  # splash grime at the foot of the walls
                put(wout, "grime", "gb", 0, 0, 0, tw + .12, .4 + 1.2 * min(wear, 1), td + .12)
            for face, along, off in ((1, tw, td / 2 + .18), (-1, tw, td / 2 + .18), (2, td, tw / 2 + .18), (-2, td, tw / 2 + .18)):
                for k in range(int(along / 6 * min(wear, 1.5) + rw.random())):  # streaks under the roof edge
                    a, ln = (rw.random() - .5) * (along - 1), (yb - ya) * (.1 + .5 * rw.random()) * min(wear, 1)
                    if ln < .5:
                        continue
                    sw_ = .3 + rw.random() * .9
                    if abs(face) == 1:
                        put(wout, "grime", "st%d_%d_%d" % (ti, face, k), a, yb - .2 - ln, face * off, sw_, ln, .04)
                    else:
                        put(wout, "grime", "st%d_%d_%d" % (ti, face, k), face // 2 * off, yb - .2 - ln, a, .04, ln, sw_)
    if micro and tiers and h > 5:
        rm = random.Random("%s:mb:%s" % (seed, l["id"]))
        wf, y0, y1 = tiers[0]
        tw, td, yb = w * wf, d * wf, h * y1
        for s in (-1, 1):  # downspouts down the front corners
            put(mout, "iron", "ds%d" % s, s * (tw / 2 - .3), 0, zf * (td / 2 + .14), .16, yb, .16)
        for k in range(rm.randrange(4)):  # vents on the side walls
            s = rm.choice((-1, 1))
            put(mout, "cabinet", "vt%d" % k, s * (tw / 2 + .12), 2.5 + rm.random() * max(yb - 4, 0), (rm.random() - .5) * (td - 2), .25, .5, .7)
        if fam in ("block", "house", "setback") and rm.random() < .6:  # satellite dishes on the front roof edge
            for k in range(1 + rm.randrange(2)):
                put(mout, "paint", "sd%d" % k, (rm.random() - .5) * (tw - 2), yb, zf * (td / 2 - .7), .8, .8, .1)
        if l["row"] == 0 and rm.random() < .4:  # posters at eye level on a side wall
            s = rm.choice((-1, 1))
            for k in range(min(1 + rm.randrange(3), int((td - 2) / 1.4))):
                put(mout, "poster_%d" % rm.randrange(2), "po%d" % k, s * (tw / 2 + .06), 1.0 + rm.random() * .4,
                    zf * (td / 2 - 1.2 - k * 1.4), .03, 1.2, 1.0)


def _cube_instancer(stage, path, inst):
    _mesh(stage, path + "/Prototypes/cube", *_boxes([(1, 0, 1)]))
    return _instancer(stage, path, [path + "/Prototypes/cube"], inst)


def _custom_proto(stage, path, usd_file, stretch):
    """Reference a building asset and normalize it: base centred on the origin, unit footprint."""
    src = Usd.Stage.Open(usd_file)
    dp = src and (src.GetDefaultPrim() or next(iter(src.GetPseudoRoot().GetChildren()), None))
    if not dp:
        raise ValueError("Custom model %r: cannot open, or it has no root prim" % usd_file)
    # shortcut: assumes a Y-up, metre asset; add an up-axis fix when a Z-up kit shows up
    r = UsdGeom.BBoxCache(Usd.TimeCode.Default(), ["default", "render", "proxy"]).ComputeWorldBound(dp).ComputeAlignedRange()
    if r.IsEmpty():
        raise ValueError("Custom model %r has no geometry bounds" % usd_file)
    mn, sz = r.GetMin(), r.GetSize()
    foot = max(sz[0], sz[2])
    x = UsdGeom.Xform.Define(stage, path)
    x.AddScaleOp().Set(Gf.Vec3f(1 / sz[0], 1 / sz[1], 1 / sz[2]) if stretch else Gf.Vec3f(1 / foot))
    x.AddTranslateOp().Set(Gf.Vec3d(-(mn[0] + sz[0] / 2), -mn[1], -(mn[2] + sz[2] / 2)))
    stage.DefinePrim(path + "/asset").GetReferences().AddReference(usd_file, dp.GetPath())


def _camera(stage, path, eye, target):
    cam = UsdGeom.Camera.Define(stage, path)
    cam.AddTransformOp().Set(Gf.Matrix4d().SetLookAt(Gf.Vec3d(*eye), Gf.Vec3d(*target), Gf.Vec3d(0, 1, 0)).GetInverse())
    cam.CreateFocalLengthAttr(24)
    cam.CreateHorizontalApertureAttr(36)
    cam.CreateVerticalApertureAttr(20.25)
    cam.CreateClippingRangeAttr(Gf.Vec2f(.3, 50000))


def _facade_mat(kind, R):
    """Material of a facade piece kind; 'trim__<style>' / 'roof__<style>': a painted style's own trim and roof (1.17)."""
    base, _, st = kind.partition("__")
    if st:
        return {"trim": "style_%s_trim" % st if REGIONS[st].get("trim") else "stone", "roof": "style_%s_roof" % st}[base]
    return {"trim": "region_trim" if R.get("trim") else "stone", "roof": "region_roof"}.get(kind, kind)


STREET_TEXTURES = ("asphalt_color.png", "asphalt_rough.png", "asphalt_normal.png", "paint_wear.png", "arrows.png", "road_damage.png", "road_pool.png")  # textures/street/
ROAD_TILE = 6.0  # m: one repeat of the asphalt textures
GRASS_TEXTURES = ("grass_color.png", "grass_rough.png", "grass_normal.png", "grass_patches.png")  # 1.37 textures/grass/
ARROW_CELLS = 5  # arrows.png: straight, left, right, straight + right, straight + left; a cell is 1.4 m wide and 4.2 m long on the street


def street_tex_dir(hda_path=""):
    """1.35: the folder of the baked street textures (tools/build_street_textures.py): textures/street beside the otls folder of the
    HDA file (repo, install, or h20.5/otls one level further up) or beside src/. "" when there are none: the road is flat asphalt."""
    cands, f = [], globals().get("__file__")
    if hda_path:
        d = os.path.dirname(os.path.abspath(hda_path))
        cands += [os.path.join(d, "..", "textures", "street"), os.path.join(d, "..", "..", "textures", "street")]
    if f:
        cands.append(os.path.join(os.path.dirname(os.path.abspath(f)), "..", "textures", "street"))
    for c in cands:
        if all(os.path.isfile(os.path.join(c, n)) for n in STREET_TEXTURES):
            return os.path.normpath(c).replace("\\", "/")
    return ""


class _H:
    """A node output: the shader prim, the output's name and its value type."""
    __slots__ = ("sh", "name", "typ")

    def __init__(self, sh, name, typ):
        self.sh, self.name, self.typ = sh, name, typ


class _K:
    """A constant of an explicit value type (colours: Gf.Vec3f is a float3 otherwise)."""
    __slots__ = ("v", "t")

    def __init__(self, v, t):
        self.v, self.t = v, t


class _MX:
    """1.35: a MaterialX node graph written as UsdShade shaders under `base`. n(nodedef, type, **inputs) -> the output handle (a list
    for outs=[(name, type), ...]); an input is a handle (connected), a float, a string, an asset path or a _K. The helpers (add, mul,
    ge ...) are float nodes; masks are 0 / 1 floats (ge, le, rng), so `and` is mul and `or` is mx_."""
    F = Sdf.ValueTypeNames.Float

    def __init__(self, stage, base):
        self.stage, self.base, self.k = stage, base, 0

    def n(self, nd, typ, outs=None, **ins):
        self.k += 1
        sh = UsdShade.Shader.Define(self.stage, "%s/%s%d" % (self.base, nd.split("_")[1], self.k))
        sh.CreateIdAttr(nd)
        for key, v in ins.items():
            if isinstance(v, _H):
                sh.CreateInput(key, v.typ).ConnectToSource(v.sh.ConnectableAPI(), v.name)
            elif isinstance(v, _K):
                sh.CreateInput(key, v.t).Set(v.v)
            else:
                tn = {float: self.F, int: self.F, str: Sdf.ValueTypeNames.String, Sdf.AssetPath: Sdf.ValueTypeNames.Asset}[type(v)]
                sh.CreateInput(key, tn).Set(float(v) if tn == self.F else v)
        hs = [_H(sh, o, t) for o, t in (outs or (("out", typ),))]
        for h in hs:
            sh.CreateOutput(h.name, h.typ)
        return hs[0] if len(hs) == 1 else hs

    def f2(self, nd, a, b):
        return self.n(nd, self.F, in1=a, in2=b)

    def add(self, a, b):
        return self.f2("ND_add_float", a, b)

    def sub(self, a, b):
        return self.f2("ND_subtract_float", a, b)

    def mul(self, a, b):
        return self.f2("ND_multiply_float", a, b)

    def div(self, a, b):
        return self.f2("ND_divide_float", a, b)

    def mod(self, a, b):
        return self.f2("ND_modulo_float", a, b)

    def mx_(self, a, b):
        return self.f2("ND_max_float", a, b)

    def ab(self, a):
        return self.n("ND_absval_float", self.F, **{"in": a})

    def fl(self, a):
        return self.n("ND_floor_float", self.F, **{"in": a})

    def mn(self, a, b):
        return self.f2("ND_min_float", a, b)

    def cl(self, a, lo, hi):  # min / max rather than ND_clamp_float: its limits are constants in some renderers
        return self.mn(self.mx_(a, lo), hi)

    def ge(self, a, b):
        return self.n("ND_ifgreatereq_float", self.F, value1=a, value2=b, in1=1.0, in2=0.0)

    def le(self, a, b):
        return self.ge(b, a)

    def rng(self, x, lo, hi):
        return self.mul(self.ge(x, lo), self.le(x, hi))

    def mix(self, bg, fg, t):
        return self.n("ND_mix_float", self.F, bg=bg, fg=fg, mix=t)

    def vec2(self, a, b):
        return self.n("ND_combine2_vector2", Sdf.ValueTypeNames.Float2, in1=a, in2=b)

    def split(self, h, k):
        """The k components of a vector2 / vector3 handle."""
        names = "xyz"[:k]
        return self.n("ND_separate%d_vector%d" % (k, k), self.F, outs=[("out" + c, self.F) for c in names], **{"in": h})

    def image(self, path, typ, tc, **kw):
        nd = {"float": "ND_image_float", "color3": "ND_image_color3", "vector3": "ND_image_vector3"}[typ]
        h = self.n(nd, {"float": self.F, "color3": Sdf.ValueTypeNames.Color3f, "vector3": Sdf.ValueTypeNames.Float3}[typ],
                   file=Sdf.AssetPath(path), texcoord=tc, **kw)
        h.sh.GetInput("file").GetAttr().SetColorSpace("srgb_texture" if typ == "color3" else "raw")
        return h


def grass_tex_dir(street_dir):
    """1.37: textures/grass beside the street textures' folder, "" when its files are not all there (the lawn stays flat green)."""
    d = os.path.join(os.path.dirname(street_dir), "grass") if street_dir else ""
    return d.replace("\\", "/") if d and all(os.path.isfile(os.path.join(d, n)) for n in GRASS_TEXTURES) else ""


SURFACE_CHANNELS = {"albedo": ("albedo", "diffuse", "basecolor"), "ao": ("ao",), "roughness": ("roughness",),
                    "normal": ("normal",), "displacement": ("displacement", "height"),
                    "opacity": ("opacity", "alpha", "mask")}  # 1.39: a decal set's cut-out


def surface_maps(folder, res="2k"):
    """1.38: the maps of a scanned surface folder (Quixel Bridge layout: <id>_4K_Albedo.jpg beside the folder's json, the smaller sizes in
    Thumbs/2k, Thumbs/1k): {"albedo", "ao", "roughness", "normal", "displacement": path}, only those found. Per map the size nearest to
    `res` (1k / 2k / 4k / 8k) that is not above it, else the smallest above. {} when the folder is not one."""
    folder = os.path.expanduser(os.path.expandvars(str(folder or "").strip()))
    if not folder or not os.path.isdir(folder):
        return {}
    want = {"1k": 1, "2k": 2, "4k": 4, "8k": 8}.get(str(res).lower(), 2)
    best = {}
    for dp, dn, fn in os.walk(folder):
        dn[:] = [d for d in dn if d.lower() != "previews"] if dp[len(folder):].count(os.sep) < 2 else []
        for f in fn:
            mt = re.match(r".*_(\d+)k_([a-z]+)\.(?:jpe?g|png|tiff?)$", f, re.I)
            if not mt:
                continue
            size, ch = int(mt.group(1)), mt.group(2).lower()
            for key, names in SURFACE_CHANNELS.items():
                rank = (size > want, abs(size - want))
                if ch in names and (key not in best or rank < best[key][0]):
                    best[key] = (rank, os.path.join(dp, f).replace("\\", "/"))
    return {k: v[1] for k, v in best.items()}


def lawn_surfaces(P):
    """1.38: the scanned surfaces of the lawn, [maps of Grass Surface, maps of Moss Surface], each only when its folder has an albedo map."""
    res = P.get("grass_res", "2k")
    return [s for s in (surface_maps(P.get("grass_a"), res), surface_maps(P.get("grass_b"), res)) if "albedo" in s]


def _lawn_surface_material(stage, path, P, surfaces):
    """1.38 Vegetation: the lawn from one or two scanned surfaces (Grass Surface, Moss Surface: albedo, AO, roughness, normal,
    displacement), projected in world XZ, one repeat every Surface Size metres. Every map is read twice (the second read bigger, shifted)
    and the two reads are blended through a slow noise, so no tile shows. Moss grows where a slow noise and the surfaces' height
    difference agree (Moss Amount, Moss Patch Size): the moss fills the low places of the grass. AO darkens the albedo's cavities."""
    mat = UsdShade.Material.Define(stage, path)
    mat.GetPrim().SetCustomDataByKey("displayColor", Gf.Vec3f(*MATS["grass"][0]))  # _display_colors: the viewport colour
    g = _MX(stage, path)
    F, V3, C3, I1 = Sdf.ValueTypeNames.Float, Sdf.ValueTypeNames.Float3, Sdf.ValueTypeNames.Color3f, Sdf.ValueTypeNames.Int
    x, y, z = g.split(g.n("ND_position_vector3", V3, space="world"), 3)
    size = max(.05, float(P.get("grass_scan", 1.0)))
    per = dict(uaddressmode="periodic", vaddressmode="periodic")

    def noise(scale, off):  # 0..1, slow, in the ground plane
        p3 = g.n("ND_combine3_vector3", V3, in1=g.add(g.div(x, scale), off), in2=off * .31, in3=g.add(g.div(z, scale), off * 1.7))
        n = g.n("ND_fractal3d_float", F, position=p3, octaves=_K(3, I1))
        return g.cl(g.add(.5, g.mul(n, .6)), 0.0, 1.0)

    def tc(s, du, dv):
        return g.vec2(g.add(g.div(x, s), du), g.add(g.div(z, s), dv))

    brk = g.cl(g.mul(g.sub(noise(9.0, .31), .4), 5.0), 0.0, 1.0)  # which of the two reads shows

    def twice(m_, ch, typ):
        a = g.image(m_[ch], typ, tc(size, 0.0, 0.0), **per)
        b = g.image(m_[ch], typ, tc(size * 1.37, .37, .71), **per)
        if typ == "float":
            return g.mix(a, b, brk)
        return g.n({"color3": "ND_mix_color3", "vector3": "ND_mix_vector3"}[typ], {"color3": C3, "vector3": V3}[typ], bg=a, fg=b, mix=brk)

    def layer(m_):
        col = twice(m_, "albedo", "color3")
        if "ao" in m_:  # the cavities of the scan
            ao = g.mix(1.0, g.image(m_["ao"], "float", tc(size, 0.0, 0.0), **per), .85)
            col = g.n("ND_multiply_color3FA", C3, in1=col, in2=ao)
        rough = twice(m_, "roughness", "float") if "roughness" in m_ else g.add(g.mul(brk, 0.0), .8)
        nrm = twice(m_, "normal", "vector3") if "normal" in m_ else None
        h = g.image(m_["displacement"], "float", tc(size, 0.0, 0.0), **per) if "displacement" in m_ else g.add(g.mul(brk, 0.0), .5)
        return col, rough, nrm, h

    (cg, rg, ng, hg) = layer(surfaces[0])
    col, rough, nrm, wgt = cg, rg, ng, None
    if len(surfaces) > 1:
        cm, rm, nm, hm = layer(surfaces[1])
        amount = max(0.0, min(1.0, float(P.get("grass_moss", .35))))
        msz = max(1.0, float(P.get("grass_moss_size", 14.0)))
        mv = g.add(g.add(g.mul(noise(msz, .13), .6), g.mul(noise(msz * .23, .57), .4)), g.mul(g.sub(hm, hg), .5))
        wgt = g.cl(g.add(g.mul(g.sub(mv, .5 + (.5 - amount) * .9), 3.5), .5), 0.0, 1.0)
        col = g.n("ND_mix_color3", C3, bg=cg, fg=cm, mix=wgt)
        rough = g.mix(rg, rm, wgt)
        if ng is not None and nm is not None:
            nrm = g.n("ND_mix_vector3", V3, bg=ng, fg=nm, mix=wgt)
    col = g.n("ND_multiply_color3FA", C3, in1=col, in2=g.add(.88, g.mul(noise(23.0, .77), .24)))  # slow patches of lighter and darker lawn
    col = g.n("ND_multiply_color3", C3, in1=col, in2=_K(Gf.Vec3f(1.04, 1.12, .92), C3))  # a little greener than the scans' neutral albedo
    sh = UsdShade.Shader.Define(stage, path + "/surface")
    sh.CreateIdAttr("ND_standard_surface_surfaceshader")
    sh.CreateInput("base", F).Set(1.0)
    sh.CreateInput("base_color", C3).ConnectToSource(col.sh.ConnectableAPI(), col.name)
    sh.CreateInput("specular_roughness", F).ConnectToSource(rough.sh.ConnectableAPI(), rough.name)
    sh.CreateInput("specular", F).Set(.3)
    sh.CreateInput("metalness", F).Set(0.0)
    if nrm is not None:
        nm_ = g.n("ND_normalmap", V3, **{"in": nrm, "tangent": _K(Gf.Vec3f(1, 0, 0), V3)})
        sh.CreateInput("normal", V3).ConnectToSource(nm_.sh.ConnectableAPI(), nm_.name)
    mat.CreateSurfaceOutput("mtlx").ConnectToSource(sh.ConnectableAPI(), "out")
    return mat


def _grass_material(stage, path, P):
    """1.37 Vegetation: the lawn of every green area. Baked grass (colour, roughness, normal) projected in world XZ, one repeat every
    Grass Tile metres (no UVs needed), with dry patches from a slow texture repeating every 60 m. None without the textures.
    1.38: Grass Surface / Moss Surface folders (scans) replace the baked grass with a realistic mix of the two."""
    surfaces = lawn_surfaces(P)
    if surfaces:
        return _lawn_surface_material(stage, path, P, surfaces[:2])
    tex = grass_tex_dir(P.get("street_tex") or street_tex_dir())
    if not tex:
        return None
    mat = UsdShade.Material.Define(stage, path)
    mat.GetPrim().SetCustomDataByKey("displayColor", Gf.Vec3f(*MATS["grass"][0]))  # _display_colors: the viewport colour
    g = _MX(stage, path)
    F, V3, C3 = Sdf.ValueTypeNames.Float, Sdf.ValueTypeNames.Float3, Sdf.ValueTypeNames.Color3f
    x, _, z = g.split(g.n("ND_position_vector3", V3, space="world"), 3)
    tile = max(.25, float(P.get("grass_tile", 4.0)))
    per = dict(uaddressmode="periodic", vaddressmode="periodic")
    tc = g.vec2(g.div(x, tile), g.div(z, tile))
    col = g.image("%s/grass_color.png" % tex, "color3", tc, **per)
    dry = g.image("%s/grass_patches.png" % tex, "float", g.vec2(g.div(x, 60.0), g.div(z, 60.0)), **per)
    tint = g.n("ND_multiply_color3", C3, in1=col, in2=_K(Gf.Vec3f(1.45, 1.2, .62), C3))
    col = g.n("ND_mix_color3", C3, bg=col, fg=tint, mix=g.n("ND_convert_float_color3", C3, **{"in": g.mul(dry, .55)}))
    rough = g.image("%s/grass_rough.png" % tex, "float", tc, **per)
    normal = g.n("ND_normalmap", V3, **{"in": g.image("%s/grass_normal.png" % tex, "vector3", tc, **per)})
    sh = UsdShade.Shader.Define(stage, path + "/surface")
    sh.CreateIdAttr("ND_standard_surface_surfaceshader")
    sh.CreateInput("base", F).Set(1.0)
    sh.CreateInput("base_color", C3).ConnectToSource(col.sh.ConnectableAPI(), col.name)
    sh.CreateInput("specular_roughness", F).ConnectToSource(rough.sh.ConnectableAPI(), rough.name)
    sh.CreateInput("specular", F).Set(.3)
    sh.CreateInput("metalness", F).Set(0.0)
    sh.CreateInput("normal", V3).ConnectToSource(normal.sh.ConnectableAPI(), normal.name)
    mat.CreateSurfaceOutput("mtlx").ConnectToSource(sh.ConnectableAPI(), "out")
    return mat


def _road_material(stage, path, P):
    """1.35: the street surface. Asphalt from baked tileable textures (colour, roughness, normal) and every marking drawn procedurally
    from the ribbon's primvars (_street_primvars): st = (metres along, across), mk_d = metres from the start / to the end of the stretch
    between two junctions, mk_f = (start is a junction, end is a junction, width; 0 = no paint). Lane dividers (dashed), centre line
    (dashed white, solid double yellow from 12 m), edge lines, stop lines, zebra crossings at the junction ends and lane arrows
    (arrows.png) before them. Weathering amount wears the paint away (paint_wear.png). Sharp at any distance, no texture memory for lines."""
    mat = UsdShade.Material.Define(stage, path)
    mat.GetPrim().SetCustomDataByKey("displayColor", Gf.Vec3f(.1, .1, .11))  # _display_colors: the viewport colour without MaterialX
    g = _MX(stage, path)
    F, V2, V3, C3 =Sdf.ValueTypeNames.Float, Sdf.ValueTypeNames.Float2, Sdf.ValueTypeNames.Float3, Sdf.ValueTypeNames.Color3f
    tex = P.get("street_tex") or street_tex_dir()
    sw, wear = float(P["sidewalk"]), max(0.0, min(1.0, float(P["road_wear"])))
    u, v = g.split(g.n("ND_texcoord_vector2", V2), 2)
    d0, d1 = g.split(g.n("ND_geompropvalue_vector2", V2, geomprop="mk_d"), 2)
    j0, j1, w = g.split(g.n("ND_geompropvalue_vector3", V3, geomprop="mk_f"), 3)
    lane_pitch, split, park = g.split(g.n("ND_geompropvalue_vector3", V3, geomprop="mk_lane"), 3)
    lw = g.mx_(lane_pitch, .1)
    half, travel = g.mul(w, .5), g.sub(g.mul(w, .5), park)
    av, right = g.ab(g.sub(v, split)), g.ge(v, split)
    side_width = g.mix(g.add(travel, split), g.sub(travel, split), right)
    lanes = g.fl(g.add(g.div(side_width, lw), .02))
    two_way = g.ge(g.sub(travel, g.ab(split)), .1)
    dash = lambda per, on_: g.le(g.mod(u, per), on_)
    inner = g.mul(g.ge(d0, 1.8), g.ge(d1, 1.8))  # between the stop lines
    big = g.mul(two_way, g.ge(w, 12.0))
    yellow = g.mul(g.mul(big, g.le(g.ab(g.sub(av, .16)), .06)), inner)  # a solid double line on a wide street
    centre = g.mul(two_way, g.mul(g.mul(g.mul(g.ge(w, 8.0), g.sub(1.0, big)), g.le(av, .08)), dash(9.0, 3.0)))
    rk = g.fl(g.add(g.div(av, lw), .5))  # the nearest lane line
    divider = g.mul(g.mul(g.ge(rk, 1.0), g.ge(g.sub(lanes, 1.0), rk)), g.mul(g.le(g.ab(g.sub(av, g.mul(rk, lw))), .075), dash(6.0, 2.0)))
    edge = g.mul(g.ge(w, 8.0), g.le(g.ab(g.sub(g.ab(v), g.sub(half, .35))), .075))
    lines = g.mul(inner, g.mx_(g.mx_(centre, divider), edge))
    curb = g.le(g.ab(v), g.sub(travel, .3))
    stop = g.mul(g.ge(w, 6.0), g.mx_(g.mul(g.mul(j1, right), g.mul(g.rng(d1, 1.0, 1.4), curb)),
                                      g.mul(g.mul(j0, g.sub(1.0, right)), g.mul(g.rng(d0, 1.0, 1.4), curb))))
    zone = g.mx_(g.mul(j1, g.rng(d1, -.9 * sw, -.1 * sw)), g.mul(j0, g.rng(d0, -.9 * sw, -.1 * sw)))  # past the end of the stretch: the crossing street's sidewalk
    zebra = g.mul(g.mul(zone, g.le(g.mod(g.add(v, g.sub(half, .5)), 1.0), .5)), g.mul(g.le(g.ab(v), g.sub(half, .5)), 1.0 if sw > 0 else 0.0))
    paint = g.mx_(g.mx_(lines, stop), zebra)
    # T-shaped limits for parallel parking, ending before either crossing.
    bay_start = PARKING_START - PARKING_PITCH/2
    bay_index = g.fl(g.add(.5,g.div(g.sub(d0,bay_start),PARKING_PITCH)))
    boundary = g.add(bay_start,g.mul(bay_index,PARKING_PITCH))
    bay = g.ab(g.sub(d0,boundary))
    bay_side = g.sub(g.ab(v),travel)
    limit = g.mx_(g.mul(g.le(bay,.0525),g.rng(bay_side,0.,g.sub(park,.35))),
                  g.mul(g.le(bay,.41),g.le(g.ab(bay_side),.06)))
    span = g.add(d0,d1)
    bays = g.mul(g.ge(bay_index,0.),g.ge(g.sub(span,boundary),bay_start+.001))
    bays = g.mul(bays,g.mul(g.ge(park,1.8),g.ge(span,2*PARKING_START+.001)))
    paint = g.mx_(paint,g.mul(bays,limit))
    wetness = max(0., min(1., float(P["road_wet"])))
    damage = max(0., min(1., float(P["road_damage"])))
    tracks = max(0., min(1., float(P["road_tracks"])))
    asphalt, rough, normal = _K(Gf.Vec3f(.08, .08, .09), C3), .7, None
    if tex:
        # World space for the continuous road bed and rain. Ribbon metres for directional paint and traffic.
        x, _, z = g.split(g.n("ND_position_vector3", V3, space="world"), 3)
        periodic = dict(uaddressmode="periodic", vaddressmode="periodic")
        maps = surface_maps(P["road_scan"], "4k")
        tile = 3. if maps.get("albedo") else ROAD_TILE
        tc = g.vec2(g.div(x,tile),g.div(z,tile))

        def texture(channel, fallback, kind):
            return g.image(maps.get(channel, tex+"/"+fallback), kind, tc, **periodic)

        def multiply(color, factor):
            return g.n("ND_multiply_color3FA", C3, in1=color, in2=factor)

        def ramp(value, lo, hi):
            t = g.cl(g.div(g.sub(value,lo),hi-lo),0.,1.)
            return g.mul(g.mul(t,t),g.sub(3.,g.mul(t,2.)))

        asphalt = texture("albedo","asphalt_color.png","color3")
        rough = texture("roughness","asphalt_rough.png","float")
        grain = texture("normal","asphalt_normal.png","vector3")
        if "ao" in maps:
            asphalt = multiply(asphalt, g.image(maps["ao"],"float",tc,**periodic))
        fields = g.vec2(g.div(x,12.),g.div(z,12.))
        erosion, fracture, oil = g.split(g.image(tex+"/road_damage.png","vector3",fields,**periodic),3)
        rain, height, patch = g.split(g.image(tex+"/road_pool.png","vector3",
            g.vec2(g.div(g.add(x,g.mul(z,.35)),17.),g.div(g.sub(z,g.mul(x,.35)),17.)),**periodic),3)
        # A pair of tracks per travel lane. Suppress them in parking strips and across junction centres.
        offset = g.ab(g.sub(g.mod(av,lw),g.mul(.5,lw)))
        path_dist = g.ab(g.sub(offset,g.mn(.75,g.mul(.26,lw))))
        wheels = g.mul(g.sub(1.,ramp(path_dist,.05,.32)),g.le(g.ab(v),travel))
        wheels = g.mul(wheels,ramp(g.mn(d0,d1),-sw-.1,.5))
        tyre = g.mul(tracks,g.mul(wheels,g.add(.3,g.mul(.7,patch))))
        crack = g.mul(fracture,damage)
        stain = g.mul(oil,damage)
        tone = g.mul(g.sub(1.,g.mul(.72,crack)),g.sub(1.,g.mul(.46,stain)))
        tone = g.mul(tone,g.sub(1.,g.mul(.33,tyre)))
        asphalt = multiply(asphalt,g.mul(tone,g.add(.79,g.mul(.36,height))))
        rough = g.cl(g.sub(rough,g.add(g.mul(.25,stain),g.mul(.2,tyre))),0.,1.)
        # arrows before the junction at the end of each lane's direction: the curb lane turns right or goes on, the centre lane left or on
        df, jf = g.mix(d0, d1, right), g.mix(j0, j1, right)
        rka = g.cl(g.fl(g.div(av, lw)), 0.0, g.sub(lanes, 1.0))
        xl = g.sub(av, g.mul(g.add(rka, .5), lw))
        first, last = g.le(rka, 0.0), g.ge(rka, g.sub(lanes, 1.0))
        kind = g.mul(g.ge(lanes, 2.0), g.add(g.mul(first, 4.0), g.mul(g.mul(g.sub(1.0, first), last), 3.0)))
        atlas = g.image("%s/arrows.png" % tex, "float", g.vec2(g.div(g.add(kind, g.div(g.add(xl, .7), 1.4)), float(ARROW_CELLS)),
                                                                   g.sub(1.0, g.div(g.sub(df, 8.0), 4.2))),
                        uaddressmode="clamp", vaddressmode="clamp")
        where = g.mul(g.mul(g.rng(df, 8.0, 12.2), g.le(g.ab(xl), .7)), g.mul(g.mul(jf, g.ge(g.add(d0, d1), 30.0)), g.ge(w, 8.0)))
        paint = g.mx_(paint, g.mul(where, atlas))
        fine = g.image(tex+"/paint_wear.png","float",g.vec2(g.mul(u,.2),g.mul(v,.2)),**periodic)
        loss = g.add(erosion,g.mul(.21,g.sub(1.,fine)))
        loss = g.add(loss,g.mul(.22,tyre))
        threshold = 1.04-.73*wear
        chips = ramp(loss,threshold-.105,threshold+.105)
        keep = g.sub(1.,g.mul(chips,min(.94,wear*2.4)))
        keep = g.mul(keep,g.sub(1.,g.mul(.85,crack)))
        keep = g.mul(keep,g.add(.76,g.mul(.23,patch)))
    else:
        keep = 1.0
    on = g.ge(w, 1.0)
    white = g.mul(g.mul(paint, keep), on)
    yel = g.mul(g.mul(yellow, keep), on)
    to3 = lambda h: g.n("ND_convert_float_color3", C3, **{"in": h})  # Karma has no ND_mix_color3FA: the mix is a colour
    col = g.n("ND_mix_color3", C3, bg=asphalt, fg=_K(Gf.Vec3f(.62, .60, .54), C3), mix=to3(white))
    col = g.n("ND_mix_color3", C3, bg=col, fg=_K(Gf.Vec3f(.77, .49, .045), C3), mix=to3(yel))
    sh = UsdShade.Shader.Define(stage, path + "/surface")
    sh.CreateIdAttr("ND_standard_surface_surfaceshader")
    sh.CreateInput("base", F).Set(1.0)
    if tex:
        painted = g.mx_(white,yel)
        dry = g.mix(g.add(.55,g.mul(.3,rough)),.49,painted)
        ro = dry
        bump = g.sub(1.,g.mul(.32,painted))
        if wetness > 0.:
            # Water gathers first in depressions, then covers high spots.
            level = g.add(g.mul(.7,rain),g.mul(.3,g.sub(1.,height)))
            damp = g.mul(min(1.,wetness*5.),ramp(level,.58-.68*wetness,.86-.68*wetness))
            wet = g.mul(min(1.,wetness*4.),ramp(level,.82-.66*wetness,1.01-.66*wetness))
            pool = g.mul(min(1.,wetness*3.),ramp(level,.99-.65*wetness,1.045-.65*wetness))
            ro = g.mix(g.mix(g.mix(dry,g.mul(.5,dry),damp),.15,wet),.04,pool)
            col = multiply(col,g.mul(g.mix(1.,.79,damp),g.mix(1.,.62,wet)))
            bump = g.mul(bump,g.sub(1.,pool))
            coat = g.mx_(pool,g.mul(.25,wet))
            sh.CreateInput("coat",F).ConnectToSource(coat.sh.ConnectableAPI(),coat.name)
            sh.CreateInput("coat_IOR",F).Set(1.333)
            sh.CreateInput("coat_roughness",F).Set(.03)
        normal = g.n("ND_normalmap",V3,**{"in":grain,"scale":bump,"tangent":_K(Gf.Vec3f(1,0,0),V3)})
        sh.CreateInput("specular_roughness",F).ConnectToSource(ro.sh.ConnectableAPI(),ro.name)
    else:
        sh.CreateInput("specular_roughness",F).Set(.7)
    sh.CreateInput("base_color",C3).ConnectToSource(col.sh.ConnectableAPI(),col.name)
    sh.CreateInput("metalness", F).Set(0.0)
    if normal is not None:
        sh.CreateInput("normal", V3).ConnectToSource(normal.sh.ConnectableAPI(), normal.name)
    mat.CreateSurfaceOutput("mtlx").ConnectToSource(sh.ConnectableAPI(), "out")
    return mat


def _looks(stage, root, top, P):
    look = LOOKS[P["look"]]
    R = REGIONS[P["region"]]
    mats = dict(MATS, **{"region_wall_%d" % k: (c, .85, 0, None, None) for k, c in enumerate(R.get("walls", ()))})
    mats["region_trim"] = (R.get("trim", MATS["stone"][0]), .75, 0, None, None)
    mats["region_roof"] = (R.get("roof", (.3, .32, .35)), .5, .6, None, None)
    A = authored_load(P.get("authored", ""))  # 1.17 Architecture Paint, 1.18 Manual Overrides: the styles in use
    for st in sorted((set(A["styles"].values()) | {o["style"] for o in A["overrides"].values() if "style" in o}
                      | {v["style"] for v in A.get("palettes", {}).values() if v.get("style")}) - {P["region"]}):
        RS = REGIONS[st]
        mats.update({"style_%s_wall_%d" % (st, k): (c, .85, 0, None, None) for k, c in enumerate(RS.get("walls", ()))})
        mats["style_%s_trim" % st] = (RS.get("trim", MATS["stone"][0]), .75, 0, None, None)
        mats["style_%s_roof" % st] = (RS.get("roof", (.3, .32, .35)), .5, .6, None, None)
    for name, (col, rough, metal, ecol, esrc) in mats.items():
        if name == "road" and P["look"] != "clay":  # 1.35: textured asphalt with procedural paint
            _road_material(stage, "%s/Looks/road" % root, P)
            continue
        if name == "grass" and P["grass_tex"] and P["look"] != "clay" and _grass_material(stage, "%s/Looks/grass" % root, P):
            continue  # 1.37: the textured lawn
        emit = {"sign": look[5] * P["sign_intensity"], "window": look[6], None: 0.0}[esrc] if P["look_on"] else 0.0  # 1.33 Lookdev off: no glow
        if P["look"] == "clay":
            col, rough, metal = (.5, .5, .5), .7, 0
        mat = UsdShade.Material.Define(stage, "%s/Looks/%s" % (root, name))
        sh = UsdShade.Shader.Define(stage, "%s/Looks/%s/surface" % (root, name))
        sh.CreateIdAttr("ND_standard_surface_surfaceshader")
        sh.CreateInput("base", Sdf.ValueTypeNames.Float).Set(1.0)
        sh.CreateInput("base_color", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*col))
        sh.CreateInput("specular_roughness", Sdf.ValueTypeNames.Float).Set(rough)
        sh.CreateInput("metalness", Sdf.ValueTypeNames.Float).Set(float(metal))
        sh.CreateInput("emission", Sdf.ValueTypeNames.Float).Set(emit)
        sh.CreateInput("emission_color", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*(ecol or (0, 0, 0))))
        mat.CreateSurfaceOutput("mtlx").ConnectToSource(sh.ConnectableAPI(), "out")
    zc = dict({z: d["color"] for z, d in ZONES.items()}, **P["zone_colors"])
    for z, col in zc.items():  # building colour and a darker ground colour per area type
        for prefix, k in (("zone_", 1.0), ("zoneground_", .5)):
            c = (.5, .5, .5) if P["look"] == "clay" else tuple(v * k for v in col)
            if prefix == "zoneground_" and P["look"] not in ("plan", "clay"):  # a hint of the code, not paint, in shot looks
                c = tuple(.2 * .88 + v * .12 for v in col)
            mat = UsdShade.Material.Define(stage, "%s/Looks/%s%s" % (root, prefix, z))
            sh = UsdShade.Shader.Define(stage, "%s/Looks/%s%s/surface" % (root, prefix, z))
            sh.CreateIdAttr("ND_standard_surface_surfaceshader")
            sh.CreateInput("base", Sdf.ValueTypeNames.Float).Set(1.0)
            sh.CreateInput("base_color", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*c))
            sh.CreateInput("specular_roughness", Sdf.ValueTypeNames.Float).Set(.85)
            mat.CreateSurfaceOutput("mtlx").ConnectToSource(sh.ConnectableAPI(), "out")
    if not P["look_on"]:  # 1.33 Lookdev master off: the scene is lit by the user's own lights
        return
    sun = UsdLux.DistantLight.Define(stage, top + "/Lights/Sun")
    sun.CreateIntensityAttr(look[0])
    sun.CreateColorAttr(Gf.Vec3f(*look[1]))
    sun.CreateAngleAttr(1.0)
    sun.CreateNormalizeAttr(True)  # without it a 1 degree sun contributes almost nothing in Karma
    sun.AddRotateXYZOp().Set(Gf.Vec3f(-look[2], 35, 0))
    if P["atmo_sky"] and P["look"] in ("day", "haze"):
        # Karma's physical sky (the type the Karma Physical Sky LOP authors): visible to the camera, sun matched
        # to our sun. Our sun is rotateXYZ(-elev, 35, 0); the LOP's sun for azimuth 0 is rotateY 180, so azimuth = 35 - 180.
        sky = stage.DefinePrim(top + "/Lights/Sky", "KarmaSkyDomeLight")
        for n, tp, v in (("inputs:intensity", Sdf.ValueTypeNames.Float, look[0] * .9), ("inputs:normalize", Sdf.ValueTypeNames.Bool, True),
                         ("inputs:solar_altitude", Sdf.ValueTypeNames.Float, float(look[2])),
                         ("inputs:solar_azimuth", Sdf.ValueTypeNames.Float, (35.0 - 180.0) % 360.0),
                         ("inputs:turbidity", Sdf.ValueTypeNames.Float, 3.0 if P["look"] == "day" else 7.0),
                         ("inputs:ground_color", Sdf.ValueTypeNames.Color3f, Gf.Vec3f(.22, .22, .21)),
                         ("inputs:ground_albedo", Sdf.ValueTypeNames.Color3f, Gf.Vec3f(.2, .2, .2)),
                         ("inputs:karma:light:renderlightgeo", Sdf.ValueTypeNames.Bool, True)):  # sky seen by the camera
            sky.CreateAttribute(n, tp).Set(v)
    else:
        sky = UsdLux.DomeLight.Define(stage, top + "/Lights/Sky")
        sky.CreateIntensityAttr(look[3])
        sky.CreateColorAttr(Gf.Vec3f(*look[4]))


# ---------------------------------------------------------------- generator
_LOT_CACHE = {}
_TILE_CACHE = {}  # one entry: the last authored tiles, for look-only edits
STATIC_DRESSING = {"StreetLights", "Furniture", "StreetTrees", "Vehicles", "People", "Utilities", "Signals", "Cables", "Micro",
                   "Promenade", "Vegetation"}
LOOK_ONLY = {"look", "look_on", "sign_intensity", "road_wear", "road_damage", "road_wet", "road_tracks", "road_scan", "atmo_sky", "atmo_fog", "fog_visibility", "fog_height", "fog_color", "publish_dir",
             "override_layer", "grass_tex", "grass_tile", "grass_a", "grass_b", "grass_res", "grass_scan", "grass_moss", "grass_moss_size"}
# applied by optimize() after the tile caches: changing them reuses the cached tiles
OPTIMIZE_ONLY = {"cam_on", "cam_prim", "cam_frame", "cam_frustum", "cam_margin", "cam_behind", "cam_behind_keep", "cam_distcull",
                 "cam_maxdist", "cam_density", "cam_dnear", "cam_dfar", "cam_dmin", "cam_seed", "lod_on", "lod_by", "lod_d1", "lod_d2",
                 "lod_d3", "lod_s1", "lod_s2", "lod_s3", "lodg_on", "lodg_1", "lodg_2", "lodg_proxy", "lodg_3", "lodg_min", "lod_dir", "lod_primvar",
                 "display", "cam_info", "view_proxy", "view_pct", "merge_on", "aov_ids", "aov_light", "optimize_later"}
# 1.28: the Atmosphere tab (every atmo_* parameter but the sky, plus the 1.6 fog, now Global Atmosphere): read by the
# atmosphere node after optimize, never by generate, and not part of the tile key
ATMO_FOG = {"atmo_fog", "fog_visibility", "fog_height", "fog_color"}


def atmo_only(name):
    """name: a parameter or (generate reads them one by one) a tuple component such as fog_colorr."""
    return (name.startswith("atmo_") and name != "atmo_sky") or name in ATMO_FOG or name[:-1] in ATMO_FOG


# 1.28: the volume layers. Per layer: label, on for new nodes, density (on the material, per metre), height (fog and
# haze falloff, plume length) or altitude (clouds), thickness (layer depth, plume radius at the top), coverage (cloud
# cover, fog and haze patches, share of smoke sources that emit), colour, noise size (m), breakup and the Production
# voxel size (m; Preview doubles it). Starting values from NIMBUS presets.json (fog.ground / valley, cloud.stratus,
# smoke.chimney / steam, haze.urban), scaled to a city.
ATMO_LAYERS = ("ground_fog", "sky_clouds", "smoke", "rooftop", "urban_haze")
ATMO_PRIMS = dict(ground_fog="GroundFog", sky_clouds="SkyClouds", smoke="Smoke", rooftop="Rooftop", urban_haze="UrbanHaze")
ATMO_LAYER_SPECS = {
    "ground_fog": dict(label="Ground Fog", on=1, density=.06, height=10.0, thickness=40.0, coverage=.7,
                       color=(.88, .9, .93), noise=80.0, breakup=.4, voxel=2.0),
    "sky_clouds": dict(label="Skyscraper Clouds", on=0, density=.12, height=160.0, thickness=40.0, coverage=.6,
                       color=(.95, .95, .97), noise=150.0, breakup=.3, voxel=3.0),
    "smoke": dict(label="Industrial Smoke", on=1, density=.5, height=70.0, thickness=7.0, coverage=1.0,
                  color=(.42, .4, .38), noise=10.0, breakup=.6, voxel=.6),
    "rooftop": dict(label="Rooftop Emissions", on=1, density=.35, height=12.0, thickness=2.0, coverage=.35,
                    color=(.92, .92, .92), noise=3.0, breakup=.7, voxel=.25),
    "urban_haze": dict(label="Urban Haze", on=1, density=.004, height=80.0, thickness=200.0, coverage=.75,
                       color=(.8, .78, .74), noise=600.0, breakup=.25, voxel=12.0),
}
ATMO_DISPLAYS = ("volume", "bounds", "off")
ATMO_SOURCE_KINDS = {"smoke": ("chimney", "emitter_smoke", "manual_smoke"), "rooftop": ("vent", "emitter_steam", "manual_steam")}
ATMO_ZONE_W = {"skyscraper": 1.0, "industrial": .9, "commercial": .8, "residential": .5, "suburban": .3, "farm": .15, "park": .05}
ATMO_FIELD_N = 160  # the Field raster has at most this many cells along a side (25 m cells up to a 4 km city)
ATMO_BUDGET = {"preview": 20.0, "production": 50.0}  # million dense-equivalent voxels per layer (the asset coarsens past it)
# LOD over the shot: tiers Near / Mid / Far by the distance from the camera path (m); beyond Far the voxel layers stop
# (Urban Haze and Global Atmosphere carry the distance). Each tier is its own layer instance and Volume prim (name +
# ATMO_TIER_NAMES), its voxels times ATMO_TIER_VOXEL; continuous layers crossfade over ATMO_LOD_OVERLAP.
ATMO_LOD = (300.0, 900.0, 2500.0)
ATMO_LOD_OVERLAP = 80.0
ATMO_LOD_MARGIN = .1  # frustum sides opened by 10%
ATMO_TIER_VOXEL = (1.0, 3.0, 9.0)
ATMO_TIER_NAMES = ("", "Mid", "Far")
ATMO_TIERED = ("ground_fog", "sky_clouds", "smoke", "rooftop")  # Urban Haze is the far air: one coarse tier


def atmo_layer_parm(layer, key):
    """The city parameter of a layer setting: atmo_<layer>_<key>; the clouds' height is their altitude."""
    return "atmo_%s_%s" % (layer, "altitude" if key == "height" and layer == "sky_clouds" else key)


def atmo_layer_defaults():
    """Pure-API defaults of the layer parameters: every layer off."""
    out = {}
    for l, sp in ATMO_LAYER_SPECS.items():
        for k in ("height", "density", "thickness", "coverage", "color", "noise", "breakup", "voxel"):
            out[atmo_layer_parm(l, k)] = sp[k]
        out[atmo_layer_parm(l, "on")] = 0
        out[atmo_layer_parm(l, "display")] = "volume"
    return out


DEFAULTS.update(atmo_layer_defaults())
# 1.28 presets: the shared air, Global Atmosphere and every layer's look (not voxel sizes, displays, caches or Intensity),
# over the layers' own starting values; visibility follows the reference board (clear 8-12 km, light haze 4-8 km,
# moderate 2-4 km, heavy fog .5-2 km)
ATMO_AIR = ("atmo_quality", "atmo_animate", "atmo_wind_dir", "atmo_wind_speed", "atmo_turbulence")  # read by every layer
ATMO_PRESET_KEYS = ("atmo_fog", "fog_visibility", "fog_height", "fog_color", "atmo_wind_dir", "atmo_wind_speed",
                    "atmo_turbulence") + tuple(atmo_layer_parm(l, k) for l in ATMO_LAYERS for k in (
                        "on", "density", "height", "thickness", "coverage", "color", "noise", "breakup"))
ATMO_PRESET_LABELS = (("clear", "Clear"), ("morning_mist", "Morning Mist"), ("urban_haze", "Dense Urban Haze"),
                      ("industrial_smog", "Industrial Smog"), ("above_clouds", "Skyscrapers Above the Clouds"),
                      ("heavy_fog", "Heavy Fog"), ("rainy", "Rainy Metropolis"), ("dystopian", "Dystopian Megacity"),
                      ("desert", "Desert Dust and Haze"))


def _atmo_preset(**kw):
    """A preset over the base: the layers' starting values (their own on / off), Global Atmosphere on. Keyword
    <layer>=dict(...) sets that layer's keys, the rest are parameter names."""
    p = {k: DEFAULTS[k] for k in ATMO_PRESET_KEYS}
    p.update({atmo_layer_parm(l, "on"): ATMO_LAYER_SPECS[l]["on"] for l in ATMO_LAYERS}, atmo_fog=1)
    for k, v in kw.items():
        if k in ATMO_LAYERS:
            p.update({atmo_layer_parm(k, x): y for x, y in v.items()})
        else:
            p[k] = v
    return p


ATMO_PRESETS = dict(
    clear=_atmo_preset(fog_visibility=10000.0, fog_color=(.74, .82, .93), atmo_wind_speed=2.0,
                       ground_fog=dict(on=0), urban_haze=dict(density=.0015, coverage=.6),
                       smoke=dict(density=.3), rooftop=dict(density=.2)),
    morning_mist=_atmo_preset(fog_visibility=4000.0, fog_color=(.92, .88, .84), atmo_wind_speed=1.5, atmo_turbulence=.3,
                              ground_fog=dict(density=.1, height=15.0, thickness=50.0, coverage=.85, color=(.93, .91, .89)),
                              urban_haze=dict(density=.003, color=(.88, .84, .8)), smoke=dict(density=.35)),
    urban_haze=_atmo_preset(fog_visibility=3000.0, fog_color=(.78, .76, .72),
                            ground_fog=dict(density=.05),
                            urban_haze=dict(density=.008, height=120.0, thickness=300.0, coverage=.85, color=(.72, .7, .66))),
    industrial_smog=_atmo_preset(fog_visibility=2500.0, fog_color=(.62, .6, .55), atmo_wind_speed=4.0, atmo_turbulence=.7,
                                 urban_haze=dict(density=.01, coverage=.9, color=(.6, .58, .52)),
                                 smoke=dict(density=.8, height=110.0, thickness=10.0, color=(.3, .29, .28)),
                                 rooftop=dict(density=.4, coverage=.5)),
    above_clouds=_atmo_preset(fog_visibility=8000.0, fog_color=(.82, .87, .95), ground_fog=dict(on=0),
                              sky_clouds=dict(on=1, density=.2, height=140.0, thickness=60.0, coverage=.85),
                              urban_haze=dict(density=.002), smoke=dict(density=.4)),
    heavy_fog=_atmo_preset(fog_visibility=1000.0, fog_color=(.8, .82, .84), atmo_wind_speed=1.0, atmo_turbulence=.3,
                           ground_fog=dict(density=.18, height=30.0, thickness=90.0, coverage=.95),
                           urban_haze=dict(density=.012, color=(.82, .83, .85)), smoke=dict(density=.3)),
    rainy=_atmo_preset(fog_visibility=2000.0, fog_color=(.55, .6, .66), atmo_wind_speed=7.0, atmo_turbulence=1.0,
                       sky_clouds=dict(on=1, density=.25, height=90.0, thickness=50.0, coverage=.9, color=(.6, .63, .68)),
                       urban_haze=dict(density=.009, color=(.6, .64, .7)), ground_fog=dict(density=.08, color=(.65, .68, .72)),
                       smoke=dict(density=.4)),
    dystopian=_atmo_preset(fog_visibility=1500.0, fog_color=(.5, .45, .38), atmo_wind_speed=5.0, atmo_turbulence=1.2,
                           urban_haze=dict(density=.014, thickness=350.0, color=(.55, .5, .42)),
                           smoke=dict(density=1.0, height=140.0, thickness=12.0, color=(.2, .19, .18)),
                           sky_clouds=dict(on=1, density=.22, height=180.0, thickness=70.0, coverage=.8, color=(.5, .48, .45)),
                           rooftop=dict(density=.5, coverage=.5), ground_fog=dict(density=.07, color=(.55, .52, .48))),
    desert=_atmo_preset(fog_visibility=3500.0, fog_color=(.86, .74, .56), atmo_wind_speed=8.0, atmo_turbulence=.9,
                        urban_haze=dict(density=.007, height=150.0, thickness=400.0, noise=900.0, color=(.85, .72, .52)),
                        ground_fog=dict(density=.04, height=6.0, thickness=20.0, coverage=.5, color=(.82, .7, .52)),
                        smoke=dict(density=.3), rooftop=dict(on=0)),
)


def atmo_preset_values(a, b, t):
    """1.28 Blend: the values of preset a mixed with preset b by t (0: a, 1: b). Numbers and colours interpolate,
    toggles take the nearer preset's value."""
    A, B, t = ATMO_PRESETS[a], ATMO_PRESETS[b], min(max(float(t), 0.0), 1.0)
    mix = lambda x, y: x * (1.0 - t) + y * t  # noqa: E731 (exact at 0 and 1)
    out = {}
    for k in ATMO_PRESET_KEYS:
        if k == "atmo_fog" or k.endswith("_on"):
            out[k] = A[k] if t < .5 else B[k]
        elif isinstance(A[k], tuple):
            out[k] = tuple(mix(x, y) for x, y in zip(A[k], B[k]))
        else:
            out[k] = mix(A[k], B[k])
    return out


def atmo_apply_preset(node):
    """1.28 Preset / Blend With / Blend / Reset to Preset: writes the blended preset's parameters on the city node in
    one undo step (Custom writes nothing). Never touches Light (look), Intensity, voxel sizes, displays or caches."""
    import hou
    a = node.parm("atmo_preset").evalAsString()
    if a not in ATMO_PRESETS:
        return
    b = node.parm("atmo_blend_with").evalAsString()
    vals = atmo_preset_values(a, b if b in ATMO_PRESETS else a, node.evalParm("atmo_blend"))
    with hou.undos.group("Metropolaris atmosphere preset"):
        for k, v in vals.items():
            node.parmTuple(k).set(v if isinstance(v, tuple) else (v,))


# 1.14: brush settings of the Interactive Mode viewer state; no node reads them, so changing a brush never cooks
UI_ONLY = {"var_group", "ia_inspect", "ia_veg_planting", "veg_sel",
           "veg_tpl", "veg_tpl_dir",
           "kz_sel", "kz_tpl", "kz_tpl_dir", "ia_kz_tool", "ia_kz_layer", "ia_kz_preset", "ia_kz_radius", "ia_kz_weight", "ia_kz_rot", "ia_kz_info",  # 1.39 Key Zones
           "ia_mode", "ia_zone", "dp_zone", "dp_pick", "ia_radius", "ia_strength", "ia_info", "ia_road_class", "ia_snap", "ia_road_type", "ia_road_mode", "ia_grid_snap", "ia_road_h", "ia_ikind",
           "ia_shore_side", "ia_shore_island", "ia_shore_beach",  # 1.36
           "ia_stamp_src", "ia_stamp_fam",
           "ia_stamp_w", "ia_stamp_d", "ia_stamp_h", "ia_stamp_file", "ia_stamp_pick", "ia_stamp_size", "ia_stamp_rot",
           "ia_stamp_align", "ia_stamp_overlap", "ia_style",
           "ia_ov_h_on", "ia_ov_h", "ia_ov_fam", "ia_ov_style", "rules_preset", "rules_file", "rules_loaded",  # 1.18
           "ia_sculpt_op", "ia_sculpt_amount", "ia_sculpt_step",  # 1.19
           "blueprint", "bp_stage", "bp_live", "bp_info",  # 1.21: workflow state; bp_preview does cook
           "bp_publish_dir",  # 1.25
           "bp_style",  # 1.34: the Blueprint window's look
           "deploy_info", "deploy_key",  # 1.27: the Deploy info line and the Library digest at Deploy
           "show_legend",  # 1.27: the colour legend (viewport overlay and the label under the parameters)
           "ia_ed_id", "ia_ed_tx", "ia_ed_ty", "ia_ed_tz", "ia_ed_ry", "ia_ed_s", "ia_ed_model",
           "ia_em_kind", "ia_em_strength", "ia_em_sel"}  # 1.26 Edit Building
_TRI_CACHE = {}  # one entry: the last layout. Look, dressing, massing and hero edits reuse it.


def _at(pts, cum, s):
    """Plan point and unit tangent at arc length s. cum = cumulative plan lengths of pts."""
    i = min(max(bisect.bisect_right(cum, s) - 1, 0), len(pts) - 2)
    a, b = pts[i], pts[i + 1]
    l = (cum[i + 1] - cum[i]) or 1.0
    u = (s - cum[i]) / l
    return (a[0] + (b[0] - a[0]) * u, a[2] + (b[2] - a[2]) * u), ((b[0] - a[0]) / l, (b[2] - a[2]) / l)


def _seam_base(g):
    """The source id of a street cut at a tile seam (osm_import writes '<id>@<i>_<j>' into the feature's src), else None."""
    src = str(g.get("src") or "")
    return src.split("@")[0] if "@" in src else None


def _road_spans(lines, sidewalk, cuts_out=None):
    """Stretches of ground street between intersections (vertices shared with another ground street), trimmed by
    the crossing streets' half width plus sidewalk. Returns (road, n, cumulative lengths, s0, s1, start is a
    junction, end is a junction). cuts_out (1.35): filled with {street id: the vertex indices the stretches run between}."""
    roads = [g for g in lines if g["kind"] == "road" and not g["elevated"]]
    junc = {}
    for g in roads:
        for k, q in enumerate(g["pts"]):
            junc.setdefault((round(q[0], 2), round(q[2], 2)), {}).setdefault(id(g), (g, k))

    def tangent(f, k):
        a, b = f["pts"][max(k - 1, 0)], f["pts"][min(k + 1, len(f["pts"]) - 1)]
        l = math.hypot(b[0] - a[0], b[2] - a[2]) or 1.0
        return (b[0] - a[0]) / l, (b[2] - a[2]) / l

    def trim(g, i, others):
        """Distance along g from the junction to where its sidewalk clears every crossing street. At a shallow
        crossing the corner runs long: (crossing half width + sidewalk) / sin + (own half width + sidewalk) * cot."""
        tg, need = tangent(g, i), 0.0
        for o, k in others:
            to = tangent(o, k)
            c = abs(tg[0] * to[0] + tg[1] * to[1])
            if c > .97 and len(others) > 1:
                continue  # the same street carrying on through the junction, not a crossing
            s = max(math.sqrt(max(0.0, 1 - c * c)), .25)
            need = max(need, (o["width"] / 2 + sidewalk) / s + (g["width"] / 2 + sidewalk) * c / s)
        return need

    spans = []
    for g in roads:
        pts, cum = g["pts"], [0.0]
        for a, b in zip(pts, pts[1:]):
            cum.append(cum[-1] + math.hypot(b[0] - a[0], b[2] - a[2]))
        seam = _seam_base(g)  # the pieces of one street cut at a tile seam meet end to end: not a junction
        others = [[v for key, v in junc[(round(q[0], 2), round(q[2], 2))].items()
                   if key != id(g) and not (seam and _seam_base(v[0]) == seam and i in (0, len(pts) - 1) and v[1] in (0, len(v[0]["pts"]) - 1))]
                  for i, q in enumerate(pts)]
        cuts = [i for i in range(len(pts)) if i in (0, len(pts) - 1) or others[i]]
        if cuts_out is not None:
            cuts_out[g["id"]] = cuts
        for n, (i, j) in enumerate(zip(cuts, cuts[1:])):
            s0 = cum[i] + trim(g, i, others[i])
            s1 = cum[j] - trim(g, j, others[j])
            if s1 > s0:
                spans.append((g, n, cum, s0, s1, bool(others[i]), bool(others[j])))
    return spans


def _area(r):
    return sum(r[i - 1][0] * r[i][1] - r[i][0] * r[i - 1][1] for i in range(len(r))) / 2


def _inset(ring, dist):
    """Counter-clockwise ring [(x, z)] moved inward by dist[i] along edge i (ring[i] -> ring[i + 1]). An edge that
    turns over is dropped and its neighbours meet instead. Returns [] when nothing is left."""
    E = []
    for i in range(len(ring)):
        a, b = ring[i], ring[(i + 1) % len(ring)]
        l = math.hypot(b[0] - a[0], b[1] - a[1])
        if l > 1e-6:
            u = ((b[0] - a[0]) / l, (b[1] - a[1]) / l)
            E.append(((a[0] - u[1] * dist[i], a[1] + u[0] * dist[i]), u))  # left of a CCW edge is inside
    while len(E) >= 3:
        V = []
        for (p1, u1), (p2, u2) in zip(E[-1:] + E[:-1], E):
            cr = u1[0] * u2[1] - u1[1] * u2[0]
            if abs(cr) < 1e-4:  # straight on (or a dead end turning back): start where the edge starts
                V.append(p2)
            else:
                k = ((p2[0] - p1[0]) * u2[1] - (p2[1] - p1[1]) * u2[0]) / cr
                V.append((p1[0] + u1[0] * k, p1[1] + u1[1] * k))
        n = len(V)
        worst = min(((V[(i + 1) % n][0] - V[i][0]) * E[i][1][0] + (V[(i + 1) % n][1] - V[i][1]) * E[i][1][1], i) for i in range(n))
        if worst[0] > 0:
            return V if _area(V) > 0 else []
        E.pop(worst[1])
    return []


def _cut(poly, o, u):
    """Split [(point, faces a street)] by the line through o along u. The flag belongs to the edge starting at the
    point; new edges along the cut face no street. Returns (left, right)."""
    L, R, n = [], [], len(poly)
    side = [u[0] * (q[1] - o[1]) - u[1] * (q[0] - o[0]) for q, _ in poly]
    for i in range(n):
        (a, fa), (b, _) = poly[i], poly[(i + 1) % n]
        sa, sb = side[i], side[(i + 1) % n]
        (L if sa >= 0 else R).append((a, fa))
        if (sa >= 0) != (sb >= 0):
            k = sa / (sa - sb)
            x = (a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k)
            (L if sa >= 0 else R).append((x, False))
            (R if sa >= 0 else L).append((x, fa))
    return L, R


def _parcels(poly, front, seed, pid, out, level=0):
    """Recursive bounding-box split of a block into parcels (Vanegas et al. 2012): cut across the long axis near its
    middle until a parcel is under 1.5 lot frontages long. A cut that would leave a parcel without street frontage is
    tried along the other axis, else the parcel stays whole (deep lots, fields, courtyards)."""
    pts = [q for q, _ in poly]
    best = None
    for i in range(len(pts)):  # minimum-area box over edge directions
        a, b = pts[i - 1], pts[i]
        l = math.hypot(b[0] - a[0], b[1] - a[1])
        if l < .5:
            continue
        u = ((b[0] - a[0]) / l, (b[1] - a[1]) / l)
        xs = [q[0] * u[0] + q[1] * u[1] for q in pts]
        zs = [q[1] * u[0] - q[0] * u[1] for q in pts]
        ex, ez = max(xs) - min(xs), max(zs) - min(zs)
        if best is None or ex * ez < best[0]:
            best = (ex * ez, u, ex, ez, (max(xs) + min(xs)) / 2, (max(zs) + min(zs)) / 2)
    if best is None:
        return
    _, u, ex, ez, mx, mz = best
    if ex < ez:  # u along the long side
        u, ex, ez, mx, mz = (-u[1], u[0]), ez, ex, mz, -mx
    v = (-u[1], u[0])
    ctr = (u[0] * mx + v[0] * mz, u[1] * mx + v[1] * mz)

    def frontage(p):  # enough straight street frontage for a building
        return _frontage_chain(p)[2] >= min(.5 * front, 12.0)


    if level < 14:
        j = (_rand(seed, pid) - .5) * .3
        for axis, length, along in ((u, ex, v), (v, ez, u)):
            if length <= 1.5 * front:
                continue
            o = (ctr[0] + axis[0] * j * length, ctr[1] + axis[1] * j * length)
            A, B = _cut(poly, o, along)
            if len(A) > 2 and len(B) > 2 and frontage(A) and frontage(B):
                _parcels(A, front, seed, pid + "0", out, level + 1)
                _parcels(B, front, seed, pid + "1", out, level + 1)
                return
    out.append((pid, poly))


def _frontage_chain(poly):
    """Longest run of consecutive street edges turning less than 12 degrees in all: (start, end, chord length,
    vertices). Curved streets are many short edges; one run is one stretch of frontage."""
    n = len(poly)
    seg = []
    for i, (q, f) in enumerate(poly):
        r = poly[(i + 1) % n][0]
        l = math.hypot(r[0] - q[0], r[1] - q[1]) or 1e-9
        seg.append((q, r, f, ((r[0] - q[0]) / l, (r[1] - q[1]) / l)))
    cos12 = math.cos(math.radians(12))
    starts = [i for i in range(n) if not seg[i][2] or not seg[i - 1][2]] or [0]
    best, chain = (None, None, 0.0, []), []
    for k in range(n + 1):
        i = (starts[0] + k) % n
        if chain and (k == n or not seg[i][2] or seg[chain[0]][3][0] * seg[i][3][0] + seg[chain[0]][3][1] * seg[i][3][1] < cos12):
            a, b = seg[chain[0]][0], seg[chain[-1]][1]
            if math.hypot(b[0] - a[0], b[1] - a[1]) > best[2]:
                best = (a, b, math.hypot(b[0] - a[0], b[1] - a[1]), [seg[j][0] for j in chain] + [b])
            chain = []
        if k < n and seg[i][2]:
            chain.append(i)
    return best


def _parcel_lot(pid, poly, depth):
    """Building lot in a parcel: a rectangle against its longest street edge, at most `depth` deep, inside the
    parcel. None when the parcel is too small or awkward."""
    pts = [q for q, _ in poly]
    n = len(pts)
    a, b, l, cv = _frontage_chain(poly)
    if l < 4:
        return None
    t = ((b[0] - a[0]) / l, (b[1] - a[1]) / l)
    nv = (-t[1], t[0])
    dep = [(q[0] - a[0]) * nv[0] + (q[1] - a[1]) * nv[1] for q in pts]
    # behind the chain wherever it bows inward, so the whole front stays off the sidewalk
    s0 = .5 + max(0.0, max((q[0] - a[0]) * nv[0] + (q[1] - a[1]) * nv[1] for q in cv))
    bd = min(depth, max(dep) - s0 - .5)
    if bd < 4:
        return None

    def slice_(s):  # extent along t where the line at depth s crosses the parcel
        ts = []
        for k in range(n):
            da, db = dep[k] - s, dep[(k + 1) % n] - s
            if (da >= 0) != (db >= 0):
                q, r = pts[k], pts[(k + 1) % n]
                x = (q[0] + (r[0] - q[0]) * da / (da - db), q[1] + (r[1] - q[1]) * da / (da - db))
                ts.append((x[0] - a[0]) * t[0] + (x[1] - a[1]) * t[1])
        return (min(ts), max(ts)) if len(ts) > 1 else None

    e0, e1 = slice_(s0), slice_(s0 + bd)
    if not e0 or not e1:
        return None
    lo, hi = max(e0[0], e1[0], 0.0) + .5, min(e0[1], e1[1], l) - .5  # no wider than the street frontage
    for _ in range(3):  # a concave parcel: shrink until the rectangle is inside
        w = hi - lo
        if w < 4:
            return None
        c = (a[0] + t[0] * (lo + hi) / 2 + nv[0] * (s0 + bd / 2), a[1] + t[1] * (lo + hi) / 2 + nv[1] * (s0 + bd / 2))
        box = _corners(c, t, w, bd)
        if all(_in_poly(q, pts) for q in box):
            return dict(id=pid, c=c, t=t, n=nv, w=w, d=bd, box=box, row=0, side=1)
        lo, hi = lo + w * .1, hi - w * .1
    return None


GRID_LOT = 14.0  # Build On Every Parcel: metres per side of the small lots on what a parcel's lot leaves


def _inner_lot(pid, ring, skip=0):
    """Build On Every Parcel (1.10): a lot in the middle of a parcel that has no usable street frontage, a rectangle
    around the parcel's area centroid along one of its four longest edges, shrunk until it is inside. skip leaves out
    the first candidates (a lot that was rejected tries the next). None when nothing fits."""
    n = len(ring)
    ar = sum(ring[k][0] * ring[(k + 1) % n][1] - ring[(k + 1) % n][0] * ring[k][1] for k in range(n)) / 2
    if abs(ar) < 1e-6:
        return None
    c = (sum((ring[k][0] + ring[(k + 1) % n][0]) * (ring[k][0] * ring[(k + 1) % n][1] - ring[(k + 1) % n][0] * ring[k][1])
             for k in range(n)) / (6 * ar),
         sum((ring[k][1] + ring[(k + 1) % n][1]) * (ring[k][0] * ring[(k + 1) % n][1] - ring[(k + 1) % n][0] * ring[k][1])
             for k in range(n)) / (6 * ar))  # the area centroid: triangles and wedges keep a lot
    if not _in_poly(c, ring):  # an L or U shape: start from the vertex average instead
        c = (sum(q[0] for q in ring) / n, sum(q[1] for q in ring) / n)
    edges = sorted(range(n), key=lambda k: -math.hypot(ring[(k + 1) % n][0] - ring[k][0], ring[(k + 1) % n][1] - ring[k][1]))[:4]
    found = []
    for i in edges:
        a, b = ring[i], ring[(i + 1) % n]
        l = math.hypot(b[0] - a[0], b[1] - a[1]) or 1.0
        t = ((b[0] - a[0]) / l, (b[1] - a[1]) / l)
        nv = (-t[1], t[0])
        us = [(q[0] - c[0]) * t[0] + (q[1] - c[1]) * t[1] for q in ring]
        vs = [(q[0] - c[0]) * nv[0] + (q[1] - c[1]) * nv[1] for q in ring]
        w, d = 2 * min(-min(us), max(us)) - 1.0, 2 * min(-min(vs), max(vs)) - 1.0  # symmetric about the centroid
        for _ in range(12):
            if w < 4 or d < 4:
                break
            box = _corners(c, t, w, d)
            if all(_in_poly(q, ring) for q in box):
                found.append(dict(id=pid, c=c, t=t, n=nv, w=w, d=d, box=box, row=0, side=1))
                break
            w, d = w * .88, d * .88
    found.sort(key=lambda l_: -l_["w"] * l_["d"])  # the largest first
    return found[skip] if len(found) > skip else None


def _shrunk(l, f):
    """The lot scaled by f about its centre (a rejected inner lot tries smaller)."""
    return dict(l, w=l["w"] * f, d=l["d"] * f, box=_corners(l["c"], l["t"], l["w"] * f, l["d"] * f))


def _place_lots(lines, bounds, blockers, P):
    """Lots along ground streets, fitted between intersections, rows worked inward until blocks are full. Lot method
    'parcels': blocks are subdivided into parcels instead, each with one building lot; frontage lots remain only
    along streets that close no block."""
    key = (tuple(P[k] for k in ("lot_frontage", "lot_depth", "lot_rows", "sidewalk", "seed_layout", "lot_method", "road_width",
                                "parcel_fill")) + (P.get("lot_arc_ids"),),
           tuple((g["id"], g["kind"], g["width"], g["elevated"], tuple(g["pts"])) for g in lines),
           tuple(map(tuple, bounds)), tuple(map(tuple, blockers)))
    if _LOT_CACHE.get("key") == key:
        return _LOT_CACHE["lots"]
    front, depth = P["lot_frontage"], P["lot_depth"]
    cell = 2.0 * max(front, depth)  # no lot is wider than one cell
    # street segments bucketed on a grid: a lot only tests the segments near it
    segs, reach = {}, 0.0
    for g in lines:
        clear = g["width"] / 2 + P["sidewalk"]
        reach = max(reach, clear)
        for a, b in zip(g["pts"], g["pts"][1:]):
            s = ((a[0], a[2]), (b[0], b[2]), clear, g if g["kind"] == "road" and not g["elevated"] else None)
            for i in range(math.floor(min(a[0], b[0]) / cell), math.floor(max(a[0], b[0]) / cell) + 1):
                for j in range(math.floor(min(a[2], b[2]) / cell), math.floor(max(a[2], b[2]) / cell) + 1):
                    segs.setdefault((i, j), []).append(s)
    reach += math.hypot(front, depth) / 2
    blocks = [(min(q[0] for q in b) - cell, min(q[1] for q in b) - cell, max(q[0] for q in b) + cell,
               max(q[1] for q in b) + cell, b) for b in blockers]

    def hits(c, box, w, d, look, rule=None):
        """Lot box inside a street corridor (or, by rule, too near another street), or touching a blocker."""
        samp = box + [((box[i][0] + box[i - 1][0]) / 2, (box[i][1] + box[i - 1][1]) / 2) for i in range(4)]
        rad = math.hypot(w, d) / 2
        for i in range(math.floor((c[0] - look) / cell), math.floor((c[0] + look) / cell) + 1):
            for j in range(math.floor((c[1] - look) / cell), math.floor((c[1] + look) / cell) + 1):
                for a, b, clear, road in segs.get((i, j), ()):
                    dc = _seg_dist(c, a, b)
                    if (dc < clear + rad and (dc < clear - .01 or any(_seg_dist(q, a, b) < clear - .01 for q in samp))) \
                            or (rule and rule(road, dc)):
                        return True
        return any(x0 <= c[0] <= x1 and z0 <= c[1] <= z1 and (
            any(_in_poly(v, b) for v in box + [c]) or any(_in_poly(v, box) for v in b)) for x0, z0, x1, z1, b in blocks)

    def grid_fill(pid, ring, taken):
        """Build On Every Parcel (1.11): the ground a parcel's lot leaves (an L-shaped arm, the yard behind the frontage
        lot, a parcel too odd for one lot) becomes small lots on a grid along the parcel's longest edge."""
        g = GRID_LOT
        n = len(ring)
        i = max(range(n), key=lambda k: math.hypot(ring[(k + 1) % n][0] - ring[k][0], ring[(k + 1) % n][1] - ring[k][1]))
        a, b = ring[i], ring[(i + 1) % n]
        el = math.hypot(b[0] - a[0], b[1] - a[1]) or 1.0
        t = ((b[0] - a[0]) / el, (b[1] - a[1]) / el)
        nv = (-t[1], t[0])
        us = [(q[0] - a[0]) * t[0] + (q[1] - a[1]) * t[1] for q in ring]
        vs = [(q[0] - a[0]) * nv[0] + (q[1] - a[1]) * nv[1] for q in ring]
        out, w = [], g - 1.5
        for iu in range(int((max(us) - min(us)) // g)):
            for iv in range(int((max(vs) - min(vs)) // g)):
                cu, cv = min(us) + (iu + .5) * g, min(vs) + (iv + .5) * g
                c = (a[0] + t[0] * cu + nv[0] * cv, a[1] + t[1] * cu + nv[1] * cv)
                box = _corners(c, t, w, w)
                if not all(_in_poly(q, ring) for q in box) or any(_overlap(box, o["box"]) for o in taken):
                    continue
                if (bounds and not any(_in_poly(c, bb) for bb in bounds)) or hits(c, box, w, w, reach + g):
                    continue
                out.append(dict(id="%s_g%d_%d" % (pid, iu, iv), c=c, t=t, n=nv, w=w, d=w, box=box, row=0, side=1, parcel=ring))
        return out

    parcels, blk, plots = [], [], []
    if P["lot_method"] == "parcels":
        roads = [g for g in lines if g["kind"] == "road" and not g["elevated"]]
        wid = {}
        for g in roads:
            ks = [(round(q[0], 2), round(q[2], 2)) for q in g["pts"]]
            for a, b in zip(ks, ks[1:]):
                wid[a, b] = wid[b, a] = g["width"]
        for bid, ring, _ in (_blocks(roads) if roads else []):
            if _area(ring) < 0:
                ring = ring[::-1]
            d = [wid.get((ring[i], ring[(i + 1) % len(ring)]), P["road_width"]) / 2 + P["sidewalk"] for i in range(len(ring))]
            dirs = []
            for i in range(len(ring)):
                a, b = ring[i], ring[(i + 1) % len(ring)]
                l = math.hypot(b[0] - a[0], b[1] - a[1]) or 1.0
                dirs.append(((b[0] - a[0]) / l, (b[1] - a[1]) / l))
            # drop vertices where the street runs straight on: fewer, longer edges to inset and split
            keep = [i for i in range(len(ring)) if not (d[i - 1] == d[i] and abs(dirs[i - 1][0] * dirs[i][1] - dirs[i - 1][1] * dirs[i][0]) < .003
                                                         and dirs[i - 1][0] * dirs[i][0] + dirs[i - 1][1] * dirs[i][1] > 0)]
            inner = _inset([ring[i] for i in keep], [d[i] for i in keep])
            if len(inner) < 3:
                continue
            blk.append(ring)
            leaves = []
            _parcels([(q, True) for q in inner], front, P["seed_layout"], bid + "_p", leaves)
            for pid, poly in leaves:
                pring = [q for q, _ in poly]
                parcels.append((pid, pring))
                l = _parcel_lot(pid, poly, depth)
                if P["parcel_fill"] and (not l or hits(l["c"], l["box"], l["w"], l["d"], reach + math.hypot(l["w"], l["d"]) / 2)):
                    l = None  # no usable frontage: a lot in the middle of the parcel, smaller until it clears the streets
                    for k in range(4):
                        cand = _inner_lot(pid, pring, k)
                        if cand is None:
                            break
                        for f in (1.0, .8, .64, .5):
                            q_ = _shrunk(cand, f)
                            if q_["w"] >= 4 and q_["d"] >= 4 and not hits(q_["c"], q_["box"], q_["w"], q_["d"], reach + math.hypot(q_["w"], q_["d"]) / 2):
                                l = q_
                                break
                        if l:
                            break
                if l and (not bounds or any(_in_poly(l["c"], b) for b in bounds)) \
                        and not hits(l["c"], l["box"], l["w"], l["d"], reach + math.hypot(l["w"], l["d"]) / 2):
                    l["parcel"] = pring
                    plots.append(l)
                else:
                    l = None
                if P["parcel_fill"] and abs(_area(pring)) - (l["w"] * l["d"] if l else 0.0) > GRID_LOT ** 2:
                    plots += grid_fill(pid, pring, [l] if l else [])
    blk_grid = {}  # parcelled blocks bucketed like the street segments: a lot only tests the blocks near it
    for r in blk:
        bb = (min(q[0] for q in r), min(q[1] for q in r), max(q[0] for q in r), max(q[1] for q in r), r)
        for i in range(math.floor(bb[0] / cell), math.floor(bb[2] / cell) + 1):
            for j in range(math.floor(bb[1] / cell), math.floor(bb[3] / cell) + 1):
                blk_grid.setdefault((i, j), []).append(bb)
    # Lots are spread evenly along each span, so block corners fill instead of leaving a gap.
    spans = []
    for g, n, cum, s0, s1, j0, j1 in _road_spans(lines, P["sidewalk"]):
        count = int(round((s1 - s0) / front)) if s1 - s0 >= .6 * front else 0
        if count:
            spans.append((g, n, cum, s0, (s1 - s0) / count, count))
    lots, cells = [], {}
    # row by row over all streets: every street gets its frontage first, then rows work inward
    for row in range(int(P["lot_rows"])):
        placed = len(lots)
        for g, n, cum, s0, pitch, count in spans:
            for side, tag in ((1, "L"), (-1, "R")):
                off = g["width"] / 2 + P["sidewalk"] + depth * (row + .5) + row * 2.0
                for k in range(count):
                    # lot_arc_ids (1.22 re-lay): the span by where it starts along its street, not its index, so a
                    # new junction elsewhere on the street leaves these ids (and their widths) alone
                    lid = ("%s_%s%d_%d_%02d" % (g["id"], tag, row, round(s0), k) if P.get("lot_arc_ids") else
                           "%s_%s%d_%02d_%02d" % (g["id"], tag, row, n, k))
                    q, t = _at(g["pts"], cum, s0 + (k + .5) * pitch)
                    nrm = (-t[1] * side, t[0] * side)
                    c = (q[0] + nrm[0] * off, q[1] + nrm[1] * off)
                    w = pitch * (.8 + .2 * _rand(P["seed_layout"], lid)) - 2.0
                    box = _corners(c, t, w, depth)
                    if bounds and not any(_in_poly(c, b) for b in bounds):
                        continue
                    if any(x0 <= c[0] <= x1 and z0 <= c[1] <= z1 and _in_poly(c, r)
                           for x0, z0, x1, z1, r in blk_grid.get((math.floor(c[0] / cell), math.floor(c[1] / cell)), ())):
                        continue  # this block is subdivided into parcels
                    # inside a street corridor, or (rows behind the frontage) nearer to another street:
                    # each street only fills the ground closest to it, so rows meet cleanly mid-block
                    if hits(c, box, w, depth, max(reach, off if row else 0.0),
                            lambda road, dc: row and road is not None and road is not g and dc < off - depth * .5):
                        continue
                    ck = (math.floor(c[0] / cell), math.floor(c[1] / cell))
                    if any(_overlap(box, o["box"]) for i in (-1, 0, 1) for j in (-1, 0, 1)
                           for o in cells.get((ck[0] + i, ck[1] + j), ())):
                        continue
                    lots.append(dict(id=lid, c=c, t=t, n=nrm, w=w, d=depth, box=box, row=row, side=side, road=g["id"],
                                     span=lid.rsplit("_", 1)[0]))  # 1.27 Refill re-cuts a street span
                    cells.setdefault(ck, []).append(lots[-1])
        if len(lots) == placed:
            break  # nothing fit in this row: the blocks are full
    lots = plots + lots
    _LOT_CACHE.update(key=key, lots=lots, parcels=parcels)
    return lots


# ---------------------------------------------------------------- authored city data (1.14: Interactive Mode)
# What the artist paints in the viewport, saved with the scene in the HDA's `authored` parameter (JSON). build() applies
# it on top of the procedural city: zones and height factors per square cell (keyed "i,j"), demolished and locked
# buildings by stable ID. A locked building keeps the zone, height and family it had when it was locked, whatever is
# painted or reseeded later.
def fill_cells(site):
    """1.21 Blueprint Fill: the grid cells (i, j) at site["cell"] the boundary touches: the listed cells and the cells
    under a drawn area's bounding box."""
    c = site.get("cell", FILL_CELL)
    out = {tuple(int(v) for v in k.split(",")) for k in site.get("cells", ())}
    for r in site.get("areas", ()):
        xs, zs = [p[0] for p in r["pts"]], [p[1] for p in r["pts"]]
        out.update((i, j) for i in range(math.floor(min(xs) / c), math.floor(max(xs) / c) + 1)
                   for j in range(math.floor(min(zs) / c), math.floor(max(zs) / c) + 1))
    return sorted(out)


def boundary_ground(site, step=25.0):
    """1.36: the ground of the Blueprint boundary as rectangles (x0, z0, x1, z1) of `step` m: the square under every listed cell
    and area whose centre is inside it (site_inside: not in a lake or park) and not in a cut. A boundary drawn on a converted
    city has no street blocks of its own, so this is its ground."""
    c = float(site.get("cell", FILL_CELL))
    k = max(1, round(c / step))
    out = []
    for i, j in fill_cells(site):
        ii, jj = np.meshgrid(np.arange(k), np.arange(k), indexing="ij")
        x0, z0 = (i * k + ii.ravel()) * c / k, (j * k + jj.ravel()) * c / k
        ok = site_inside(site, x0 + c / k / 2, z0 + c / k / 2)
        for r in site.get("cuts") or ():
            ok &= ~_inside(r["pts"], x0 + c / k / 2, z0 + c / k / 2)
        out += [(float(a), float(b), float(a) + c / k, float(b) + c / k) for a, b in zip(x0[ok], z0[ok])]
    return out


def fill_lots(site, P):
    """1.21 Blueprint Fill: lots packed per grid cell like a mosaic (sizes fill_min..fill_max, fill_gap between them),
    fill_density buildings per hectare kept, each lot inside the boundary. Every cell has its own random stream and
    draws its values in a fixed order, so a cell's lots depend only on that cell, the seed and the settings. A custom
    shape lot (share fill_shapes) also has `poly` (its ring) and `shape` (its id)."""
    c = site.get("cell", FILL_CELL)
    listed = {tuple(int(v) for v in k.split(",")) for k in site.get("cells", ())}
    areas = [r["pts"] for r in site.get("areas", ())]
    shapes = site.get("shapes", ())
    gap, lo = max(P["fill_gap"], 0.0), max(P["fill_min"], 1.0)
    hi = max(P["fill_max"], lo)
    out = []
    for i, j in fill_cells(site):
        rng = random.Random("%s:fill:%d,%d" % (P["seed_fill"], i, j))
        leaves, stack = [], [(i * c, j * c, c, c)]
        while stack:  # guillotine split, depth first: the order of the draws is fixed
            x, z, w, d = stack.pop()
            if max(w, d) > hi and min(w, d) >= lo:
                f = rng.uniform(.35, .65)
                stack += ([(x + w * f, z, w * (1 - f), d), (x, z, w * f, d)] if w >= d else
                          [(x, z + d * f, w, d * (1 - f)), (x, z, w, d * f)])
            else:
                leaves.append((x, z, w, d))
        draws = [(rng.random(), rng.random(), rng.random(), rng.random()) for _ in leaves]
        lots = [(n, x, z, w - gap, d - gap) for n, (x, z, w, d) in enumerate(leaves) if min(w, d) - gap >= lo - 1e-9]
        if not lots:
            continue
        keep = min(1.0, P["fill_density"] * c * c / 1e4 / len(lots))
        cand = []
        for n, x, z, lw, ld in lots:
            rk, rs, ri, rr = draws[n]
            if rk >= keep:
                continue
            cx, cz = x + (lw + gap) / 2, z + (ld + gap) / 2
            l = dict(id="f_%d_%d_%d" % (i, j, n), c=(cx, cz), t=(1.0, 0.0), n=(0.0, 1.0), w=lw, d=ld,
                     box=_corners((cx, cz), (1.0, 0.0), lw, ld), row=0, side=1)
            if shapes and rs < P["fill_shapes"]:
                sh = shapes[int(ri * len(shapes))]
                k = int(rr * 4)
                pts = sh["pts"]
                for _ in range(k):  # quarter turns
                    pts = [(-q[1], q[0]) for q in pts]
                xs, zs = [q[0] for q in pts], [q[1] for q in pts]
                bw, bd = max(xs) - min(xs), max(zs) - min(zs)
                s = min(lw / bw, ld / bd)
                ox, oz = (max(xs) + min(xs)) / 2, (max(zs) + min(zs)) / 2
                l.update(poly=[(cx + (q[0] - ox) * s, cz + (q[1] - oz) * s) for q in pts], shape=sh["id"],
                         w=bw * s, d=bd * s, box=_corners((cx, cz), (1.0, 0.0), bw * s, bd * s))
            cand.append(l)
        if (i, j) not in listed and cand:  # an area cell: every corner in a listed cell or inside an area
            ok = site_inside(site, [q[0] for l in cand for q in l["box"]], [q[1] for l in cand for q in l["box"]])
            ok = ok.reshape(-1, 4).all(axis=1)
            cand = [l for l, k in zip(cand, ok) if k]
        out += cand
    if out and (site.get("lakes") or site.get("parks")):  # 1.22: none in a lake, its band, a park or its wall (one call)
        wet = _open_hits(site, [l["box"] for l in out], P["sidewalk"])
        out = [l for l, k in zip(out, wet) if not k]
    return out


def _cut_lots(lots, site):
    """1.34: `lots` without the ones whose centre lies in a cut of the site."""
    cuts = site.get("cuts") or ()
    if not cuts or not lots:
        return lots
    xs, zs = np.array([l["c"][0] for l in lots], np.float64), np.array([l["c"][1] for l in lots], np.float64)
    hit = np.zeros(len(lots), bool)
    for r in cuts:
        hit |= _inside(r["pts"], xs, zs)
    return [l for l, h in zip(lots, hit) if not h]


def _ring_hits(a, b, ring):
    """Parameters t in (0, 1) where the segment a -> b (points (x, y, z)) crosses an edge of the ring [(x, z), ...]."""
    ax, az, dx, dz = a[0], a[2], b[0] - a[0], b[2] - a[2]
    out = []
    for (px, pz), (qx, qz) in zip(ring, ring[1:] + ring[:1]):
        ex, ez = qx - px, qz - pz
        den = dx * ez - dz * ex
        if abs(den) < 1e-12:
            continue
        t, u = ((px - ax) * ez - (pz - az) * ex) / den, ((px - ax) * dz - (pz - az) * dx) / den
        if 0 < t < 1 and 0 <= u <= 1:
            out.append(t)
    return out


def _cut_roads(F, cuts):
    """1.34: the road, rail and walkway features of F clipped by the cuts that take streets (`cuts`: records with a ring in
    "pts"): only the parts outside every cut stay. A road cut in two keeps its id on the first piece, `<id>_c<n>` on the others;
    one wholly inside is gone."""
    rings = [[(x, z) for x, z in r["pts"]] for r in cuts]
    boxes = [(min(q[0] for q in r), min(q[1] for q in r), max(q[0] for q in r), max(q[1] for q in r)) for r in rings]
    lerp = lambda a, b, t: a if t == 0.0 else b if t == 1.0 else tuple(a[i] + (b[i] - a[i]) * t for i in range(3))
    out = []
    for f in F:
        pts = f["pts"]
        if f["kind"] not in ("road", "rail", "walkway") or len(pts) < 2 or not any(
                min(q[0] for q in pts) < b[2] and max(q[0] for q in pts) > b[0] and min(q[2] for q in pts) < b[3]
                and max(q[2] for q in pts) > b[1] for b in boxes):
            out.append(f)
            continue
        pieces, cur = [], []
        for a, b in zip(pts, pts[1:]):
            ts = [0.0] + sorted({t for r in rings for t in _ring_hits(a, b, r)}) + [1.0]
            for t0, t1 in zip(ts, ts[1:]):
                mid = lerp(a, b, (t0 + t1) / 2)
                if any(_in_poly((mid[0], mid[2]), r) for r in rings):
                    if len(cur) > 1:
                        pieces.append(cur)
                    cur = []
                else:
                    cur = cur or [lerp(a, b, t0)]
                    cur.append(lerp(a, b, t1))
        if len(cur) > 1:
            pieces.append(cur)
        out += [dict(f, id=f["id"] if n == 0 else "%s_c%d" % (f["id"], n), pts=pc) for n, pc in enumerate(pieces)]
    return out


def _fresh_lots(new, frozen):
    """1.34: the lots of `new` whose bounding box touches none of the `frozen` lots' (a converted city keeps its own lots)."""
    if not frozen:
        return list(new)
    cs, grid = 50.0, {}

    def bb(l):
        return (min(q[0] for q in l["box"]), min(q[1] for q in l["box"]), max(q[0] for q in l["box"]), max(q[1] for q in l["box"]))

    def cells(b):
        return ((i, j) for i in range(math.floor(b[0] / cs), math.floor(b[2] / cs) + 1)
                for j in range(math.floor(b[1] / cs), math.floor(b[3] / cs) + 1))
    for l in frozen:
        b = bb(l)
        for k in cells(b):
            grid.setdefault(k, []).append(b)
    out = []
    for l in new:
        b = bb(l)
        if not any(o[0] < b[2] and o[2] > b[0] and o[1] < b[3] and o[3] > b[1] for k in cells(b) for o in grid.get(k, ())):
            out.append(l)
    return out


def site_inside(site, xs, zs, side=3.0):
    """1.21 Blueprint: which points (arrays xs, zs) lie inside the boundary: in a listed cell or inside a drawn area,
    and (1.22) not in a lake or park (open_inside, `side` the sidewalk)."""
    c = site.get("cell", FILL_CELL)
    xs, zs = np.asarray(xs, np.float64), np.asarray(zs, np.float64)
    out = np.zeros(xs.shape, bool)
    listed = np.array([[int(v) for v in k.split(",")] for k in site.get("cells", ())], np.int64).reshape(-1, 2)
    if len(listed):
        lo = listed.min(axis=0)
        grid = np.zeros(tuple(listed.max(axis=0) - lo + 1), bool)
        grid[listed[:, 0] - lo[0], listed[:, 1] - lo[1]] = True
        ii, jj = np.floor(xs / c).astype(np.int64) - lo[0], np.floor(zs / c).astype(np.int64) - lo[1]
        ok = (ii >= 0) & (jj >= 0) & (ii < grid.shape[0]) & (jj < grid.shape[1])
        out[ok] = grid[ii[ok], jj[ok]]
    for r in site.get("areas", ()):
        out |= _inside(r["pts"], xs, zs)
    if site.get("lakes") or site.get("parks"):  # 1.22: lakes and parks are outside the ground buildings stand on
        out &= ~open_inside(site, xs, zs, side)
    return out


# 1.22 Blueprint Lakes and Parks: open spaces keep buildings out of the water and its band, and out of a park and its
# wall (plus the sidewalk). They count as outside the boundary, so they split re-lay blocks and attach road ends.
PARK_WALL = 0.6  # metres: a park's stone wall is this thick


def _open_rings(site, side):
    """(ring, margin) per lake and park: buildings keep out of the ring and `margin` metres around it."""
    return ([(r["pts"], r["band"]) for r in site.get("lakes", ())] +
            [(r["pts"], PARK_WALL + side) for r in site.get("parks", ())])


def open_inside(site, xs, zs, side=3.0):
    """1.22: which points (arrays xs, zs) lie in a lake's water or within its band of the shore, or in a park or within
    PARK_WALL + side of its edge."""
    xs, zs = np.asarray(xs, np.float64), np.asarray(zs, np.float64)
    out = np.zeros(xs.shape, bool)
    for ring, mg in _open_rings(site, side):
        q = np.asarray(ring, np.float64)
        near = ~out & (xs > q[:, 0].min() - mg) & (xs < q[:, 0].max() + mg) & (zs > q[:, 1].min() - mg) & (zs < q[:, 1].max() + mg)
        if not near.any():
            continue
        x, z = xs[near], zs[near]
        hit = _inside(ring, x, z)
        if mg > 0:
            hit |= _line_dists(x, z, [(p[0], 0.0, p[1]) for p in list(ring) + [ring[0]]]) < mg - .05  # rows sit at mg
        out[near] = hit
    return out


def _open_hits(site, B, side=3.0):
    """1.22: which boxes (N x 4 x 2) reach into a lake (water or band) or a park (wall plus `side`): their centres and
    points every 2 m along their edges, and the open rings' points inside a box.
    shortcut: an open shape thinner than 2 m can slip between the edge samples; sample finer if that matters."""
    B = np.asarray(B, np.float64).reshape(-1, 4, 2)
    hit = np.zeros(len(B), bool)
    rings = _open_rings(site, side)
    if not rings or not len(B):
        return hit
    lo, hi = B.min(1), B.max(1)
    near = np.zeros(len(B), bool)
    for ring, mg in rings:
        q = np.asarray(ring, np.float64)
        near |= ((lo[:, 0] < q[:, 0].max() + mg) & (hi[:, 0] > q[:, 0].min() - mg)
                 & (lo[:, 1] < q[:, 1].max() + mg) & (hi[:, 1] > q[:, 1].min() - mg))
    idx = np.flatnonzero(near)
    if not len(idx):
        return hit
    C = B[idx].mean(1)
    R = np.hypot(*(B[idx] - C[:, None]).transpose(2, 0, 1)).max(1)  # half diagonals
    edge = np.zeros(len(idx), bool)
    for ring, mg in rings:  # centre inside: a hit; farther than mg + R from the shore: clear of this ring
        cin = _inside(ring, C[:, 0], C[:, 1])
        hit[idx[cin]] = True
        edge |= ~cin & (_line_dists(C[:, 0], C[:, 1], [(p[0], 0.0, p[1]) for p in list(ring) + [ring[0]]]) <= mg + R)
    idx = idx[edge & ~hit[idx]]  # only boxes near a shore or a park edge are sampled
    if not len(idx):
        return hit
    pts, own = [B[idx].mean(1)], [idx]
    for i in range(4):
        a, b = B[idx, i], B[idx, (i + 1) % 4]
        n = int(math.ceil(float(np.hypot(*(b - a).T).max()) / 2.0)) or 1
        for t in np.arange(n) / n:
            pts.append(a + (b - a) * t)
            own.append(idx)
    pts, own = np.concatenate(pts), np.concatenate(own)
    hit[np.unique(own[open_inside(site, pts[:, 0], pts[:, 1], side)])] = True
    E = np.roll(B[idx], -1, axis=1) - B[idx]  # box edges, k x 4 x 2
    for ring, _ in rings:
        V = np.asarray(ring, np.float64)  # a ring point inside a (convex) box: on the same side of all four edges
        cr = E[:, :, None, 0] * (V[None, None, :, 1] - B[idx][:, :, None, 1]) - E[:, :, None, 1] * (V[None, None, :, 0] - B[idx][:, :, None, 0])
        hit[idx[((cr > 0).all(1) | (cr < 0).all(1)).any(1)]] = True
    return hit


def park_fronts(site, P):
    """1.22: per Sidewalk-edge park its wall line as a frontage line (closed) the re-lay faces buildings to."""
    return [dict(id="%s_front" % r["id"], kind="road", width=2 * PARK_WALL, elevated=False, props={},
                 pts=[(x, 0.0, z) for x, z in list(r["pts"]) + [r["pts"][0]]])
            for r in site.get("parks", ()) if r["edge"] == "sidewalk"]


def park_edge_roads(site, P):
    """1.22: per Street-edge park a closed residential road (12 m) around it: the park ring moved outward by the wall,
    the sidewalk and half the road. A plan feature, joined to the roads it touches like a drawn road."""
    out = []
    for r in site.get("parks", ()):
        if r["edge"] != "street":
            continue
        ring = [tuple(p) for p in r["pts"]]
        if _area(ring) < 0:
            ring = ring[::-1]
        off = _inset(ring, [-(PARK_WALL + P["sidewalk"] + 6.0)] * len(ring))
        if len(off) > 2:
            out.append(dict(id="%s_edge" % r["id"], kind="road", src="park:%s_edge" % r["id"],
                            props=_road_feat_props({"class": "residential"}, {"w": 12.0}),
                            pts=[(x, None, z) for x, z in off + [off[0]]]))
    return out


def _keep_runs(segs, keep, step=.5):
    """Sub-segments ((x, z), (x, z)) of the segments `segs` where keep(xs, zs) (a bool array) holds at samples every
    `step` metres."""
    if not segs:
        return []
    A, B = np.array([s[0] for s in segs], np.float64), np.array([s[1] for s in segs], np.float64)
    n = np.maximum(np.ceil(np.hypot(*(B - A).T) / step).astype(np.int64), 1)
    own = np.repeat(np.arange(len(segs)), n + 1)
    t = np.concatenate([np.linspace(0.0, 1.0, k + 1) for k in n.tolist()])
    X, Z = A[own, 0] + (B - A)[own, 0] * t, A[own, 1] + (B - A)[own, 1] * t
    ok = keep(X, Z)
    out, o = [], 0
    for k in n.tolist():
        d = np.diff(np.concatenate(([0], ok[o:o + k + 1].astype(np.int8), [0])))
        for s, e in zip(np.flatnonzero(d == 1).tolist(), (np.flatnonzero(d == -1) - 1).tolist()):
            if e > s:
                out.append(((float(X[o + s]), float(Z[o + s])), (float(X[o + e]), float(Z[o + e]))))
        o += k + 1
    return out


def _open_roads(roads, ring, pad):
    """The ground roads whose box comes within `pad` metres of the ring's box."""
    q = np.asarray(ring, np.float64)
    x0, z0, x1, z1 = q[:, 0].min() - pad, q[:, 1].min() - pad, q[:, 0].max() + pad, q[:, 1].max() + pad
    return [g for g in _ground_roads(roads) if min(p[0] for p in g["pts"]) < x1 and max(p[0] for p in g["pts"]) > x0
            and min(p[2] for p in g["pts"]) < z1 and max(p[2] for p in g["pts"]) > z0]


def _off_road(roads, xs, zs, side, tol=0.0):
    ok = np.ones(np.shape(xs), bool)
    for g in roads:
        ok &= _line_dists(xs, zs, g["pts"]) >= g["width"] / 2 + side - tol
    return ok


def park_walls(site, roads, P):
    """1.22: a park's stone wall as segments ((x, z), (x, z)): its ring, cut where ground roads cross it (width / 2 +
    sidewalk), and along both sides of each road through the park. Never in a lake's water."""
    side, lakes, out = P["sidewalk"], [r["pts"] for r in site.get("lakes", ())], []
    for r in site.get("parks", ()):
        ring = [tuple(p) for p in r["pts"]]
        near = _open_roads(roads, ring, 40.0 + side)

        def dry(xs, zs):
            ok = _off_road(near, xs, zs, side, .02)
            for L in lakes:
                ok &= ~_inside(L, xs, zs)
            return ok

        out += _keep_runs(list(zip(ring, ring[1:] + ring[:1])), dry)
        edges = []
        for g in near:
            c = g["width"] / 2 + side
            for a, b in zip(g["pts"], g["pts"][1:]):
                l = math.hypot(b[0] - a[0], b[2] - a[2]) or 1.0
                nx, nz = -(b[2] - a[2]) / l * c, (b[0] - a[0]) / l * c
                edges += [((a[0] + s * nx, a[2] + s * nz), (b[0] + s * nx, b[2] + s * nz)) for s in (1, -1)]
        out += _keep_runs(edges, lambda xs, zs: dry(xs, zs) & _inside(ring, xs, zs))
    return out


def open_trees(site, roads, P):
    """1.22: trees of the parks and lake bands as (id, (x, 0, z), u, r), u and r in [0, 1) (model pick; size and turn).
    Park trees in clumps (about one per 150 m²) and a row 3 m inside the wall every 8 m; band trees about one per
    400 m². None in water, on a road (width / 2 + sidewalk) or within 2 m of a park wall."""
    side, out = P["sidewalk"], []
    lakes = [r["pts"] for r in site.get("lakes", ())]

    def keep(cand, rng_roads, inside=None):
        if not cand:
            return []
        xs, zs = np.array([c[1][0] for c in cand]), np.array([c[1][2] for c in cand])
        ok = _off_road(rng_roads, xs, zs, side)
        for L in lakes:
            ok &= ~_inside(L, xs, zs)
        if inside is not None:
            ok &= inside(xs, zs)
        return [c for c, k in zip(cand, ok) if k]

    for r in site.get("parks", ()):
        rng = random.Random("%s:park:%s" % (P["seed_fill"], r["id"]))
        ring = [tuple(p) for p in r["pts"]]
        loop = [(x, 0.0, z) for x, z in ring + ring[:1]]
        x0, z0 = min(q[0] for q in ring), min(q[1] for q in ring)
        x1, z1 = max(q[0] for q in ring), max(q[1] for q in ring)
        cand = []
        for k in range(int(abs(_area(ring)) / 150 / 5) + 1):  # clumps of five
            cx, cz = rng.uniform(x0, x1), rng.uniform(z0, z1)
            for j in range(5):
                cand.append(("%s_t%d_%d" % (r["id"], k, j), (cx + rng.gauss(0, 7), 0.0, cz + rng.gauss(0, 7)),
                             rng.random(), rng.random()))
        cw = ring if _area(ring) > 0 else ring[::-1]
        row = _inset(cw, [PARK_WALL + 3.0] * len(cw))
        if row:
            for k, (p, _) in enumerate(_walk([(x, 0.0, z) for x, z in row + row[:1]], 8.0, 4.0)):
                cand.append(("%s_r%d" % (r["id"], k), (p[0], 0.0, p[2]), rng.random(), rng.random()))
        out += keep(cand, _open_roads(roads, ring, 40.0 + side),
                    lambda xs, zs: _inside(ring, xs, zs) & (_line_dists(xs, zs, loop) >= PARK_WALL + 2.0))
    parks = [r["pts"] for r in site.get("parks", ())]
    for r in site.get("lakes", ()):
        if r["band"] <= 0:
            continue
        rng = random.Random("%s:lake:%s" % (P["seed_fill"], r["id"]))
        ring, b = [tuple(p) for p in r["pts"]], r["band"]
        loop = [(x, 0.0, z) for x, z in ring + ring[:1]]
        x0, z0 = min(q[0] for q in ring) - b, min(q[1] for q in ring) - b
        x1, z1 = max(q[0] for q in ring) + b, max(q[1] for q in ring) + b
        cand = [("%s_b%d" % (r["id"], k), (rng.uniform(x0, x1), 0.0, rng.uniform(z0, z1)), rng.random(), rng.random())
                for k in range(int((x1 - x0) * (z1 - z0) / 400))]

        def band(xs, zs, loop=loop, b=b):
            ok = _line_dists(xs, zs, loop) < b - 2.0
            for pr in parks:  # a park's lawn is the band there: the park plants it
                ok &= ~_inside(pr, xs, zs)
            return ok

        out += keep(cand, _open_roads(roads, ring, b + 40.0 + side), band)
    return out


# 1.37 Vegetation: a Planting is a named stack of scatter layers (after Arraytron's biome rows). A layer: name, Library type
# (VEG_TYPES: the Park category's types), density (items per 100 m2), spacing (min distance inside the layer), clearance (later
# layers keep this far from its items), edge (none nearer the area border; a soft ramp to twice that), clump (0..1 noise
# thinning: groups and glades) and clump_size (m), smin / smax (scale), turn (0..1 of a full random turn), seed, on.
VEG_TYPES = ("tree", "shrub", "flower", "grass", "rock", "hedge")
VEG_LAYER = dict(name="layer", type="tree", density=1.0, spacing=4.0, clearance=0.0, edge=2.0, clump=0.3, clump_size=25.0,
                 smin=.8, smax=1.2, turn=1.0, seed=0, on=1)
VEG_KEYS = tuple(VEG_LAYER)
VEG_MAX = 20000  # items per area and layer

def veg_layer(**kw):
    """A Planting layer with every key (VEG_LAYER's defaults for the missing ones). ValueError for an unknown key or type."""
    bad = set(kw) - set(VEG_KEYS)
    if bad:
        raise ValueError("Vegetation layer: unknown %s (use %s)" % (", ".join(sorted(bad)), ", ".join(VEG_KEYS)))
    out = dict(VEG_LAYER, **kw)
    if out["type"] not in VEG_TYPES:
        raise ValueError("Vegetation layer %s: type %r (use %s)" % (out["name"], out["type"], ", ".join(VEG_TYPES)))
    return out


def _vhash(*cols):
    """Stable uint64 hash per row of the integer columns (splitmix64 mix); /2**64 gives 0..1."""
    h = np.zeros(np.shape(cols[0]), np.uint64)
    with np.errstate(over="ignore"):
        for c in cols:
            h = h ^ (np.asarray(c).astype(np.int64).astype(np.uint64) + np.uint64(0x9E3779B97F4A7C15) + (h << np.uint64(6)) + (h >> np.uint64(2)))
            h = (h ^ (h >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
            h = (h ^ (h >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
            h = h ^ (h >> np.uint64(31))
    return h


def _vrand(*cols):
    return (_vhash(*cols) >> np.uint64(11)).astype(np.float64) / float(1 << 53)


def _veg_noise(x, z, size, salt):
    """Smooth value noise 0..1 at (x, z) (arrays), features about `size` m."""
    gx, gz = np.asarray(x) / max(size, .1), np.asarray(z) / max(size, .1)
    i, j = np.floor(gx).astype(np.int64), np.floor(gz).astype(np.int64)
    fx, fz = gx - i, gz - j
    fx, fz = fx * fx * (3 - 2 * fx), fz * fz * (3 - 2 * fz)
    v = lambda a, b: _vrand(i + a, j + b, np.full(i.shape, salt))
    return (v(0, 0) * (1 - fx) + v(1, 0) * fx) * (1 - fz) + (v(0, 1) * (1 - fx) + v(1, 1) * fx) * fz


def veg_scatter(ring, layers, seed, area_id="a", holes=(), keep=None):
    """1.37 Vegetation: scatter the Planting `layers` (veg_layer dicts, in order) over the polygon `ring` [(x, z)].
    Returns {layer name: [(id, x, z, yaw, scale)]}. Candidates sit on a fixed jittered grid (cell = the layer's spacing, at least
    1 m) with several numbered candidates per cell, each with its own stable value u from (seed, area, layer, cell, number): a
    candidate is kept while u is under the density, so a higher density only adds items and the ids stay. Kept candidates must
    be inside the ring, outside every hole ring, pass `keep(xs, zs)` (bool array; roads, water), the edge ramp and the clumping
    noise, then (in u order, so the earlier ones never move) the spacing to their own layer and the clearance of earlier layers."""
    ring = [tuple(map(float, p)) for p in ring]
    if len(ring) > 3 and ring[0] == ring[-1]:
        ring = ring[:-1]
    if len(ring) < 3:
        return {}
    x0, z0 = min(p[0] for p in ring), min(p[1] for p in ring)
    x1, z1 = max(p[0] for p in ring), max(p[1] for p in ring)
    loop = [(x, 0.0, z) for x, z in ring + ring[:1]]
    out, placed = {}, []  # placed: (points (n, 2), clearance) of the earlier layers
    for L in layers:
        L = veg_layer(**L)
        name = str(L["name"]).strip() or L["type"]
        if not L["on"] or L["density"] <= 0:
            out[name] = []
            continue
        salt = zlib.crc32(("%s:veg:%s:%s:%s" % (seed, area_id, name, L["seed"])).encode())
        c = max(1.0, float(L["spacing"]))
        per = L["density"] * c * c / 100.0  # expected kept candidates per cell
        m = int(math.ceil(per))
        i = np.arange(math.floor(x0 / c), math.floor(x1 / c) + 1, dtype=np.int64)
        j = np.arange(math.floor(z0 / c), math.floor(z1 / c) + 1, dtype=np.int64)
        if len(i) * len(j) * m > 4_000_000:  # a huge area at a high density: the densest candidates are dropped
            m = max(1, 4_000_000 // (len(i) * len(j)))
        I, J, M = (a.ravel() for a in np.meshgrid(i, j, np.arange(m, dtype=np.int64), indexing="ij"))
        S = np.full(I.shape, salt, np.int64)
        u = _vrand(I, J, M, S, np.zeros_like(I)) + M  # candidate k of a cell is kept while k + u < per
        ok = u < per
        xs = (I + _vrand(I, J, M, S, np.ones_like(I))) * c
        zs = (J + _vrand(I, J, M, S, np.full(I.shape, 2))) * c
        ok &= (xs >= x0) & (xs <= x1) & (zs >= z0) & (zs <= z1)
        I, J, M, S, u, xs, zs = (a[ok] for a in (I, J, M, S, u, xs, zs))
        ok = _inside(ring, xs, zs)
        for h in holes:
            ok &= ~_inside(h, xs, zs)
        if keep is not None and ok.any():
            ok &= keep(xs, zs)
        I, J, M, S, u, xs, zs = (a[ok] for a in (I, J, M, S, u, xs, zs))
        r3 = _vrand(I, J, M, S, np.full(I.shape, 3))
        if L["edge"] > 0 and len(xs):
            d = _line_dists(xs, zs, loop)
            ok = (d >= L["edge"]) & (r3 < np.clip((d - L["edge"]) / L["edge"], 0, 1) * 2)
        else:
            ok = np.ones(xs.shape, bool)
        if L["clump"] > 0 and len(xs):
            n = _veg_noise(xs, zs, L["clump_size"], salt)
            ok &= _vrand(I, J, M, S, np.full(I.shape, 4)) < np.clip(1 - L["clump"] + L["clump"] * (2 * n - .5), 0, 1)
        I, J, M, S, u, xs, zs = (a[ok] for a in (I, J, M, S, u, xs, zs))
        order = np.argsort(u, kind="stable")
        sp, grid, keep_k = float(L["spacing"]), {}, []
        cell = max(sp, .5)
        for k in order:
            x, z = float(xs[k]), float(zs[k])
            if any(len(pts) and (((pts - (x, z)) ** 2).sum(1) < cl * cl).any() for pts, cl in placed if cl > 0):
                continue
            gi, gj = int(x // cell), int(z // cell)
            if sp > 0 and any((x - a) ** 2 + (z - b) ** 2 < sp * sp for di in (-1, 0, 1) for dj in (-1, 0, 1)
                              for a, b in grid.get((gi + di, gj + dj), ())):
                continue
            grid.setdefault((gi, gj), []).append((x, z))
            keep_k.append(k)
            if len(keep_k) >= VEG_MAX:
                break
        keep_k = np.array(sorted(keep_k), np.int64)
        lk = _legal(name)
        yaw = _vrand(I, J, M, S, np.full(I.shape, 5)) * 2 * math.pi * L["turn"]
        sc = L["smin"] + (L["smax"] - L["smin"]) * _vrand(I, J, M, S, np.full(I.shape, 6))
        out[name] = [("%s_%s_%d_%d_%d" % (area_id, lk, I[k], J[k], M[k]), float(xs[k]), float(zs[k]), float(yaw[k]), float(sc[k]))
                     for k in keep_k]
        placed.append((np.array([(it[1], it[2]) for it in out[name]], np.float64).reshape(-1, 2), float(L["clearance"])))
    return out


def lake_bridges(lines, site, water=()):
    """1.22: (road id, [(x, z), ...], width) per piece of a ground road over a lake's water. 1.32: `water` = more rings
    (the water of a map: rivers, bays, the sea) a road crosses the same way."""
    out = []
    for ring in [[tuple(p) for p in r["pts"]] for r in site.get("lakes", ())] + [list(r) for r in water]:
        for g in _open_roads(lines, ring, 0.0):
            out += [(g["id"], piece, g["width"]) for piece in _clip_polyline([(q[0], q[2]) for q in g["pts"]], ring)]
    return out


# 1.22 Blueprint Roads: ground roads cut the Fill. A road that closes a block (both ends on the boundary edge, outside
# it, or on another road) re-lays the whole block in rows facing its streets; any other road re-lays a band of rows
# along itself. Blocks are found on a raster of the boundary minus the closing roads (no polygon clipping, no scipy).
RELAY_CELL = 4.0  # metres: the raster the closed blocks are found on
RELAY_BAND_ROWS = 2  # rows each side of a road that closes no block
RELAY_MAX_ROWS = 40  # rows a closed block fills inward at most
RELAY_HOT = .15  # a block re-lays whole when closing roads make up this share of its edge (else: a band)


def _ground_roads(lines):
    return [g for g in lines if g["kind"] == "road" and not g["elevated"]]


def _line_dists(xs, zs, pts):
    """Distance of the points (arrays xs, zs) to the polyline pts [(x, y, z), ...]."""
    d = np.full(np.shape(xs), np.inf)
    for a, b in zip(pts, pts[1:]):
        dx, dz = b[0] - a[0], b[2] - a[2]
        u = np.clip(((xs - a[0]) * dx + (zs - a[2]) * dz) / ((dx * dx + dz * dz) or 1.0), 0.0, 1.0)
        d = np.minimum(d, np.hypot(xs - a[0] - u * dx, zs - a[2] - u * dz))
    return d


def road_closing(lines, site):
    """1.22: ids of the ground roads that close a block: both ends attached. An end is attached when it lies outside
    the boundary, within width / 2 + 2 m of the boundary edge, or within that distance of another ground road."""
    roads = _ground_roads(lines)
    k = np.arange(-1.0, 1.0001, .125)
    ox, oz = (a.ravel() for a in np.meshgrid(k, k))
    disc = ox * ox + oz * oz <= 1.0
    ox, oz = ox[disc], oz[disc]  # the end and points around it, out to the radius
    out = set()
    for g in roads:
        if math.hypot(g["pts"][0][0] - g["pts"][-1][0], g["pts"][0][2] - g["pts"][-1][2]) < .01:
            continue  # a ring (a park's Street edge) never closes a block by itself
        r = g["width"] / 2 + 2.0
        ends = 0
        for p in (g["pts"][0], g["pts"][-1]):
            att = not site_inside(site, p[0] + ox * r, p[2] + oz * r).all()
            att = att or any(o is not g and o["id"] != g["id"] and _line_dists(np.array(p[0]), np.array(p[2]), o["pts"]) <= r
                             for o in roads)
            ends += bool(att)
        if ends == 2:
            out.add(g["id"])
    return out


def _boxes_on_seg(B, a, b, clear):
    """Which boxes (array N x 4 x 2) overlap the rectangle around the segment a-b ((x, z)), `clear` to each side and
    past each end (separating axes)."""
    u = np.array([b[0] - a[0], b[1] - a[1]], np.float64)
    L = float(np.hypot(*u))
    u = u / L if L > 1e-9 else np.array([1.0, 0.0])
    v = np.array([-u[1], u[0]])
    mid = (np.array(a, np.float64) + np.array(b, np.float64)) / 2
    R = np.array([mid + u * (L / 2 + clear) * sx + v * clear * sz for sx, sz in ((1, 1), (1, -1), (-1, -1), (-1, 1))])
    hit = np.ones(len(B), bool)
    for ax in (u, v):
        pb, pr = B @ ax, R @ ax
        hit &= ~((pb.max(1) <= pr.min()) | (pr.max() <= pb.min(1)))
    for e in (B[:, 1] - B[:, 0], B[:, 2] - B[:, 1]):
        ax = np.stack([-e[:, 1], e[:, 0]], 1)
        pb, pr = np.einsum("nkd,nd->nk", B, ax), np.einsum("kd,nd->nk", R, ax)
        hit &= ~((pb.max(1) <= pr.min(1)) | (pr.max(1) <= pb.min(1)))
    return hit


RAIL_CLEAR = 3.0  # 1.37: metres of free ground beside a railway bed (and the sidewalk width) where no building stands


def off_rails(lots, lines, side):
    """1.37: the lots of `lots` that stand clear of every ground railway of `lines` (half its bed width + RAIL_CLEAR + `side` each way).
    A railway is no street: nothing faces it, it closes no block; it only keeps the buildings away, whichever way the lots were made."""
    rails = [g for g in lines if g["kind"] == "rail" and not g["elevated"]]
    if not rails or not lots:
        return lots
    B = np.array([l["box"] for l in lots], np.float64).reshape(len(lots), 4, 2)
    lo, hi = B.min(1), B.max(1)
    keep = np.ones(len(lots), bool)
    for g in rails:
        clear = g["width"] / 2 + RAIL_CLEAR + side
        for a, b in zip(g["pts"], g["pts"][1:]):
            near = ((lo[:, 0] < max(a[0], b[0]) + clear) & (hi[:, 0] > min(a[0], b[0]) - clear)
                    & (lo[:, 1] < max(a[2], b[2]) + clear) & (hi[:, 1] > min(a[2], b[2]) - clear))
            idx = np.flatnonzero(near & keep)
            if len(idx):
                keep[idx[_boxes_on_seg(B[idx], (a[0], a[2]), (b[0], b[2]), clear)]] = False
    return [l for l, k in zip(lots, keep) if k]


def relay_lots(flots, lines, site, P, fronts=()):
    """1.22 Blueprint Roads: the Fill lots `flots` re-laid along the ground roads of `lines` (build()'s road dicts).
    Mosaic lots on a road (its width / 2 + sidewalk) go. Blocks are the boundary minus every ground road; a block whose
    edge is closing roads for at least RELAY_HOT of its length is re-laid whole in rows facing its streets (out to
    RELAY_MAX_ROWS rows; mosaic beyond them stays); elsewhere roads get RELAY_BAND_ROWS rows each side and the mosaic
    they overlap goes. Each row lot faces the road nearest to it. No history: the result depends only on the current roads, boundary and Fill settings.
    `fronts` (1.22, park_fronts) are lines rows face like roads that never close a block."""
    roads = _ground_roads(lines)
    if not roads and not fronts:
        return flots
    cells = fill_cells(site)
    if not cells:
        return []
    side = P["sidewalk"]
    closing = road_closing(roads, site)
    roads = roads + list(fronts)
    # (2) mosaic lots on any ground road go
    keep_m = np.ones(len(flots), bool)
    if flots:
        B = np.array([l["box"] for l in flots], np.float64)
        lo, hi = B.min(1), B.max(1)
        for g in roads:
            clear = g["width"] / 2 + side
            for a, b in zip(g["pts"], g["pts"][1:]):
                near = ((lo[:, 0] < max(a[0], b[0]) + clear) & (hi[:, 0] > min(a[0], b[0]) - clear)
                        & (lo[:, 1] < max(a[2], b[2]) + clear) & (hi[:, 1] > min(a[2], b[2]) - clear))
                idx = np.flatnonzero(near & keep_m)
                if len(idx):
                    keep_m[idx[_boxes_on_seg(B[idx], (a[0], a[2]), (b[0], b[2]), clear)]] = False
    # (3) the boundary on a raster, minus every ground road; parts edged mostly by closing roads are re-laid
    c, rc = site.get("cell", FILL_CELL), RELAY_CELL
    x0, z0 = min(i for i, _ in cells) * c - 2 * rc, min(j for _, j in cells) * c - 2 * rc
    x1, z1 = (max(i for i, _ in cells) + 1) * c + 2 * rc, (max(j for _, j in cells) + 1) * c + 2 * rc
    nx, nz = int(math.ceil((x1 - x0) / rc)), int(math.ceil((z1 - z0) / rc))
    X, Z = np.meshgrid(x0 + (np.arange(nx) + .5) * rc, z0 + (np.arange(nz) + .5) * rc)  # [row z, column x]
    corr, ccorr = np.zeros(X.shape, bool), np.zeros(X.shape, bool)
    for g in roads:
        clear = g["width"] / 2 + side
        dst = corr if g["id"] not in closing else ccorr
        for a, b in zip(g["pts"], g["pts"][1:]):
            i0 = max(int((min(a[0], b[0]) - clear - x0) // rc), 0)
            i1 = min(int((max(a[0], b[0]) + clear - x0) // rc) + 1, nx)
            j0 = max(int((min(a[2], b[2]) - clear - z0) // rc), 0)
            j1 = min(int((max(a[2], b[2]) + clear - z0) // rc) + 1, nz)
            if i0 < i1 and j0 < j1:
                dst[j0:j1, i0:i1] |= _line_dists(X[j0:j1, i0:i1], Z[j0:j1, i0:i1], [a, b]) < clear
    mask = site_inside(site, X, Z, side) & ~corr & ~ccorr
    by = ccorr.copy()  # cells next to a closing road
    by[1:] |= ccorr[:-1]
    by[:-1] |= ccorr[1:]
    by[:, 1:] |= ccorr[:, :-1]
    by[:, :-1] |= ccorr[:, 1:]
    edge = mask.copy()  # cells on a part's edge (a 4-neighbour outside it)
    edge[1:-1, 1:-1] &= ~(mask[:-2, 1:-1] & mask[2:, 1:-1] & mask[1:-1, :-2] & mask[1:-1, 2:])
    parent, runs, prev = [], [], []

    def find(q):
        while parent[q] != q:
            parent[q] = parent[parent[q]]
            q = parent[q]
        return q

    for j in range(nz):  # 4-connected parts from runs along each raster row (union-find)
        d = np.diff(np.concatenate(([0], mask[j].astype(np.int8), [0])))
        cur, k = [], 0
        for s, e in zip(np.flatnonzero(d == 1).tolist(), np.flatnonzero(d == -1).tolist()):
            r = len(parent)
            parent.append(r)
            while k < len(prev) and prev[k][1] <= s:
                k += 1
            kk = k
            while kk < len(prev) and prev[kk][0] < e:
                ra, rb = find(r), find(prev[kk][2])
                if ra != rb:
                    parent[ra] = rb
                kk += 1
            cur.append((s, e, r))
            runs.append((j, s, e, r))
        prev = cur
    touch, rim = {}, {}
    for j, s, e, r in runs:
        q = find(r)
        touch[q] = touch.get(q, 0) + int(np.count_nonzero(by[j, s:e] & edge[j, s:e]))
        rim[q] = rim.get(q, 0) + int(np.count_nonzero(edge[j, s:e]))
    hot = {q for q, n in touch.items() if n and n >= RELAY_HOT * rim[q]}  # a corner clip or an end grazing: a band
    relaid = np.zeros(X.shape, bool)
    for j, s, e, r in runs:
        if find(r) in hot:
            relaid[j, s:e] = True

    def in_relaid(xs, zs):
        ii, jj = np.floor((xs - x0) / rc).astype(np.int64), np.floor((zs - z0) / rc).astype(np.int64)
        ok = (ii >= 0) & (jj >= 0) & (ii < nx) & (jj < nz)
        out = np.zeros(ok.shape, bool)
        out[ok] = relaid[jj[ok], ii[ok]]
        return out

    # (4) rows along every ground road, kept where the block is re-laid, elsewhere in a band along each road
    fm = (P["fill_min"] + P["fill_max"]) / 2
    rows = _place_lots(roads, [[(x0, z0), (x1, z0), (x1, z1), (x0, z1)]], [],
                       dict(P, lot_method="frontage", lot_frontage=fm, lot_depth=fm, lot_rows=RELAY_MAX_ROWS,
                            seed_layout=P["seed_fill"], lot_arc_ids=1))
    kept = []
    if rows:
        C = np.array([l["c"] for l in rows], np.float64)
        Bc = np.array([l["box"] for l in rows], np.float64).reshape(-1, 2)
        ok = site_inside(site, Bc[:, 0], Bc[:, 1], side).reshape(-1, 4).all(1)
        if site.get("lakes") or site.get("parks"):
            ok &= ~_open_hits(site, Bc.reshape(-1, 4, 2), side)
        band = np.array([l["row"] < RELAY_BAND_ROWS for l in rows])
        ok &= in_relaid(C[:, 0], C[:, 1]) | band
        D = np.array([_line_dists(C[:, 0], C[:, 1], g["pts"]) for g in roads])  # [road, lot]
        ri = {g["id"]: k for k, g in enumerate(roads)}
        oi, ar = np.array([ri[l["road"]] for l in rows]), np.arange(len(rows))
        mine = D[oi, ar]
        D[oi, ar] = np.inf
        ok &= mine <= D.min(0) + 1e-6  # each building faces the road nearest to it
        p = min(1.0, P["fill_density"] * (fm + 2) ** 2 / 1e4)
        shapes = site.get("shapes", ())
        for l in (l for l, k in zip(rows, ok) if k):
            if p < 1.0 or (shapes and P["fill_shapes"] > 0):
                rng = random.Random("%s:relay:%s" % (P["seed_fill"], l["id"]))
                rk, rs, ri, rr = rng.random(), rng.random(), rng.random(), rng.random()
                if rk >= p:
                    continue
                if shapes and rs < P["fill_shapes"]:
                    sh = shapes[int(ri * len(shapes))]
                    pts = sh["pts"]
                    for _ in range(int(rr * 4)):  # quarter turns
                        pts = [(-q[1], q[0]) for q in pts]
                    xs, zs = [q[0] for q in pts], [q[1] for q in pts]
                    bw, bd = max(xs) - min(xs), max(zs) - min(zs)
                    s = min(l["w"] / bw, l["d"] / bd)
                    ox, oz = (max(xs) + min(xs)) / 2, (max(zs) + min(zs)) / 2
                    (cx, cz), t = l["c"], l["t"]
                    n = (-t[1], t[0])  # the lot's frame, as _corners builds its box
                    l = dict(l, poly=[(cx + (t[0] * (q[0] - ox) + n[0] * (q[1] - oz)) * s,
                                       cz + (t[1] * (q[0] - ox) + n[1] * (q[1] - oz)) * s) for q in pts],
                             shape=sh["id"], w=bw * s, d=bd * s, box=_corners((cx, cz), t, bw * s, bd * s))
            kept.append(dict(l))
    # (5) mosaic lots in a re-laid block within reach of its rows, or under a kept row lot, go
    if flots:
        C = np.array([l["c"] for l in flots], np.float64)
        reach = max(g["width"] / 2 for g in roads) + side + RELAY_MAX_ROWS * (fm + 2.0)
        far = np.min([_line_dists(C[:, 0], C[:, 1], g["pts"]) for g in roads], axis=0) > reach
        keep_m &= ~in_relaid(C[:, 0], C[:, 1]) | far
    grid, gc = {}, 2.0 * max(P["fill_max"], 1.5 * fm)  # no two lots that overlap are more than a cell apart
    for l in kept:
        grid.setdefault((math.floor(l["c"][0] / gc), math.floor(l["c"][1] / gc)), []).append(l)
    out = []
    for l, k in zip(flots, keep_m):
        if k:
            gi, gj = math.floor(l["c"][0] / gc), math.floor(l["c"][1] / gc)
            if not any(_overlap(l["box"], o["box"]) for i in (-1, 0, 1) for j in (-1, 0, 1) for o in grid.get((gi + i, gj + j), ())):
                out.append(l)
    return out + kept


AUTHORED_VERSION = 1
AUTHORED_CELL = 10.0  # metres: the Zone and Height brushes paint square cells of this size
HEIGHT_RANGE = (.1, 5.0)  # the height factor of a cell stays in this range
DENSITY_RANGE = (.05, 10.0)  # 1.16 Density Paint: factor on the share of lots built (a farm's .12 reaches 1 at about 8)
LOTS = {}  # city root -> lot index of the last build (lot_index()): what the viewer state picks and draws
ACCEPTED = {}  # 1.25: city root -> lot index of the last build without previewed proposals (accepted_index())


def authored_load(text):
    """The authored data of a JSON string as a dict with every key. Empty text: nothing authored."""
    try:
        a = json.loads(text) if text and text.strip() else {}
    except ValueError as e:
        raise ValueError("Authored City Data is not valid JSON: %s" % e)
    if not isinstance(a, dict) or int(a.get("version", AUTHORED_VERSION)) > AUTHORED_VERSION:
        raise ValueError("Authored City Data: version %r is newer than this Metropolaris (%d)" % (a.get("version"), AUTHORED_VERSION))
    out = dict(version=AUTHORED_VERSION, cell=float(a.get("cell", AUTHORED_CELL)), zones=dict(a.get("zones", {})),
               height={k: float(v) for k, v in a.get("height", {}).items()}, demolished=sorted(set(a.get("demolished", ()))),
               locked=dict(a.get("locked", {})), roads=[dict(r) for r in a.get("roads", ())],
               roads_removed=sorted(set(a.get("roads_removed", ()))),
               density={k: float(v) for k, v in a.get("density", {}).items()},
               districts=[dict(d) for d in a.get("districts", ())],
               reseed={k: int(v) for k, v in a.get("reseed", {}).items()},
               stamps=[dict(s) for s in a.get("stamps", ())], styles=dict(a.get("styles", {})),
               overrides={k: dict(v) for k, v in a.get("overrides", {}).items()},
               ground={k: float(v) for k, v in a.get("ground", {}).items()})
    site = a.get("site", {})
    if not isinstance(site, dict) or set(site) - set(SITE_KEYS + SITE_FILL_KEYS):
        raise ValueError("Authored City Data: site keys are %s" % ", ".join(SITE_KEYS + SITE_FILL_KEYS))
    out["site"] = {k: _site_value(k, site.get(k, [])) for k in SITE_KEYS}
    out["site"].update(_site_fill(site))
    out["road_edits"] = {str(k): _road_props(v, "plan road %s" % k) for k, v in a.get("road_edits", {}).items()}
    out["dress"] = {}
    for k, v in dict(a.get("dress", {})).items():  # 1.23 11 Dress
        authored_dress(out, k, v)
    out["removed"] = {}
    for k, v in dict(a.get("removed", {})).items():  # 1.36 Demolish: street assets removed one by one
        authored_remove_assets(out, [(k, p[0], p[1]) for p in v], True)
    out["swapped"] = {}
    for k, v in dict(a.get("swapped", {})).items():  # 1.37 Deploy anything: street assets and plants swapped one by one
        for p in v:
            authored_swap_assets(out, [(k, p[0], p[1])], p[2])
    out["plantings"] = {}
    for k, v in dict(a.get("plantings", {})).items():  # 1.37 Vegetation: green area id -> Planting name
        authored_planting(out, [k], v)
    out["veg_area"] = {}
    for k, v in dict(a.get("veg_area", {})).items():  # 1.38 Master / area values: green area id -> {"v": {key: number}, "lock": [key]}
        if not isinstance(v, dict) or set(v) - {"v", "lock"} or not isinstance(v.get("v"), dict):
            raise ValueError("Authored City Data: the area values of %s are {v: {...}, lock: [...]}" % k)
        authored_veg_area(out, [k], "set", v["v"])
        authored_veg_area(out, [k], "lock", {x: out["veg_area"][k]["v"][x] for x in v.get("lock", ()) if x in out["veg_area"].get(k, {}).get("v", {})})
    if a.get("keyzones"):  # 1.39 Key Zones: bounds, painted masks and hand edits
        out["keyzones"] = _kz_load(a["keyzones"])
        if not out["keyzones"]:
            out.pop("keyzones")
    out["lookdev"] = {}
    for k, v in dict(a.get("lookdev", {})).items():  # 1.24 Lookdev
        if not isinstance(v, dict) or set(v) - set(LOOKDEV_KEYS):
            raise ValueError("Lookdev %s: the keys are %s" % (k, ", ".join(LOOKDEV_KEYS)))
        authored_lookdev(out, k, **v)
    out["palettes"] = {}
    for k, v in dict(a.get("palettes", {})).items():  # 1.23 Assign Palettes
        authored_palette(out, k, **{f: v[f] for f in ("tags", "assets", "style") if f in v})
    out["edit"] = {}
    for k, v in dict(a.get("edit", {})).items():  # 1.26 Edit Building
        if not isinstance(v, dict) or not v or set(v) - set(EDIT_NEUTRAL):
            raise ValueError("Authored City Data: the edit of %s has %s" % (k, ", ".join(EDIT_NEUTRAL)))
        authored_edit(out, k, **v)
    for r in out["roads"]:
        r.update(_road_props({k: r.pop(k) for k in ("w", "level", "name", "kind") if k in r}, "road %s" % r.get("id")))
    bad = sorted((set(out["zones"].values()) | {d.get("zone") for d in out["districts"]}) - set(ZONES))
    if bad:
        raise ValueError("Authored City Data: unknown zone %s (use %s)" % (", ".join(bad), ", ".join(ZONES)))
    bad = sorted(set(out["styles"].values()) - set(REGIONS))
    if bad:
        raise ValueError("Authored City Data: unknown style %s (use %s)" % (", ".join(bad), ", ".join(REGIONS)))
    for r in out["roads"]:
        if r.get("cls") not in ROAD_WIDTHS or len(r.get("pts", ())) < 2 or not r.get("id"):
            raise ValueError("Authored City Data: road %r needs an id, a class (%s) and two points" % (r.get("id"), ", ".join(ROAD_CLASSES)))
        if "ys" in r:  # 1.36
            r["ys"] = _road_ys(r["ys"], len(r["pts"]))
    for d in out["districts"]:
        if len(d.get("pts", ())) < 3 or not d.get("id"):
            raise ValueError("Authored City Data: district %r needs an id, a zone and three points" % d.get("id"))
    for s in out["stamps"]:
        if not s.get("id") or "x" not in s or "z" not in s or not (s.get("model") or s.get("fam") in STAMP_FAMS):
            raise ValueError("Authored City Data: stamp %r needs an id, a position and a building type (%s) or a model"
                             % (s.get("id"), ", ".join(STAMP_FAMS)))
    for i, o in out["overrides"].items():
        if (not o or set(o) - {"h", "fam", "style", "model", "seed"} or ("h" in o and not float(o["h"]) > 0)
                or o.get("fam", "block") not in STAMP_FAMS or o.get("style", "generic") not in REGIONS
                or not (isinstance(o.get("model", "x"), str) and o.get("model", "x").strip())
                or not (type(o.get("seed", 1)) is int and o.get("seed", 1) > 0)):
            raise ValueError("Authored City Data: override of %s needs a height above 0 (h), a building type (fam: %s), "
                             "a style (%s), an asset name (model) and / or a reroll count above 0 (seed), nothing else"
                             % (i, ", ".join(STAMP_FAMS), ", ".join(REGIONS)))
    for i, lk in out["locked"].items():
        _pin_check(i, lk)
    return out


def authored_dump(a):
    """Canonical JSON (sorted keys, no spaces): the same edits give the same string, so the tile cache key is stable.
    Nothing authored gives ''."""
    a = dict(a, height={k: round(v, 4) for k, v in a["height"].items() if abs(v - 1.0) > 1e-4},
             ground={k: round(v, 3) for k, v in a.get("ground", {}).items() if abs(v) >= 1e-3},
             density={k: round(v, 4) for k, v in a.get("density", {}).items() if abs(v - 1.0) > 1e-4},
             reseed={k: v for k, v in a.get("reseed", {}).items() if v},
             demolished=sorted(set(a["demolished"])), roads_removed=sorted(set(a["roads_removed"])),
             site={k: v for k, v in a.get("site", {}).items() if v and not (k == "cell" and v == FILL_CELL)},
             road_edits=a.get("road_edits", {}))
    for k in ("site", "road_edits", "palettes", "dress", "lookdev", "edit", "removed", "swapped", "plantings", "veg_area", "keyzones"):
        if not a.get(k):
            a.pop(k, None)
    if not any(a.get(k) for k in ("zones", "height", "demolished", "locked", "roads", "roads_removed", "density", "districts",
                                  "reseed", "stamps", "styles", "overrides", "ground", "site", "road_edits", "palettes",
                                  "dress", "lookdev", "edit", "removed", "swapped", "plantings", "veg_area", "keyzones")):
        return ""
    return json.dumps(a, sort_keys=True, separators=(",", ":"))


LOOKDEV_KEYS = {"occupancy": (0.0, 1.0), "wear": (0.0, 3.0)}  # 1.24 Lookdev: the settings and their ranges


def authored_lookdev(a, key, occupancy=None, wear=None):
    """1.24 Lookdev: the lit-window share (occupancy, 0 to 1, in place of Window Occupancy) and the grime multiplier
    (wear, 0 to 3, on Weathering) of a district colour (key zone:<zone>) or of one building (lot:<id>). A building's
    entry wins over its district's, which wins over the parms. Both None removes the entry. Returns key."""
    kind, _, v = str(key).partition(":")
    if not v or kind not in ("zone", "lot") or kind == "zone" and v not in ZONES:
        raise ValueError("Lookdev is for a district (zone:<%s>) or a building (lot:<id>), not %r" % ("|".join(ZONES), key))
    e = {}
    for k, x in (("occupancy", occupancy), ("wear", wear)):
        if x is None:
            continue
        try:
            ok = LOOKDEV_KEYS[k][0] <= float(x) <= LOOKDEV_KEYS[k][1]
        except (TypeError, ValueError):
            ok = False
        if not ok:
            raise ValueError("Lookdev %s: %s runs from %g to %g, not %r" % ((key, k) + LOOKDEV_KEYS[k] + (x,)))
        e[k] = round(float(x), 4)
    ld = a.setdefault("lookdev", {})
    if e:
        ld[str(key)] = e
    else:
        ld.pop(str(key), None)
    return str(key)


def _lookdev_edit(a, keys, occupancy=None, wear=None):
    """1.24 proposal kind lookdev: one setting for several keys (a district, or the selected buildings)."""
    if isinstance(keys, str) or not keys:
        raise ValueError("A lookdev edit needs a list of keys (zone:<zone> or lot:<id>)")
    for k in keys:
        authored_lookdev(a, k, occupancy, wear)
    return a


def lookdev_of(A, P, lid, zone):
    """1.24: the (occupancy, wear multiplier) of building `lid` in district `zone`: its own entry, else its district's,
    else the Window Occupancy parm and 1."""
    ld = A.get("lookdev") or {}
    own, dz = ld.get("lot:%s" % lid, {}), ld.get("zone:%s" % zone, {}) if zone else {}
    return (own.get("occupancy", dz.get("occupancy", P["window_occupancy"])), own.get("wear", dz.get("wear", 1.0)))


def authored_cells(a, x, z, radius):
    """Keys of the cells whose centre lies within `radius` of (x, z)."""
    c = a["cell"]
    r = max(radius, c * .5)
    own = "%d,%d" % (math.floor(x / c), math.floor(z / c))
    out = [own]  # a click paints at least the cell under it
    for i in range(math.floor((x - r) / c), math.floor((x + r) / c) + 1):
        for j in range(math.floor((z - r) / c), math.floor((z + r) / c) + 1):
            k = "%d,%d" % (i, j)
            if k != own and ((i + .5) * c - x) ** 2 + ((j + .5) * c - z) ** 2 <= r * r:
                out.append(k)
    return out


def authored_paint_zone(a, x, z, radius, zone):
    """Zone Paint dab: the cells under the brush take `zone`; None erases them back to the procedural zone. Returns the keys."""
    if zone is not None and zone not in ZONES:
        raise ValueError("Unknown zone %r" % zone)
    keys = authored_cells(a, x, z, radius)
    for k in keys:
        if zone is None:
            a["zones"].pop(k, None)
        else:
            a["zones"][k] = zone
    return keys


_ROAD_SEGS = {}  # lot-index serial -> (n, 4) street segments x1, z1, x2, z2 of the last build, for block_rows


def _road_segments(ix):
    key = ix["serial"]
    if _ROAD_SEGS.get("key") != key:
        segs = [(p[0], p[1], q[0], q[1]) for r in ix["roads"] for p, q in zip(r[1], r[1][1:])]
        _ROAD_SEGS.update(key=key, segs=np.asarray(segs, np.float64).reshape(-1, 4))
    return _ROAD_SEGS["segs"]


def block_rows(ix, row, gap=60.0):
    """District Paint (1.31): the rows of the street block of the building `row` of lot index `ix`: the buildings
    reachable from it through gaps under `gap` metres without a straight line between centres crossing a street."""
    c, rad = ix["c"], np.hypot(ix["wd"][:, 0], ix["wd"][:, 1]) / 2
    sg = _road_segments(ix)
    seen, todo = {row}, [row]
    while todo:
        i = todo.pop()
        d = np.hypot(c[:, 0] - c[i, 0], c[:, 1] - c[i, 1]) - rad - rad[i]
        for j in np.nonzero(d < gap)[0]:
            j = int(j)
            if j in seen:
                continue
            if len(sg):  # proper intersection of the centre-to-centre line with each street segment
                p, q = c[i], c[j]
                a, b = sg[:, :2], sg[:, 2:]
                s = lambda u, v, w: (v[..., 0] - u[..., 0]) * (w[..., 1] - u[..., 1]) - (v[..., 1] - u[..., 1]) * (w[..., 0] - u[..., 0])
                d1, d2, d3, d4 = s(p, q, a), s(p, q, b), s(a, b, p[None]), s(a, b, q[None])
                if ((d1 * d2 < 0) & (d3 * d4 < 0)).any():
                    continue
            seen.add(j)
            todo.append(j)
    return sorted(seen)


def authored_paint_buildings(a, ix, rows, zone, margin=2.0):
    """District Paint (1.31): the zone cells under the footprints of the buildings `rows` (lot index `ix`) take `zone`
    (None clears them back to the procedural zone). Each building gets at least the cell under its centre. Returns the keys."""
    if zone is not None and zone not in ZONES:
        raise ValueError("Unknown zone %r" % zone)
    cs, keys = a["cell"], []
    for r in rows:
        (x, z), (tx, tz), (w, d) = ix["c"][r], ix["t"][r], ix["wd"][r]
        reach = math.hypot(w, d) / 2 + margin
        own = "%d,%d" % (math.floor(x / cs), math.floor(z / cs))
        got = [own]
        for i in range(math.floor((x - reach) / cs), math.floor((x + reach) / cs) + 1):
            for j in range(math.floor((z - reach) / cs), math.floor((z + reach) / cs) + 1):
                u, v = (i + .5) * cs - x, (j + .5) * cs - z
                if abs(u * tx + v * tz) <= w / 2 + margin and abs(-u * tz + v * tx) <= d / 2 + margin and "%d,%d" % (i, j) != own:
                    got.append("%d,%d" % (i, j))
        keys += got
    for k in keys:
        if zone is None:
            a["zones"].pop(k, None)
        else:
            a["zones"][k] = zone
    return keys


def authored_paint_style(a, x, z, radius, style):
    """Architecture Paint dab (1.17): the cells under the brush take the architectural style `style` (a REGIONS preset);
    None erases them back to the node's Region. Returns the keys."""
    if style is not None and style not in REGIONS:
        raise ValueError("Unknown style %r (use %s)" % (style, ", ".join(REGIONS)))
    keys = authored_cells(a, x, z, radius)
    for k in keys:
        if style is None:
            a["styles"].pop(k, None)
        else:
            a["styles"][k] = style
    return keys


def authored_paint_height(a, x, z, radius, factor, touched, kind="height"):
    """Height Paint dab: each cell under the brush is multiplied by `factor` once per stroke (`touched`: the keys done in
    this stroke), so the result does not depend on mouse speed. factor None resets the cells to 1. Returns the new keys.
    kind "density": the same on the Density Paint factors (authored_paint_density)."""
    lo, hi = HEIGHT_RANGE if kind == "height" else DENSITY_RANGE
    cells = a[kind]
    new = [k for k in authored_cells(a, x, z, radius) if k not in touched]
    for k in new:
        touched.add(k)
        if factor is None:
            cells.pop(k, None)
        else:
            cells[k] = min(max(cells.get(k, 1.0) * factor, lo), hi)
    return new


def authored_paint_density(a, x, z, radius, factor, touched):
    """Density Paint dab (1.16): the share of lots built (and of the lot a building covers, at most all of it) in each
    cell under the brush is multiplied by `factor`, once per stroke; None resets. Applies to zoned cities."""
    return authored_paint_height(a, x, z, radius, factor, touched, "density")


def authored_paint_reseed(a, x, z, radius, touched, reset=False):
    """Regional Regenerate dab (1.16): each cell under the brush gets the next variation, once per stroke, so the
    buildings there draw new random values (kept or left empty, height, family) while the rest of the city stays.
    reset: back to the original variation. Returns the new keys."""
    new = [k for k in authored_cells(a, x, z, radius) if k not in touched]
    for k in new:
        touched.add(k)
        if reset:
            a["reseed"].pop(k, None)
        else:
            a["reseed"][k] = a["reseed"].get(k, 0) + 1
    return new


def _inside(poly, x, z):
    """Even-odd test of the points (x, z) (arrays) against the polygon [(x, z), ...]."""
    x, z = np.asarray(x, np.float64), np.asarray(z, np.float64)
    out = np.zeros(x.shape, bool)
    q = np.asarray(poly, np.float64)
    for (x1, z1), (x2, z2) in zip(q, np.roll(q, -1, axis=0)):
        if z1 == z2:
            continue
        cross = (z1 > z) != (z2 > z)
        out ^= cross & (x < x1 + (z - z1) * (x2 - x1) / (z2 - z1))
    return out


def authored_add_district(a, pts, zone):
    """District Draw (1.16): the polygon [(x, z), ...] becomes a district of `zone`. Returns its id (ad_001, ...).
    A later district wins where two overlap; cells painted with Zone Paint win over both."""
    if zone not in ZONES:
        raise ValueError("Unknown zone %r" % zone)
    pts = [[round(float(x), 2), round(float(z), 2)] for x, z in pts]
    pts = [q for i, q in enumerate(pts) if i == 0 or q != pts[i - 1]]
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts.pop()
    if len(pts) < 3:
        raise ValueError("A district needs three different points")
    n = max([int(d["id"][3:]) for d in a["districts"] if d["id"][3:].isdigit()] + [0]) + 1
    did = "ad_%03d" % n
    a["districts"].append(dict(id=did, zone=zone, pts=pts))
    return did


def authored_district_at(a, x, z):
    """Id of the district at (x, z) (the latest drawn where they overlap), or None."""
    for d in reversed(a["districts"]):
        if _inside(d["pts"], x, z):
            return d["id"]
    return None


def authored_remove_district(a, did):
    a["districts"] = [d for d in a["districts"] if d["id"] != did]
    return a


STAMP_FAMS = tuple(TIERS)  # 1.17 Building Stamp: the procedural building types a stamp can be
# the zone a stamped building takes (its colour, facade, Building Bank rows), whatever zone it stands in
STAMP_ZONE = dict(tower="skyscraper", setback="commercial", block="residential", house="suburban", factory="industrial", barn="farm")
_MODEL_SIZE = {}


def model_size(usd_file):
    """(width, height, depth) of a model scaled to a 1 m footprint (its longer side), as _custom_proto places it."""
    path = os.path.expandvars(usd_file)
    if path not in _MODEL_SIZE:
        src = Usd.Stage.Open(path)
        dp = src and (src.GetDefaultPrim() or next(iter(src.GetPseudoRoot().GetChildren()), None))
        if not dp:
            raise ValueError("Stamp model %r: cannot open, or it has no root prim" % usd_file)
        sz = UsdGeom.BBoxCache(Usd.TimeCode.Default(), ["default", "render", "proxy"]).ComputeWorldBound(dp).ComputeAlignedRange().GetSize()
        foot = max(sz[0], sz[2]) or 1.0
        _MODEL_SIZE[path] = (sz[0] / foot, sz[1] / foot, sz[2] / foot)
    return _MODEL_SIZE[path]


def stamp_box(s):
    """Footprint corners [(x, z)] of a stamp: w along its frame, d across; a model stamp takes its model's proportions."""
    yaw = math.radians(s["yaw"])
    t = (math.cos(yaw), -math.sin(yaw))
    if s.get("model"):
        mw, _, md = model_size(s["model"])
        return _corners((s["x"], s["z"]), t, s["size"] * mw, s["size"] * md)
    return _corners((s["x"], s["z"]), t, s["w"], s["d"])


def authored_add_stamp(a, x, z, yaw, w=20.0, d=20.0, h=30.0, fam="block", model="", size=30.0):
    """Building Stamp (1.17): a building placed by hand at (x, z), turned `yaw` degrees. Procedural: type `fam`
    (STAMP_FAMS) of w x d x h metres; model: the USD file `model` scaled to a `size` metre footprint. Returns its id
    (as_001, ...). The lots it overlaps are left empty; it never moves the rest of the city."""
    if not model and fam not in STAMP_FAMS:
        raise ValueError("Unknown building type %r (use %s)" % (fam, ", ".join(STAMP_FAMS)))
    if min(w, d, h, size) <= 0:
        raise ValueError("A stamp needs a positive size")
    n = max([int(s["id"][3:]) for s in a["stamps"] if s["id"][3:].isdigit()] + [0]) + 1
    sid = "as_%03d" % n
    s = dict(id=sid, x=round(float(x), 2), z=round(float(z), 2), yaw=round(float(yaw), 2) % 360)
    s.update(dict(model=str(model), size=round(float(size), 2)) if model else
             dict(fam=fam, w=round(float(w), 2), d=round(float(d), 2), h=round(float(h), 2)))
    a["stamps"].append(s)
    return sid


def authored_remove_stamp(a, sid):
    a["stamps"] = [s for s in a["stamps"] if s["id"] != sid]
    return a


SCULPT_OPS = ("raise", "lower", "flatten", "smooth", "terrace")  # 1.19 Terrain Sculpt (menu order: keys 1 - 5)
SCULPT_RANGE = (-150.0, 400.0)  # metres a cell's ground may move from the generated terrain
GROUND = {}  # city root -> the generated terrain h(x, z) of the last build, before sculpting (None: flat)


def _sculpt_weight(d, r):
    """Brush falloff: 1 in the middle, 0 at the radius, smooth."""
    q = min(d / max(r, 1e-6), 1.0)
    return (1 - q * q) ** 2


def authored_sculpt(a, x, z, radius, op, amount=5.0, touched=None, base=None, target=None, step=6.0):
    """Terrain Sculpt dab (1.19) on the ground offsets (metres per 10 m cell) under a smooth brush. raise / lower: by
    `amount` metres in the middle; flatten: towards the height `target`; smooth: towards the mean of the 3 x 3 cells
    around; terrace: towards steps of `step` metres; reset: back to the generated terrain. Cells in `touched` (a set
    kept for one stroke) are skipped, so a stroke changes each cell once. base(x, z): the generated terrain (None:
    flat). Returns the keys changed."""
    if op not in SCULPT_OPS + ("reset",):
        raise ValueError("Unknown sculpt operation %r (use %s)" % (op, ", ".join(SCULPT_OPS + ("reset",))))
    if op == "flatten" and target is None:
        raise ValueError("Flatten needs a target height")
    if op == "terrace" and not step > 0:
        raise ValueError("Terrace needs a step above 0 m")
    c, G = a["cell"], a["ground"]
    touched = set() if touched is None else touched

    def centre(k):
        i, j = (int(v) for v in k.split(","))
        return (i + .5) * c, (j + .5) * c

    def total(k):  # ground height of a cell centre: generated terrain + offset
        cx, cz = centre(k)
        return (float(base(cx, cz)) if base else 0.0) + G.get(k, 0.0)
    keys = [k for k in authored_cells(a, x, z, radius) if k not in touched]
    own = "%d,%d" % (math.floor(x / c), math.floor(z / c))
    if op == "smooth":
        mean = {}
        for k in keys:
            i, j = (int(v) for v in k.split(","))
            mean[k] = sum(total("%d,%d" % (i + di, j + dj)) for di in (-1, 0, 1) for dj in (-1, 0, 1)) / 9.0
    for k in keys:
        cx, cz = centre(k)
        w = max(_sculpt_weight(math.hypot(cx - x, cz - z), radius), .5 if k == own else 0.0)  # the cell clicked moves too
        old = G.get(k, 0.0)
        if op == "raise":
            new = old + amount * w
        elif op == "lower":
            new = old - amount * w
        elif op == "reset":
            new = old * (1 - w)
        else:
            h = total(k)
            goal = target if op == "flatten" else mean[k] if op == "smooth" else round(h / step) * step
            new = old + (goal - h) * w
        new = min(max(new, SCULPT_RANGE[0]), SCULPT_RANGE[1])
        if abs(new) < 1e-3:
            G.pop(k, None)
        else:
            G[k] = new
        touched.add(k)
    return keys


def ground_field(cells, cell=AUTHORED_CELL):
    """The sculpted ground offsets (1.19) as a function of (x, z): bilinear between cell centres, 0 outside the
    sculpted area. Takes floats or numpy arrays. None when nothing is sculpted."""
    if not cells:
        return None
    ij = np.array([[int(v) for v in k.split(",")] for k in cells], np.int64)
    i0, j0 = ij.min(0) - 1  # a ring of zero cells around, so clamped lookups outside read 0
    n = ij.max(0) - ij.min(0) + 3
    G = np.zeros((int(n[0]), int(n[1])))
    G[ij[:, 0] - i0, ij[:, 1] - j0] = list(cells.values())
    ni, nj = G.shape

    def f(x, z):
        u, v = x / cell - .5 - i0, z / cell - .5 - j0
        if isinstance(u, np.ndarray) or isinstance(v, np.ndarray):
            u, v = np.clip(u, 0, ni - 1), np.clip(v, 0, nj - 1)
            iu, iv = np.minimum(np.floor(u).astype(np.int64), ni - 2), np.minimum(np.floor(v).astype(np.int64), nj - 2)
            tu, tv = u - iu, v - iv
            return ((G[iu, iv] * (1 - tu) + G[iu + 1, iv] * tu) * (1 - tv) + (G[iu, iv + 1] * (1 - tu) + G[iu + 1, iv + 1] * tu) * tv)
        u, v = min(max(u, 0.0), ni - 1.0), min(max(v, 0.0), nj - 1.0)
        iu, iv = min(int(u), ni - 2), min(int(v), nj - 2)
        tu, tv = u - iu, v - iv
        return float((G[iu, iv] * (1 - tu) + G[iu + 1, iv] * tu) * (1 - tv) + (G[iu, iv + 1] * (1 - tu) + G[iu + 1, iv + 1] * tu) * tv)
    return f


def terrain_with(base, cells, cell=AUTHORED_CELL):
    """Ground h(x, z): the generated terrain `base` (or flat) plus the sculpted offsets `cells`. None when both are flat."""
    sf = ground_field(cells, cell)
    if sf is None:
        return base
    return (lambda x, z: base(x, z) + sf(x, z)) if base else sf


DRESS_LAYERS = ("lights", "furniture", "trees", "vehicles", "people", "promenade")  # 1.23 11 Dress: the paintable layers
NOT_ASSETS = ("sidewalks", "cables", "paint")  # 1.36: street layers made of lines or paint: not one asset each
REMOVE_TOL = .3  # m: a removed asset is the item of its layer standing this close to the recorded point
ASSET_REACH = {"lights": (3.0, 1.2), "trees": (3.0, 2.2), "vehicles": (.8, 2.2), "people": (.9, .7), "furniture": (.5, 1.0)}  # (height of the pick point, pick radius)


def authored_remove_assets(a, items, on=True):
    """1.36 Demolish: take street assets out of the city one by one, or (on False) bring them back. `items`: [(layer, x, z)]
    of the street dressing item (a light, a tree, a car, a person, furniture, a prop) at that point; it is the item of the
    layer standing there, so the record survives a changed street cache. Returns a."""
    rm = a.setdefault("removed", {})
    for layer, x, z in items:
        if not isinstance(layer, str) or not layer or layer in NOT_ASSETS:
            raise ValueError("Cannot demolish a %r: use a street dressing layer (lights, trees, furniture, vehicles, people, props ...)" % (layer,))
        pts = [p for p in rm.get(layer, ()) if abs(p[0] - float(x)) >= REMOVE_TOL or abs(p[1] - float(z)) >= REMOVE_TOL]
        if on:
            pts.append([round(float(x), 2), round(float(z), 2)])
        if pts:
            rm[layer] = sorted([list(p) for p in pts])
        else:
            rm.pop(layer, None)
    return a


def authored_planting(a, ids, name=None):
    """1.37 Vegetation: give the green areas `ids` (Blueprint park ids, park lot ids, park parcel ids) the Planting `name`, or (name
    None or '') take their own Planting off (they get Default Planting again). Returns a."""
    pl = a.setdefault("plantings", {})
    if name is not None and not isinstance(name, str):
        raise ValueError("A Planting is named by a string")
    for i in ids:
        if not isinstance(i, str) or not i:
            raise ValueError("A green area id is a string, not %r" % (i,))
        if name:
            pl[i] = name.strip()
        else:
            pl.pop(i, None)
    return a


def plantings_of(node):
    """1.37: the Plantings of a city node's Vegetation tab: [{"name", "layers": [veg_layer dicts]}] (layers off included)."""
    out = []
    for i in range(1, node.evalParm("plantings") + 1):
        layers = []
        for j in range(1, node.evalParm("vl_count%d" % i) + 1):
            g = lambda k: node.parm("vl_%s%d_%d" % (k, i, j))
            layers.append(veg_layer(**{k: (g(k).evalAsString() if k in ("name", "type") else g(k).eval()) for k in VEG_KEYS if g(k)}))
        pid = node.parm("pl_id%d" % i)  # 1.38: a stable id, so renaming a group keeps its areas (older groups: the name)
        name = node.evalParm("pl_name%d" % i).strip()
        out.append(dict(id=(pid.eval() if pid is not None else "") or name, name=name, layers=layers))
    return out


def _planting_write(node, base, layers):
    """1.38: append a Planting of `layers` (veg_layer dicts) to a city node under the name `base` (numbered when taken); its name."""
    have = {p["name"] for p in plantings_of(node)}
    name, k = base, 2
    while name in have:
        name, k = "%s %d" % (base, k), k + 1
    i = node.evalParm("plantings") + 1
    node.parm("plantings").set(i)
    node.parm("pl_name%d" % i).set(name)
    if node.parm("pl_id%d" % i) is not None:
        node.parm("pl_id%d" % i).set("g" + hashlib.md5(("%s:%s:%s" % (name, i, time.time())).encode()).hexdigest()[:7])
    node.parm("vl_count%d" % i).set(len(layers))
    for j, L in enumerate(layers, 1):
        for k_, v in L.items():
            p = node.parm("vl_%s%d_%d" % (k_, i, j))
            if p is not None:
                p.set(v)
    return name


def planting_id(node, name):
    """1.38: the id of the group named `name` of a city node (the name when it has none yet), or None."""
    return next((p["id"] for p in plantings_of(node) if p["name"] == name), None)


def planting_copy(node, src, base):
    """1.38: a new Planting that starts as a copy of the Planting `src` of a city node, named `base` (numbered when taken); its name.
    ValueError when there is no Planting `src`."""
    for p in plantings_of(node):
        if p["name"] == src:
            return _planting_write(node, base, p["layers"])
    raise ValueError("There is no Planting named %r" % (src,))


def authored_swap_assets(a, items, file=None):
    """1.37 Deploy anything: swap street assets or plants one by one for the Library asset `file` (a USD file path), or (file None)
    give them back what the city chose. `items`: [(layer, x, z)], the item of that layer standing at the point (by position, as
    Demolish records it, so the record survives a changed street cache). The swapped item keeps its place and turn and takes the
    asset at its real size. Returns a."""
    sw = a.setdefault("swapped", {})
    for layer, x, z in items:
        if not isinstance(layer, str) or not layer or layer in NOT_ASSETS:
            raise ValueError("Cannot swap a %r: use a street dressing or vegetation layer (lights, trees, furniture, vehicles, people ...)" % (layer,))
        if file is not None and not (isinstance(file, str) and file.strip()):
            raise ValueError("Swap needs an asset file")
        pts = [p for p in sw.get(layer, ()) if abs(p[0] - float(x)) >= REMOVE_TOL or abs(p[1] - float(z)) >= REMOVE_TOL]
        if file is not None:
            pts.append([round(float(x), 2), round(float(z), 2), str(file).replace("\\", "/")])
        if pts:
            sw[layer] = sorted([list(p) for p in pts])
        else:
            sw.pop(layer, None)
    return a


def swap_model(file):
    """1.37: the model entry (as deploy_models makes) of a swapped asset file: name sw_<digest>, its real size. ValueError when the
    file does not open (asset_size)."""
    w, h, d = asset_size(file)
    return dict(name="sw_" + hashlib.sha1(file.encode("utf-8")).hexdigest()[:10], file=file, w=w, h=h, d=d, tris=0, lods=())


def _apply_swaps(street, SW, specs):
    """1.37: the street layers with the swapped items on their Library asset (specs gains its model); a file that does not open is
    skipped (the item keeps its model)."""
    out = dict(street)
    for layer, recs in SW.items():
        if layer not in out or layer in NOT_ASSETS:
            continue
        items = []
        for it in out[layer]:
            s = next((r for r in recs if abs(it[2][0] - r[0]) < REMOVE_TOL and abs(it[2][2] - r[1]) < REMOVE_TOL), None)
            if s is not None:
                try:
                    m_ = swap_model(s[2])
                except ValueError:
                    s = None
            if s is None:
                items.append(it)
                continue
            specs[m_["name"]] = m_
            lib = isinstance(specs.get(it[1]), dict)  # a Library model already faces +Z; a built-in one points along +X
            items.append((it[0], m_["name"], it[2], it[3] + (0.0 if lib else LIB_YAW), (1, 1, 1)) + tuple(it[5:]))
        out[layer] = items
    return out


VEG_PROXY = {"tree": "tree", "shrub": "shrub", "flower": "flower", "grass": "grasstuft", "rock": "rock", "hedge": "hedge"}


def veg_areas(P, A, osite, park_lots, zone_of=None, flots=None):
    """1.37 Vegetation: the green areas a Planting can dress: [(id, ring [(x, z)])]: the Blueprint parks (pk_###), the park lots
    (lot id) and, on a parcel plan, the park parcels (parcel id; a park lot on its parcel is that parcel)."""
    out = [(r["id"], [tuple(q) for q in r["pts"]]) for r in osite.get("parks", ())]
    parcels = zone_of is not None and P["infill"] and P["lot_method"] == "parcels" and flots is None
    if parcels:
        for pid, pr in _LOT_CACHE.get("parcels", ()):
            mid = (sum(q[0] for q in pr) / len(pr), sum(q[1] for q in pr) / len(pr))
            if zone_of(mid) == "park":
                out.append((pid, [tuple(q) for q in pr]))
    for l in park_lots:
        if not (parcels and l.get("parcel")):
            out.append((l["id"], [tuple(q) for q in l["parcel"]] if l.get("parcel") else _corners(l["c"], l["t"], l["w"], l["d"])))
    return out


def green_area_at(x, z):
    """1.37 Vegetation tool: the id of the green area of the last build holding the point (x, z), or None."""
    for aid, ring in _LOT_CACHE.get("green_areas") or ():
        if _in_poly((x, z), ring):
            return aid
    return None


def veg_menu(node, none=True):
    """1.37: the Planting menu (Default Planting, the tool's Planting): None, then the Vegetation tab's Plantings, as token, label.
    1.38: none=False leaves out None (the Park Areas menu)."""
    out = ["", "None"] if none else []
    for p in plantings_of(node):
        if p["name"]:
            out += [p["id"], p["name"]]
    return out


def veg_area_rows(node):
    """1.38 Park Areas: the green areas of the last build as [(id, m2, group name or '')] in id order. Empty before the first cook."""
    A = authored_load(node.evalParm("authored"))
    P = dict(plantings=plantings_of(node) + [g for g in (master_group(node),) if g])
    names = {p["id"]: p["name"] for p in P["plantings"]}
    return sorted((aid, abs(_area(ring)), names.get(planting_of(P, A, aid), "")) for aid, ring in _LOT_CACHE.get("green_areas") or ())


def veg_area_menu(node):
    """1.38: the Park Areas menu: token = area id, label = id, size and Planting."""
    out = []
    for aid, m2, name in veg_area_rows(node):
        out += [aid, "%s  %s  %s" % (aid, "%.2f ha" % (m2 / 1e4) if m2 >= 1e4 else "%d m2" % round(m2), name or "(not scattered)")]
    return out or ["", "(cook the city first)"]


def veg_area_button(node, what):
    """1.38 Park Areas buttons, one undo step each. `what`: 'all' / 'none' select; 'scatter' makes a new park group (Park Group N, one
    tree layer, renamed in its own box under Park Groups) of the selected areas, moving them out of any group they were in;
    'reset' takes the selected areas out of their group (they scatter nothing). Returns a message."""
    import hou
    ids = node.evalParm("veg_sel").split()
    with hou.undos.group("Metropolaris Park Areas: %s" % what):
        if what in ("all", "none"):
            node.parm("veg_sel").set(" ".join(r[0] for r in veg_area_rows(node)) if what == "all" else "")
            return "%s areas selected" % len(node.evalParm("veg_sel").split())
        if not ids:
            return "Select one or more green areas first"
        a = authored_load(node.evalParm("authored"))
        if what == "reset":
            authored_planting(a, ids, None)
            msg = "%d areas out of their group" % len(ids)
        else:
            name = _planting_write(node, "Park Group", [veg_layer(name="trees")])
            authored_planting(a, ids, planting_id(node, name))
            msg = "%d areas scattered as %s: rename it and set its layers under Park Groups" % (len(ids), name)
        text = authored_dump(a)
        if text != node.evalParm("authored"):
            node.parm("authored").set(text)
    return msg


def veg_group_remove(node, parm):
    """1.38 Park Groups, Remove Group (the button of group number N): delete that group with its layers and take its areas out of it
    (they scatter nothing). One undo step. Returns a message."""
    import hou
    i = int(re.search(r"(\d+)$", parm.name()).group(1))
    grp = plantings_of(node)[i - 1]
    with hou.undos.group("Metropolaris Remove Group"):
        a = authored_load(node.evalParm("authored"))
        mine = [k for k, v in a.get("plantings", {}).items() if v in (grp["id"], grp["name"])]
        if mine:
            authored_planting(a, mine, None)
            text = authored_dump(a)
            if text != node.evalParm("authored"):
                node.parm("authored").set(text)
        node.parm("plantings").removeMultiParmInstance(i - 1)
    return "%s removed (%d areas no longer scattered)" % (grp["name"], len(mine))


def veg_say(msg):
    """1.38: show a Park Areas button's message in Houdini's status bar (nothing without the interface). Returns msg."""
    try:
        import hou
        if hou.isUIAvailable():
            hou.ui.setStatusMessage(str(msg))
    except Exception:
        pass
    return msg


# ----- 1.38 Master / area values: creative values over the Planting, resolved from the most specific authored one
VEG_AREA = {"density": (1.0, 0.0, 5.0), "scale": (1.0, .1, 5.0), "seed": (0, 0, 9999)}  # key: (master default, lowest, highest)
VEG_STATES = ("Inherited", "Local", "Locked")


def _veg_area_value(key, v):
    lo, hi = VEG_AREA[key][1:]
    try:
        v = int(v) if key == "seed" and float(v) == int(float(v)) else float(v)
    except (TypeError, ValueError):
        raise ValueError("Area %s is a number, not %r" % (key, v))
    if key == "seed" and not isinstance(v, int):
        raise ValueError("Area seed is a whole number, not %r" % (v,))
    if not lo <= v <= hi:
        raise ValueError("Area %s runs from %s to %s, not %s" % (key, lo, hi, v))
    return v


def authored_veg_area(a, ids, op, values=None):
    """1.38 Master / area values: per green area `ids`, creative values (VEG_AREA: density, scale, seed multipliers / offset) over the
    master defaults (veg_m_*). op 'set' writes `values` {key: number} as Local values (a Locked key keeps its value); 'lock' makes the
    keys of `values` Locked at those numbers (batch edits leave them); 'unlock' keeps the number but allows batch edits again;
    'reset' takes the unlocked Local values of the keys in `values` (all keys when None) off, so the area inherits the master.
    ValueError for a bad id, key or number. Returns a."""
    if op not in ("set", "lock", "unlock", "reset"):
        raise ValueError("Area values: op is set, lock, unlock or reset, not %r" % (op,))
    keys = list(VEG_AREA if values is None else values)
    bad = [k for k in keys if k not in VEG_AREA]
    if bad:
        raise ValueError("Area values: unknown %s (use %s)" % (", ".join(map(str, bad)), ", ".join(VEG_AREA)))
    values_op(a.setdefault("veg_area", {}), ids, op, keys, values, _veg_area_value, "A green area id")
    return a


def values_op(table, ids, op, keys, values, check, what):
    """1.38 / 1.39, shared by the green areas and the Key Zones: write the creative values of `keys` of every id into `table`
    ({id: {"v": {key: number}, "lock": [key]}}); op as authored_veg_area says. `check(key, value)` returns the number or raises."""
    for i in ids:
        if not isinstance(i, str) or not i:
            raise ValueError("%s is a string, not %r" % (what, i))
        rec = table.setdefault(i, {"v": {}, "lock": []})
        for k in keys:
            if op == "set" and k not in rec["lock"]:
                rec["v"][k] = check(k, values[k])
            elif op == "lock":
                rec["v"][k] = check(k, values[k])
                if k not in rec["lock"]:
                    rec["lock"].append(k)
            elif op == "unlock" and k in rec["lock"]:
                rec["lock"].remove(k)
            elif op == "reset" and k not in rec["lock"]:
                rec["v"].pop(k, None)
        rec["lock"] = [k for k in VEG_AREA if k in rec["lock"] and k in rec["v"]]
        if not rec["v"]:
            table.pop(i)
    return table


def inherit(master, rec, keys):
    """1.38 / 1.39, shared: {key: (value, state)} of a record {"v", "lock"}: its own value (Local, or Locked) else the master's (Inherited)."""
    rec = rec or {}
    return {k: ((rec["v"][k], "Locked" if k in rec.get("lock", ()) else "Local") if k in rec.get("v", {}) else (master[k], "Inherited"))
            for k in keys}


def veg_master(P):
    """1.38: the master defaults {key: value} of the Vegetation & Parks > Park Areas > Master Defaults group."""
    return {k: P.get("veg_m_" + k, VEG_AREA[k][0]) for k in VEG_AREA}


def veg_area_values(master, A, aid):
    """1.38: {key: (value, state)} of green area `aid`: its own authored value (Local, or Locked) or the master's (Inherited)."""
    return inherit(master, (A.get("veg_area") or {}).get(aid), VEG_AREA)


def veg_area_layers(layers, vals):
    """1.38: the Planting `layers` with an area's values: density multiplied, scale ranges multiplied, seed offset added.
    vals = (density, scale, seed). The ids of the plants do not change with them (density only adds)."""
    d, s, sd = vals
    return [dict(L, density=L["density"] * d, smin=L["smin"] * s, smax=L["smax"] * s, seed=int(L["seed"]) + int(sd)) for L in layers]



# ----- 1.39 Key Zones: persistent high-detail dressing zones. The settings (name, type, overlap, layers) are HDA parameters (P["kzones"]);
# the geometry and hand edits live in authored["keyzones"] = {"bounds": {zone: {incl, excl, source, ref}}, "masks": {zone: {layer: {cell: w}}},
# "edits": {zone: {layer: {stamp, erase, xf, replace, pin}}}}.
KZ_TARGETS = ("sidewalk", "road", "curb", "facade", "rooftop", "entrance", "terrain", "intersection", "railway")
KZ_MODES = ("procedural", "surface", "brush", "mask", "line")
KZ_KINDS = ("asset", "decal")
KZ_OVERLAP = ("add", "replace", "exclude")
KZ_DETAIL = {"city": dict(budget=.25, res="1k", full=False), "mid": dict(budget=.6, res="2k", full=True),
             "hero": dict(budget=1.0, res="4k", full=True)}  # budget x the layer's budget; res: decal maps; full: Library Detail as set, else bounding boxes
KZ_FLAT = ("sidewalk", "road", "curb", "rooftop", "terrain", "intersection", "railway")  # what a decal lies on (not a wall or a door)
KZ_MAX = 20000  # instances per layer
KZ_ID = re.compile(r"^KZ_\d{3,}$")
KZ_LAYER = dict(name="layer", on=True, kind="asset", target="sidewalk", mode="procedural", assets="", density=1.0, count=0, spacing=2.0,
                clump=0.0, clump_size=10.0, jitter=.3, smin=.9, smax=1.1, yaw=360.0, tilt=0.0, offset=0.0, align=True, slope=90.0,
                hmin=-1000.0, hmax=1000.0, noise=0.0, noise_size=20.0, footprint=.5, priority=0, seed=0, budget=750,
                decal="", decal_size=1.0, solo=False, lock=False)
KZ_LAYER_KEYS = tuple(KZ_LAYER)
KZ_RANGE = dict(density=(0, 20), count=(0, KZ_MAX), spacing=(0, 500), clump=(0, 1), clump_size=(.5, 500), jitter=(0, 1), smin=(.01, 50),
                smax=(.01, 50), yaw=(0, 360), tilt=(0, 90), offset=(-50, 50), slope=(0, 90), hmin=(-1e4, 1e4), hmax=(-1e4, 1e4),
                noise=(0, 1), noise_size=(.5, 1000), footprint=(0, 50), priority=(-100, 100), seed=(0, 999999), budget=(1, KZ_MAX),
                decal_size=(.05, 100))
KZ_ZONE = dict(name="", type="custom", on=True, detail="hero", overlap="add", priority=0, falloff=1.0, saved=False, lock=False)
KZ_TYPES = {  # starter layer stacks (a zone keeps no link to its preset)
    "hero_street": [dict(name="furniture", target="sidewalk", assets="type:sidewalk", spacing=6.0),
                    dict(name="signals", target="intersection", assets="type:intersection", spacing=12.0),
                    dict(name="microdetails", target="sidewalk", assets="type:sidewalk", spacing=1.2, smin=.5, smax=.9),
                    dict(name="decals", kind="decal", target="road", mode="mask", noise=.6)],
    "back_alley": [dict(name="pipes", target="facade", mode="line", assets="type:facade", spacing=3.0),
                   dict(name="dumpsters", target="road", assets="type:road", spacing=14.0),
                   dict(name="vents", target="facade", assets="type:facade", spacing=5.0),
                   dict(name="puddles", kind="decal", target="road", mode="mask", noise=.7)],
    "commercial": [dict(name="storefronts", target="entrance", assets="type:entrance", spacing=4.0),
                   dict(name="signs", target="facade", assets="type:facade", spacing=7.0),
                   dict(name="seating", target="sidewalk", assets="type:sidewalk", spacing=5.0)],
    "rooftop": [dict(name="hvac", target="rooftop", assets="type:rooftop", spacing=6.0),
                dict(name="antennas", target="rooftop", assets="type:rooftop", spacing=9.0)],
    "industrial": [dict(name="machinery", target="terrain", assets="type:terrain", spacing=10.0),
                   dict(name="containers", target="terrain", assets="type:terrain", spacing=14.0),
                   dict(name="stains", kind="decal", target="terrain", mode="mask", noise=.5)],
    "public_space": [dict(name="furniture", target="sidewalk", assets="type:sidewalk", spacing=7.0),
                     dict(name="plants", target="terrain", assets="type:terrain", spacing=4.0)],
    "construction": [dict(name="fences", target="curb", mode="line", assets="type:curb", spacing=2.5),
                     dict(name="materials", target="terrain", assets="type:terrain", spacing=8.0)],
    "custom": []}


def _kz_num(key, v):
    lo, hi = KZ_RANGE[key]
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError("Key Zone layer %s is a number, not %r" % (key, v))
    if key in ("seed", "budget", "count"):
        if x != int(x):
            raise ValueError("Key Zone layer %s is a whole number, not %r" % (key, v))
        x = int(x)
    if not (lo <= x <= hi):  # also False for NaN
        raise ValueError("Key Zone layer %s runs from %s to %s, not %s" % (key, lo, hi, v))
    return x


def kz_layer(**kw):
    """1.39 Key Zones: a layer's settings (KZ_LAYER keys) with defaults filled in. ValueError for an unknown key, a kind / target / mode
    outside KZ_KINDS / KZ_TARGETS / KZ_MODES, a number outside KZ_RANGE, a name that is empty or has ':' (ids use it), smin above smax."""
    bad = sorted(set(kw) - set(KZ_LAYER))
    if bad:
        raise ValueError("Key Zone layer: unknown %s (use %s)" % (", ".join(bad), ", ".join(KZ_LAYER_KEYS)))
    out = dict(KZ_LAYER, **kw)
    for key, allowed in (("kind", KZ_KINDS), ("target", KZ_TARGETS), ("mode", KZ_MODES)):
        if out[key] not in allowed:
            raise ValueError("Key Zone layer %s is one of %s, not %r" % (key, ", ".join(allowed), out[key]))
    for key in KZ_RANGE:
        out[key] = _kz_num(key, out[key])
    for key in ("name", "assets", "decal"):
        out[key] = str(out[key]).strip()
    if not out["name"] or ":" in out["name"] or "/" in out["name"] or "\\" in out["name"]:
        raise ValueError("A Key Zone layer name is not empty and has no ':', '/' or backslash, not %r" % out["name"])
    if out["smin"] > out["smax"]:
        raise ValueError("Key Zone layer scale: smin %s is above smax %s" % (out["smin"], out["smax"]))
    if out["kind"] == "decal" and out["target"] not in KZ_FLAT:
        raise ValueError("A Key Zone decal lies on a flat surface (%s), not on %r" % (", ".join(KZ_FLAT), out["target"]))
    for key in ("on", "align", "solo", "lock"):
        out[key] = bool(out[key])
    return out


def kz_zone(**kw):
    """1.39: a zone's settings (KZ_ZONE keys) with defaults filled in; ValueError for an unknown key, type, detail or overlap."""
    bad = sorted(set(kw) - set(KZ_ZONE))
    if bad:
        raise ValueError("Key Zone: unknown %s (use %s)" % (", ".join(bad), ", ".join(KZ_ZONE)))
    out = dict(KZ_ZONE, **kw)
    for key, allowed in (("type", tuple(KZ_TYPES)), ("detail", tuple(KZ_DETAIL)), ("overlap", KZ_OVERLAP)):
        if out[key] not in allowed:
            raise ValueError("Key Zone %s is one of %s, not %r" % (key, ", ".join(allowed), out[key]))
    for key, lo, hi in (("priority", -100, 100), ("falloff", 0, 100)):
        try:
            ok = lo <= float(out[key]) <= hi
        except (TypeError, ValueError):
            ok = False
        if not ok:
            raise ValueError("Key Zone %s runs from %s to %s, not %r" % (key, lo, hi, out[key]))
    out["name"], out["on"], out["saved"], out["lock"] = str(out["name"]).strip(), bool(out["on"]), bool(out["saved"]), bool(out["lock"])
    return out


def _kz_id(zone):
    if not isinstance(zone, str) or not KZ_ID.match(zone):
        raise ValueError("A Key Zone id is KZ_001, KZ_002 ..., not %r" % (zone,))
    return zone


def _kz_name(layer):
    if not isinstance(layer, str) or not layer.strip() or ":" in layer:
        raise ValueError("A Key Zone layer name is not empty and has no ':', not %r" % (layer,))
    return layer


def _kz_ring(ring, what):
    out = []
    for p in ring or ():
        try:
            x, z = float(p[0]), float(p[1])
        except (TypeError, ValueError, IndexError):
            raise ValueError("%s: a point is [x, z], not %r" % (what, p))
        if not (math.isfinite(x) and math.isfinite(z)):
            raise ValueError("%s: a point is finite, not %r" % (what, p))
        out.append([round(x, 2), round(z, 2)])
    if len(out) < 3:
        raise ValueError("%s: a ring needs three points, got %d" % (what, len(out)))
    return out


def _kz_prune(a):
    k = a.get("keyzones")
    if k is not None:
        for sub in ("bounds", "masks", "edits", "values"):
            k[sub] = {z: v for z, v in k.get(sub, {}).items() if v}
        for z, layers in list(k["edits"].items()):
            k["edits"][z] = {l: r for l, r in layers.items() if r}
        k["edits"] = {z: v for z, v in k["edits"].items() if v}
        if not any(k.values()):
            a.pop("keyzones")
    return a


def _kz(a):
    k = a.setdefault("keyzones", {"bounds": {}, "masks": {}, "edits": {}})
    k.setdefault("values", {})
    return k


def authored_kz_bounds(a, zone, incl=None, excl=None, source="draw", ref=None):
    """1.39 Key Zones: the boundary of `zone`: inclusion rings `incl` (a ring or a list of rings, [x, z] points) and exclusion rings `excl`.
    source: draw, freehand, brush, parcel, street, building or camera; ref: what it came from (parcel ids, a camera path). Writes only the
    rings given. ValueError for a bad id, a ring of fewer than three finite points, or an unknown source. Returns a."""
    _kz_id(zone)
    if source not in ("draw", "freehand", "brush", "parcel", "street", "building", "camera"):
        raise ValueError("A Key Zone boundary comes from draw, freehand, brush, parcel, street, building or camera, not %r" % (source,))
    rec = dict(_kz(a)["bounds"].get(zone) or {"incl": [], "excl": []})
    for key, rings in (("incl", incl), ("excl", excl)):
        if rings is not None:
            rings = [rings] if rings and not isinstance(rings[0][0], (list, tuple)) else rings
            rec[key] = [_kz_ring(r, "Key Zone %s %s" % (zone, key)) for r in rings]
    rec["source"], rec["ref"] = source, ref
    if not rec["incl"] and not rec["excl"]:
        _kz(a)["bounds"].pop(zone, None)
    else:
        a["keyzones"]["bounds"][zone] = rec
    return _kz_prune(a)


def authored_kz_mask(a, zone, layer, cells):
    """1.39: the painted weights {cell "i,j": 0..1} of `layer` in `zone` on 1 m cells. A weight of 0 removes the cell (nothing painted);
    the layer's mask / brush mode reads them. ValueError for a bad id, name, cell key or weight. Returns a."""
    _kz_id(zone), _kz_name(layer)
    if not isinstance(cells, dict):
        raise ValueError("Key Zone mask cells are {cell: weight}")
    cur = dict((_kz(a)["masks"].get(zone) or {}).get(layer, {}))
    for k, v in cells.items():
        try:
            ok = 0.0 <= float(v) <= 1.0
        except (TypeError, ValueError):
            ok = False
        if not re.match(r"^-?\d+,-?\d+$", str(k)) or not ok:
            raise ValueError("A Key Zone mask cell is 'i,j' with a weight from 0 to 1, not %r: %r" % (k, v))
        if float(v) <= 0.0:
            cur.pop(str(k), None)
        else:
            cur[str(k)] = round(float(v), 3)
    zl = a["keyzones"]["masks"].setdefault(zone, {})
    if cur:
        zl[layer] = cur
    else:
        zl.pop(layer, None)
    return _kz_prune(a)


KZ_EDIT_OPS = ("stamp", "erase", "unerase", "xf", "xf_reset", "replace", "pin", "unpin")


def authored_kz_edit(a, zone, layer, op, **kw):
    """1.39 Key Zones hand edits of `layer` in `zone`, kept by instance id (they survive a seed or neighbour change):
    stamp (x, z, yaw=0, s=1, model='') adds an instance, id kz:<zone>:<layer>:s<n>; erase (ids=[...]) / unerase; xf (id, any of x, z, yaw, s)
    moves, turns or scales one; xf_reset (id); replace (id, model; '' puts the generated model back); pin (id, x, z, yaw, s, model) keeps one
    instance at that placement whatever the scatter does; unpin (id). ValueError for a bad op, id or number. Returns a."""
    _kz_id(zone), _kz_name(layer)
    if op not in KZ_EDIT_OPS:
        raise ValueError("Key Zone edit op is one of %s, not %r" % (", ".join(KZ_EDIT_OPS), op))
    rec = _kz(a)["edits"].setdefault(zone, {}).setdefault(layer, {})
    prefix = "kz:%s:%s:" % (zone, layer)

    def num(k, default=None):
        v = kw.get(k, default)
        try:
            v = float(v)
        except (TypeError, ValueError):
            raise ValueError("Key Zone edit %s: %s is a number, not %r" % (op, k, v))
        if not math.isfinite(v):
            raise ValueError("Key Zone edit %s: %s is finite" % (op, k))
        return round(v, 3)

    def iid():
        i = kw.get("id")
        if not isinstance(i, str) or not i.startswith(prefix):
            raise ValueError("Key Zone edit %s: id is an instance id of %s, not %r" % (op, prefix, i))
        return i
    if op == "stamp":
        n = 1 + max([int(s["id"].rsplit(":s", 1)[1]) for s in rec.get("stamp", ())] or [0])
        rec.setdefault("stamp", []).append(dict(id="%ss%d" % (prefix, n), x=num("x"), z=num("z"), yaw=num("yaw", 0), s=num("s", 1),
                                                  model=str(kw.get("model") or "")))
    elif op in ("erase", "unerase"):
        ids = kw.get("ids") or ()
        if not ids or not all(isinstance(i, str) and i.startswith(prefix) for i in ids):
            raise ValueError("Key Zone edit %s: ids are instance ids of %s" % (op, prefix))
        cur = set(rec.get("erase", ()))
        stamps = {i for i in ids if re.match(r"^s\d+$", i.rsplit(":", 1)[1])}  # a stamp that is erased is gone (its id is free again), not listed
        rec["erase"] = sorted(cur | (set(ids) - stamps) if op == "erase" else cur - set(ids))
        if op == "erase" and stamps:
            rec["stamp"] = [s for s in rec.get("stamp", ()) if s["id"] not in stamps]
    elif op == "xf":
        i = iid()
        vals = {k: num(k) for k in ("x", "z", "yaw", "s") if k in kw}
        if not vals:
            raise ValueError("Key Zone edit xf: give x, z, yaw or s")
        rec.setdefault("xf", {}).setdefault(i, {}).update(vals)
    elif op == "xf_reset":
        rec.setdefault("xf", {}).pop(iid(), None)
    elif op == "replace":
        i = iid()
        if kw.get("model"):
            rec.setdefault("replace", {})[i] = str(kw["model"])
        else:
            rec.setdefault("replace", {}).pop(i, None)
    elif op == "pin":
        rec.setdefault("pin", {})[iid()] = dict(x=num("x"), z=num("z"), yaw=num("yaw", 0), s=num("s", 1), model=str(kw.get("model") or ""))
    elif op == "unpin":
        rec.setdefault("pin", {}).pop(iid(), None)
    for k in [k for k, v in rec.items() if not v]:
        rec.pop(k)
    return _kz_prune(a)


def _kz_value(key, v):
    return _veg_area_value(key, v)


def authored_kz_values(a, zones, op, values=None):
    """1.39 Key Zones: per zone, the creative values of the Master (density, scale, seed: VEG_AREA) it keeps its own number for, as
    authored_veg_area does for a green area (same ops: set, lock, unlock, reset; Local, Locked or Inherited). ValueError for a bad
    zone id, key or number. Returns a."""
    if op not in ("set", "lock", "unlock", "reset"):
        raise ValueError("Key Zone values: op is set, lock, unlock or reset, not %r" % (op,))
    keys = list(VEG_AREA if values is None else values)
    bad = [k for k in keys if k not in VEG_AREA]
    if bad:
        raise ValueError("Key Zone values: unknown %s (use %s)" % (", ".join(map(str, bad)), ", ".join(VEG_AREA)))
    for z in zones:
        _kz_id(z)
    values_op(_kz(a)["values"], zones, op, keys, values, _kz_value, "A Key Zone id")
    return _kz_prune(a)


def authored_kz_remove(a, zone, layer=None):
    """1.39: take a Key Zone (or one of its layers) out of the authored data: its boundary, masks and hand edits. Returns a."""
    _kz_id(zone)
    k = a.get("keyzones")
    if not k:
        return a
    if layer is None:
        for sub in ("bounds", "masks", "edits", "values"):
            k[sub].pop(zone, None)
    else:
        _kz_name(layer)
        for sub in ("masks", "edits"):
            k[sub].get(zone, {}).pop(layer, None)
    return _kz_prune(a)


def kz_next_id(a, used=()):
    """1.39: the next free zone id (KZ_001 ...) beside the zones of the authored data and the ids in `used` (the HDA's zones)."""
    k = a.get("keyzones") or {}
    have = set(used) | set(k.get("bounds", {})) | set(k.get("masks", {})) | set(k.get("edits", {})) | set(k.get("values", {}))
    n = 1 + max([int(z[3:]) for z in have if KZ_ID.match(z)] or [0])
    return "KZ_%03d" % n


def _kz_load(raw):
    """authored_load for the Key Zones record: every part goes through its validator; ValueError names what is wrong."""
    out = {}
    if not isinstance(raw, dict) or set(raw) - {"bounds", "masks", "edits", "values"}:
        raise ValueError("Authored City Data: keyzones has bounds, masks, edits and values")
    for z, rec in dict(raw.get("values", {})).items():
        free = {k: v for k, v in dict(rec.get("v", {})).items() if k not in rec.get("lock", ())}
        authored_kz_values(out, [z], "set", free) if free else None
        held = {k: v for k, v in dict(rec.get("v", {})).items() if k in rec.get("lock", ())}
        authored_kz_values(out, [z], "lock", held) if held else None
    for z, b in dict(raw.get("bounds", {})).items():
        authored_kz_bounds(out, z, incl=b.get("incl", []), excl=b.get("excl", []), source=b.get("source", "draw"), ref=b.get("ref"))
    for z, layers in dict(raw.get("masks", {})).items():
        for l, cells in layers.items():
            authored_kz_mask(out, z, l, cells)
    for z, layers in dict(raw.get("edits", {})).items():
        for l, rec in layers.items():
            if set(rec) - {"stamp", "erase", "xf", "replace", "pin"}:
                raise ValueError("Authored City Data: the edits of %s %s are stamp, erase, xf, replace and pin" % (z, l))
            for s in rec.get("stamp", ()):
                authored_kz_edit(out, z, l, "stamp", **{k: s[k] for k in ("x", "z", "yaw", "s", "model") if k in s})
                out["keyzones"]["edits"][z][l]["stamp"][-1]["id"] = s["id"]  # keep the recorded id (n may have gaps)
            if rec.get("erase"):
                authored_kz_edit(out, z, l, "erase", ids=list(rec["erase"]))
            for i, v in dict(rec.get("xf", {})).items():
                authored_kz_edit(out, z, l, "xf", id=i, **v)
            for i, m_ in dict(rec.get("replace", {})).items():
                authored_kz_edit(out, z, l, "replace", id=i, model=m_)
            for i, v in dict(rec.get("pin", {})).items():
                authored_kz_edit(out, z, l, "pin", id=i, **v)
    return out.get("keyzones")


# ----- 1.38 Templates: a dressed area (its Planting and values) saved as a JSON file and applied to other areas
def _tpl_dir(node):
    return node.evalParm("veg_tpl_dir").replace("\\", "/").rstrip("/")


def _tpl_file(node, name):
    return "%s/%s.json" % (_tpl_dir(node), re.sub(r"[^\w .-]", "_", name).strip() or "template")


def veg_template_menu(node):
    """1.38: the template files of the Templates folder: token = file name, label = its name."""
    d = _tpl_dir(node)
    out = []
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else ():
        if f.lower().endswith(".json"):
            out += [f, f[:-5]]
    return out or ["", "(no templates yet)"]


def veg_template_promote(node, parm):
    """1.38 Promote To Template (the button of group number N under Park Groups): save that group's layers, and the areas it scatters
    (the source), to the Templates folder as <group name>.json (a file of that name is replaced); the Template menu then lists it.
    Returns a message."""
    i = int(re.search(r"(\d+)$", parm.name()).group(1))
    grp = plantings_of(node)[i - 1]
    A = authored_load(node.evalParm("authored"))
    src = sorted(k for k, v in A.get("plantings", {}).items() if v in (grp["id"], grp["name"]))
    doc = dict(metropolaris_template=1, name=grp["name"], layers=grp["layers"], source_areas=src)
    path = _tpl_file(node, grp["name"])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1, sort_keys=True)
    node.parm("veg_tpl").set(os.path.basename(path))
    return "Saved template %s (%d layers, %d source areas): apply it under Templates" % (grp["name"], len(grp["layers"]), len(src))


def veg_template_apply(node):
    """1.38 Apply Template: scatter the parks with the template of the menu: its layers as a park group named after it (an existing
    group of that name with the same layers is reused). Parks selected in Areas get it; with none selected, every green area gets it
    except the template's source areas, which keep their own group. One undo step. Returns a message."""
    import hou
    fname = node.parm("veg_tpl").evalAsString()
    path = "%s/%s" % (_tpl_dir(node), fname)
    if not fname or not os.path.isfile(path):
        return "Choose a template first (Promote To Template, in a group, makes one)"
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        layers = [veg_layer(**l) for l in doc["layers"]]
        source = [str(x) for x in doc.get("source_areas", ())]
    except (ValueError, KeyError, TypeError) as exc:
        return "%s is not a Metropolaris template (%s)" % (fname, exc)
    ids = node.evalParm("veg_sel").split() or [r[0] for r in veg_area_rows(node) if r[0] not in source]
    if not ids:
        return "No parks to apply it to (cook the city, or select parks)"
    with hou.undos.group("Metropolaris Apply Template"):
        name = str(doc.get("name") or fname[:-5]).strip()
        a = authored_load(node.evalParm("authored"))
        used = {a.get("plantings", {}).get(k) for k in source}  # the source's own group is never shared: a copy is independent
        same = next((p["id"] for p in plantings_of(node) if p["layers"] == layers and p["id"] not in used and p["name"] not in used
                     and p["name"].split(" ")[0] == name.split(" ")[0]), None)
        gid = same or planting_id(node, _planting_write(node, name, layers))
        authored_planting(a, ids, gid)
        text = authored_dump(a)
        if text != node.evalParm("authored"):
            node.parm("authored").set(text)
    return "%d parks scattered with %s" % (len(ids), name)


def master_group(node):
    """1.38 Master Park: the group of the parks that are in no group of their own, {"id": "master", "name", "layers"}; None while
    Scatter All Other Parks is off."""
    if not node.evalParm("veg_master_on"):
        return None
    layers = []
    for j in range(1, node.evalParm("ml_count") + 1):
        g = lambda k: node.parm("ml_%s%d" % (k, j))
        layers.append(veg_layer(**{k: (g(k).evalAsString() if k in ("name", "type") else g(k).eval()) for k in VEG_KEYS if g(k)}))
    return dict(id="master", name="Master Park", layers=layers)


def planting_of(P, A, area_id):
    """1.37: the id of the Planting group an area is scattered with (authored["plantings"]; an older name works too); '' for none."""
    group = A.get("plantings", {}).get(area_id) or ""
    for p in P.get("plantings") or ():
        if group and group in (p.get("id"), p.get("name")) and p.get("id") != "master":
            return p.get("id") or p.get("name") or ""
    return "master" if any(p.get("id") == "master" for p in P.get("plantings") or ()) else ""


def _vegetation(P, A, osite, park_lots, zone_of, flots, polys, lines, choice, gy, hfun, wl, skey):
    """1.37 Vegetation: ({"veg:<layer>": [(id, model, (x, y, z), yaw, scale)]}, planted area ids), cached on its inputs. A plant
    takes a Library Park asset of its layer's type (Deploy; trees also the Street Dressing trees), else the built-in proxy."""
    plant = {p.get("id") or p["name"]: p["layers"] for p in P.get("plantings") or () if p.get("name")}
    areas = veg_areas(P, A, osite, park_lots, zone_of, flots)
    _LOT_CACHE["green_areas"] = areas  # green_area_at (the Vegetation tool)
    mast = veg_master(P)  # 1.38: an area's density, scale and seed: its own value, else the master's
    use = [(aid, ring, planting_of(P, A, aid), tuple(v[0] for v in veg_area_values(mast, A, aid).values())) for aid, ring in areas]
    use = [u for u in use if u[2]]
    planted = {u[0] for u in use}
    vkey = (skey, repr(sorted(plant.items())), repr(use), P["seed_dressing"]) if use else None
    if vkey is not None and _LOT_CACHE.get("vkey") == vkey:
        return _LOT_CACHE["veg_items"], planted
    holes = [f["ring"] for f in polys if f["kind"] == "water"] + [r["pts"] for r in osite.get("lakes", ())]
    out, types = {}, {}
    for aid, ring, name, vals in use:
        if wl is not None and hfun is not None:
            mid = (sum(q[0] for q in ring) / len(ring), sum(q[1] for q in ring) / len(ring))
            if float(hfun(*mid)) < wl + .5:
                continue
        near_ = _open_roads(_ground_roads(lines), ring, 40.0 + P["sidewalk"])
        got = veg_scatter(ring, veg_area_layers(plant[name], vals), P["seed_dressing"], aid, holes,
                          lambda xs, zs: _off_road(near_, xs, zs, P["sidewalk"]))
        for L in plant[name]:
            L = veg_layer(**L)
            lname = str(L["name"]).strip() or L["type"]
            ty = L["type"]
            types[_legal(lname)] = ty
            ms = choice.get("park_" + ty) or ((choice.get("park_tree") or choice.get("tree")) if ty == "tree" else None)
            items = out.setdefault("veg:" + lname, [])
            for iid, x, z, yaw, s in got.get(lname, ()):
                q = (x, gy(x, z) if gy else 0.0, z)
                if ms:
                    items.append((iid, ms[zlib.crc32(iid.encode()) % len(ms)], q, yaw, (s, s, s)))
                elif ty == "tree":
                    h = 7.0 * s
                    items.append((iid, "tree", q, yaw, (h * .7, h, h * .7)))
                else:
                    items.append((iid, VEG_PROXY[ty], q, yaw, (s, s, s)))
    _LOT_CACHE.update(vkey=vkey, veg_items=out, veg_types=types)
    return out, planted


# ----- 1.39 Key Zones: the region of a zone, the target surfaces of the city inside it, and the scatter modes
class KZRegion:
    """A zone's boundary: inclusion rings minus exclusion rings ([(x, z)] each), thinned to nothing across `falloff` metres from any edge.
    A ring of fewer than three points is ignored, so a half drawn zone is an empty region (area 0, contains nothing)."""

    def __init__(self, bounds, falloff=0.0):
        b = bounds or {}
        self.incl = [[(float(p[0]), float(p[1])) for p in r] for r in b.get("incl", ()) if len(r) >= 3]
        self.excl = [[(float(p[0]), float(p[1])) for p in r] for r in b.get("excl", ()) if len(r) >= 3]
        self.falloff = max(0.0, float(falloff))
        pts = [p for r in self.incl for p in r]
        self.bbox = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)) if pts else (0.0, 0.0, 0.0, 0.0)
        self.area = max(0.0, sum(abs(_area(r)) for r in self.incl) - sum(abs(_area(r)) for r in self.excl)) if pts else 0.0

    def contains(self, x, z):
        p = (x, z)
        return any(_in_poly(p, r) for r in self.incl) and not any(_in_poly(p, r) for r in self.excl)

    def weight(self, x, z):
        """1 inside, 0 outside or in a hole, between across the falloff band."""
        if not self.contains(x, z):
            return 0.0
        if self.falloff <= 0.0:
            return 1.0
        d = min(_seg_dist((x, z), r[i - 1], r[i]) for r in self.incl + self.excl for i in range(len(r)))
        return min(1.0, d / self.falloff)


def _kz_overlap(ring, bbox, pad=2.0):
    xs, zs = [p[0] for p in ring], [p[1] for p in ring]
    return min(xs) <= bbox[2] + pad and max(xs) >= bbox[0] - pad and min(zs) <= bbox[3] + pad and max(zs) >= bbox[1] - pad


def _kz_up():
    return (0.0, 1.0, 0.0)


def kz_targets(target, region, ctx):
    """1.39 Key Zones: the surfaces of `target` (KZ_TARGETS) inside the bounding box of `region`, from the data the build already has.
    ctx: lines (street dicts), lots (lot dicts with box / c / n / h), sidewalk (m), spans (optional, _road_spans of lines).
    Returns {"patches": [...], "edges": [...], "points": [...]}: a flat patch {"ring": [(x, z)], "dy", "n"} lies dy above the ground; a wall patch
    {"a": (x, z), "b": (x, z), "h", "n": (nx, 0, nz), "front"} stands on the ground; an edge {"pts": [(x, z)], "ns": [(nx, nz)], "dy"} is a line with a
    normal per point (pointing away from the street or the wall); a point {"p": (x, z), "dy", "n"}."""
    if target not in KZ_TARGETS:
        raise ValueError("A Key Zone target is one of %s, not %r" % (", ".join(KZ_TARGETS), target))
    out = dict(patches=[], edges=[], points=[])
    if not region.incl:
        return out
    bb, sw = region.bbox, float(ctx.get("sidewalk", 3.0))
    lines = [g for g in ctx.get("lines", ()) if g["kind"] in ("road", "rail") and not g.get("elevated")]
    if target in ("sidewalk", "road", "curb"):
        spans = ctx.get("spans")
        if spans is None:
            spans = _road_spans(ctx.get("lines", ()), sw)
        for g, n, cum, s0, s1, j0, j1 in spans:
            w, L = g["width"], s1 - s0
            steps = max(1, int(L / (2.0 if target == "curb" else 4.0)))
            def at(s, off, g=g, cum=cum):  # the plan point off metres to the right of the direction of travel at arc length s
                q, t = _at(g["pts"], cum, s)
                return (q[0] - t[1] * off, q[1] + t[0] * off)
            if target == "road":
                for k in range(steps):
                    a, b = s0 + L * k / steps, s0 + L * (k + 1) / steps
                    ring = [at(a, w / 2 - .3), at(b, w / 2 - .3), at(b, -(w / 2 - .3)), at(a, -(w / 2 - .3))]
                    if _kz_overlap(ring, bb):
                        out["patches"].append(dict(ring=ring, dy=_road_lift(w), n=_kz_up()))
                continue
            for side in (1, -1):
                if target == "sidewalk":
                    for k in range(steps):
                        a, b = s0 + L * k / steps, s0 + L * (k + 1) / steps
                        ring = [at(a, side * w / 2), at(b, side * w / 2), at(b, side * (w / 2 + sw)), at(a, side * (w / 2 + sw))]
                        if _kz_overlap(ring, bb):
                            out["patches"].append(dict(ring=ring, dy=.2, n=_kz_up()))
                else:
                    pts, ns = [], []
                    for k in range(steps + 1):
                        s = s0 + L * k / steps
                        t = _at(g["pts"], cum, s)[1]
                        pts.append(at(s, side * (w / 2 + .15)))
                        ns.append((-side * t[1], side * t[0]))
                    if _kz_overlap(pts, bb):
                        out["edges"].append(dict(pts=pts, ns=ns, dy=.2))
    elif target == "railway":
        for g in lines:
            if g["kind"] != "rail":
                continue
            cum = [0.0]
            for a, b in zip(g["pts"], g["pts"][1:]):
                cum.append(cum[-1] + math.hypot(b[0] - a[0], b[2] - a[2]))
            if cum[-1] < 1e-6:
                continue
            steps = max(1, int(cum[-1] / 3.0))
            for side in (1, -1):
                pts, ns = [], []
                for k in range(steps + 1):
                    q, t = _at(g["pts"], cum, cum[-1] * k / steps)
                    off = side * (g["width"] / 2 + .5)
                    pts.append((q[0] - t[1] * off, q[1] + t[0] * off))
                    ns.append((-side * t[1], side * t[0]))
                if _kz_overlap(pts, bb):
                    out["edges"].append(dict(pts=pts, ns=ns, dy=.2))
    elif target == "intersection":
        at_ = {}
        for g in lines:
            if g["kind"] == "road":
                for q in g["pts"]:
                    at_.setdefault((round(q[0], 1), round(q[2], 1)), {})[g["id"]] = g["width"]
        for (x, z), ws in at_.items():
            if len(ws) >= 2:
                r = max(ws.values()) / 2 + sw
                ring = [(x - r, z - r), (x + r, z - r), (x + r, z + r), (x - r, z + r)]
                if _kz_overlap(ring, bb, 0.0):
                    out["patches"].append(dict(ring=ring, dy=.2, n=_kz_up()))
    elif target == "terrain":
        out["patches"] = [dict(ring=r, dy=0.0, n=_kz_up()) for r in region.incl]
    else:  # rooftop, facade, entrance: the lots
        for l in ctx.get("lots", ()):
            box = l.get("box")
            if not box or not _kz_overlap(box, bb, 0.0):
                continue
            h, c = float(l.get("h") or 12.0), l["c"]
            if target == "rooftop":
                out["patches"].append(dict(ring=[tuple(p) for p in box], dy=h, n=_kz_up()))
            elif target == "entrance":
                fn = (-l["n"][0], -l["n"][1])
                out["points"].append(dict(p=(c[0] + fn[0] * l["d"] / 2, c[1] + fn[1] * l["d"] / 2), dy=0.0, n=(fn[0], 0.0, fn[1])))
            else:
                fn = (-l["n"][0], -l["n"][1])
                for i in range(4):
                    a, b = box[i - 1], box[i]
                    m = ((a[0] + b[0]) / 2 - c[0], (a[1] + b[1]) / 2 - c[1])
                    k = math.hypot(*m) or 1.0
                    nx, nz = m[0] / k, m[1] / k
                    out["patches"].append(dict(a=tuple(a), b=tuple(b), h=h, n=(nx, 0.0, nz), front=nx * fn[0] + nz * fn[1] > .9))
    return out


def _kz_noise(seed, x, z, size):
    """Smooth value noise 0..1 on a lattice of `size` metres."""
    u, v = x / size, z / size
    i, j = math.floor(u), math.floor(v)
    fu, fv = u - i, v - j
    fu, fv = fu * fu * (3 - 2 * fu), fv * fv * (3 - 2 * fv)
    h = lambda a, b: _rand(seed, "kzn%d,%d" % (a, b))
    return (h(i, j) * (1 - fu) + h(i + 1, j) * fu) * (1 - fv) + (h(i, j + 1) * (1 - fu) + h(i + 1, j + 1) * fu) * fv


def _kz_slope(gy, x, z):
    """The ground slope in degrees at (x, z): central differences over 1 m."""
    if gy is None:
        return 0.0
    return math.degrees(math.atan(math.hypot((gy(x + .5, z) - gy(x - .5, z)), (gy(x, z + .5) - gy(x, z - .5)))))


def kz_scatter(layer, targets, region, seed, zone, gy=None, mask=None):
    """1.39 Key Zones: the instances of one layer on `targets` (kz_targets) inside `region`:
    [(id, x, y, z, yaw, scale, (pitch, roll))], ids "kz:<zone>:<layer>:<n>". The layer's own random stream draws a fixed number of values per
    attempt, so more density only adds instances (the first ones keep their ids and places) and nothing depends on other layers. Modes:
    procedural / surface (on the surface), brush (only where `mask` {"i,j": weight} on 1 m cells is above 0), mask (the painted weights, or
    everything while nothing is painted, times noise, slope and height), line (spots along the target's edges). yaw is the facing angle
    (the direction along +X turned about Y, as the street layers use, so library assets add LIB_YAW) plus the layer's yaw spread."""
    L = kz_layer(**layer)
    items = []
    if not region.incl or L["density"] <= 0:
        return items
    rng = random.Random("%s:kz:%s:%s:%s" % (seed, zone, L["name"], L["seed"]))
    mask, cap = mask or {}, min(L["budget"], KZ_MAX, L["count"] or KZ_MAX)
    yaw_sp, tilt = math.radians(L["yaw"]), math.radians(L["tilt"])
    prefix = "kz:%s:%s:" % (zone, L["name"])
    ground = (lambda x, z: float(gy(x, z))) if gy else (lambda x, z: 0.0)

    def weight(x, y, z):
        w = region.weight(x, z)
        if w <= 0 or not (L["hmin"] <= y <= L["hmax"]) or (L["slope"] < 90 and _kz_slope(gy, x, z) > L["slope"]):
            return 0.0
        if L["noise"] > 0:
            w *= 1.0 - L["noise"] * (1.0 - _kz_noise(seed, x, z, L["noise_size"]))
        if L["mode"] in ("brush", "mask"):
            pw = mask.get("%d,%d" % (math.floor(x), math.floor(z)), 0.0)
            if L["mode"] == "brush" or mask:
                w *= pw
        return w

    def finish(n, x, y, z, face, d):
        pitch, roll = (d[4] * 2 - 1) * tilt, (d[5] * 2 - 1) * tilt
        items.append((prefix + str(n), x, y, z, face + (d[2] - .5) * yaw_sp, L["smin"] + (L["smax"] - L["smin"]) * d[3], (pitch, roll)))

    if L["mode"] == "line":
        sp = L["spacing"] if L["spacing"] > 0 else 2.0
        n = 0
        for e in targets.get("edges", ()):
            cum = [0.0]
            for a, b in zip(e["pts"], e["pts"][1:]):
                cum.append(cum[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
            s = sp / 2
            while s < cum[-1] and len(items) < cap:
                d = [rng.random() for _ in range(7)]  # accept, along, yaw, scale, pitch, roll, across
                i = min(max(bisect.bisect_right(cum, s) - 1, 0), len(e["pts"]) - 2)
                u = (s - cum[i]) / ((cum[i + 1] - cum[i]) or 1.0)
                a, b, na, nb = e["pts"][i], e["pts"][i + 1], e["ns"][i], e["ns"][i + 1]
                nx, nz = na[0] + (nb[0] - na[0]) * u, na[1] + (nb[1] - na[1]) * u
                k = math.hypot(nx, nz) or 1.0
                nx, nz = nx / k, nz / k
                x = a[0] + (b[0] - a[0]) * u + nx * L["offset"] + (d[1] - .5) * L["jitter"] * sp * (b[0] - a[0]) / ((cum[i + 1] - cum[i]) or 1.0)
                z = a[1] + (b[1] - a[1]) * u + nz * L["offset"] + (d[1] - .5) * L["jitter"] * sp * (b[1] - a[1]) / ((cum[i + 1] - cum[i]) or 1.0)
                y = ground(x, z) + e.get("dy", 0.0)
                if d[0] < min(1.0, L["density"]) * weight(x, y, z):
                    finish(n, x, y, z, math.atan2(-nz, nx) if L["align"] else 0.0, d)
                n += 1
                s += sp
        return items
    pieces = []  # (area, kind, data): the surfaces to draw from
    for p in targets.get("patches", ()):
        a = abs(_area(p["ring"])) if "ring" in p else math.hypot(p["b"][0] - p["a"][0], p["b"][1] - p["a"][1]) * p["h"]
        if a > 1e-6:
            pieces.append((a, p))
    for p in targets.get("points", ()):
        pieces.append((1.0, p))
    total = sum(a for a, _ in pieces)
    if total <= 0:
        return items
    cumarea = []
    for a, _ in pieces:
        cumarea.append((cumarea[-1] if cumarea else 0.0) + a)
    s_eff = L["spacing"] if L["spacing"] > 0 else 1.0
    want = L["count"] or int(round(L["density"] * min(total, region.area or total) * .35 / (s_eff * s_eff)))
    want = min(want, cap)
    gap = max(L["spacing"], 2 * L["footprint"])
    grid, accepted = {}, []

    def free(x, z):
        if gap <= 0:
            return True
        ci, cj = math.floor(x / gap), math.floor(z / gap)
        return not any((x - q[0]) ** 2 + (z - q[1]) ** 2 < gap * gap for i in (-1, 0, 1) for j in (-1, 0, 1) for q in grid.get((ci + i, cj + j), ()))
    # a fixed Count tries hard to place that many; a Density only draws about the count it implies, so a mask, noise, slope or the falloff thins it
    for n in range(L["count"] * 12 + 24 if L["count"] else int(want * 1.5) + 8):
        if len(items) >= want:
            break
        d = [rng.random() for _ in range(12)]  # patch, u, v, accept, yaw, scale, pitch, roll, clump, pick, radius, angle
        a_, p = pieces[min(bisect.bisect_right(cumarea, d[0] * total), len(pieces) - 1)]
        if "p" in p:  # an entrance point
            x, z, y0, nrm = p["p"][0], p["p"][1], ground(*p["p"]) + p["dy"], p["n"]
        elif "ring" in p:
            r = p["ring"]
            if len(r) == 4:
                top = (r[0][0] + (r[1][0] - r[0][0]) * d[1], r[0][1] + (r[1][1] - r[0][1]) * d[1])
                bot = (r[3][0] + (r[2][0] - r[3][0]) * d[1], r[3][1] + (r[2][1] - r[3][1]) * d[1])
                x, z = top[0] + (bot[0] - top[0]) * d[2], top[1] + (bot[1] - top[1]) * d[2]
            else:
                xs, zs = [q[0] for q in r], [q[1] for q in r]
                x, z = min(xs) + (max(xs) - min(xs)) * d[1], min(zs) + (max(zs) - min(zs)) * d[2]
                if not _in_poly((x, z), r):
                    continue
            y0, nrm = ground(x, z) + p["dy"], p["n"]
        else:  # a wall: a along b, v up
            x, z = p["a"][0] + (p["b"][0] - p["a"][0]) * d[1], p["a"][1] + (p["b"][1] - p["a"][1]) * d[1]
            y0, nrm = ground(x, z) + d[2] * p["h"], p["n"]
        if d[8] < L["clump"] and accepted:  # a cluster: beside an instance already placed
            q = accepted[min(int(d[9] * len(accepted)), len(accepted) - 1)]
            ang, rad = d[11] * 2 * math.pi, d[10] * L["clump_size"] / 2
            x, z = q[0] + math.cos(ang) * rad, q[1] + math.sin(ang) * rad
        if L["offset"] and "ring" in p:
            y0 += L["offset"]
        elif L["offset"]:
            x, z = x + nrm[0] * L["offset"], z + nrm[2] * L["offset"]
        if not free(x, z) or d[3] >= weight(x, y0, z):
            continue
        accepted.append((x, z))
        grid.setdefault((math.floor(x / gap) if gap > 0 else 0, math.floor(z / gap) if gap > 0 else 0), []).append((x, z))
        finish(n, x, y0, z, math.atan2(-nrm[2], nrm[0]) if (L["align"] and nrm[1] < .5) else 0.0, d)
    return items


KZ_PROXY = dict(sidewalk="bench", road="manhole", curb="bollard", facade="cabinet", rooftop="ac", entrance="bollard", terrain="crate",
                intersection="bollard", railway="cabinet")  # the built-in stand-in of a layer without Library assets (PROXY names)


def kz_palette(layer, choice, specs):
    """1.39 Key Zones: (model names, unknown names) of a layer's `assets` tokens: a model name, type:<target> (the Library assets of that Key
    Zone type, deployed as kz_<type>), kind:<street kind> (Street Dressing: tree, car, person, bench, bin, hydrant, light, props) or
    asset:<Library name, _ for anything but letters and digits> (that one deployed Library asset; section HUDs write it). Names
    `specs` does not know are returned apart (a model missing on this PC), never placed."""
    names, missing = set(), set()
    for tok in re.split(r"[\s,;]+", layer["assets"]):
        if tok:
            got = (choice.get("kz_" + tok[5:], ()) if tok.startswith("type:") else choice.get(tok[5:], ()) if tok.startswith("kind:") else
                   [n for n, s in specs.items() if isinstance(s, dict) and s.get("lib") == tok[6:]] or (tok,) if tok.startswith("asset:") else (tok,))
            for n in got:
                (names if n in specs else missing).add(n)
    return sorted(names), sorted(missing)


def kz_apply_edits(items, rec, gy=None):
    """1.39 Key Zones: the hand edits `rec` (authored["keyzones"]["edits"][zone][layer]) on scattered `items` [(id, x, y, z, yaw, scale, lean)]:
    returns [(id, x, y, z, yaw, scale, lean, model)] with model '' (the palette picks) unless an edit chose one. Order: erase, move / turn / scale
    (xf), replace, stamps, pins. A pin keeps its placement whatever the scatter did, so it also wins over an erase."""
    rec = rec or {}
    ground = (lambda x, z: float(gy(x, z))) if gy else (lambda x, z: 0.0)
    erase = set(rec.get("erase", ()))
    out = [list(t) + [""] for t in items if t[0] not in erase]
    for t in out:
        e = (rec.get("xf") or {}).get(t[0])
        if e:
            x, z = e.get("x", t[1]), e.get("z", t[3])
            t[2] += ground(x, z) - ground(t[1], t[3])  # the height above the ground stays
            t[1], t[3] = x, z
            t[4], t[5] = e.get("yaw", t[4]), e.get("s", t[5])
        if t[0] in (rec.get("replace") or {}):
            t[7] = rec["replace"][t[0]]
    out = [tuple(t) for t in out]
    out += [(s["id"], s["x"], ground(s["x"], s["z"]), s["z"], s["yaw"], s["s"], (0.0, 0.0), s.get("model", "")) for s in rec.get("stamp", ())]
    pins = rec.get("pin") or {}
    out = [t for t in out if t[0] not in pins] + [(i, p["x"], ground(p["x"], p["z"]), p["z"], p["yaw"], p["s"], (0.0, 0.0), p.get("model", ""))
                                                    for i, p in sorted(pins.items())]
    return out


def _kz_decal_folder(P, name):
    name = os.path.expanduser(os.path.expandvars(str(name or "").strip()))
    return "" if not name else name if os.path.isabs(name) else os.path.join(str(P.get("kz_decal_dir") or ""), name).replace("\\", "/")


def _keyzones(P, A, lines, lots, choice, specs, gy, skey):
    """1.39 Key Zones: ({"kz:<zone>:<layer>": [(id, model, (x, y, z), yaw, (sx, sy, sz), lean)]}, meta), cached per layer on everything that
    layer depends on (the street cache key, the zone's boundary, the layer's settings, its painted mask, its hand edits, its palette), so
    editing one layer leaves every other layer's list (the same object) alone. meta: decals {layer key: {folder, size, res, name}}, missing
    (model names the palette could not find), zones {id: {name, detail, overlap, priority}}, detail {layer key: Library Detail variant}."""
    out, meta = {}, dict(decals={}, missing=[], zones={}, detail={}, ring={}, stale=[])
    zones = [z for z in (P.get("kzones") or ()) if z.get("on", True)]
    master, cdir = kz_master(P), str(P.get("kz_cache_dir") or "")
    cache = _LOT_CACHE.setdefault("kz", {})
    if not zones:
        cache.clear()
        _LOT_CACHE["kzkey"] = None
        return out, meta
    kz = A.get("keyzones") or {}
    sw, live = float(P["sidewalk"]), set()
    for z in zones:
        zid = z["id"]
        try:
            zs = kz_zone(**{k: z[k] for k in KZ_ZONE if k in z})
        except ValueError as exc:  # a value typed into the zone's parameters: the zone waits, the city still cooks
            meta.setdefault("warnings", []).append("Key Zone %s skipped: %s" % (zid, exc))
            continue
        b = (kz.get("bounds") or {}).get(zid)
        region = KZRegion(b, zs["falloff"])
        if not region.incl:
            continue
        layers = []
        for l in z.get("layers", ()):
            try:
                layers.append(kz_layer(**l))
            except ValueError as exc:  # e.g. Scale Min above Scale Max, a decal on a facade: that layer waits
                meta.setdefault("warnings", []).append("Key Zone %s layer %s skipped: %s" % (zid, l.get("name"), exc))
        layers = [l for l in layers if l["solo"]] or layers
        meta["zones"][zid] = dict(name=zs["name"] or zid, detail=zs["detail"], overlap=zs["overlap"], priority=zs["priority"],
                                  targets=sorted({l["target"] for l in layers if l["on"]}), ring=repr(b))
        meta["ring"][zid] = region
        det = KZ_DETAIL[zs["detail"]]
        vals = inherit(master, (kz.get("values") or {}).get(zid), VEG_AREA)
        layers = [kz_layer_values(l, vals) for l in layers]
        near = [l for l in lots if l.get("box") and _kz_overlap(l["box"], region.bbox, 0.0)]
        lsig = tuple((l["id"], tuple(l["c"]), l["w"], l["d"], round(float(l.get("h") or 0), 2)) for l in near)
        targets = {}
        for L in layers:
            if not L["on"]:
                continue
            lk = "kz:%s:%s" % (zid, L["name"])
            live.add(lk)
            mask = ((kz.get("masks") or {}).get(zid) or {}).get(L["name"])
            rec = ((kz.get("edits") or {}).get(zid) or {}).get(L["name"])
            pal, miss = kz_palette(L, choice, specs) if L["kind"] == "asset" else ([], [])
            folder = _kz_decal_folder(P, L["decal"]) if L["kind"] == "decal" else ""
            own = (repr(b), zs["falloff"], zs["detail"], repr(sorted(L.items())), repr(sorted((mask or {}).items())), repr(rec),
                   tuple(pal), P["seed_dressing"], folder)  # what the layer itself is
            ctx = (skey, lsig)  # the city around it: a saved zone keeps its dressing when this changes, and says so (stale)
            key = ("saved", own) if zs["saved"] else (ctx, own)
            hit = cache.get(lk)
            keep = bool(zs["saved"] and cdir)  # a saved zone keeps its dressing; it is stale with no file yet, a layer changed since, or another city
            ctxh = _kz_hash(ctx)
            if hit and hit[0] == key:
                items, old = hit[1], keep and (hit[5] or hit[4] != ctxh)
            elif keep and (saved := kz_load(cdir, zid, L["name"], own)) is not None:
                items, old = saved[0], saved[1] != ctxh
                cache[lk] = (key, items, L["target"], own, saved[1], False)
            else:
                old = keep
                if L["target"] not in targets:
                    targets[L["target"]] = kz_targets(L["target"], region, dict(lines=lines, lots=near, sidewalk=sw))
                got = kz_scatter(dict(L, budget=max(1, int(L["budget"] * det["budget"]))), targets[L["target"]], region, P["seed_dressing"], zid, gy, mask)
                items = []
                for iid, x, y, zz, yaw, s, lean, mdl in kz_apply_edits(got, rec, gy):
                    if L["kind"] == "decal":
                        items.append((iid, "kzdecal", (x, y, zz), yaw, (s * L["decal_size"], 1.0, s * L["decal_size"]), (0.0, 0.0)))
                        continue
                    mdl = mdl if mdl in specs else (pal[zlib.crc32(iid.encode()) % len(pal)] if pal else KZ_PROXY[L["target"]])
                    items.append((iid, mdl, (x, y, zz), yaw + (LIB_YAW if isinstance(specs.get(mdl), dict) else 0.0), (s, s, s), lean))
                cache[lk] = (key, items, L["target"], own, ctxh, keep)
            if old:
                meta["stale"].append(lk)
            out[lk] = items
            meta["detail"][lk] = P["library_detail"] if det["full"] else "bounds"
            meta["missing"] += miss
            if L["kind"] == "decal":
                meta["decals"][lk] = dict(folder=folder, res=det["res"], size=L["decal_size"], name=L["decal"])
    for lk in [k for k in cache if k not in live]:
        del cache[lk]
    meta["missing"] = sorted(set(meta["missing"]))
    _LOT_CACHE["kzkey"] = tuple(sorted((lk, id(cache[lk][1])) for lk in live if lk in cache)) + tuple(sorted(meta["zones"].items(), key=str))
    return out, meta


def _decal_material(stage, path, folder, res, warn):
    """1.39 Key Zones: the material of a decal set (the folder's albedo, opacity, roughness and normal maps, the scanned-surface layout of
    surface_maps) on the texcoords of the decal quad. A folder without an albedo map gives a flat grey half transparent material and a
    warning (never a crash)."""
    maps = surface_maps(folder, res) if folder else {}
    mat = UsdShade.Material.Define(stage, path)
    mat.GetPrim().SetCustomDataByKey("displayColor", Gf.Vec3f(.3, .3, .3))
    g = _MX(stage, path)
    F, V2, V3, C3 = Sdf.ValueTypeNames.Float, Sdf.ValueTypeNames.Float2, Sdf.ValueTypeNames.Float3, Sdf.ValueTypeNames.Color3f
    sh = UsdShade.Shader.Define(stage, path + "/surface")
    sh.CreateIdAttr("ND_standard_surface_surfaceshader")
    sh.CreateInput("base", F).Set(1.0)
    sh.CreateInput("metalness", F).Set(0.0)
    if "albedo" in maps:
        tc = g.n("ND_texcoord_vector2", V2)
        col = g.image(maps["albedo"], "color3", tc)
        sh.CreateInput("base_color", C3).ConnectToSource(col.sh.ConnectableAPI(), col.name)
        if "opacity" in maps:
            op = g.n("ND_convert_float_color3", C3, **{"in": g.image(maps["opacity"], "float", tc)})
            sh.CreateInput("opacity", C3).ConnectToSource(op.sh.ConnectableAPI(), op.name)
        if "roughness" in maps:
            rg = g.image(maps["roughness"], "float", tc)
            sh.CreateInput("specular_roughness", F).ConnectToSource(rg.sh.ConnectableAPI(), rg.name)
        if "normal" in maps:
            nm = g.n("ND_normalmap", V3, **{"in": g.image(maps["normal"], "vector3", tc), "tangent": _K(Gf.Vec3f(1, 0, 0), V3)})
            sh.CreateInput("normal", V3).ConnectToSource(nm.sh.ConnectableAPI(), nm.name)
    else:
        warn("Key Zone decal set %r has no albedo map: a flat grey decal stands in" % (folder,))
        sh.CreateInput("base_color", C3).Set(Gf.Vec3f(.3, .3, .3))
        sh.CreateInput("opacity", C3).Set(Gf.Vec3f(.5, .5, .5))
    mat.CreateSurfaceOutput("mtlx").ConnectToSource(sh.ConnectableAPI(), "out")
    return mat


def _author_decals(stage, path, items, info, warn):
    """1.39 Key Zones: one PointInstancer of unit decal quads (1 m, lying in XZ, lifted 1.5 cm) at `path`, its material the decal set's."""
    proto = path + "/Prototypes/decal"
    _mesh(stage, proto, [(-.5, .015, -.5), (.5, .015, -.5), (.5, .015, .5), (-.5, .015, .5)], [4], [0, 3, 2, 1])
    pv = UsdGeom.PrimvarsAPI(stage.GetPrimAtPath(proto)).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray, UsdGeom.Tokens.vertex)
    pv.Set([(0, 1), (1, 1), (1, 0), (0, 0)])
    mp = path + "/Looks/decal"
    _decal_material(stage, mp, info["folder"], info["res"], warn)
    UsdShade.MaterialBindingAPI.Apply(stage.GetPrimAtPath(proto)).Bind(UsdShade.Material(stage.GetPrimAtPath(mp)))
    pr = _instancer(stage, path, [proto], [(i, 0, q, y, s, *lean) for i, _k, q, y, s, *lean in items], pad=10.0)
    pr.CreateAttribute("metropolaris:decal", Sdf.ValueTypeNames.String).Set(info.get("name") or info["folder"])
    return pr


def kz_master(P):
    """1.39: the Master {density, scale, seed} every zone inherits unless it has its own (Local / Locked) value: the Master group of the
    Key Zones tab (km_*) while Master is on, the neutral values (1, 1, 0) otherwise."""
    return {k: (P.get("km_" + k, VEG_AREA[k][0]) if P.get("kz_master_on") else VEG_AREA[k][0]) for k in VEG_AREA}


def kz_layer_values(L, vals):
    """1.39: layer settings `L` with a zone's resolved values ({key: (value, state)} from inherit): density and scale multiplied, seed
    offset added, kept inside the layer ranges. The same dict when the values are neutral."""
    d, s, sd = vals["density"][0], vals["scale"][0], int(vals["seed"][0])
    if d == 1 and s == 1 and not sd:
        return L
    cl = lambda k, v: min(max(v, KZ_RANGE[k][0]), KZ_RANGE[k][1])
    return dict(L, density=cl("density", L["density"] * d), smin=cl("smin", L["smin"] * s), smax=cl("smax", L["smax"] * s),
                seed=int(cl("seed", int(L["seed"]) + sd)))


# 1.39 overlap: what a zone set to Replace takes out of the city, by the target its layers dress (street layer names of the city)
KZ_REPLACES = dict(sidewalk=("furniture", "trees", "lights", "people", "micro", "utilities"), road=("vehicles", "roaddetail", "weathering", "signals"),
                   curb=("furniture", "micro", "promenade"), intersection=("signals", "lights"), railway=("signals", "utilities"),
                   terrain=("trees",))


def kz_overlap_filter(street, zones, regions):
    """1.39 Key Zones overlap: `street` ({layer: items}) with what zones set to Replace / Exclude take out inside their region
    (regions {zone: KZRegion}; zones {zone: {overlap, priority, targets}}): Replace the city layers that match the zone's layer targets
    (KZ_REPLACES), Exclude every city asset layer (not lines or paint). Both also take out the Key Zone layers of zones with a lower
    priority. Add removes nothing. The Key Zone layers of the zone itself, Plantings (veg:) and equal or higher priorities stay."""
    cut = {z: v for z, v in zones.items() if v["overlap"] in ("replace", "exclude") and z in regions}
    if not cut:
        return street
    out = {}
    for layer, items in street.items():
        zone = layer.split(":")[1] if layer.startswith("kz:") else None
        lay = [z for z, v in cut.items() if z != zone and (
            (zone is not None and zones[zone]["priority"] < v["priority"]) or
            (zone is None and not layer.startswith("veg:") and layer not in NOT_ASSETS and
             (v["overlap"] == "exclude" or layer in {l for t in v["targets"] for l in KZ_REPLACES.get(t, ())})))]
        out[layer] = [it for it in items if not any(regions[z].contains(it[2][0], it[2][2]) for z in lay)] if lay and items else items
    return out


def _kz_hash(key):
    return hashlib.sha1(repr(key).encode("utf-8")).hexdigest()[:16]


def kz_save(cdir, zone):
    """1.39 Save Zone: write the dressed layers of `zone` from the last build to <cdir>/<zone>/<layer>.json (the layer's items, a hash of its
    own settings and one of the city it was dressed in). A saved zone (its `saved` setting on) then loads these instead of scattering,
    and says so when the layer or the city changed since (kz_stale). Returns the folder; ValueError without a folder or dressed layers."""
    cache = _LOT_CACHE.get("kz") or {}
    layers = {lk: v for lk, v in cache.items() if lk.startswith("kz:%s:" % zone)}
    if not cdir or not layers:
        raise ValueError("Nothing to save: cook the city with the zone on and a Key Zone cache folder set")
    base = "%s/%s" % (str(cdir).replace("\\", "/").rstrip("/"), zone)
    os.makedirs(base, exist_ok=True)
    for lk, (key, items, target, own, ctxh, _nofile) in layers.items():
        doc = dict(version=1, own=_kz_hash(own), ctx=ctxh, target=target,
                   items=[[i, mdl, list(q), yaw, list(s), list(lean)] for i, mdl, q, yaw, s, lean in items])
        with open("%s/%s.json" % (base, lk.split(":", 2)[2]), "w", encoding="utf-8") as fh:
            json.dump(doc, fh)
        cache[lk] = (key, items, target, own, ctxh, False)
    return base


def kz_load(cdir, zone, layer, own):
    """1.39: (items, city hash) of a saved layer whose own settings still hash to `own`; None for no file, a changed layer or a file that
    does not read."""
    path = "%s/%s/%s.json" % (str(cdir).replace("\\", "/").rstrip("/"), zone, layer)
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        if doc.get("version") != 1 or doc["own"] != _kz_hash(own):
            return None
        return [(i, mdl, tuple(q), yaw, tuple(s), tuple(lean)) for i, mdl, q, yaw, s, lean in doc["items"]], doc["ctx"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


# ----- 1.39 Templates: a layer or a whole zone kept as a JSON file (name_v001.json ...) and applied to other zones as an independent copy
KZ_TPL_ZONE = ("type", "detail", "overlap", "priority", "falloff")  # a zone template's settings: never the name, id, boundary, masks or edits


def kz_template_write(folder, doc):
    """1.39: write template `doc` (kz_template_doc) to <folder>/<name>_v###.json, the next free number; returns the path."""
    os.makedirs(folder, exist_ok=True)
    stem = re.sub(r"[^\w .-]", "_", str(doc["name"])).strip() or "template"
    n = 1 + max([int(m_.group(1)) for f in os.listdir(folder) for m_ in [re.match(r"^%s_v(\d{3})\.json$" % re.escape(stem), f)] if m_] or [0])
    path = "%s/%s_v%03d.json" % (str(folder).replace("\\", "/").rstrip("/"), stem, n)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1, sort_keys=True)
    return path


def kz_template_doc(zones, kind, zone, layer=None, name="", values=None):
    """1.39 Promote To Template: the template of one layer (kind 'layer': settings and palette) or a whole zone (kind 'zone': its type,
    detail, overlap, priority, falloff, layers and Master values `values` {"v", "lock"}). Settings only: never boundary, masks or edits.
    ValueError for an unknown zone or layer."""
    z = next((z for z in zones if z.get("id") == zone), None)
    if z is None:
        raise ValueError("No Key Zone %s" % (zone,))
    if kind == "layer":
        L = next((kz_layer(**l) for l in z.get("layers", ()) if l.get("name") == layer), None)
        if L is None:
            raise ValueError("Key Zone %s has no layer %r" % (zone, layer))
        return dict(metropolaris_kz_template=1, kind="layer", name=name or L["name"], layer=L)
    if kind != "zone":
        raise ValueError("A template is a layer or a zone, not %r" % (kind,))
    zs = kz_zone(**{k: z[k] for k in KZ_ZONE if k in z})
    return dict(metropolaris_kz_template=1, kind="zone", name=name or zs["name"] or zone, zone={k: zs[k] for k in KZ_TPL_ZONE},
                layers=[kz_layer(**l) for l in z.get("layers", ())], values=json.loads(json.dumps(values or {"v": {}, "lock": []})))


def kz_template_apply(doc, zones, zone):
    """1.39 Apply Template: (zones with the template applied to `zone`, the zone's Master values record or None), without writing
    anything (a preview is this result, not saved). A layer template adds its layer (a name that exists gets ' 2', ' 3' ...); a zone
    template replaces the zone's type, detail, overlap, priority, falloff and layers and gives the Master values it carries. The result is
    an independent copy: nothing of it is shared with the template or with the other zones. ValueError for a document that is not a
    template or a missing zone."""
    if not isinstance(doc, dict) or doc.get("metropolaris_kz_template") != 1 or doc.get("kind") not in ("layer", "zone"):
        raise ValueError("Not a Metropolaris Key Zone template")
    out = json.loads(json.dumps([dict(z, layers=list(z.get("layers", ()))) for z in zones]))
    z = next((z for z in out if z.get("id") == zone), None)
    if z is None:
        raise ValueError("No Key Zone %s" % (zone,))
    values = None
    if doc["kind"] == "layer":
        L = kz_layer(**doc["layer"])
        names = {l.get("name") for l in z["layers"]}
        base, n = L["name"], 1
        while L["name"] in names:
            n += 1
            L["name"] = "%s %d" % (base, n)
        z["layers"].append(L)
    else:
        z.update({k: v for k, v in kz_zone(**doc["zone"]).items() if k in KZ_TPL_ZONE})
        keep = {l["name"]: l for l in z.get("layers", ()) if l.get("lock")}  # a Locked layer is not replaced: it keeps its place, or goes last
        z["layers"] = [keep.pop(l.get("name"), None) or kz_layer(**l) for l in doc["layers"]] + list(keep.values())
        values = json.loads(json.dumps(doc.get("values") or {"v": {}, "lock": []}))
    return out, values


def kz_camera_region(stage, cam_path, f1, f2, max_dist=150.0):
    """1.39 Camera zone: the ring [[x, z], ...] on the ground (y = 0) the camera sees over frames f1..f2 (shot_cameras samples), at most
    `max_dist` metres out: the convex hull of the camera's own spot and where each corner of its view meets the ground (a corner above the
    horizon is taken `max_dist` out). None when no corner of any frame looks down, or the footprint has no area. ValueError for a missing camera."""
    pts, down = [], False
    for cm in shot_cameras(stage, cam_path, f1, f2):
        inv = np.linalg.inv(cm["view"])
        eye = cm["eye"]
        pts.append((eye[0], eye[2]))
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            d = np.array([sx * cm["hx"], sy * cm["hy"], -1.0, 0.0]) @ inv  # the corner's direction in the world (row-vector matrices)
            h = math.hypot(d[0], d[2])
            if h < 1e-9:
                continue
            if d[1] < -1e-9 and eye[1] > 0:
                down, t = True, min(eye[1] / -d[1], max_dist / h)
            else:
                t = max_dist / h  # level or upward: out to the cap
            pts.append((eye[0] + d[0] * t, eye[2] + d[2] * t))
    hull = _convex_hull(pts) if down else []
    return [list(p) for p in hull] if len(hull) >= 3 and abs(_area(hull)) > 1.0 else None

def _convex_hull(pts):
    p = sorted(set((round(float(x), 3), round(float(z), 3)) for x, z in pts))
    if len(p) < 3:
        return p
    cross = lambda o, a, b: (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo, up = [], []
    for q in p:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], q) <= 0:
            lo.pop()
        lo.append(q)
    for q in reversed(p):
        while len(up) >= 2 and cross(up[-2], up[-1], q) <= 0:
            up.pop()
        up.append(q)
    return lo[:-1] + up[:-1]


def _kz_apply_rule(doc, A, zones, zid):
    """One template onto one zone, Master values included; a layer template replaces the zone's layer of that name."""
    if doc.get("kind") == "layer":
        z = next(z for z in zones if z["id"] == zid)
        z["layers"] = [l for l in z.get("layers", ()) if l.get("name") != doc["layer"].get("name") or l.get("lock")]
    zones, values = kz_template_apply(doc, zones, zid)
    if values is not None:
        authored_kz_values(A, [zid], "reset")
        for op, pick in (("set", lambda k: k not in values["lock"]), ("lock", lambda k: k in values["lock"])):
            got = {k: v for k, v in values["v"].items() if pick(k)}
            if got:
                authored_kz_values(A, [zid], op, got)
    return zones


def kz_rules_apply(stage, A, zones, rules, cams, f1=1.0, f2=1.0, max_dist=150.0):
    """1.39 Rules: apply each rule {template: a template doc, scope: 'all' | 'camera:<name>' | 'type:<zone type>', mode: 'create' | 'update'}
    and return (A, zones, made). camera:<name> (all: every camera of `cams` {name: prim path}) dresses the ground that camera sees (a
    Key Zone made from kz_camera_region, source 'camera') with the template; a camera zone that exists is refreshed (update; create adds
    only when there is none), one that looks at no ground makes no zone. type:<t> applies the template to every zone of that type. A
    Locked zone (`lock`) is never changed. `made`: the ids of the zones created or refreshed."""
    zones = json.loads(json.dumps(zones))
    bounds = lambda zid: ((A.get("keyzones") or {}).get("bounds") or {}).get(zid) or {}
    made = []
    for rule in rules:
        doc, scope = rule["template"], str(rule.get("scope", "all"))
        if scope.startswith("type:"):
            for zid in [z["id"] for z in zones if z.get("type", "custom") == scope[5:] and not z.get("lock")]:
                zones = _kz_apply_rule(doc, A, zones, zid)
                made.append(zid)
            continue
        names = sorted(cams) if scope == "all" else [scope[7:]] if scope.startswith("camera:") and scope[7:] in cams else []
        for nm in names:
            ref = cams[nm]
            have = next((z for z in zones if bounds(z["id"]).get("source") == "camera" and bounds(z["id"]).get("ref") == ref), None)
            ring = kz_camera_region(stage, ref, f1, f2, max_dist)
            if ring is None or (have is not None and (have.get("lock") or rule.get("mode", "update") == "create")):
                continue
            if have is None:
                have = dict(id=kz_next_id(A, [z["id"] for z in zones]), name="Camera " + nm, layers=[])
                zones.append(have)
            authored_kz_bounds(A, have["id"], incl=ring, source="camera", ref=ref)
            zones = _kz_apply_rule(doc, A, zones, have["id"])
            made.append(have["id"])
    return A, zones, made

# ----- 1.39 Key Zones tab: the zones as HDA parameters (multiparm kzones, nested kzl_count#), the buttons, and the helpers of the viewer tool
KZ_ZONE_KEYS = ("name", "type", "on", "detail", "overlap", "priority", "falloff", "saved", "lock")
KZ_BOOLS, KZ_STRINGS = ("on", "align", "solo", "lock"), ("name", "assets", "decal")


def kzones_of(node):
    """1.39: the Key Zones of a city node's Key Zones tab: [{id, name, type, on, detail, overlap, priority, falloff, saved, lock,
    layers: [KZ_LAYER dicts]}] (zones and layers that are off included)."""
    out = []
    for i in range(1, node.evalParm("kzones") + 1):
        layers, seen = [], set()
        for j in range(1, node.evalParm("kzl_count%d" % i) + 1):
            g = lambda k: node.parm("kzl_%s%d_%d" % (k, i, j))
            L = {k: (g(k).evalAsString() if k in KZ_STRINGS + ("kind", "target", "mode") else bool(g(k).eval()) if k in KZ_BOOLS else g(k).eval())
                 for k in KZ_LAYER if g(k) is not None}
            base = re.sub(r"[:/\\]", "_", str(L.get("name", "")).strip()) or "layer"  # a name is an id and a prim name: clean, and one per layer
            name, n = base, 1
            while re.sub(r"\W", "_", name).lower() in seen:  # a second layer added with + starts as "layer" too
                n += 1
                name = "%s %d" % (base, n)
            seen.add(re.sub(r"\W", "_", name).lower())
            layers.append(dict(L, name=name))
        z = {k: (node.parm("kz_%s%d" % (k, i)).evalAsString() if k in ("name", "type", "detail", "overlap") else bool(node.parm("kz_%s%d" % (k, i)).eval()) if k in ("on", "saved", "lock") else node.parm("kz_%s%d" % (k, i)).eval())
             for k in KZ_ZONE_KEYS if node.parm("kz_%s%d" % (k, i)) is not None}
        out.append(dict(z, id=node.evalParm("kz_id%d" % i), layers=layers))
    return out


def _kz_index(parm):
    return int(re.search(r"(\d+)$", parm.name()).group(1))


def kz_zone_write(node, i, z):
    """1.39: write zone dict `z` into instance `i` (1-based) of the node's zones, adding the instance when it is the next one; only the
    parameters that differ are set, so an unchanged zone does not cook again."""
    if i > node.evalParm("kzones"):
        node.parm("kzones").set(i)
    put = lambda p, v: p.set(v) if p is not None and (p.evalAsString() if isinstance(v, str) else p.eval()) != v else None
    put(node.parm("kz_id%d" % i), z["id"])
    for k in KZ_ZONE_KEYS:
        if k in z:
            put(node.parm("kz_%s%d" % (k, i)), z[k] if isinstance(z[k], (str, float)) else int(z[k]))
    put(node.parm("kzl_count%d" % i), len(z.get("layers", ())))
    for j, L in enumerate(z.get("layers", ()), 1):
        L = dict(KZ_LAYER, **L)
        for k, v in L.items():
            put(node.parm("kzl_%s%d_%d" % (k, i, j)), v if isinstance(v, (str, float)) else int(v))


def kz_zone_menu(node):
    """1.39: the Zone menu: token = id, label = id and name."""
    out = []
    for z in kzones_of(node):
        out += [z["id"], "%s  %s" % (z["id"], z["name"] or "(unnamed)")]
    return out or ["", "(add a zone first)"]


def kz_layer_menu(node):
    """1.39: the layers of the selected zone (the viewer tool's Layer menu)."""
    z = next((z for z in kzones_of(node) if z["id"] == node.evalParm("kz_sel")), None)
    out = []
    for L in (z or {}).get("layers", ()):
        out += [L["name"], L["name"]]
    return out or ["", "(no layers)"]


def kz_zone_add(node, preset="custom", name="", group=True):
    """1.39 Add Zone: a new zone with the layer stack of `preset` (KZ_TYPES); returns its id. The zone has no boundary yet: draw one in
    the Key Zone tool (K) or pick buildings, a street or a camera."""
    import hou
    if preset not in KZ_TYPES:
        raise ValueError("Key Zone type is one of %s, not %r" % (", ".join(KZ_TYPES), preset))
    A = authored_load(node.evalParm("authored"))
    zones = kzones_of(node)
    zid = kz_next_id(A, [z["id"] for z in zones])
    z = dict(kz_zone(name=name or "Zone %s" % zid[3:], type=preset), id=zid, layers=[kz_layer(**l) for l in KZ_TYPES[preset]])
    with hou.undos.group("Metropolaris Add Key Zone") if group else _null():
        kz_zone_write(node, len(zones) + 1, z)
        node.parm("kz_sel").set(zid)
    return zid


class _null:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def kz_zone_remove(node, parm):
    """1.39 Remove Zone (the button of zone N): the zone, its boundary, masks, hand edits and values. One undo step."""
    import hou
    i = _kz_index(parm)
    z = kzones_of(node)[i - 1]
    with hou.undos.group("Metropolaris Remove Key Zone"):
        a = authored_load(node.evalParm("authored"))
        authored_kz_remove(a, z["id"])
        text = authored_dump(a)
        if text != node.evalParm("authored"):
            node.parm("authored").set(text)
        node.parm("kzones").removeMultiParmInstance(i - 1)
        if node.evalParm("kz_sel") == z["id"]:
            node.parm("kz_sel").set("")
    return "%s removed" % (z["name"] or z["id"])


def kz_zone_duplicate(node, parm):
    """1.39 Duplicate Zone: a new zone with the settings and layers of zone N (no boundary: draw one). Returns a message."""
    i = _kz_index(parm)
    z = kzones_of(node)[i - 1]
    a = authored_load(node.evalParm("authored"))
    zid = kz_next_id(a, [x["id"] for x in kzones_of(node)])
    import hou
    with hou.undos.group("Metropolaris Duplicate Key Zone"):
        kz_zone_write(node, node.evalParm("kzones") + 1, dict(z, id=zid, name=(z["name"] or z["id"]) + " Copy", saved=False))
        node.parm("kz_sel").set(zid)
    return "%s made from %s: give it a boundary" % (zid, z["id"])


def kz_zone_save(node, parm):
    """1.39 Save Zone (the button of zone N): write its dressed layers to the Key Zone cache folder and turn Saved on, so the dressing
    stays as it is and loads without scattering. Returns a message."""
    import hou
    i = _kz_index(parm)
    z = kzones_of(node)[i - 1]
    node.cook(force=False)
    try:
        base = kz_save(node.evalParm("kz_cache_dir"), z["id"])
    except ValueError as exc:
        return str(exc)
    with hou.undos.group("Metropolaris Save Key Zone"):
        node.parm("kz_saved%d" % i).set(1)
    return "%s saved to %s" % (z["name"] or z["id"], base)


def kz_zone_regen(node, parm):
    """1.39 Regenerate (the button of zone N): another seed on every layer (+1), so the zone dresses differently; hand edits stay (by id)."""
    import hou
    i = _kz_index(parm)
    zid = kzones_of(node)[i - 1]["id"]
    if node.evalParm("kz_lock%d" % i):
        return "%s is Locked: Regenerate leaves it alone" % zid
    with hou.undos.group("Metropolaris Regenerate Key Zone"):
        todo = [j for j in range(1, node.evalParm("kzl_count%d" % i) + 1) if not node.evalParm("kzl_lock%d_%d" % (i, j))]
        for j in todo:
            p = node.parm("kzl_seed%d_%d" % (i, j))
            p.set(min(int(p.eval()) + 1, KZ_RANGE["seed"][1]))
    return "%s regenerated (seed + 1 on %d layers; stamps and pins stay, erased or moved items follow the new ids)" % (zid, len(todo))


def kz_template_menu(node):
    """1.39: the template files of the Key Zone templates folder: token = file name, label = its name."""
    d = node.evalParm("kz_tpl_dir").replace("\\", "/").rstrip("/")
    out = []
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else ():
        if f.lower().endswith(".json"):
            out += [f, f[:-5]]
    return out or ["", "(no templates yet)"]


def kz_template_promote_button(node, parm, kind):
    """1.39 Promote Layer / Zone To Template (buttons of zone N): save the zone's layer named in Layer (kind 'layer') or the whole zone
    (kind 'zone': settings, layers and Master values) as <name>_v###.json in the templates folder. Returns a message."""
    i = _kz_index(parm)
    zones = kzones_of(node)
    z = zones[i - 1]
    A = authored_load(node.evalParm("authored"))
    try:
        names = [l["name"] for l in z["layers"]]
        layer = node.evalParm("ia_kz_layer") if node.evalParm("ia_kz_layer") in names else (names[0] if names else None)  # the tool's layer is of the selected zone
        doc = kz_template_doc(zones, kind, z["id"], layer, values=((A.get("keyzones") or {}).get("values") or {}).get(z["id"]))
        path = kz_template_write(node.evalParm("kz_tpl_dir").replace("\\", "/"), doc)
    except ValueError as exc:
        return str(exc)
    node.parm("kz_tpl").set(os.path.basename(path))
    return "Saved template %s (%s): apply it under Templates" % (os.path.basename(path), kind)


def kz_template_apply_button(node, parm, preview=False):
    """1.39 Apply Template / Preview Template (buttons of zone N): the template of the Template menu applied to the zone as an independent
    copy. Preview changes nothing and says what the zone would have. One undo step."""
    import hou
    i = _kz_index(parm)
    fname = node.parm("kz_tpl").evalAsString()
    path = "%s/%s" % (node.evalParm("kz_tpl_dir").replace("\\", "/").rstrip("/"), fname)
    if not fname or not os.path.isfile(path):
        return "Choose a template first (Promote Layer / Zone To Template makes one)"
    zones = kzones_of(node)
    try:
        with open(path, encoding="utf-8") as fh:
            out, values = kz_template_apply(json.load(fh), zones, zones[i - 1]["id"])
    except (ValueError, KeyError, TypeError, OSError) as exc:
        return "%s is not a Metropolaris Key Zone template (%s)" % (fname, exc)
    z = out[i - 1]
    if zones[i - 1].get("lock"):
        return "%s is Locked: templates leave it alone" % z["id"]
    say = "%s: %s" % (z["id"], ", ".join(L["name"] for L in z["layers"]) or "no layers")
    if preview:
        return "Preview, nothing changed. %s" % say
    with hou.undos.group("Metropolaris Apply Key Zone Template"):
        kz_zone_write(node, i, z)
        if values is not None:
            A = authored_load(node.evalParm("authored"))
            authored_kz_values(A, [z["id"]], "reset")
            for op, pick in (("set", lambda k: k not in values["lock"]), ("lock", lambda k: k in values["lock"])):
                got = {k: v for k, v in values["v"].items() if pick(k)}
                if got:
                    authored_kz_values(A, [z["id"]], op, got)
            node.parm("authored").set(authored_dump(A))
    return "Applied %s. %s" % (fname, say)


def kz_rule_scope_menu(node):
    """1.39: the scopes a rule can have: every Site camera, one camera, or one zone type."""
    cams = authored_load(node.evalParm("authored")).get("site", {}).get("cameras", [])
    out = ["all", "All cameras"] + sum([["camera:" + c["name"], "Camera: " + c["name"]] for c in cams], [])
    return out + sum([["type:" + t, "Zone type: " + t] for t in KZ_TYPES], [])


def kz_rules_button(node):
    """1.39 Apply Rules: each rule (scope, template, mode) of the Rules table applied, in order: camera zones made or refreshed from the
    ground each Site camera sees (the playbar's frames), zones of a type dressed with a template. A Locked zone stays. One undo step.
    Returns a message."""
    import hou
    folder = node.evalParm("kz_tpl_dir").replace("\\", "/").rstrip("/")
    rules = []
    for r in range(1, node.evalParm("kz_rules") + 1):
        f = node.parm("kzr_template%d" % r).evalAsString()
        if f and os.path.isfile("%s/%s" % (folder, f)):
            with open("%s/%s" % (folder, f), encoding="utf-8") as fh:
                rules.append(dict(template=json.load(fh), scope=node.parm("kzr_scope%d" % r).evalAsString(),
                                  mode=node.parm("kzr_mode%d" % r).evalAsString()))
    if not rules:
        return "Add a rule with a template first"
    a = authored_load(node.evalParm("authored"))
    top = atmo_top(node)
    cams = {c["name"]: "%s/Cameras/%s" % (top, shot_prim_name(c["name"])) for c in a.get("site", {}).get("cameras", [])}
    f1, f2 = hou.playbar.frameRange()
    node.cook(force=False)
    try:
        a, zones, made = kz_rules_apply(node.stage(), a, kzones_of(node), rules, cams, f1, f2)
    except (ValueError, KeyError) as exc:
        return "Rules: %s" % exc
    with hou.undos.group("Metropolaris Key Zone Rules"):
        for i, z in enumerate(zones, 1):
            kz_zone_write(node, i, z)
        node.parm("authored").set(authored_dump(a))
    return "%d zones made or refreshed by the rules" % len(set(made)) if made else "The rules changed nothing (no camera sees the ground, or the zones are Locked)"


# viewer-tool helpers (pure): the Key Zone tool (city_state.py, key K) calls these with points it collected
def kz_zone_at(a, x, z, ids=None):
    """1.39: the id of the smallest zone of the authored data whose boundary holds the point, or None. `ids`: only these zones count (the
    node's zones: a boundary left behind by a zone removed in the multiparm cannot be picked)."""
    best = None
    for zid, b in ((a.get("keyzones") or {}).get("bounds") or {}).items():
        if ids is not None and zid not in ids:
            continue
        r = KZRegion(b)
        if r.contains(x, z) and (best is None or r.area < best[1]):
            best = (zid, r.area)
    return best[0] if best else None


def kz_ring_clean(points, min_step=1.0):
    """1.39: a clean boundary ring [[x, z], ...] from the points of a drawn stroke or clicks: points closer than `min_step` to the last
    one and the closing duplicate dropped, rounded to 1 cm. ValueError for fewer than three points or an area under 4 m2."""
    out = []
    for p in points:
        q = (round(float(p[0]), 2), round(float(p[1]), 2))
        if not out or math.hypot(q[0] - out[-1][0], q[1] - out[-1][1]) >= min_step:
            out.append(q)
    while len(out) > 1 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) < min_step:
        out.pop()
    if len(out) < 3 or abs(_area(out)) < 4.0:
        raise ValueError("A Key Zone boundary needs three points around at least 4 m2")
    return [list(q) for q in out]


def kz_brush_cells(x, z, radius, weight=1.0, hardness=.5):
    """1.39: the mask cells {"i,j": weight} of a round brush at (x, z) on 1 m cells: full weight inside `hardness` x radius, falling to 0 at
    the radius. Weights are rounded to 1/100 (authored_kz_mask keeps 3 places)."""
    r = max(float(radius), .5)
    out = {}
    for i in range(int(math.floor(x - r)), int(math.floor(x + r)) + 1):
        for j in range(int(math.floor(z - r)), int(math.floor(z + r)) + 1):
            d = math.hypot(i + .5 - x, j + .5 - z)
            if d <= r:
                t = 1.0 if d <= r * hardness else (r - d) / (r * (1 - hardness) or 1.0)
                w = round(max(min(float(weight) * t, 1.0), 0.0), 2)
                if w > 0:
                    out["%d,%d" % (i, j)] = w
    return out


def kz_instance_near(layer, x, z, reach=1.5):
    """1.39: the id of the instance of Key Zone layer `layer` ("kz:<zone>:<layer>") of the last build nearest (x, z) within `reach` m, or None."""
    best = None
    for it in _kz_items(layer):
        d = math.hypot(it[2][0] - x, it[2][2] - z)
        if d <= reach and (best is None or d < best[0]):
            best = (d, it[0])
    return best[1] if best else None


def _kz_items(layer):
    """1.39: the items of Key Zone layer `layer` ("kz:<zone>:<layer>") of the last build."""
    return list(((_LOT_CACHE.get("kz") or {}).get(layer) or (0, []))[1])


def _asset_arrays():
    """{layer: (ids, positions (n, 3))} of the street items of the last build, before anything was removed or thinned."""
    street = _LOT_CACHE.get("street") or {}
    veg = dict(_LOT_CACHE.get("veg_items") or {})  # 1.37 Vegetation; 1.39 the Key Zone layers
    veg.update({k: v[1] for k, v in (_LOT_CACHE.get("kz") or {}).items()})
    key = (id(street), tuple((k, id(v)) for k, v in sorted(veg.items())))
    if _ASSET_CACHE.get("key") != key:
        out = {}
        for layer, items in list(street.items()) + list(veg.items()):
            if layer not in NOT_ASSETS and items and len(items[0]) > 2 and not isinstance(items[0][1], (list, tuple)):
                out[layer] = ([it[0] for it in items], np.array([it[2] for it in items], np.float64))
        _ASSET_CACHE.update(key=key, arrays=out, ref=(street, veg))
    return _ASSET_CACHE["arrays"]


_ASSET_CACHE = {}


def pick_asset(origin, direction, reach=1500.0, vehicle_positions=None):
    """1.36 Demolish: the street asset a viewport ray hits first: (layer, id, x, z, t) with t the distance along the ray, or None. An
    item is hit when the ray passes within its radius (ASSET_REACH, 1.2 m for a layer not listed) of the point mid-height above its base."""
    o, d = np.asarray(origin, np.float64), np.asarray(direction, np.float64)
    d = d / (np.linalg.norm(d) or 1.0)
    best = None
    for layer, (ids, P) in _asset_arrays().items():
        h, r = ASSET_REACH.get(layer, (.5, 1.2))
        visible = P
        if layer == "vehicles" and vehicle_positions is not None:
            visible = np.asarray([vehicle_positions.get(i, (np.nan, np.nan, np.nan)) for i in ids])
        V = visible + [0.0, h, 0.0] - o
        t = V @ d
        dist = np.linalg.norm(V - t[:, None] * d, axis=1)
        ok = np.flatnonzero((t > 0) & (t < reach) & (dist < r))
        if len(ok):
            k = ok[int(np.argmin(t[ok]))]
            if best is None or t[k] < best[4]:
                best = (layer, ids[k], float(P[k][0]), float(P[k][2]), float(t[k]))
    return best


def asset_near(x, z, radius=3.0):
    """1.36 Demolish (Blueprint): the street asset nearest the plan point (x, z) within `radius` m: (layer, id, x, z), or None."""
    best = None
    for layer, (ids, P) in _asset_arrays().items():
        dist = np.hypot(P[:, 0] - x, P[:, 2] - z)
        k = int(np.argmin(dist)) if len(dist) else None
        if k is not None and dist[k] <= radius and (best is None or dist[k] < best[4]):
            best = (layer, ids[k], float(P[k][0]), float(P[k][2]), float(dist[k]))
    return best and best[:4]


def authored_dress(a, layer, cells):
    """1.23 11 Dress: the weights {cell "i,j": 0..1} of dressing `layer` (DRESS_LAYERS) on the authored cells. A weight
    thins that layer in its cell (1 keeps every item, 0 none); weight 1 removes the cell. Returns a."""
    if layer not in DRESS_LAYERS:
        raise ValueError("Unknown dressing layer %r (use %s)" % (layer, ", ".join(DRESS_LAYERS)))
    if not isinstance(cells, dict):
        raise ValueError("Dress cells are {cell: weight}")
    d = dict(a.setdefault("dress", {}).get(layer, {}))
    for k, v in cells.items():
        try:
            ok = 0.0 <= float(v) <= 1.0
        except (TypeError, ValueError):
            ok = False
        if not re.match(r"^-?\d+,-?\d+$", str(k)) or not ok:
            raise ValueError("A dress cell is 'i,j' with a weight from 0 to 1, not %r: %r" % (k, v))
        if float(v) >= 1.0:
            d.pop(str(k), None)
        else:
            d[str(k)] = round(float(v), 4)
    if d:
        a["dress"][layer] = d
    else:
        a["dress"].pop(layer, None)
    return a


def dress_brush(a, layer, pts, radius, falloff=.5, mode="erase", strength=1.0):
    """1.23 11 Dress: the new weights {cell: weight} of a brush stroke through the plan points `pts` [(x, z)] on `layer`:
    full strength within radius x (1 - falloff) of the stroke, fading to nothing at the radius; erase moves a cell's
    weight toward 0, paint toward 1. Pass the result to authored_dress (proposal kind dress) as one edit."""
    if mode not in ("erase", "paint"):
        raise ValueError("A dress brush paints or erases, not %r" % mode)
    c, r = a["cell"], max(float(radius), 1e-3)
    old, inner, best = a.get("dress", {}).get(layer, {}), r * (1.0 - min(max(float(falloff), 0.0), 1.0)), {}
    for x, z in pts:
        k0 = "%d,%d" % (math.floor(x / c), math.floor(z / c))  # the cell under the brush, however small it is
        best[k0] = max(best.get(k0, 0.0), min(max(float(strength), 0.0), 1.0))
        for i in range(math.floor((x - r) / c), math.floor((x + r) / c) + 1):
            for j in range(math.floor((z - r) / c), math.floor((z + r) / c) + 1):
                dd = math.hypot((i + .5) * c - x, (j + .5) * c - z)
                f = 1.0 if dd <= inner else max(0.0, (r - dd) / max(r - inner, 1e-6))
                if f > 0:
                    k = "%d,%d" % (i, j)
                    best[k] = max(best.get(k, 0.0), f * min(max(float(strength), 0.0), 1.0))
    target = 0.0 if mode == "erase" else 1.0
    return {k: round(old.get(k, 1.0) + (target - old.get(k, 1.0)) * f, 4) for k, f in sorted(best.items())}


def authored_override(a, ids, h=None, fam=None, style=None, model=None, reseed=False):
    """Manual Overrides (1.18): the buildings `ids` get a height in metres, a building type (STAMP_FAMS) and / or an
    architectural style (REGIONS); None leaves that value to the generator. 1.23 Art Direct: `model` swaps the asset
    (an asset name: its file name without extension); `reseed` counts one more reroll of the pick (Regenerate). All
    None (and no reseed) clears their overrides. Locked buildings keep what they have and stamped ones (as_###) are
    edited as stamps: both are skipped. Returns the ids changed."""
    if fam is not None and fam not in STAMP_FAMS:
        raise ValueError("Unknown building type %r (use %s)" % (fam, ", ".join(STAMP_FAMS)))
    if style is not None and style not in REGIONS:
        raise ValueError("Unknown style %r (use %s)" % (style, ", ".join(REGIONS)))
    if h is not None and not h > 0:
        raise ValueError("An override height must be above 0 m")
    if model is not None and not (isinstance(model, str) and model.strip()):
        raise ValueError("An asset override names an asset (its file name without extension)")
    o = {k: v for k, v in (("h", None if h is None else round(float(h), 3)), ("fam", fam), ("style", style),
                           ("model", model and model.strip().lower())) if v is not None}
    done = []
    for i in dict.fromkeys(ids):
        if not i or i in a["locked"] or any(s["id"] == i for s in a["stamps"]):
            continue
        if reseed:
            a["overrides"][i] = dict(a["overrides"].get(i, {}), seed=int(a["overrides"].get(i, {}).get("seed", 0)) + 1, **o)
        elif o:
            a["overrides"][i] = dict(a["overrides"].get(i, {}), **o)
        elif a["overrides"].pop(i, None) is None:
            continue
        done.append(i)
    return done


EDIT_NEUTRAL = {"t": [0.0, 0.0, 0.0], "ry": 0.0, "s": 1.0, "model": "", "fit": ""}  # 1.26 Edit Building: the values of no edit; 1.32 fit: "keep" = Direct Deploy


def authored_edit(a, id, t=None, ry=None, s=None, model=None, fit=None, reset=False):
    """Edit Building (1.26): building `id` moved by `t` (metres from its generated position), turned by `ry` degrees
    about Y, scaled by `s` and / or drawn with the USD file `model`, through the hero path of build(). `fit` (1.32 Direct
    Deploy): "keep" draws the model at its own proportions, centred and shrunk evenly to the lot; "" stretches it to the
    lot (Replace Model). A fit without a model is no edit. None leaves a
    value as it is; neutral values (EDIT_NEUTRAL) are dropped and an edit without values goes. reset: forget the edit.
    Returns the building's edit."""
    e = {} if reset else dict(a["edit"].get(id, {}))
    if t is not None:
        e["t"] = [round(float(v), 3) for v in t]
        if len(e["t"]) != 3:
            raise ValueError("Edit of %s: a move has three values (x, y, z)" % id)
    if ry is not None:
        e["ry"] = round(float(ry), 3)
    if s is not None:
        e["s"] = round(float(s), 4)
        if not e["s"] > 0:
            raise ValueError("Edit of %s: the scale must be above 0" % id)
    if model is not None:
        if not isinstance(model, str):
            raise ValueError("Edit of %s: the model is a USD file path" % id)
        e["model"] = model.strip().replace("\\", "/")  # 1.32: a backslash path would break the JSON in the parameter
    if fit is not None:
        if fit not in ("", "keep"):
            raise ValueError("Edit of %s: fit is \"\" (stretch to the lot) or \"keep\" (its own proportions)" % id)
        e["fit"] = fit
    if not e.get("model"):
        e.pop("fit", None)  # a fit belongs to a model
    e = {k: v for k, v in e.items() if v != EDIT_NEUTRAL[k]}
    if e:
        a["edit"][id] = e
    else:
        a["edit"].pop(id, None)
    return e


_ASSET_SIZE = {}


def asset_size(usd_file):
    """1.32 Direct Deploy: (w, h, d) metres of the aligned bounding box of an asset's default prim (cached per file and
    modification time). ValueError for a file that does not open or has no bounds."""
    key = (usd_file, os.path.getmtime(usd_file) if os.path.isfile(usd_file) else None)
    if key not in _ASSET_SIZE:
        try:  # a file that exists but does not parse raises pxr.Tf.ErrorException, not ValueError
            src = Usd.Stage.Open(usd_file) if os.path.isfile(usd_file) else None
            dp = src and (src.GetDefaultPrim() or next(iter(src.GetPseudoRoot().GetChildren()), None))
            r = dp and UsdGeom.BBoxCache(Usd.TimeCode.Default(), ["default", "render", "proxy"]).ComputeWorldBound(dp).ComputeAlignedRange()
        except Exception:
            dp = None
        if not dp:
            raise ValueError("Asset %r: cannot open, or it has no root prim" % usd_file)
        if r.IsEmpty() or min(r.GetSize()) <= 0:
            raise ValueError("Asset %r has no geometry bounds" % usd_file)
        _ASSET_SIZE[key] = tuple(float(v) for v in r.GetSize())
    return _ASSET_SIZE[key]


def direct_fit(lot_w, lot_d, size):
    """1.32 Direct Deploy: the even scale of an asset of `size` (w, h, d) on a lot lot_w x lot_d: 1 when it fits, else the
    tighter side. An asset is shrunk, never enlarged."""
    return min(1.0, lot_w / size[0], lot_d / size[2])


def direct_files(assets):
    """1.32 Deploy Asset: the files of the Library assets (dicts of the Library) that can be dragged into the viewport, in the
    order given: those whose file exists. 1.37: any category: dropped on a building it replaces the building, on a street asset or
    a plant it swaps that item."""
    return [str(a["file"]).replace("\\", "/") for a in assets if os.path.isfile(str(a.get("file", "")))]


def edit_gen(ix, row):
    """Edit Building (1.26): the generated transform of lot `row` of a lot index: (x, y, z, yaw in degrees), as build()
    places a placeholder. shortcut: a fitted model may be turned 90 or 180 degrees more (its front to the street), so the
    handle's axes can sit turned on it; the edit is relative, so its values stay right. Record the yaw per lot if that
    matters."""
    t = ix["t"][row]
    return (float(ix["c"][row][0]), float(ix["y0"][row]), float(ix["c"][row][1]), math.degrees(math.atan2(-t[1], t[0])))


def edit_select(node, id):
    """Edit Building: building `id` (or '' for none) becomes the one the Interactive tab edits; its edit fills the
    Move / Rotate Y / Scale / Replace Model fields (UI_ONLY, so this never cooks)."""
    e = dict(EDIT_NEUTRAL, **authored_load(node.evalParm("authored"))["edit"].get(id, {})) if id else EDIT_NEUTRAL
    node.parm("ia_ed_id").set(id or "")
    node.parmTuple("ia_ed_t").set(e["t"])
    node.parm("ia_ed_ry").set(e["ry"])
    node.parm("ia_ed_s").set(e["s"])
    node.parm("ia_ed_model").set(e["model"])


def edit_apply(node, undo=True):
    """Edit Building: the Move / Rotate Y / Scale / Replace Model fields become the selected building's edit in the
    authored data (one undo step; parameter callbacks and the handle's release)."""
    import hou
    i = node.evalParm("ia_ed_id")
    if not i:
        return
    a = authored_load(node.evalParm("authored"))
    authored_edit(a, i, t=node.parmTuple("ia_ed_t").eval(), ry=node.evalParm("ia_ed_ry"), s=max(node.evalParm("ia_ed_s"), 1e-3),
                  model=node.evalParm("ia_ed_model"))
    text = authored_dump(a)
    if text != node.evalParm("authored"):
        if undo:
            with hou.undos.group("Metropolaris Edit Building"):
                node.parm("authored").set(text)
        else:
            node.parm("authored").set(text)


def edit_button(node, what):
    """Edit Building buttons: 'reset' forgets the selected building's edit, 'delete' demolishes it (a locked building
    stays; Demolish or the Blueprint restores it), in one undo step."""
    import hou
    i = node.evalParm("ia_ed_id")
    if not i:
        return
    a = authored_load(node.evalParm("authored"))
    if what == "reset":
        authored_edit(a, i, reset=True)
    else:
        authored_set(a, "demolished", [i], True)
    with hou.undos.group("Metropolaris Edit Building: %s" % what.title()):
        node.parm("authored").set(authored_dump(a))
        edit_select(node, i)


def authored_set(a, kind, ids, on, index=None):
    """Demolish (kind 'demolished') or Lock (kind 'locked') the buildings `ids`; on False restores / unlocks them.
    Locking records the zone, height and family from `index` (lot_index()). A locked building is never demolished."""
    ids = [i for i in ids if i]
    if kind == "demolished":
        d = set(a["demolished"])
        d = d | {i for i in ids if i not in a["locked"]} if on else d - set(ids)
        a["demolished"] = sorted(d)
    elif kind == "locked":
        for i in ids:
            if not on:
                a["locked"].pop(i, None)
            elif index is not None and i in index["row"] and i not in a["demolished"]:
                r = index["row"][i]
                a["locked"][i] = dict(zone=index["zone"][r], h=round(float(index["h"][r]), 3), fam=index["fam"][r])
    else:
        raise ValueError("Unknown kind %r" % kind)
    return a


def _ids(ids):
    """1.22: a list of building ids (strings), else ValueError."""
    if not isinstance(ids, (list, tuple)) or not all(isinstance(i, str) and i for i in ids):
        raise ValueError("Building ids must be a list of ids")
    return list(ids)


def authored_mark(a, mark, ids, on, rec=None):
    """1.22 Blueprint Buildings: Demolish (mark 'demolished') or Lock (mark 'locked') the buildings `ids`; on False
    restores / unlocks them. A lock records each building's zone, height and type: `rec` {id: {zone, h, fam}}, read from
    the lot index when the edit is made, so a pending lock keeps what the artist saw."""
    ids = _ids(ids)
    if mark not in ("demolished", "locked"):
        raise ValueError("Unknown mark %r (use demolished or locked)" % mark)
    if mark == "locked" and on and not all(i in (rec or {}) for i in ids):
        raise ValueError("A lock records each building's zone, height and type (rec)")
    if mark == "locked" and on:
        for i in ids:
            _pin_check(i, rec[i])
        rows = {i: k for k, i in enumerate(ids)}
        index = dict(row=rows, zone=[str(rec[i]["zone"]) for i in ids], h=[float(rec[i]["h"]) for i in ids],
                     fam=[str(rec[i]["fam"]) for i in ids])
        authored_set(a, mark, ids, True, index)
        for i in ids:  # 1.23 Pin: the asset and the footprint too, when the window recorded them
            if i in a["locked"]:
                a["locked"][i].update({k: rec[i][k] for k in PIN_KEYS if k in rec[i]})
        return a
    return authored_set(a, mark, ids, bool(on))


PIN_KEYS = ("model", "c", "t", "w", "d", "side", "stretch")  # 1.23 Pin: the asset ('' for a generated building) and the footprint


def _pin_check(i, lk):
    """ValueError unless the pin keys of the lock record `lk` of building `i` are well formed."""
    try:
        ok = (isinstance(lk.get("model", ""), str) and all(len(lk[k]) == 2 and all(math.isfinite(float(v)) for v in lk[k])
                                                           for k in ("c", "t") if k in lk)
              and all(float(lk[k]) > 0 for k in ("w", "d") if k in lk) and lk.get("side", 0) in (-1, 0, 1)
              and isinstance(lk.get("stretch", False), bool) and (("c" in lk) == ("t" in lk) == ("w" in lk) == ("d" in lk)))
    except (TypeError, ValueError, AttributeError):
        ok = False
    if not ok:
        raise ValueError("The pin of %s needs an asset name (model), a centre c and a direction t [x, z], a width w and a "
                         "depth d above 0 m, a side -1, 0 or 1 and stretch true or false" % i)


def authored_forget(a, ids):
    """1.22 Blueprint Buildings: drop every mark (demolish, lock, override) of the buildings `ids`, e.g. those a refill
    no longer makes."""
    ids = set(_ids(ids))
    a["demolished"] = [i for i in a["demolished"] if i not in ids]
    for key in ("locked", "overrides"):
        a[key] = {i: v for i, v in a[key].items() if i not in ids}
    return a


def authored_add_road(a, pts, cls, w=None, level=0.0, name="", kind="", ys=None):
    """Road Draw (1.15): a new road through the plan points [(x, z), ...] of class `cls`. Returns its id (ar_001, ...;
    a deleted road's id is never given again while later roads exist). 1.21 Blueprint: optional width `w` (metres,
    instead of the class width), deck `level` (decks above ground, x Level Height, as plan roads), street `name` and
    `kind` (ROAD_KINDS). 1.36: `ys`, the height in metres above the ground of each point (a bridge, a ramp)."""
    if cls not in ROAD_WIDTHS:
        raise ValueError("Unknown road class %r" % cls)
    pts = _road_pts(pts)
    extra = _road_props({k: v for k, v in (("w", w), ("level", level), ("name", name), ("kind", kind)) if v}, "the new road")
    if ys:
        extra["ys"] = _road_ys(ys, len(pts))
    n = max([int(r["id"][3:]) for r in a["roads"] if r["id"][3:].isdigit()] + [0]) + 1
    rid = "ar_%03d" % n
    a["roads"].append(dict(id=rid, cls=cls, pts=pts, **extra))
    return rid


def _road_ys(ys, n):
    ys = [round(float(y), 2) for y in ys]
    if len(ys) != n or min(ys) < 0 or max(ys) > 60:
        raise ValueError("A road's heights are one per point, 0 to 60 m")
    return ys


GRADE = .06  # 1.36: how steeply a bridge or a ramp climbs
BRIDGE_H = 9.0  # m: default deck height of a bridge or an interchange's upper highway
INTERCHANGES = ("cloverleaf", "stack")


def _resample(pts, step=10.0):
    """The polyline [(x, z), ...] with a point at least every `step` metres (its corners kept)."""
    out = [(float(pts[0][0]), float(pts[0][1]))]
    for (ax, az), (bx, bz) in zip(pts, pts[1:]):
        n = max(1, int(math.ceil(math.hypot(bx - ax, bz - az) / step)))
        out += [(ax + (bx - ax) * k / n, az + (bz - az) * k / n) for k in range(1, n + 1)]
    return out


def ramp_profile(pts, peak=BRIDGE_H, grade=GRADE):
    """1.36: (points, heights) of a bridge along the polyline `pts` [(x, z), ...]: the line resampled every 10 m or less, the height rising from
    0 at each end at `grade` up to `peak` (lower on a short bridge, where the two slopes meet)."""
    q = _resample(pts)
    s = [0.0]
    for a, b in zip(q, q[1:]):
        s.append(s[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
    return [(round(x, 2), round(z, 2)) for x, z in q], [round(min(peak, grade * d, grade * (s[-1] - d)), 2) for d in s]


def authored_bridge_add(a, pts, h=BRIDGE_H, w=14.0, cls="primary"):
    """1.36 Bridges: a road kind bridge along `pts` that climbs at 6 % from both ends to a deck `h` m above the ground (pillars under it). Returns its id."""
    if not 3.0 <= float(h) <= 40.0:
        raise ValueError("A bridge's height is 3 to 40 m, not %g" % float(h))
    q, ys = ramp_profile(_road_pts(pts), float(h))
    return authored_add_road(a, q, cls, w=float(w), kind="bridge", ys=ys)


def interchange_roads(kind="cloverleaf", h=BRIDGE_H, reach=300.0):
    """1.36 Interchanges: the roads [{pts, ys, w, cls, kind}] (local metres, centre at the origin, the upper highway along x) of a multi-level
    interchange of `kind` (INTERCHANGES): an upper highway `h` m up on ramps from both ends, the lower one on the ground along z, and a
    ramp in each quadrant down from the upper to the lower (loops for a cloverleaf, short diagonals for a stack)."""
    if kind not in INTERCHANGES:
        raise ValueError("An interchange is %s, not %r" % (" or ".join(INTERCHANGES), kind))
    if not 4.0 <= float(h) <= 12.0:
        raise ValueError("An interchange's upper highway is 4 to 12 m up, not %g" % float(h))
    h = float(h)
    up, uy = ramp_profile([(-reach, 0.0), (reach, 0.0)], h)
    out = [dict(pts=up, ys=uy, w=30.0, cls="primary", kind="highway"),
           dict(pts=_resample([(0.0, -reach), (0.0, reach)]), ys=None, w=30.0, cls="primary", kind="highway")]
    x0 = 100.0
    top = min(h, GRADE * (reach - x0))
    k = 130.0 if kind == "cloverleaf" else 50.0
    for sx in (1, -1):
        for sz in (1, -1):
            # leaves the upper highway outward (out handle), joins the lower one coming in from beyond (in handle)
            q = bezier_flatten([(sx * x0, 0.0, 0.0, 0.0, sx * k, 0.0), (0.0, sz * x0, 0.0, sz * k, 0.0, 0.0)])
            s = [0.0]
            for a, b in zip(q, q[1:]):
                s.append(s[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
            out.append(dict(pts=[(round(x, 2), round(z, 2)) for x, z in q], w=9.0, cls="secondary", kind="",
                            ys=[round(top * (1 - d / s[-1]), 2) for d in s]))
    return out


def authored_interchange_add(a, x, z, yaw=0.0, kind="cloverleaf", h=BRIDGE_H):
    """1.36 Interchanges: add a multi-level interchange of `kind` centred on (x, z), the upper highway along `yaw` radians (0 = east). Returns its 6 road ids."""
    ids = []
    cs, sn = math.cos(float(yaw)), math.sin(float(yaw))
    for r in interchange_roads(kind, h):
        pts = [(float(x) + p[0] * cs - p[1] * sn, float(z) + p[0] * sn + p[1] * cs) for p in r["pts"]]
        ids.append(authored_add_road(a, pts, r["cls"], w=r["w"], kind=r["kind"], ys=r["ys"]))
    return ids


def _road_pts(pts):
    pts = [[round(float(x), 2), round(float(z), 2)] for x, z in pts]
    pts = [q for i, q in enumerate(pts) if i == 0 or q != pts[i - 1]]
    if len(pts) < 2:
        raise ValueError("A road needs two different points")
    return pts


def _road_props(d, what):
    """1.21: the optional road settings w / level / name / kind / cls, checked; level 0, '' and None are dropped."""
    out = {}
    for k, v in dict(d).items():
        if k == "w" and v is not None:
            if not float(v) > 0:
                raise ValueError("Width of %s must be above 0" % what)
            out[k] = float(v)
        elif k == "level":
            if float(v) < 0:
                raise ValueError("Level of %s must be 0 or above" % what)
            if float(v) > 0:
                out[k] = float(v)
        elif k == "name":
            if v:
                out[k] = str(v)
        elif k == "kind":
            if v and v not in ROAD_KINDS:
                raise ValueError("Kind of %s must be one of %s" % (what, ", ".join(ROAD_KINDS)))
            if v:
                out[k] = v
        elif k == "cls":
            if v not in ROAD_WIDTHS:
                raise ValueError("Unknown road class %r" % v)
            out[k] = v
        elif v is not None:
            raise ValueError("%s has no setting %r (use w, level, name, kind, cls)" % (what.capitalize(), k))
    return out


def authored_edit_road(a, rid, **changes):
    """1.21 Blueprint: change width (w), class (cls), name, level, kind or, for a drawn road, its points (pts). A road
    drawn here is edited in place ('authored'); a road of the plan gets an entry in road_edits ('plan')."""
    pts = changes.pop("pts", None)
    props = _road_props(changes, "road %s" % rid)

    def merge(r):
        for k in ("w", "level", "name", "kind"):  # a cleared value (level 0, '', None) removes the key
            if k in changes and k not in props:
                r.pop(k, None)
        r.update(props)
        return r
    for r in a["roads"]:
        if r["id"] == rid:
            pts = None if pts is None else _road_pts(pts)  # checked before anything changes
            merge(r)
            if pts is not None:
                r["pts"] = pts
                r.pop("ys", None)  # 1.36: heights belong to the old points
            return "authored"
    if rid.startswith("ar_"):
        raise ValueError("Road %s no longer exists" % rid)
    if pts is not None:
        raise ValueError("Road %s comes from the plan: its points cannot move (delete it and draw a new one)" % rid)
    e = merge(dict(a["road_edits"].get(rid, {})))
    if e:
        a["road_edits"][rid] = e
    else:
        a["road_edits"].pop(rid, None)
    return "plan"


def polygon_check(pts):
    """1.21: a polygon [(x, z), ...] rounded to cm, without repeated points or a closing duplicate. ValueError for fewer
    than 3 points or an area under 1 m² (a double click)."""
    q = [[round(float(x), 2), round(float(z), 2)] for x, z in pts]
    q = [p for i, p in enumerate(q) if i == 0 or p != q[i - 1]]
    if len(q) > 1 and q[0] == q[-1]:
        q.pop()
    if len(q) < 3:
        raise ValueError("A polygon needs three different points")
    area = .5 * abs(sum(q[i - 1][0] * q[i][1] - q[i][0] * q[i - 1][1] for i in range(len(q))))
    if area < 1.0:
        raise ValueError("The polygon has no area (%.2f m²)" % area)
    return q


def _site_value(key, v):
    """1.21: one Site value, checked and normalised (see authored_site_set)."""
    try:
        if key == "boundary":
            return polygon_check(v) if v else []
        if key == "water":
            return [{"pts": polygon_check(w["pts"]), "level": float(w.get("level", 0.0))} for w in v]
        if key == "protected":
            return [polygon_check(p) for p in v]
        if key == "entries":
            return [{"name": str(e["name"]), "x": float(e["x"]), "z": float(e["z"])} for e in v]
        if key == "cameras":
            out, prims = [], set()
            for c in v:
                pos, tgt = [float(x) for x in c["pos"]], [float(x) for x in c["target"]]
                if not c["name"] or len(pos) != 3 or len(tgt) != 3 or pos == tgt or not float(c.get("focal", 35)) > 0:
                    raise ValueError("bad camera")
                prim = shot_prim_name(c["name"])
                if prim in prims:  # two cameras on one prim path would fail the cook
                    raise ValueError("two cameras are named %s" % prim)
                prims.add(prim)
                out.append({"name": str(c["name"]), "pos": pos, "target": tgt, "focal": float(c.get("focal", 35))})
            return out
    except (KeyError, TypeError, ValueError) as e:
        raise ValueError("Authored City Data: site %s is not valid (%s)" % (key, e))
    raise ValueError("Authored City Data: site keys are %s, not %r" % (", ".join(SITE_KEYS), key))


def authored_site_set(a, key, value):
    """1.21 Blueprint Site: set one of SITE_KEYS. boundary: a polygon [(x, z), ...] (or [] to clear); water: [{pts,
    level}]; protected: [polygon]; entries: [{name, x, z}]; cameras: [{name, pos (x, y, z), target (x, y, z), focal}]."""
    a.setdefault("site", _site_empty())[key] = _site_value(key, value)
    return a


def authored_site_add(a, key, item):
    """1.21 Blueprint Site: add one item to a list key (water, protected, entries, cameras), checked with the others. A
    pending proposal carries the item only, so proposals made one after another all survive Accept."""
    if key == "boundary" or key not in SITE_KEYS:
        raise ValueError("Authored City Data: items are added to %s, not %r" % (", ".join(SITE_KEYS[1:]), key))
    site = a.setdefault("site", _site_empty())
    site[key] = _site_value(key, list(site[key]) + [item])
    return a


def _site_empty():
    out = {k: [] for k in SITE_KEYS}
    out.update(_site_fill({}))
    return out


def _cell_keys(keys, what="cell"):
    """Keys "i,j" of whole numbers, normalised; ValueError otherwise."""
    out = []
    for k in keys:
        try:
            i, j = str(k).split(",")
            out.append("%d,%d" % (int(i), int(j)))
        except ValueError:
            raise ValueError("A %s key is two whole numbers 'i,j', not %r" % (what, k))
    return out


def _site_fill(site):
    """1.21 buildings first: the boundary cells, drawn areas and custom shapes of a site dict, checked."""
    try:
        cell = float(site.get("cell", FILL_CELL))
        if not 10.0 <= cell <= 1000.0:
            raise ValueError("cell size %g is outside 10-1000 m" % cell)
        return {"cell": cell, "cells": sorted(set(_cell_keys(site.get("cells", ())))),
                "areas": [{"id": str(r["id"]), "pts": polygon_check(r["pts"])} for r in site.get("areas", ())],
                "shapes": [{"id": str(r["id"]), "pts": [[round(float(x), 3), round(float(z), 3)] for x, z in r["pts"]]}
                           for r in site.get("shapes", ())],
                "lakes": [dict({"id": str(r["id"]), "pts": polygon_check(r["pts"]), "band": _lake_band(r.get("band", LAKE_BAND))},
                               **({"kind": r["kind"]} if r.get("kind") in ("river", "sea") else {}),  # 1.32
                               **({"beach": [[round(float(x), 2), round(float(z), 2)] for x, z in r["beach"]],
                                   "closed": bool(r.get("closed"))} if r.get("beach") else {}))  # 1.36 shores
                          for r in site.get("lakes", ())],
                "parks": [{"id": str(r["id"]), "pts": polygon_check(r["pts"]), "edge": _park_edge(r.get("edge", "street"))}
                          for r in site.get("parks", ())],
                "plan": _plan_value(site.get("plan")),
                "cuts": [{"id": str(r["id"]), "pts": _simple_ring(polygon_check(r["pts"]), "cut"), "streets": bool(r.get("streets"))}
                         for r in site.get("cuts", ())]}  # 1.34
    except (KeyError, TypeError, ValueError) as e:
        raise ValueError("Authored City Data: site boundary is not valid (%s)" % e)


def _plan_value(v):
    """1.32 Convert to Blueprint: the frozen plan {feats: [feature dicts as build() takes them], zone_cell: (gx, gz), source,
    file} checked and normalised: points become (x, y or None, z) tuples again after the JSON round trip. {} when empty."""
    if not v:
        return {}
    feats = []
    for f in v["feats"]:
        pts = [(float(p[0]), None if p[1] is None else float(p[1]), float(p[2])) for p in f["pts"]]
        feats.append(dict(id=str(f["id"]), kind=str(f["kind"]), props=dict(f.get("props") or {}), pts=pts, src=str(f.get("src", ""))))
    gx, gz = (float(x) for x in v["zone_cell"])
    return {"feats": feats, "zone_cell": (gx, gz), "source": str(v.get("source", "")), "file": str(v.get("file", ""))}


def _site(a):
    site = a.setdefault("site", _site_empty())
    for k, v in _site_empty().items():
        site.setdefault(k, v)
    return site


def _next_id(items, prefix):
    n = max([int(r["id"][len(prefix):]) for r in items if r["id"][len(prefix):].isdigit()] + [0]) + 1
    return "%s%03d" % (prefix, n)


def authored_boundary_cells(a, add=(), remove=()):
    """Blueprint Boundary: add / remove boundary cells (keys "i,j" at the site's cell size). Cells that share an edge
    form one area."""
    site = _site(a)
    add, remove = _cell_keys(add), set(_cell_keys(remove))
    site["cells"] = sorted((set(site["cells"]) | set(add)) - remove)
    return a


def authored_cell_size(a, size):
    """Blueprint Boundary: the cell size (10-1000 m; also the Grid Snap grid). Refused while cells exist: their keys
    would move."""
    size = float(size)
    if not 10.0 <= size <= 1000.0:
        raise ValueError("Cell Size is 10 to 1000 m, not %g" % size)
    site = _site(a)
    if site["cells"] and size != site["cell"]:
        raise ValueError("Remove the %d cells before changing the Cell Size" % len(site["cells"]))
    site["cell"] = size
    return a


def authored_area_add(a, pts):
    """Blueprint Boundary: add a drawn (freestyle or grid snapped) polygon to the boundary. Returns its id ba_###."""
    site = _site(a)
    q = polygon_check(pts)
    aid = _next_id(site["areas"], "ba_")
    site["areas"].append({"id": aid, "pts": q})
    return aid


def authored_area_remove(a, aid):
    site = _site(a)
    if aid not in [r["id"] for r in site["areas"]]:
        raise ValueError("Area %s no longer exists" % aid)
    site["areas"] = [r for r in site["areas"] if r["id"] != aid]
    return a


def authored_cut_add(a, pts, streets=False):
    """1.34 Blueprint Boundary, Cut: a drawn polygon takes the lots whose centre it holds out of the city (a converted grid city
    included). `streets`: the streets inside it go too (roads are clipped at its edge). Returns its id cu_###."""
    site = _site(a)
    cid = _next_id(site["cuts"], "cu_")
    site["cuts"].append({"id": cid, "pts": _simple_ring(polygon_check(pts), "cut"), "streets": bool(streets)})
    return cid


def authored_cut_remove(a, cid):
    site = _site(a)
    if cid not in [r["id"] for r in site["cuts"]]:
        raise ValueError("Cut %s no longer exists" % cid)
    site["cuts"] = [r for r in site["cuts"] if r["id"] != cid]
    return a


def authored_shape_add(a, pts):
    """Blueprint Fill: add a custom building footprint. Stored around its centroid. Returns its id bs_###."""
    site = _site(a)
    q = polygon_check(pts)
    n = len(q)
    cr = [q[i - 1][0] * q[i][1] - q[i][0] * q[i - 1][1] for i in range(n)]
    s = sum(cr) * 3.0
    cx = sum((q[i - 1][0] + q[i][0]) * cr[i] for i in range(n)) / s
    cz = sum((q[i - 1][1] + q[i][1]) * cr[i] for i in range(n)) / s
    sid = _next_id(site["shapes"], "bs_")
    site["shapes"].append({"id": sid, "pts": [[round(x - cx, 3), round(z - cz, 3)] for x, z in q]})
    return sid


def authored_shape_remove(a, sid):
    site = _site(a)
    if sid not in [r["id"] for r in site["shapes"]]:
        raise ValueError("Shape %s no longer exists" % sid)
    site["shapes"] = [r for r in site["shapes"] if r["id"] != sid]
    return a


LAKE_BAND = 25.0  # m: 1.22 the green band between a lake's water and the city
PARK_EDGES = ("street", "sidewalk")  # 1.22 a park's edge: a road runs around it, or the buildings stand behind a sidewalk


def _lake_band(v):
    v = float(v)
    if not 0.0 <= v <= 200.0:
        raise ValueError("a lake's Band is 0 to 200 m, not %g" % v)
    return v


def _park_edge(v):
    if v not in PARK_EDGES:
        raise ValueError("a park's Edge is %s, not %r" % (" or ".join(PARK_EDGES), v))
    return v


def smooth_ring(pts):
    """1.22: a closed ring smoothed into a soft curve (Chaikin corner cutting, 3 passes), its points no closer than
    2 m and at most 400 (cm-rounded, through polygon_check)."""
    q = [(float(x), float(z)) for x, z in polygon_check(pts)]
    for _ in range(3):
        q = [p for a, b in zip(q, q[1:] + q[:1])
             for p in ((.75 * a[0] + .25 * b[0], .75 * a[1] + .25 * b[1]), (.25 * a[0] + .75 * b[0], .25 * a[1] + .75 * b[1]))]
    step = max(2.0, sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(q, q[1:] + q[:1])) / 399)
    out = [q[0]]
    for p in q[1:]:
        if math.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) >= step:
            out.append(p)
    return polygon_check(out)


def _simple_ring(q, what):
    """1.22: ValueError when the closed ring q [(x, z), ...] crosses itself (its water or lawn would be wrong in 3D)."""
    A = np.asarray(q, np.float64)
    B = np.roll(A, -1, axis=0)
    n = len(A)
    i, k = np.triu_indices(n, 2)
    keep = (k - i) % n != n - 1  # neighbours share a point
    i, k = i[keep], k[keep]
    cross = lambda o, p, r: (p[:, 0] - o[:, 0]) * (r[:, 1] - o[:, 1]) - (p[:, 1] - o[:, 1]) * (r[:, 0] - o[:, 0])
    d1, d2 = cross(A[k], B[k], A[i]), cross(A[k], B[k], B[i])
    d3, d4 = cross(A[i], B[i], A[k]), cross(A[i], B[i], B[k])
    if ((d1 * d2 < 0) & (d3 * d4 < 0)).any():
        raise ValueError("The %s crosses itself: draw it without crossing its own edge" % what)
    return q


def authored_lake_add(a, pts, band=LAKE_BAND):
    """1.22 Blueprint Lakes & Parks: add a lake (its shore always smoothed) with a green band `band` m wide. Returns
    its id lk_###."""
    site = _site(a)
    lid = _next_id(site["lakes"], "lk_")
    site["lakes"].append({"id": lid, "pts": _simple_ring(smooth_ring(pts), "lake"), "band": _lake_band(band)})
    return lid


RIVER_WIDTH = 60.0  # m: 1.32 Blueprint River, across
RIVER_RUN = 400.0  # m: a river runs on this far past both ends of the line drawn, so it enters and leaves the city
SEA_REACH = 6000.0  # m: a sea stretches this far along its coast (both ways) and away from it


def _thin(pts, step):
    """The points of the polyline [(x, z), ...] no closer than `step` metres to the one before (the last always kept)."""
    out = []
    for x, z in pts:
        if not out or math.hypot(x - out[-1][0], z - out[-1][1]) >= step:
            out.append((float(x), float(z)))
    if len(out) > 1 and (out[-1][0], out[-1][1]) != (float(pts[-1][0]), float(pts[-1][1])):
        out.append((float(pts[-1][0]), float(pts[-1][1])))
    return out


def _smooth_line(q, passes):
    for _ in range(passes):
        q = q[:1] + [p for a, b in zip(q, q[1:]) for p in ((.75 * a[0] + .25 * b[0], .75 * a[1] + .25 * b[1]),
                                                          (.25 * a[0] + .75 * b[0], .25 * a[1] + .75 * b[1]))] + q[-1:]
    return q


MAX_STROKE = 400  # 1.34: most points a flattened Bezier or a simplified freehand stroke gives


def bezier_flatten(ctrl, tol=1.0):
    """1.34 Bezier roads: the polyline [(x, z), ...] of the cubic Bezier through the anchors `ctrl`, each
    (x, z, in_dx, in_dz, out_dx, out_dz) with the handles as offsets from the anchor. Segments are split until the curve is
    within `tol` metres of its chord; the result has at most MAX_STROKE points (the tolerance is relaxed when it would not).
    ValueError for fewer than two different anchors."""
    a = [tuple(float(v) for v in c[:6]) for c in ctrl]
    a = [c for i, c in enumerate(a) if i == 0 or (c[0], c[1]) != (a[i - 1][0], a[i - 1][1])]
    if len(a) < 2:
        raise ValueError("A Bezier road needs two different anchors")

    def seg(p0, p1, p2, p3, t, out, depth=0):
        d = math.hypot(p3[0] - p0[0], p3[1] - p0[1]) or 1e-9  # the controls' distance from the chord bounds the curve's
        e = max(abs((p3[0] - p0[0]) * (p0[1] - q[1]) - (p0[0] - q[0]) * (p3[1] - p0[1])) / d for q in (p1, p2))
        if depth > 12 or .75 * e <= t:
            out.append(p3)
            return
        mid = lambda u, v: ((u[0] + v[0]) / 2, (u[1] + v[1]) / 2)
        a1, b1, c1 = mid(p0, p1), mid(p1, p2), mid(p2, p3)
        a2, b2 = mid(a1, b1), mid(b1, c1)
        m = mid(a2, b2)
        seg(p0, a1, a2, m, t, out, depth + 1)
        seg(m, b2, c1, p3, t, out, depth + 1)

    t = max(float(tol), 1e-6)
    while True:
        out = [(a[0][0], a[0][1])]
        for u, v in zip(a, a[1:]):
            seg((u[0], u[1]), (u[0] + u[4], u[1] + u[5]), (v[0] + v[2], v[1] + v[3]), (v[0], v[1]), t, out)
        if len(out) <= MAX_STROKE:
            return out
        t *= 2


def freehand_simplify(pts, tol=2.0):
    """1.34 freehand roads: the stroke `pts` [(x, z), ...] reduced (Ramer-Douglas-Peucker, `tol` metres) and smoothed, the two
    ends kept, at most MAX_STROKE points. ValueError for fewer than two different points."""
    q = [(float(x), float(z)) for x, z in pts]
    q = [p for i, p in enumerate(q) if i == 0 or p != q[i - 1]]
    if len(q) < 2:
        raise ValueError("A freehand road needs two different points")

    def rdp(t):
        keep, stack = {0, len(q) - 1}, [(0, len(q) - 1)]
        while stack:
            lo, hi = stack.pop()
            (ax, az), (bx, bz) = q[lo], q[hi]
            d = math.hypot(bx - ax, bz - az)
            far, at = 0.0, None
            for i in range(lo + 1, hi):
                e = (abs((bx - ax) * (az - q[i][1]) - (ax - q[i][0]) * (bz - az)) / d if d > 1e-9
                     else math.hypot(q[i][0] - ax, q[i][1] - az))
                if e > far:
                    far, at = e, i
            if at is not None and far > t:
                keep.add(at)
                stack += [(lo, at), (at, hi)]
        return [q[i] for i in sorted(keep)]

    t = max(float(tol), 1e-6)
    while True:
        r = rdp(t)
        if len(r) * 4 <= MAX_STROKE:  # two smoothing passes make four times the points
            break
        t *= 1.5
    r = _smooth_line(r, 2) if len(r) > 2 else r
    return r[:MAX_STROKE]


def _unit(a, b):
    d = math.hypot(b[0] - a[0], b[1] - a[1]) or 1.0
    return ((b[0] - a[0]) / d, (b[1] - a[1]) / d)


def river_ring(pts, width=RIVER_WIDTH):
    """1.32 Blueprint River: the water ring [(x, z), ...] of a river drawn along `pts` (at least two points), `width` m
    across, smoothed, and running RIVER_RUN m on past both ends. ValueError when it would cross itself."""
    if not 5.0 <= float(width) <= 500.0:
        raise ValueError("a river's Width is 5 to 500 m, not %g" % float(width))
    q = _thin(pts, max(10.0, float(width) / 2))
    if len(q) < 2:
        raise ValueError("A river needs two different points")
    u0, un = _unit(q[1], q[0]), _unit(q[-2], q[-1])
    q = [(q[0][0] + u0[0] * RIVER_RUN, q[0][1] + u0[1] * RIVER_RUN)] + q + [(q[-1][0] + un[0] * RIVER_RUN, q[-1][1] + un[1] * RIVER_RUN)]
    rings = river_rings(q, float(width), smooth=2)
    if len(rings) != 1:
        raise ValueError("The river bends too sharply for %g m of width: draw a gentler course or a narrower river" % float(width))
    return polygon_check(rings[0])


def _coast(pts):
    """The coast line [(x, z), ...] of the polyline `pts`, thinned to 8 m and smoothed. ValueError for fewer than two different points."""
    q = _thin(pts, 8.0)
    if len(q) < 2:
        raise ValueError("A coast needs two different points")
    return _smooth_line(q, 2)


def sea_ring(pts, water="right"):
    """1.32 Blueprint Sea: the water ring of a sea on the `water` side (right or left, looking along the line) of the coast
    line `pts`: the coast smoothed, then straight out SEA_REACH m past both ends and SEA_REACH m away from the shore."""
    if water not in ("right", "left"):
        raise ValueError("A sea lies on the right or the left of its coast, not %r" % water)
    q = _coast(pts)
    u0, un = _unit(q[1], q[0]), _unit(q[-2], q[-1])
    a = (q[0][0] + u0[0] * SEA_REACH, q[0][1] + u0[1] * SEA_REACH)
    b = (q[-1][0] + un[0] * SEA_REACH, q[-1][1] + un[1] * SEA_REACH)
    d = _unit(a, b)
    n = (-d[1], d[0]) if water == "right" else (d[1], -d[0])  # x east, z south: looking along +x the right hand is +z
    far = lambda p: (p[0] + n[0] * SEA_REACH, p[1] + n[1] * SEA_REACH)
    return polygon_check(_simple_ring([a] + q + [b, far(b), far(a)], "sea"))


def authored_river_add(a, pts, width=RIVER_WIDTH, band=LAKE_BAND):
    """1.32 Blueprint Lakes & Parks: add a river (one lake of the river's shape, kind river) with a green band `band` m wide.
    Returns its id lk_###."""
    site = _site(a)
    lid = _next_id(site["lakes"], "lk_")
    site["lakes"].append({"id": lid, "pts": river_ring(pts, width), "band": _lake_band(band), "kind": "river"})
    return lid


def authored_sea_add(a, pts, water="right", band=0.0):
    """1.32 Blueprint Lakes & Parks: add a sea (one lake that reaches far past the city, kind sea) on the `water` side of the
    coast line `pts`. Its band is off: it would plant the whole shore. Returns its id lk_###."""
    site = _site(a)
    lid = _next_id(site["lakes"], "lk_")
    site["lakes"].append({"id": lid, "pts": sea_ring(pts, water), "band": _lake_band(band), "kind": "sea"})
    return lid


BEACH_WIDTH = 30.0  # m: 1.36 the sand of a shore, on the land side of the coast


def _crosses_ring(p, q, ring):
    """True when the segment p-q properly crosses an edge of the closed `ring`."""
    for a, b in zip(ring, ring[1:] + ring[:1]):
        d1 = (q[0] - p[0]) * (a[1] - p[1]) - (q[1] - p[1]) * (a[0] - p[0])
        d2 = (q[0] - p[0]) * (b[1] - p[1]) - (q[1] - p[1]) * (b[0] - p[0])
        d3 = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
        d4 = (b[0] - a[0]) * (q[1] - a[1]) - (b[1] - a[1]) * (q[0] - a[0])
        if d1 * d2 < 0 and d3 * d4 < 0:
            return True
    return False


def island_water(coast):
    """1.36: the water ring of a sea all round the closed `coast` ring: a 2 x SEA_REACH square round it with the island cut out,
    joined by a 0.5 m wide slit from the square's corner to the nearest coast point a straight line reaches (one simple polygon)."""
    R = SEA_REACH
    cx = sum(p[0] for p in coast) / len(coast)
    cz = sum(p[1] for p in coast) / len(coast)
    outer = [(cx - R, cz - R), (cx + R, cz - R), (cx + R, cz + R), (cx - R, cz + R)]
    a0 = outer[0]
    k = next((i for i in sorted(range(len(coast)), key=lambda i: math.hypot(coast[i][0] - a0[0], coast[i][1] - a0[1]))
              if not _crosses_ring(a0, coast[i], [tuple(p) for p in coast])), None)
    if k is None:
        raise ValueError("The shore is too twisted: no straight line reaches it from outside")
    area = lambda r: sum(r[i - 1][0] * r[i][1] - r[i][0] * r[i - 1][1] for i in range(len(r)))
    inner = [tuple(p) for p in coast]
    if area(inner) * area(outer) > 0:  # the island runs the opposite way round to the square
        inner.reverse()
        k = len(inner) - 1 - k
    inner = inner[k:] + inner[:k]  # starts at the slit
    s = (.5, 0.0)
    ring = [(outer[0][0] + s[0], outer[0][1])] + outer[1:] + [outer[0]] + inner + [(inner[0][0] + s[0], inner[0][1])]
    return polygon_check(ring)


def authored_shore_add(a, pts, water="right", beach=BEACH_WIDTH, closed=False):
    """1.36 Blueprint / viewport Shores: add a hand-drawn coast: the sea on the `water` side (right or left, looking along the
    line) of the open line `pts`, or, with `closed`, all round the island the ring `pts` makes; a sand beach `beach` m wide
    on the land side. One lake record of kind sea: `beach` is the coast line, `closed` its flag. Returns its id lk_###."""
    site = _site(a)
    lid = _next_id(site["lakes"], "lk_")
    if closed:
        coast = _simple_ring(smooth_ring(pts), "shore")
        ring, line = island_water(coast), [list(p) for p in coast]
    else:
        line = _coast(pts)
        ring, line = sea_ring(pts, water), [[round(x, 2), round(z, 2)] for x, z in line]
    site["lakes"].append({"id": lid, "pts": ring, "band": _lake_band(beach), "kind": "sea", "beach": line, "closed": bool(closed)})
    return lid


def authored_park_add(a, pts, edge="street", smooth=False):
    """1.22 Blueprint Lakes & Parks: add a park, its edge a street or a sidewalk; `smooth` (a freehand drag) rounds
    it, else it keeps the clicked corners. Returns its id pk_###."""
    site = _site(a)
    pid = _next_id(site["parks"], "pk_")
    site["parks"].append({"id": pid, "pts": _simple_ring(smooth_ring(pts) if smooth else polygon_check(pts), "park"),
                          "edge": _park_edge(edge)})
    return pid


def authored_open_remove(a, oid):
    """1.22 Blueprint Lakes & Parks: remove a lake or a park by id."""
    site = _site(a)
    if oid not in [r["id"] for r in site["lakes"] + site["parks"]]:
        raise ValueError("Lake or park %s no longer exists" % oid)
    site["lakes"] = [r for r in site["lakes"] if r["id"] != oid]
    site["parks"] = [r for r in site["parks"] if r["id"] != oid]
    return a


def authored_zone_cells(a, cells, zone):
    """Blueprint Districts: colour the 10 m zone cells `cells` with `zone` ('' clears them)."""
    if zone and zone not in ZONES:
        raise ValueError("Unknown district %r (use %s)" % (zone, ", ".join(ZONES)))
    for k in _cell_keys(cells, "zone cell"):
        if zone:
            a["zones"][k] = zone
        else:
            a["zones"].pop(k, None)
    return a


def boundary_hit(a, x, z):
    """What of the boundary lies under (x, z): ("cut", id) of the last cut there (1.34), else ("cell", "i,j"), else
    ("area", id) of the last drawn area there, else None."""
    site = a.get("site") or _site_empty()
    for r in reversed(site.get("cuts", ())):
        if _inside(r["pts"], [x], [z])[0]:
            return ("cut", r["id"])
    c = site.get("cell", FILL_CELL)
    k = "%d,%d" % (math.floor(x / c), math.floor(z / c))
    if k in site.get("cells", ()):
        return ("cell", k)
    for r in reversed(site.get("areas", ())):
        if _inside(r["pts"], [x], [z])[0]:
            return ("area", r["id"])
    return None


def shot_prim_name(name):
    """The prim name of a Site camera: /World/Cameras/Shot_<name>, letters and digits kept."""
    return "Shot_" + "".join(ch if ch.isalnum() else "_" for ch in str(name))


def camera_item(a, x0, z0, x1, z1, height, look, focal):
    """1.22 Blueprint Cameras: the Site camera of a drag on the map, from where it stands (x0, z0) at `height` m to what
    it looks at (x1, z1) at `look` m, `focal` mm; named shot_01, shot_02, ... (the first free name). ValueError for a
    click (under 1 m) or a focal length not above 0."""
    if math.hypot(x1 - x0, z1 - z0) < 1.0:
        raise ValueError("Drag from the camera to what it looks at")
    if not focal > 0:
        raise ValueError("A focal length must be above 0 mm")
    used = {c["name"] for c in (a.get("site") or _site_empty())["cameras"]}
    name = next("shot_%02d" % k for k in range(1, len(used) + 2) if "shot_%02d" % k not in used)
    return {"name": name, "pos": [float(x0), float(height), float(z0)], "target": [float(x1), float(look), float(z1)],
            "focal": float(focal)}


def authored_camera_remove(a, name):
    """1.22 Blueprint Cameras: remove the Site camera `name`."""
    site = a.setdefault("site", _site_empty())
    if name not in [c["name"] for c in site["cameras"]]:
        raise ValueError("Camera %s no longer exists" % name)
    site["cameras"] = [c for c in site["cameras"] if c["name"] != name]
    return a


def authored_palette(a, key, tags=(), assets=(), style=""):
    """1.23 Assign Palettes: which assets may build in a district colour (key zone:<zone>) or along a street
    (road:<road id>), by tag and / or asset name (its file name without extension), and the Region style there. All
    empty removes the palette. A street palette wins over its district's for the lots facing that street. Returns key."""
    kind, _, v = str(key).partition(":")
    if not v or kind not in ("zone", "road") or kind == "zone" and v not in ZONES:
        raise ValueError("A palette is for a district (zone:<%s>) or a street (road:<id>), not %r" % ("|".join(ZONES), key))
    if (isinstance(tags, str) or isinstance(assets, str)
            or not all(isinstance(t, str) and t.strip() for t in list(tags) + list(assets))):
        raise ValueError("Palette %s: tags and assets are lists of names" % key)
    if style and style not in REGIONS:
        raise ValueError("Palette %s: unknown style %r (use %s)" % (key, style, ", ".join(REGIONS)))
    p = {"tags": sorted({t.strip().lower() for t in tags}), "assets": sorted({s.strip().lower() for s in assets}),
         "style": style or ""}
    pal = a.setdefault("palettes", {})
    if p["tags"] or p["assets"] or p["style"]:
        pal[key] = p
    else:
        pal.pop(key, None)
    return key


def asset_stem(m):
    """The name a palette uses for a model: its file name without extension, lower case."""
    return os.path.splitext(os.path.basename(m["file"]))[0].lower()


def palette_pool(models, p):
    """1.23: indices of the models palette p allows: an asset it names, or one with one of its tags."""
    tags, names = set(p["tags"]), set(p["assets"])
    return [i for i, m in enumerate(models) if asset_stem(m) in names or tags & set(m.get("tags", ()))]


def fit_view(m):
    """1.23 Blueprint Assets: a model as it stands on a lot. A side entrance (door on +X) is turned a quarter (turn,
    radians, added to the yaw) so the door faces the street: its depth runs along the street. A frontage replaces the
    width it takes along the street."""
    w, d = (m["d"], m["w"]) if m.get("entrance") == "side" else (m["w"], m["d"])
    w = float(m.get("frontage") or w)
    if not m.get("frontage") and m.get("entrance") != "side":
        return m
    return dict(m, w=w, d=d, lw=math.log(w), ld=math.log(d), turn=-math.pi / 2 if m.get("entrance") == "side" else 0.0)


def palette_pick(l, models, idx, seed, fill, label):
    """1.23 Populate: the asset of lot l (id, w, d, h; corner True on a corner lot) among models[idx] (a palette's pool,
    `label` names it) and why: (index into models or None, stretched, [reasons]). Corner assets go first on a corner lot
    and stand on no other lot unless the pool has nothing else. The best fit at the model's own proportions (_fit, on
    fit_view: frontage, side entrance); else, with `fill` (Fill Unfitted Lots), the closest proportions stretched to
    the lot; else None: no palette asset fits."""
    if not idx:
        return None, False, ["the %s palette allows no asset this city has" % label]
    cor = [i for i in idx if models[i].get("corner")]
    rest = [i for i in idx if not models[i].get("corner")]
    sets = [cor, rest] if l.get("corner") and cor else [rest or idx]
    pre = ["corner lot: the corner assets first"] if l.get("corner") and cor else []
    for ids in sets:
        if not ids:
            continue
        sub = [fit_view(models[i]) for i in ids]
        r = _fit(sub, ("palette", label, tuple((m["name"], m["w"], m["d"]) for m in sub)), l, seed)  # a new frontage refits
        if r is not None:
            m = sub[r]
            s = min(l["w"] / m["w"], l["d"] / m["d"])
            return ids[r], False, pre + ["%s palette: %s" % (label, asset_stem(m))] + (
                ["side entrance: turned to face the street"] if m.get("turn") else []) + [
                "frontage %.0f m, the asset %.0f m along the street (scale %.2f)" % (l["w"], m["w"], s),
                "height %.0f m, the asset %.0f m at that scale" % (l["h"], m["h"] * s)]
    ids = next(s_ for s_ in sets if s_)
    sub = [fit_view(models[i]) for i in ids]
    if fill:
        cost = sorted((abs(math.log(l["w"] / m["w"] * m["h"] / l["h"])) + abs(math.log(l["d"] / m["d"] * m["h"] / l["h"])), k)
                      for k, m in enumerate(sub))
        near = [k for e, k in cost if e < cost[0][0] + .15][:3]
        k = near[int(_rand(seed, "fill" + l["id"]) * len(near))]
        return ids[k], True, pre + ["%s palette: %s" % (label, asset_stem(sub[k])),
                                    "no asset fits at its own proportions: stretched to %.0f x %.0f m, %.0f m tall (Fill "
                                    "Unfitted Lots)" % (l["w"], l["d"], l["h"])]
    ws = [fit_view(models[i])["w"] for i in idx]
    return None, False, ["no %s asset fits a %.0f m wide, %.0f m deep, %.0f m tall lot (assets %.0f-%.0f m wide)"
                         % (label, l["w"], l["d"], l["h"], min(ws), max(ws))]


def authored_remove_road(a, rid):
    """Delete a road: an authored one is forgotten, a road of the plan is suppressed (kept in roads_removed). A drawn
    road (ar_) that no longer exists raises ValueError: suppressing its id would hide the next road given that id."""
    before = len(a["roads"])
    a["roads"] = [r for r in a["roads"] if r["id"] != rid]
    if len(a["roads"]) == before:
        if rid.startswith("ar_"):
            raise ValueError("Road %s no longer exists" % rid)
        a["roads_removed"] = sorted(set(a["roads_removed"]) | {rid})
    return a


def authored_info(node):
    """Read-out of the Interactive Mode: what is authored, in words."""
    try:
        a = authored_load(node.evalParm("authored"))
    except ValueError as e:
        return str(e)
    return authored_summary(a)


def authored_summary(a):
    out = ("%d zone cells, %d districts, %d density cells, %d height cells, %d style cells, %d regenerated cells, "
           "%d sculpted cells, %d stamped, %d overridden, %d demolished, %d locked, %d roads drawn, %d removed"
           % (len(a["zones"]), len(a["districts"]), len(a["density"]), len(a["height"]), len(a["styles"]), len(a["reseed"]),
              len(a["ground"]), len(a["stamps"]), len(a["overrides"]), len(a["demolished"]), len(a["locked"]), len(a["roads"]),
              len(a["roads_removed"])))
    s = a.get("site", {})
    if s.get("cells") or s.get("areas") or s.get("shapes"):
        out += ", boundary: %d cells, %d areas, %d shapes" % (len(s["cells"]), len(s["areas"]), len(s["shapes"]))
    if any(s.get(k) for k in SITE_KEYS):
        out += ", site: %s, %d water, %d protected, %d entries, %d cameras" % (
            "boundary" if s["boundary"] else "no boundary", len(s["water"]), len(s["protected"]), len(s["entries"]), len(s["cameras"]))
    if a.get("road_edits"):
        out += ", %d plan roads edited" % len(a["road_edits"])
    return out


# ---------------------------------------------------------------- Blueprint (1.21): workflow state and proposals
BLUEPRINT_STEPS = ("boundary", "fill", "districts", "roads", "open", "cameras",  # the window's steps, in order (roads to cameras: 1.22)
                   "dress", "lookdev",  # 1.23 Build, 1.24 Lookdev
                   "publish",  # 1.25
                   "demolish")  # 1.36: click anything to take it out
# 1.27: steps retired (their jobs: the Interactive tools, the Asset Library, Deploy); a scene saved on one opens the next
RETIRED_STEPS = {"edit": "cameras", "assets": "dress", "palettes": "dress", "populate": "dress"}
BLUEPRINT_ROADS = {"highway": dict(cls="primary", w=30.0, kind="highway"),  # 1.22 4 Roads: what each road type commits
                   "road": dict(cls="residential", w=12.0, kind=""),
                   "rail": dict(cls="secondary", w=4.4, kind="rail")}  # 1.37: a ballast bed 4.4 m wide
PROGRESS = ("planned", "massing", "populated", "art_directed", "dressed", "lookdev", "final")
PROPOSAL_KINDS = ("road", "district", "site", "site_add", "road_edit", "remove_road", "cells", "cell_size", "area_add",
                  "area_remove", "shape_add", "shape_remove", "zone_cells", "lake_add", "park_add", "open_remove",
                  "override", "mark", "forget", "camera_remove", "palette", "dress", "lookdev",
                  "river_add", "sea_add", "cut_add", "cut_remove", "shore_add", "bridge_add", "interchange_add", "remove_assets")  # 1.32; 1.34 cuts; 1.36 shores, bridges, Demolish
_BP_DEFAULT = dict(rev=0, stage="boundary", live=True, proposals=[], progress={}, review=[])  # review: 1.25


def blueprint_load(text):
    """The Blueprint workflow state of a JSON string (the `blueprint` parm): rev, stage, live, proposals, progress."""
    try:
        b = json.loads(text) if text and text.strip() else {}
    except ValueError as e:
        raise ValueError("Blueprint Data is not valid JSON: %s" % e)
    if not isinstance(b, dict) or set(b) - set(_BP_DEFAULT):
        raise ValueError("Blueprint Data keys are %s" % ", ".join(_BP_DEFAULT))
    stage = b.get("stage", "boundary")
    stage = "boundary" if stage in ("site", "structure", "build") else stage  # saved by the first 1.21 window
    stage = RETIRED_STEPS.get(stage, stage)
    out = dict(rev=int(b.get("rev", 0)), stage=stage, live=bool(b.get("live", True)),
               proposals=[], progress=dict(b.get("progress", {})), review=sorted(set(b.get("review", []))))
    if out["stage"] not in BLUEPRINT_STEPS or out["rev"] < 0:
        raise ValueError("Blueprint Data: stage must be one of %s and rev 0 or above" % ", ".join(BLUEPRINT_STEPS))
    if set(out["review"]) - set(ZONES):
        raise ValueError("Blueprint Data: review lists districts (%s)" % ", ".join(ZONES))
    bad = sorted(set(out["progress"].values()) - set(PROGRESS))
    if bad:
        raise ValueError("Blueprint Data: unknown progress %s (use %s)" % (", ".join(bad), ", ".join(PROGRESS)))
    for p in b.get("proposals", ()):
        _proposal_check(p.get("kind"), p.get("data", {}))
        out["proposals"].append({"id": str(p["id"]), "kind": p["kind"], "data": json.loads(json.dumps(p["data"]))})
    return out


def blueprint_progress(b, zone, value):
    """1.23: the progress of district colour `zone` (ZONES) in the Blueprint state b: one of PROGRESS, or '' to clear
    it. It travels with the publish (1.25). Returns b."""
    if zone not in ZONES:
        raise ValueError("Unknown district %r (use %s)" % (zone, ", ".join(ZONES)))
    if value and value not in PROGRESS:
        raise ValueError("Unknown progress %r (use %s)" % (value, ", ".join(PROGRESS)))
    if value:
        b["progress"][zone] = value
    else:
        b["progress"].pop(zone, None)
    b["review"] = [z for z in b.get("review", []) if z != zone]  # 1.25: set again = reviewed
    return b


def blueprint_review(b, impact):
    """1.25: after accepting proposals with `impact` (lot_impact), each district whose lots changed drops one progress
    step (when it has one beyond planned) and is listed in b["review"] until its progress is set again. Returns the
    districts marked."""
    out = []
    for z, n in sorted(((impact or {}).get("by_zone") or {}).items()):
        cur = b["progress"].get(z)
        if n and cur and cur != PROGRESS[0]:
            b["progress"][z] = PROGRESS[PROGRESS.index(cur) - 1]
            out.append(z)
    b["review"] = sorted(set(b.get("review", [])) | set(out))
    return out


def blueprint_dump(b):
    """Canonical JSON of the Blueprint state; '' while it equals the defaults."""
    return "" if b == _BP_DEFAULT else json.dumps(b, sort_keys=True, separators=(",", ":"))


def _apply_proposal(a, kind, data):
    fn = {"road": authored_add_road, "district": authored_add_district, "site": authored_site_set,
          "site_add": authored_site_add, "road_edit": authored_edit_road, "remove_road": authored_remove_road,
          "cells": authored_boundary_cells, "cell_size": authored_cell_size, "area_add": authored_area_add,
          "area_remove": authored_area_remove, "shape_add": authored_shape_add, "shape_remove": authored_shape_remove,
          "zone_cells": authored_zone_cells, "lake_add": authored_lake_add, "park_add": authored_park_add,
          "open_remove": authored_open_remove, "override": authored_override, "mark": authored_mark,
          "forget": authored_forget, "camera_remove": authored_camera_remove, "palette": authored_palette,
          "dress": authored_dress, "lookdev": _lookdev_edit,
          "river_add": authored_river_add, "sea_add": authored_sea_add, "shore_add": authored_shore_add,
          "bridge_add": authored_bridge_add, "interchange_add": authored_interchange_add, "remove_assets": authored_remove_assets,
          "cut_add": authored_cut_add, "cut_remove": authored_cut_remove}.get(kind)
    if kind in ("override", "mark", "forget"):
        _ids(data.get("ids"))
    if fn is None:
        raise ValueError("Unknown proposal kind %r (use %s)" % (kind, ", ".join(PROPOSAL_KINDS)))
    try:
        return fn(a, **data)
    except TypeError as e:  # a missing or unknown argument
        raise ValueError("Proposal %s: %s" % (kind, e))


def _proposal_check(kind, data):
    """Raise ValueError unless `data` is a valid proposal of `kind`. Edits of existing roads are checked for their
    values only: whether the road still exists is known when the proposal is applied."""
    if kind in ("road_edit", "remove_road"):
        if not isinstance(data.get("rid"), str) or not data["rid"]:
            raise ValueError("Proposal %s needs a road id (rid)" % kind)
        rest = {k: v for k, v in data.items() if k != "rid"}
        if kind == "remove_road" and rest:
            raise ValueError("Proposal remove_road takes only rid")
        if "pts" in rest:
            _road_pts(rest.pop("pts"))
        _road_props(rest, "road %s" % data["rid"])
        return
    if kind in ("area_remove", "shape_remove", "open_remove", "camera_remove", "cut_remove"):  # whether it still exists is known on Accept
        key = {"area_remove": "aid", "shape_remove": "sid", "open_remove": "oid", "camera_remove": "name", "cut_remove": "cid"}[kind]
        if set(data) != {key} or not isinstance(data[key], str) or not data[key]:
            raise ValueError("Proposal %s takes only %s, an id" % (kind, key))
        return
    _apply_proposal(authored_load(""), kind, data)


def blueprint_propose(b, kind, data):
    """Add a pending proposal (drawn dashed, applied on Accept). `data`: the keyword arguments of the authored call of
    `kind` (road: authored_add_road, district: authored_add_district, site: authored_site_set, site_add:
    authored_site_add, road_edit:
    authored_edit_road, remove_road: authored_remove_road). Returns its id."""
    _proposal_check(kind, data)
    n = max([int(p["id"][3:]) for p in b["proposals"] if p["id"][3:].isdigit()] + [0]) + 1
    pid = "bp_%03d" % n
    b["proposals"].append({"id": pid, "kind": kind, "data": json.loads(json.dumps(data))})
    return pid


def blueprint_update(b, pid, data):
    """Replace the data of a pending proposal (a moved vertex of a dashed street)."""
    for p in b["proposals"]:
        if p["id"] == pid:
            _proposal_check(p["kind"], data)
            p["data"] = json.loads(json.dumps(data))
            return
    raise ValueError("No pending proposal %s" % pid)


def blueprint_apply(a, proposals):
    """Apply proposals to the authored data `a` in order. One that fails (its road was deleted) is skipped.
    Returns (applied ids, messages)."""
    done, msgs = [], []
    for p in proposals:
        try:
            _apply_proposal(a, p["kind"], p["data"])
            done.append(p["id"])
        except ValueError as e:
            msgs.append("%s (%s) skipped: %s" % (p["id"], p["kind"], e))
    return done, msgs


def blueprint_accept(b, a, ids=None):
    """Accept the listed (default: all) proposals: applied to `a`, removed from `b`; rev rises when any applied."""
    sel = [p for p in b["proposals"] if ids is None or p["id"] in ids]
    done, msgs = blueprint_apply(a, sel)
    b["proposals"] = [p for p in b["proposals"] if p not in sel]
    if done:
        b["rev"] += 1
    return done, msgs


def blueprint_reject(b, ids=None):
    """Drop the listed (default: all) proposals. Returns their ids."""
    gone = [p["id"] for p in b["proposals"] if ids is None or p["id"] in ids]
    b["proposals"] = [p for p in b["proposals"] if p["id"] not in gone]
    return gone


def _clip_polyline(pts, ring):
    """Pieces of the polyline [(x, z), ...] inside the polygon `ring`. A piece running along the edge is dropped."""
    R = np.array(ring + ring[:1], np.float64)
    E0, ED = R[:-1], R[1:] - R[:-1]
    pieces, cur = [], []
    for a, b in zip(pts, pts[1:]):
        a, b = np.array(a, np.float64), np.array(b, np.float64)
        d = b - a
        den = d[0] * ED[:, 1] - d[1] * ED[:, 0]
        ok = np.abs(den) > 1e-12
        w = E0 - a
        t = np.where(ok, (w[:, 0] * ED[:, 1] - w[:, 1] * ED[:, 0]) / np.where(ok, den, 1), -1)
        u = np.where(ok, (w[:, 0] * d[1] - w[:, 1] * d[0]) / np.where(ok, den, 1), -1)
        ts = sorted({0.0, 1.0} | {float(x) for x in t[ok & (t > 0) & (t < 1) & (u >= 0) & (u <= 1)]})
        for t0, t1 in zip(ts, ts[1:]):
            p0, p1, mid = a + d * t0, a + d * t1, a + d * (t0 + t1) / 2
            seg_d = np.hypot(*(E0 + ED * np.clip(((mid - E0) * ED).sum(1) / (ED * ED).sum(1), 0, 1)[:, None] - mid).T).min()
            if _inside(ring, np.array([mid[0]]), np.array([mid[1]]))[0] and seg_d > .5:
                if not cur or np.hypot(*(np.array(cur[-1]) - p0)) > 1e-6:
                    if len(cur) > 1:
                        pieces.append(cur)
                    cur = [tuple(p0)]
                cur.append(tuple(p1))
            elif len(cur) > 1:
                pieces.append(cur)
                cur = []
            else:
                cur = []
    if len(cur) > 1:
        pieces.append(cur)
    return pieces


def propose_streets(area, pattern="grid", block=(120.0, 80.0), seed=1):
    """Blueprint Structure > Propose: local streets of a street pattern (street_plan) over the area's bounding box,
    clipped to the polygon `area` [(x, z), ...]. Streets along its edge and pieces under 5 m are dropped.
    Returns [[(x, z), ...], ...] rounded to cm."""
    ring = [tuple(p) for p in polygon_check(area)]
    xs, zs = [p[0] for p in ring], [p[1] for p in ring]
    x0, z1 = min(xs), max(zs)
    # 2 cm wider: the plan's far streets stop 1 cm short of its size, so they cross the edge and end on it
    plan = street_plan(pattern, max(xs) - x0 + .02, z1 - min(zs) + .02, float(block[0]), float(block[1]), seed=seed)
    out = []
    for f in plan:
        if f["kind"] != "road":
            continue
        for piece in _clip_polyline([(x + x0, z + z1) for x, _, z in f["pts"]], ring):
            q = [(round(float(x), 2), round(float(z), 2)) for x, z in piece]
            if sum(math.hypot(q[i + 1][0] - q[i][0], q[i + 1][1] - q[i][1]) for i in range(len(q) - 1)) >= 5:
                out.append(q)
    return out


BLUEPRINT_SEL = {}  # city root -> {kind: lot | road | district, id, serial}: the selection shared by the map and the viewport


def select_linked(root, kind, id_):
    """Select on the Blueprint map and in the viewport (Inspect) at once: both read BLUEPRINT_SEL and follow its serial.
    kind None clears the selection."""
    old = BLUEPRINT_SEL.get(root.rstrip("/"), {})
    BLUEPRINT_SEL[root.rstrip("/")] = {"kind": kind, "id": id_, "serial": old.get("serial", 0) + 1}
    return BLUEPRINT_SEL[root.rstrip("/")]["serial"]


def road_snap_arrays(roads):
    """Snap data of the lot index roads (moved from the 1.15 viewer state, 1.21): segment starts sa and ends sb (n, 2),
    the road index of each segment sr, its street's full width sw, and the snap points sv (street ends, junctions)."""
    sa, sb, sr, count, ends = [], [], [], {}, set()
    for k, r in enumerate(roads):
        pts = r[1]
        for a, b in zip(pts, pts[1:]):
            sa.append(a)
            sb.append(b)
            sr.append(k)
        for q in pts:
            kq = (round(q[0], 2), round(q[1], 2))
            count[kq] = count.get(kq, 0) + 1
        ends.update({(round(q[0], 2), round(q[1], 2)) for q in (pts[0], pts[-1])})
    sw = np.array([roads[k][2] for k in sr], np.float64)
    sv = np.array(sorted(k for k, n in count.items() if n > 1 or k in ends), np.float64).reshape(-1, 2)
    return np.array(sa, np.float64).reshape(-1, 2), np.array(sb, np.float64).reshape(-1, 2), sr, sw, sv


def snap_plan_point(arrays, x, z, dist, extra=()):
    """Where a click at (x, z) lands (Road Draw, Blueprint Draw): the nearest street end, junction or `extra` point
    within `dist` ('point'), else the nearest point of a street within `dist` ('street'), else (x, z) itself (None).
    `arrays`: road_snap_arrays(). Returns (x, z, kind)."""
    sa, sb, _, _, sv = arrays
    p = np.array((x, z), np.float64)
    verts = np.vstack([sv, np.array(extra, np.float64).reshape(-1, 2)]) if len(extra) else sv
    if len(verts):
        d = np.linalg.norm(verts - p, axis=1)
        i = int(np.argmin(d))
        if d[i] <= dist:
            return float(verts[i][0]), float(verts[i][1]), "point"
    if len(sa):
        sd = sb - sa
        t = np.clip(((p - sa) * sd).sum(1) / np.maximum((sd * sd).sum(1), 1e-12), 0, 1)
        q = sa + t[:, None] * sd
        d = np.linalg.norm(q - p, axis=1)
        i = int(np.argmin(d))
        if d[i] <= dist:
            return float(q[i][0]), float(q[i][1]), "street"
    return float(x), float(z), None


def blueprint_layers(ix, a, b, sel=None):
    """What the Blueprint map draws (plain lists, world x / z): boundary, water, protected [ring]; districts [(id, zone,
    ring)]; roads [(id, polyline, width, name, level, authored, kind)]; lots [(id, 4 corners, 'massing' | 'gone')];
    marks [(id, 4 corners, 'override' | 'locked')] of hand-edited buildings (1.22); nofit [(id, 4 corners)] of the
    lots no palette asset fits (1.23);
    proposals [(pid, kind, polyline or ring)]; entries [(name, x, z)]; cameras [(name, pos, target, focal)]; selection: the
    item of sel = (kind, id) or None; bounds (xmin, zmin, xmax, zmax)."""
    ix = ix or dict(ids=[], c=np.zeros((0, 2)), t=np.zeros((0, 2)), wd=np.zeros((0, 2)), gone=np.zeros(0, bool), roads=[])
    site = a.get("site") or _site_empty()
    c, t, wd = (np.asarray(ix[k], np.float64).reshape(-1, 2) for k in ("c", "t", "wd"))
    n = np.c_[-t[:, 1], t[:, 0]]
    hw, hd = t * wd[:, :1] / 2, n * wd[:, 1:] / 2
    quads = np.stack([c - hw - hd, c + hw - hd, c + hw + hd, c - hw + hd], 1).round(2).tolist()
    zones = ix.get("zone") or [""] * len(ix["ids"])
    ring = ix.get("ring") or {}  # 1.32: a footprint building is drawn with its own outline
    lots = [(i, [[round(x, 2), round(z, 2)] for x, z in ring[i]] if i in ring else q, "gone" if g else z or "plain")
            for i, q, g, z in zip(ix["ids"], quads, np.asarray(ix["gone"]).tolist(), zones)]
    cs = site.get("cell", FILL_CELL)

    def quad(k, s):  # the square of cell key "i,j" at size s
        i, j = (int(v) for v in k.split(","))
        return [[i * s, j * s], [(i + 1) * s, j * s], [(i + 1) * s, (j + 1) * s], [i * s, (j + 1) * s]]
    roads = [(r[0], [list(p) for p in r[1]], float(r[2]), r[4] if len(r) > 4 else "", r[5] if len(r) > 5 else 0.0, bool(r[3]),
              r[6] if len(r) > 6 else "") for r in ix["roads"]]
    rmap = {r[0]: r[1] for r in roads}
    qmap = {lot[0]: lot[1] for lot in lots}
    props = []
    for p in b["proposals"]:
        d = p["data"]
        if p["kind"] in ("override", "mark", "forget"):  # 1.22 6 Buildings: the buildings a pending edit touches
            props += [(p["id"], "lot_edit", qmap[i]) for i in d["ids"] if i in qmap]
        elif p["kind"] in ("road", "district"):
            props.append((p["id"], p["kind"], d["pts"]))
        elif p["kind"] in ("road_edit", "remove_road"):
            props.append((p["id"], p["kind"], d.get("pts") or rmap.get(d["rid"], [])))
        elif p["kind"] == "cells":  # 1.21 buildings first: pending cells and colours drawn as their squares
            props += [(p["id"], "cells", quad(k, cs)) for k in d.get("add", ())]
        elif p["kind"] == "zone_cells":
            props += [(p["id"], "zone_cells", quad(k, AUTHORED_CELL)) for k in d["cells"]]
        elif p["kind"] in ("area_add", "shape_add", "lake_add", "park_add", "cut_add"):
            props.append((p["id"], p["kind"], d["pts"]))
        elif p["kind"] == "river_add":  # 1.32: the water the line will make, drawn as a lake
            props.append((p["id"], "lake_add", river_ring(d["pts"], d.get("width", RIVER_WIDTH))))
        elif p["kind"] == "sea_add":
            props.append((p["id"], "lake_add", sea_ring(d["pts"], d.get("water", "right"))))
        elif p["kind"] == "bridge_add":  # 1.36: the bridge's line
            props.append((p["id"], "road", [list(q) for q in _road_pts(d["pts"])]))
        elif p["kind"] == "interchange_add":  # 1.36: its roads, turned and moved to the click
            cs_, sn_ = math.cos(float(d.get("yaw", 0.0))), math.sin(float(d.get("yaw", 0.0)))
            props += [(p["id"], "road", [[d["x"] + q[0] * cs_ - q[1] * sn_, d["z"] + q[0] * sn_ + q[1] * cs_] for q in r_["pts"]])
                      for r_ in interchange_roads(d.get("kind", "cloverleaf"), d.get("h", BRIDGE_H))]
        elif p["kind"] == "shore_add":  # 1.36: the beach's coast line (an island's ring when closed)
            props.append((p["id"], "lake_add" if d.get("closed") else "shore", smooth_ring(d["pts"]) if d.get("closed") else _coast(d["pts"])))
        elif p["kind"] not in ("site", "site_add"):  # cell_size, area_remove, shape_remove: nothing to draw
            continue
        elif d["key"] == "cameras" and p["kind"] == "site_add":  # 1.22 7 Cameras: where it stands and looks
            props.append((p["id"], "camera", [[float(d["item"]["pos"][0]), float(d["item"]["pos"][2])],
                                              [float(d["item"]["target"][0]), float(d["item"]["target"][2])]]))
        elif d["key"] == "boundary":
            props.append((p["id"], "site", d["value"]))
        elif d["key"] in ("water", "protected"):
            items = [d["item"]] if p["kind"] == "site_add" else d["value"]
            props += [(p["id"], "site", w["pts"] if d["key"] == "water" else w) for w in items]
    L = dict(boundary=[site["boundary"]] if site["boundary"] else [], water=[w["pts"] for w in site["water"]],
             protected=list(site["protected"]), districts=[(d["id"], d["zone"], d["pts"]) for d in a.get("districts", ())],
             roads=roads, lots=lots, proposals=props, entries=[(e["name"], e["x"], e["z"]) for e in site["entries"]],
             cameras=[(cm["name"], cm["pos"], cm["target"], cm["focal"]) for cm in site["cameras"]], selection=None,
             cells=[(k, quad(k, cs)) for k in site.get("cells", ())], areas=[(r["id"], r["pts"]) for r in site.get("areas", ())],
             shapes=[(r["id"], r["pts"]) for r in site.get("shapes", ())], grid=cs,
             cuts=[(r["id"], r["pts"], bool(r.get("streets"))) for r in site.get("cuts", ())],  # 1.34: taken out of the city
             gwater=[[[round(x, 1), round(z, 1)] for x, z in r] for r in (ix.get("water") or ())],  # 1.32: the water of a map
             lakes=[(r["id"], r["pts"], 0.0 if r.get("beach") else r["band"]) for r in site.get("lakes", ())],  # 1.22 Lakes & Parks
             beaches=[(r["id"], r["beach"], bool(r.get("closed")), r["band"]) for r in site.get("lakes", ()) if r.get("beach")],  # 1.36
             parks=[(r["id"], r["pts"], r["edge"]) for r in site.get("parks", ())],
             marks=[(i, qmap[i], "locked" if i in a.get("locked", {}) else "override")  # 1.22: hand-edited buildings
                    for i in sorted(set(a.get("locked", {})) | set(a.get("overrides", {}))) if i in qmap],
             nofit=[(i, qmap[i]) for i, p in sorted((ix.get("pick") or {}).items()) if p[3] and i in qmap])  # 1.23
    if sel:
        L["selection"] = next((it for it in L.get({"road": "roads", "lot": "lots", "district": "districts"}.get(sel[0], ""), ())
                               if it[0] == sel[1]), None)
    xs = [c[:, 0].min(), c[:, 0].max()] if len(c) else []
    zs = [c[:, 1].min(), c[:, 1].max()] if len(c) else []
    seas = {r["id"] for r in site.get("lakes", ()) if r.get("kind") == "sea"}  # 1.32: a sea reaches km away: not in the view's fit
    for ring in (L["boundary"] + L["water"] + [r[1] for r in roads] + [d[2] for d in L["districts"]] + [q for _, q in L["cells"]]
                 + [r[1] for r in L["areas"]] + [r[1] for r in L["lakes"] if r[0] not in seas] + [r[1] for r in L["parks"]]
                 + [[(c[1][0], c[1][2])] for c in L["cameras"]]):  # 1.22: where the cameras stand
        xs += [p[0] for p in ring]
        zs += [p[1] for p in ring]
    L["bounds"] = (float(min(xs)), float(min(zs)), float(max(xs)), float(max(zs))) if xs else (-100.0, -100.0, 100.0, 100.0)
    return L


def lot_cells(ix, ids, cell=AUTHORED_CELL):
    """Blueprint Districts: keys of the `cell` cells (default the 10 m zone cells) that the footprints of the lots `ids`
    overlap, so a colour stays on the ground under them through a refill."""
    out, rows = set(), {i: k for k, i in enumerate(ix["ids"])}
    for i in ids:
        k = rows.get(i)
        if k is None:
            continue
        c, t, (w, d) = ix["c"][k], ix["t"][k], ix["wd"][k]
        box = _corners((float(c[0]), float(c[1])), (float(t[0]), float(t[1])), float(w), float(d))
        out.add("%d,%d" % (math.floor(c[0] / cell), math.floor(c[1] / cell)))
        for a in range(math.floor(min(q[0] for q in box) / cell), math.floor(max(q[0] for q in box) / cell) + 1):
            for b in range(math.floor(min(q[1] for q in box) / cell), math.floor(max(q[1] for q in box) / cell) + 1):
                e = 1e-6 * cell  # shrunk a hair: a cell that only touches the footprint is not under it
                sq = [(a * cell + e, b * cell + e), ((a + 1) * cell - e, b * cell + e), ((a + 1) * cell - e, (b + 1) * cell - e),
                      (a * cell + e, (b + 1) * cell - e)]
                if _overlap(box, sq):
                    out.add("%d,%d" % (a, b))
    return sorted(out)


STREET_PATHS = (("paint", "/Transport/Paint"), ("lights", "/Dressing/StreetLights"), ("furniture", "/Dressing/Furniture"),
                ("trees", "/Dressing/StreetTrees"), ("vehicles", "/Dressing/Vehicles"), ("people", "/Dressing/People"),
                ("roaddetail", "/Transport/Details"), ("utilities", "/Dressing/Utilities"), ("signals", "/Dressing/Signals"),
                ("weathering", "/Transport/Weathering"), ("micro", "/Dressing/Micro"),
                ("promenade", "/Dressing/Promenade"))  # the street layers under a tile, by the layer names of the street cache


# 1.37 ID AOVs: every instance carries four integer primvars (vertex interpolation, one value per instance) that Karma writes as
# AOVs: mp_building (1 + the lot's row in the Blueprint index, 0 = not a building), mp_district (1 + index in ZONES),
# mp_category (1 + index in AOV_CATEGORIES: the Asset Library's categories), mp_type (1 + index in AOV_TYPES). 0 = none.
AOV_VARS = ("building", "district", "category", "type")
AOV_CATEGORIES = tuple(z.title() for z in ZONES) + ("Street Dressing", "Other")
AOV_TYPES = ("tower", "office", "block", "house", "factory", "barn") + STREET_KINDS + tuple(
    t_ for t_ in ("shrub", "flower", "grass", "rock", "hedge") if t_ not in STREET_KINDS)  # 1.37: the Vegetation types after the old ones
AOV_FAMILY_TYPE = {"setback": "office"}  # a lot's family is its type, but the Library calls a setback an office
AOV_STREET = {"StreetLights": "light", "Furniture": "bench", "StreetTrees": "tree", "Vehicles": "car", "People": "person",
              "Utilities": "props", "Signals": "light", "Micro": "props", "Promenade": "props", "Details": "props",
              "Weathering": "props", "Trees": "tree", "Props": "props"}  # instancer name -> Street Dressing type


def aov_codes(root, ids, name):
    """1.37: (building, district, category, type) int arrays, one value per instance id of an instancer named `name` under
    the city at `root`. A building (or a piece of one: <id>_w03, <id>_sign) takes its lot's district and family; a street
    layer its Street Dressing type; anything else is category Other."""
    ix = LOTS.get(root) or {}
    rows, zone, fam = ix.get("row", {}), ix.get("zone", ()), ix.get("fam", ())
    cat_street, cat_other = AOV_CATEGORIES.index("Street Dressing") + 1, len(AOV_CATEGORIES)
    sty = AOV_STREET.get(name)
    street = (cat_street, AOV_TYPES.index(sty) + 1) if sty in AOV_TYPES else None
    vty = (_LOT_CACHE.get("veg_types") or {}).get(name[4:]) if name.startswith("Veg_") else None  # 1.37: a Vegetation layer
    if vty:
        street = (AOV_CATEGORIES.index("Park") + 1, AOV_TYPES.index(vty) + 1 if vty in AOV_TYPES else 0)
    memo, out = {}, np.zeros((4, len(ids)), np.int32)
    for k, i in enumerate(ids):
        c = memo.get(i)
        if c is None:
            b = str(i)
            while b and b not in rows:
                b = b.rpartition("_")[0]
            if b:
                r = rows[b]
                z, f = zone[r] or "", fam[r]
                st = z if z in ZONES else FAMILY_STYLE.get(f, "")
                c = (r + 1, ZONES_ORDER.get(z, 0), AOV_CATEGORIES.index(st.title()) + 1 if st.title() in AOV_CATEGORIES else cat_other,
                     AOV_TYPES.index(AOV_FAMILY_TYPE.get(f, f)) + 1 if AOV_FAMILY_TYPE.get(f, f) in AOV_TYPES else 0)
            else:
                c = (0, 0) + (street or (cat_other, 0))
            memo[i] = c
        out[:, k] = c
    return out


ZONES_ORDER = {z: k + 1 for k, z in enumerate(ZONES)}


def aov_legend(root):
    """1.37: what the ID AOV values mean: {"district": {name: n}, "category": {name: n}, "type": {name: n}, "building": {lot id: n}}."""
    ix = LOTS.get(root) or {}
    return dict(district=dict(ZONES_ORDER), category={c: k + 1 for k, c in enumerate(AOV_CATEGORIES)},
                type={t: k + 1 for k, t in enumerate(AOV_TYPES)}, building={i: r + 1 for i, r in ix.get("row", {}).items()})


# 1.37 lighting AOVs: (name, LPE) colour planes whose sum is the beauty, and data planes (name, USD data type, source type, source name)
LIGHT_AOVS = (("diffuse_direct", "C<RD>[<L.>O]"), ("diffuse_indirect", "C<RD>[DS]+[<L.>O]"), ("specular_direct", "C<RS>[<L.>O]"),
              ("specular_indirect", "C<RS>[DS]+[<L.>O]"), ("transmission", "C<TS>.*[<L.>O]"), ("emission", "CO"),
              ("light_sun", "C.*<L.'sun'>"), ("light_sky", "C.*<L.'sky'>"))
DATA_AOVS = (("albedo", "color3f", "lpe", "CDA"), ("depth", "float", "raw", "ray:hitPz"), ("N", "normal3f", "raw", "ray:hitN"),
             ("P", "point3f", "raw", "ray:hitP"))


def author_id_aovs(stage, root, with_ids=True, light=False):
    """1.37: with `light`, the lighting AOVs (LIGHT_AOVS, DATA_AOVS) in the product too, and the sun and sky tagged for the light-group planes.
    With `with_ids`: the four ID primvars on every active instancer under <root>/Tiles and <root>/Merged that has instance ids, and
    <top>/Render/Ids: one RenderVar per primvar (a float AOV named mp_<name>, whole numbers, closest sample) in a product of its own. Returns the number
    of instancers tagged. Run after the merge so the merged instancers carry them."""
    n = 0
    for sub in ("Tiles", "Merged") if with_ids else ():
        top = stage.GetPrimAtPath(root + "/" + sub)
        for prim in (Usd.PrimRange(top) if top else ()):
            if prim.GetTypeName() != "PointInstancer" or not prim.IsActive() or not prim.HasAttribute("metropolaris:instanceIds"):
                continue
            ids = prim.GetAttribute("metropolaris:instanceIds").Get()
            if not ids:
                continue
            codes = aov_codes(root, ids, prim.GetName())
            pv = UsdGeom.PrimvarsAPI(prim)
            for k, v in enumerate(AOV_VARS):
                pv.CreatePrimvar("mp_" + v, Sdf.ValueTypeNames.IntArray, UsdGeom.Tokens.vertex).Set(Vt.IntArray.FromNumpy(codes[k]))
            lots = (LOTS.get(root) or {}).get("ids", ())  # the same four, as names, for the Cryptomatte layers
            lists = (lots, list(ZONES), AOV_CATEGORIES, AOV_TYPES)
            for k, v in enumerate(AOV_VARS):
                pv.CreatePrimvar("mp_%s_name" % v, Sdf.ValueTypeNames.StringArray, UsdGeom.Tokens.vertex).Set(
                    Vt.StringArray([lists[k][c - 1] if c else "(none)" for c in codes[k].tolist()]))
            n += 1
    top = Sdf.Path(root).GetParentPath()
    rs = UsdRender.Settings(stage.GetPrimAtPath(top.AppendPath("Render/Settings")))
    if (n or light) and rs:
        base = top.AppendPath("Render/Ids")
        vars_ = [_render_var(stage, base.AppendChild("C"), "C", "C.*[LO]", True)]  # husk wants a colour plane in every product
        if light:
            for lname, tag in (("Sun", "sun"), ("Sky", "sky")):  # the light-group planes read these tags
                lp = stage.GetPrimAtPath("%s/Lights/%s" % (top, lname))
                if lp:
                    lp.CreateAttribute("inputs:karma:light:lpetag", Sdf.ValueTypeNames.String).Set(tag)
            for lname, lpe in LIGHT_AOVS:
                vars_.append(_render_var(stage, base.AppendChild(lname), lname, lpe))
            for dname, dtype, stype, sname in DATA_AOVS:
                rv = UsdRender.Var.Define(stage, base.AppendChild(dname))
                rv.CreateDataTypeAttr(dtype)
                rv.CreateSourceTypeAttr(stype)
                rv.CreateSourceNameAttr(sname)
                for k in ("aov", "aov:husk"):
                    rv.GetPrim().CreateAttribute("driver:parameters:%s:name" % k, Sdf.ValueTypeNames.String).Set(dname)
                    rv.GetPrim().CreateAttribute("driver:parameters:%s:format" % k, Sdf.ValueTypeNames.Token).Set(
                        "float" if dtype == "float" else "float3" if dtype == "point3f" else "half3" if dtype == "normal3f" else "color3h")
                if stype == "raw":  # the closest sample, never blended
                    rv.GetPrim().CreateAttribute("driver:parameters:aov:karma:filter", Sdf.ValueTypeNames.String).Set('["minmax",{"mode":"zmin"}]')
                vars_.append(rv.GetPath())
        for v in AOV_VARS if n else ():
            rv = UsdRender.Var.Define(stage, base.AppendChild(v))
            rv.CreateDataTypeAttr("float")  # an int dataType comes out scaled; whole numbers read back exactly as floats
            rv.CreateSourceTypeAttr("primvar")
            rv.CreateSourceNameAttr("mp_" + v)
            for k in ("aov", "aov:husk"):
                rv.GetPrim().CreateAttribute("driver:parameters:%s:name" % k, Sdf.ValueTypeNames.String).Set("mp_" + v)
                rv.GetPrim().CreateAttribute("driver:parameters:%s:format" % k, Sdf.ValueTypeNames.Token).Set("float")
            rv.GetPrim().CreateAttribute("driver:parameters:aov:karma:filter", Sdf.ValueTypeNames.String).Set('["minmax",{"mode":"zmin"}]')  # the closest sample: ids are never blended
            vars_.append(rv.GetPath())
        for v, rank in zip(AOV_VARS, (6, 2, 2, 2)) if n else ():  # Cryptomatte (Nuke, Fusion, COPs): a hashed name per id, a manifest in the EXR
            rv = UsdRender.Var.Define(stage, base.AppendChild("crypto_" + v))
            rv.CreateDataTypeAttr("color4f")
            rv.CreateSourceTypeAttr("primvar")
            rv.CreateSourceNameAttr("mp_%s_name" % v)
            for k in ("aov", "aov:husk"):
                rv.GetPrim().CreateAttribute("driver:parameters:%s:name" % k, Sdf.ValueTypeNames.String).Set("crypto_" + v)
                rv.GetPrim().CreateAttribute("driver:parameters:%s:format" % k, Sdf.ValueTypeNames.Token).Set("color4f")
            rv.GetPrim().CreateAttribute("driver:parameters:aov:karma:cryptomatte", Sdf.ValueTypeNames.Bool).Set(True)
            rv.GetPrim().CreateAttribute("driver:parameters:aov:karma:cryptomatterank", Sdf.ValueTypeNames.Int).Set(rank)
            vars_.append(rv.GetPath())
        pd = UsdRender.Product.Define(stage, base.AppendChild("Product"))
        pd.CreateProductNameAttr("render/city.$F4.exr")
        pd.CreateOrderedVarsRel().SetTargets(vars_)
        rel = rs.CreateProductsRel()
        rel.SetTargets([t for t in rel.GetTargets() if t != pd.GetPath()] + [pd.GetPath()])
    return n


def locate(stage, root, path, instance=None, cell=10.0):
    """1.24 Locate (render pick to map): what the Blueprint knows about the prim `path` of the city at `root`, as the
    Scene Viewer or a Karma render pick gives it: a prim, or an instancer with its instance index (`.../Name[12]`, or
    `instance`). {"kind": "building", "id"} for a building, its windows, signs or roof pieces; {"kind": "dress", "layer",
    "id", "cell" (the `cell` m Dress cell 'i,j' it stands in), "pos" (x, z)} for a street dressing item; {"kind":
    "road" | "water" | "terrain" | "structure" | "city"} otherwise; None outside the city or for a missing prim."""
    root, s = root.rstrip("/"), str(path or "").strip()
    mt = re.match(r"^(/[^\[]*)\[(\d+)\]", s)  # an instance pick: the outer instancer and its index
    if mt:
        s, instance = mt.group(1), int(mt.group(2))
    if not s.startswith(root + "/") or not Sdf.Path.IsValidPathString(s):
        return None
    prim = stage.GetPrimAtPath(s)
    if not prim or not prim.IsValid():
        return None
    rows = (LOTS.get(root) or {}).get("row", {})

    def building(i):  # a building id, or an id of one of its pieces (<id>_w03, <id>_sign, ...)
        while i:
            if i in rows:
                return i
            i = i.rpartition("_")[0]
        return None
    p = prim
    while p.GetPath().pathElementCount > 1 and not p.IsA(UsdGeom.PointInstancer):  # a prototype's mesh: its instancer
        p = p.GetParent()
    if p.IsA(UsdGeom.PointInstancer) and instance is not None:
        ids = p.GetAttribute("metropolaris:instanceIds").Get() if p.HasAttribute("metropolaris:instanceIds") else None
        pos = UsdGeom.PointInstancer(p).GetPositionsAttr().Get()
        if ids is None or not 0 <= int(instance) < len(ids):
            return None
        iid, ps = str(ids[int(instance)]), str(p.GetPath())
        layer = next((ly for ly, sub in STREET_PATHS if sub + "/" in ps + "/"), None)  # the path decides: ids may overlap
        if layer:
            x, z = (float(pos[int(instance)][0]), float(pos[int(instance)][2])) if pos is not None else (0.0, 0.0)
            return {"kind": "dress", "layer": layer, "id": iid, "cell": "%d,%d" % (math.floor(x / cell), math.floor(z / cell)),
                    "pos": (x, z)}
        if building(iid):
            return {"kind": "building", "id": building(iid)}
    cd = prim.GetCustomDataByKey("metropolaris") or {}
    if building(str(cd.get("id", ""))):
        return {"kind": "building", "id": building(str(cd["id"]))}
    parts = s[len(root) + 1:].split("/")
    group = parts[2] if len(parts) > 2 and parts[0] == "Tiles" else ""  # Tiles/T_xxx_zzz/<group>/...
    return {"kind": {"Transport": "road", "Water": "water", "Terrain": "terrain", "Structures": "structure"}.get(group, "city")}


def lot_index(root="/World/City"):
    """The buildings of the last build of the city at `root`: ids, centres c (n, 2), tangents t (n, 2), sizes wd (n, 2),
    heights h, base heights y0, zone, fam and painted style names, gone (suppressed or demolished), row (id -> index), serial, and roads:
    [(id, [(x, z), ...], width, drawn in Road Draw, name, deck level, kind ('' or 'highway', 1.22))] of the streets, site: {boundary: ring,
    water: [ring], protected: [ring]} of the Blueprint Site (1.21), pick: {id: (asset, source, palette, no fit, reasons)}
    (1.23, see explain_lot), side (-1 / 0 / 1, the side of its street) and conflicts [pinned ids a road now runs over] (1.23).
    None before the first build."""
    return LOTS.get(root.rstrip("/"))


PICK_SOURCES = {"palette": "", "stamp": "a stamped model",
                "bank": "no palette here: the Building Bank or tagged asset of its district and type that fits it best",
                "library": "no palette here: the Model Library asset that fits it best",
                "fill": "no palette here: the closest asset, stretched to the lot (Fill Unfitted Lots)",
                "generated": "no palette here: a generated building",
                "override": "", "pin": ""}  # 1.23 Art Direct: an asset set by hand, a pinned building's asset


def explain_lot(root, lid):
    """1.23 Populate: why the building `lid` of the last build at `root` has its asset: dict(id, asset (file name
    without extension, '' for a generated or placeholder building), source (PICK_SOURCES), palette ('' or its key),
    nofit (a palette lot no asset fits), reasons [str]). None for an id that build did not place. The build records
    what its pick decided, so the answer is what was built."""
    p = (LOTS.get(root.rstrip("/")) or {}).get("pick", {}).get(lid)
    if p is None:
        return None
    asset, src, pk, nofit, why = p
    stretched = src == "fill" or any("stretched" in r for r in why or ())
    return dict(id=lid, asset=asset, source=src, palette=pk, nofit=bool(nofit), reasons=list(why or [PICK_SOURCES[src]]),
                stretched=stretched)


# 1.37 Inspect: the Street Dressing type of a street layer (the Library type an asset of that layer has)
STREET_LAYER_TYPE = {"lights": "light", "trees": "tree", "vehicles": "car", "people": "person", "furniture": "bench", "props": "props",
                     "promenade": "props", "utilities": "props", "signals": "light", "micro": "props"}


def library_asset_of(name_or_file, library=None):
    """1.37 Inspect: the Asset Library entry (dict) whose file is `name_or_file`, or whose file name without extension is it (a
    deployed model name dep<n>_<name> also matches its asset); None when the Library has none."""
    data = library if library is not None else library_module().load_library()
    key = str(name_or_file or "").replace("\\", "/")
    if not key:
        return None
    stem = os.path.splitext(os.path.basename(key))[0].lower()
    dep = re.sub(r"^dep\d+_", "", stem)
    for a in data.get("assets", ()):
        f = str(a.get("file", "")).replace("\\", "/")
        s = os.path.splitext(os.path.basename(f))[0].lower()
        if f and (f == key or s == stem or _legal(str(a.get("name", s))).lower() == dep or s == dep):
            return a
    return None


def _lib_fields(a):
    return {} if not a else dict(asset_name=a.get("name", ""), asset_file=str(a.get("file", "")).replace("\\", "/"),
                                 lib_category=a.get("category") or "", lib_type=a.get("type") or "", tags=list(a.get("tags", ())),
                                 tris=a.get("tris"))


def inspect_info(root, lid=None, asset=None, authored=None, library=None):
    """1.37 Inspect: everything the last build of `root` knows about building `lid`, or about the street asset or plant `asset`
    = (layer, id, x, z) as pick_asset gives it. Building: id, district, category and type (the Library asset's own when it has
    one, else the ID AOV values), family, height, footprint, centre, style, the asset and how it was chosen (explain_lot), its
    Library entry, the edits of `authored` and the four AOV codes. Asset: layer, id, position, model (its file and Library entry),
    swapped. None for an id or asset the build did not place."""
    root = root.rstrip("/")
    ix = LOTS.get(root)
    a = authored or {}
    if lid is not None:
        if not ix or lid not in ix["row"]:
            return None
        r = ix["row"][lid]
        codes = [int(v) for v in aov_codes(root, [lid], "")[:, 0]]
        ex = explain_lot(root, lid) or {}
        lib = library_asset_of(ex.get("asset"), library) if ex.get("asset") else None
        w, d = (float(v) for v in ix["wd"][r])
        edits = [k for k, on in (("locked", lid in a.get("locked", {})), ("pinned", bool(set(PIN_KEYS) & set(a.get("locked", {}).get(lid, {})))),
                                 ("override", lid in a.get("overrides", {})), ("edited", lid in a.get("edit", {})),
                                 ("own lookdev", "lot:" + lid in a.get("lookdev", {})), ("demolished", bool(ix["gone"][r]))) if on]
        out = dict(kind="building", id=lid, district=ix["zone"][r] or "", family=ix["fam"][r], height=float(ix["h"][r]), width=w, depth=d,
                   area=w * d, centre=(float(ix["c"][r][0]), float(ix["c"][r][1])), style=ix["style"][r] if "style" in ix else "",
                   category=AOV_CATEGORIES[codes[2] - 1] if codes[2] else "", type=AOV_TYPES[codes[3] - 1] if codes[3] else "",
                   asset=ex.get("asset", ""), source=ex.get("source", ""), palette=ex.get("palette", ""), reasons=ex.get("reasons", []),
                   edits=edits, aov=dict(zip(AOV_VARS, codes)))
        out.update(_lib_fields(lib))
        if lib:
            out["category"], out["type"] = lib.get("category") or out["category"], lib.get("type") or out["type"]
        return out
    if asset is None:
        return None
    layer, aid, x, z = asset[:4]
    items = ((_LOT_CACHE.get("street") or {}).get(layer) or []) + list((_LOT_CACHE.get("veg_items") or {}).get(layer) or []) + _kz_items(layer)
    it = next((i for i in items if i[0] == aid), None)
    if it is None:
        return None
    sw = next((s for s in a.get("swapped", {}).get(layer, ()) if abs(s[0] - x) < REMOVE_TOL and abs(s[1] - z) < REMOVE_TOL), None)
    model = sw[2] if sw else (it[1] if isinstance(it[1], str) else "")
    mfile = model if sw else (_LOT_CACHE.get("model_files") or {}).get(model, "")
    lib = library_asset_of(mfile or model, library) if (mfile or model) else None
    out = dict(kind="asset", layer=layer, id=aid, position=(float(it[2][0]), float(it[2][1]), float(it[2][2])), model=model or "built-in",
               model_file=str(mfile or "").replace("\\", "/"), swapped=bool(sw),
               category="Key Zone" if layer.startswith("kz:") else "Park" if layer.startswith("veg:") else "Street Dressing",
               type=(((_LOT_CACHE.get("kz") or {}).get(layer) or (0, 0, "terrain"))[2] if layer.startswith("kz:")
                     else (_LOT_CACHE.get("veg_types") or {}).get(_legal(layer[4:]), "tree") if layer.startswith("veg:")
                     else STREET_LAYER_TYPE.get(layer, "props")))
    out.update(_lib_fields(lib))
    if lib:
        out["category"], out["type"] = lib.get("category") or out["category"], lib.get("type") or out["type"]
    return out


def inspect_text(info):
    """1.37 Inspect: inspect_info as the lines the Interactive tab shows."""
    if not info:
        return "Nothing under the cursor."
    if info["kind"] == "building":
        L = ["Building %s" % info["id"],
             "District %s   Category %s   Type %s   Family %s" % (info["district"] or "-", info["category"] or "-", info["type"] or "-", info["family"]),
             "Height %.1f m   Footprint %.1f x %.1f m (%.0f m2)   Centre %.1f, %.1f" % (info["height"], info["width"], info["depth"], info["area"],
                                                                                    info["centre"][0], info["centre"][1]),
             "Style %s   Asset %s   Chosen by %s%s" % (info["style"] or "-", info["asset"] or "generated", info["source"] or "-",
                                                         ("   Palette " + info["palette"]) if info["palette"] else "")]
    else:
        L = ["%s %s (%s)" % (info["type"].title(), info["id"], info["layer"]),
             "Category %s   Type %s   Model %s%s" % (info["category"], info["type"], info["model"], "   (swapped)" if info["swapped"] else ""),
             "Position %.1f, %.1f, %.1f" % info["position"]]
    if info.get("asset_file"):
        L.append("Library: %s   %s / %s   %s%s" % (info["asset_name"], info["lib_category"] or "-", info["lib_type"] or "-", info["asset_file"],
                                                ("   tags " + ", ".join(info["tags"])) if info["tags"] else ""))
    if info["kind"] == "building":
        if info["edits"]:
            L.append("Edits: " + ", ".join(info["edits"]))
        L.append("AOV ids: " + "  ".join("%s %d" % kv for kv in info["aov"].items()))
        L += ["Why: " + r for r in info["reasons"][:3]]
    return "\n".join(L)


def accepted_index(root="/World/City"):
    """1.25: the lot index of the last build of `root` without previewed proposals (as lot_index)."""
    return ACCEPTED.get(root.rstrip("/"))


def lot_impact(old, new, tol=0.5):
    """1.25 change impact from lot index `old` to `new`: added, removed and moved ids (moved: centre further than `tol`
    m, or width, depth or height changed by more than `tol`), by_zone {district ('' none): changed lots, by the district
    the lot has (had, for a removed one)}, conflicts (pinned buildings a road runs over in `new`), unchanged count."""
    def live(ix):
        return {i: r for i, r in ix["row"].items() if not ix["gone"][r]}
    o, n = live(old), live(new)
    both = set(o) & set(n)
    added, removed = sorted(set(n) - set(o)), sorted(set(o) - set(n))
    moved = sorted(i for i in both if math.hypot(*(np.asarray(old["c"][o[i]]) - np.asarray(new["c"][n[i]]))) > tol
                   or float(np.abs(np.asarray(old["wd"][o[i]]) - np.asarray(new["wd"][n[i]])).max()) > tol
                   or abs(float(old["h"][o[i]]) - float(new["h"][n[i]])) > tol)
    by_zone = {}
    for ids, ix, rows in ((added, new, n), (removed, old, o), (moved, new, n)):
        for i in ids:
            z = ix["zone"][rows[i]] or ""
            by_zone[z] = by_zone.get(z, 0) + 1
    return dict(added=added, removed=removed, moved=moved, by_zone=by_zone, conflicts=list(new.get("conflicts", [])),
                unchanged=len(both) - len(moved))


def blueprint_impact(root="/World/City"):
    """1.25: the impact of the previewed proposals of `root` (lot_impact of accepted_index against lot_index); None
    while the last build is the accepted one."""
    old, new = accepted_index(root), lot_index(root)
    return None if old is None or new is None or old is new else lot_impact(old, new)


def _road_clear(roads, c, half):
    """The worst overlap (m) of a building of half size `half` at `c` with the ground roads [(pts (n, 2), width)], and
    the unit direction away from that road."""
    worst, push = 0.0, None
    for pts, wd in roads:
        best = None
        for a, b in zip(pts, pts[1:]):
            ab = b - a
            u = min(max(float(np.dot(c - a, ab) / (float(np.dot(ab, ab)) or 1.0)), 0.0), 1.0)
            q = a + u * ab
            dq = float(np.hypot(*(c - q)))
            if float(np.dot(ab, ab)) > 1e-12 and (best is None or dq < best[0]):
                best = (dq, q, ab)
        if best is None:
            continue
        ov = wd / 2 + half - best[0]
        if ov > worst:
            dv, ab = c - best[1], best[2]
            nrm = float(np.hypot(*dv))
            worst, push = ov, (dv / nrm if nrm > 1e-6 else np.array([-ab[1], ab[0]]) / float(np.hypot(*ab)))
    return worst, push


def pin_resolution(ix, a, lid, how):
    """1.25 Conflicts: the Blueprint edit (kind, data) that resolves the pinned building `lid` a road runs over, from
    the lot index `ix` and the authored data `a` that holds its pin: release (unpin it), move (the same footprint
    pushed clear of the ground roads along the road's normal), shrink (scaled about its centre until it clears;
    ValueError when that leaves under a quarter of its size). Commit it with blueprint_commit(node, kind, data)."""
    if how not in ("release", "move", "shrink"):
        raise ValueError("A conflict is resolved by release, move or shrink, not %r" % how)
    lk = (a.get("locked") or {}).get(lid)
    if not lk or "c" not in lk:
        raise ValueError("%s is not a pinned building" % lid)
    if how == "release":
        return "mark", {"mark": "locked", "on": False, "ids": [lid]}
    roads = [(np.asarray(pts, float), float(w)) for _, pts, w, _, _, lvl, _ in
             list((ix or {}).get("roads", ())) + list((ix or {}).get("proposal_roads", ())) if not lvl and len(pts) > 1]
    c, w, d = np.asarray(lk["c"], float), float(lk["w"]), float(lk["d"])
    for _ in range(8):  # several roads: clear the worst, then look again
        ov, push = _road_clear(roads, c, min(w, d) / 2)
        if ov <= 0:
            break
        if how == "move":
            c = c + push * (ov + .5)
        else:
            f = (min(w, d) / 2 - ov - .5) / (min(w, d) / 2)
            if f * min(w, d) < .25 * min(float(lk["w"]), float(lk["d"])):
                raise ValueError("%s would shrink under a quarter of its size: move or release it" % lid)
            w, d = w * f, d * f
    else:
        if _road_clear(roads, c, min(w, d) / 2)[0] > 0:
            raise ValueError("%s is still on a road after %s: release it or move it by hand" % (lid, how))
    rec = dict(lk, c=[round(float(v), 3) for v in c], w=round(w, 3), d=round(d, 3))
    return "mark", {"mark": "locked", "on": True, "ids": [lid], "rec": {lid: rec}}


def tile_name(x, z, size):
    """The tile that holds world point (x, z), as the build names it (T_xxx_zzz, m for minus)."""
    return ("T_%03d_%03d" % (math.floor(x / size), math.floor(-z / size))).replace("-", "m")


def publish_tiles(ix, scope, size, zone=None, camera=None, reach=2000.0):
    """1.25: the tile names a publish of `scope` holds: None for city (all), the tiles of district `zone`'s lots, or the
    tiles a Site camera {pos, target, focal} sees within `reach` m (36 mm film back), plus its own tile."""
    if scope == "city":
        return None
    if scope == "district":
        if zone not in ZONES:
            raise ValueError("A district publish needs a district (%s)" % ", ".join(ZONES))
        return sorted({tile_name(c[0], c[1], size) for c, z, g in zip(ix["c"], ix["zone"], ix["gone"]) if z == zone and not g})
    if scope != "shot":
        raise ValueError("Publish scope is city, district or shot, not %r" % scope)
    if not camera:
        raise ValueError("A shot publish needs a Site camera")
    px, pz = camera["pos"][0], camera["pos"][2]
    yaw = math.atan2(camera["target"][2] - pz, camera["target"][0] - px)
    half = math.atan(18.0 / max(float(camera["focal"]), 1e-3))
    if math.hypot(camera["target"][2] - pz, camera["target"][0] - px) < 1e-3:
        half = math.pi  # looking straight down (or up): every direction
    out = {tile_name(px, pz, size)}
    for a in (yaw - half, yaw, yaw + half):  # the wedge's edges and centre line, so a narrow wedge misses no tile
        for k in range(int(reach / (size / 4.0)) + 1):
            out.add(tile_name(px + math.cos(a) * k * size / 4.0, pz + math.sin(a) * k * size / 4.0, size))
    n = int(reach // size) + 1
    for i in range(math.floor(px / size) - n, math.floor(px / size) + n + 1):
        for j in range(math.floor(-pz / size) - n, math.floor(-pz / size) + n + 1):
            pts = [(i * size + u * size, -(j * size + v * size)) for u in (0, .5, 1) for v in (0, .5, 1)]
            for x, z in pts:
                dist, ang = math.hypot(x - px, z - pz), math.atan2(z - pz, x - px)
                if dist <= reach and abs((ang - yaw + math.pi) % (2 * math.pi) - math.pi) <= half:
                    out.add(tile_name(i * size + 1e-6, -(j * size + 1e-6), size))
                    break
    return sorted(out)


def _sha1(path):
    with open(path, "rb") as fh:
        return hashlib.sha1(fh.read()).hexdigest()


def publish_versions(base, name):
    """1.25: the finished version folders (v001, ... with a manifest.json) of publish `name` under `base`, oldest first."""
    d = os.path.join(base, name)
    return sorted(v for v in (os.listdir(d) if os.path.isdir(d) else ())
                  if re.match(r"^v\d{3}$", v) and os.path.isfile(os.path.join(d, v, "manifest.json")))


def publish_verify(root_file, source, city_root="/World/City", tiles=None):
    """1.25: open a publish in a clean stage and check it: composition errors, missing assets (UsdUtils
    ComputeAllDependencies), the prim count under the city root against `source` (the stage it came from, only the
    published `tiles`), material bindings to prims that do not exist. Returns (problems [str], facts dict)."""
    clean = Usd.Stage.Open(root_file, Usd.Stage.LoadAll)
    problems = [str(e) for e in (clean.GetCompositionErrors() if hasattr(clean, "GetCompositionErrors") else ())]
    layers, assets, unresolved = UsdUtils.ComputeAllDependencies(root_file)
    problems += ["missing asset %s" % u for u in unresolved]
    root = Sdf.Path(city_root.rstrip("/"))
    skip = ([] if tiles is None else [root.AppendPath("Tiles/" + p.GetName()) for p in
                                      (source.GetPrimAtPath(root.AppendChild("Tiles")).GetChildren()
                                       if source.GetPrimAtPath(root.AppendChild("Tiles")) else ())
                                      if p.GetName() not in tiles])

    def count(st, skip_=()):
        n, types, binds, bad = 0, {}, 0, 0
        top = st.GetPrimAtPath(root)
        for pr in (Usd.PrimRange(top) if top else ()):
            if any(pr.GetPath().HasPrefix(s) for s in skip_):
                continue
            n += 1
            types[pr.GetTypeName() or "-"] = types.get(pr.GetTypeName() or "-", 0) + 1
            rel = pr.GetRelationship("material:binding")
            if rel:
                for t in rel.GetTargets():
                    binds += 1
                    bad += not st.GetPrimAtPath(t)
        return n, types, binds, bad
    here = os.path.normcase(os.path.dirname(os.path.abspath(root_file)))
    for pr in clean.Traverse():  # 1.28: a shot's atmosphere files are part of the version
        if pr.IsA(UsdVol.OpenVDBAsset):
            fp = UsdVol.OpenVDBAsset(pr).GetFilePathAttr()
            for t in fp.GetTimeSamples() or [Usd.TimeCode.Default()]:
                v = fp.Get(t)
                if v and v.resolvedPath and not os.path.normcase(os.path.abspath(v.resolvedPath)).startswith(here + os.sep):
                    problems.append("atmosphere file outside the version: %s" % v.resolvedPath)
    n_pub, types, binds, bad = count(clean)
    n_src = count(source, skip)[0]
    if n_pub != n_src:
        problems.append("%d prims under %s, the source has %d" % (n_pub, root, n_src))
    if bad:
        problems.append("%d material bindings point to prims that do not exist" % bad)
    top = clean.GetPrimAtPath(root)  # 1.37: the viewport draws the proxies, Karma the render purpose
    pur = collections.Counter(UsdGeom.Imageable(p).GetPurposeAttr().Get() for p in (Usd.PrimRange(top) if top else ()) if p.IsA(UsdGeom.Imageable))
    return problems, dict(purposes={k: pur[k] for k in ("proxy", "render", "guide")}, prims=n_pub, types=dict(sorted(types.items(), key=lambda kv: -kv[1])[:12]), bindings=binds,
                          layers=len(layers), assets=sorted(a.replace("\\", "/") for a in assets),
                          missing=sorted(unresolved))


def publish_version(stage, base, name, b=None, scope="city", zone=None, camera=None, city_root="/World/City",
                    tile_size=500.0, hda="", atmosphere=None, localize=True):
    """1.25 Publish: write the city of `stage` to `base/<name>/v###/` (the next free version) with publish_stage,
    restricted to the scope's tiles (publish_tiles), write manifest.json and verify it in a clean stage
    (publish_verify). The manifest: name, version, rev, progress and review (Blueprint state `b`), hda, scope, zone,
    camera, tiles {name: sha1}, changed / removed tiles against the previous version, the verification facts, ok and
    problems. 1.28: a shot publish copies `atmosphere` {layer: [cached .vdb files]} into the version (manifest
    `atmosphere` {layer: [relative files]}); city and district publishes leave the layers out. Returns the manifest (its
    `root` is the root file)."""
    if not re.match(r"^[A-Za-z0-9_-]+$", str(name or "")):
        raise ValueError("A publish name is letters, digits, _ and -, not %r" % name)
    b = b or blueprint_load("")
    root = city_root.rstrip("/")
    ix = LOTS.get(root)
    if scope == "district" and ix is None:
        raise ValueError("Build the city before a district publish")
    keep = publish_tiles(ix, scope, tile_size, zone, camera)
    if keep == []:
        raise ValueError("Nothing to publish: no tiles hold the %s" % ("%s district" % zone if scope == "district" else "shot"))
    zone_ = zone if scope == "district" else None
    cam_ = camera.get("name") if scope == "shot" and camera else None
    d = os.path.join(base, name)
    used = sorted(v for v in (os.listdir(d) if os.path.isdir(d) else ()) if re.match(r"^v\d{3}$", v))
    version = "v%03d" % (int(used[-1][1:]) + 1 if used else 1)  # never reuse a folder, finished or not
    prev, previous = {}, None
    for v in reversed(publish_versions(base, name)):  # changes against the last publish of the same scope
        try:
            with open(os.path.join(d, v, "manifest.json"), encoding="utf-8") as fh:
                pm = json.load(fh)
        except (OSError, ValueError):
            continue
        if (pm.get("scope"), pm.get("zone"), pm.get("camera")) == (scope, zone_, cam_):
            prev, previous = pm.get("tiles", {}), v
            break
    out = os.path.join(d, version)
    try:
        air = (atmosphere or {}) if scope == "shot" else None
        root_file = publish_stage(stage, out, city_root, tiles=keep, atmosphere=air, localize=localize)
        tdir = os.path.join(out, "tiles")
        with open(os.path.join(out, "aov_legend.json"), "w", encoding="utf-8") as fh:  # 1.37: what the ID AOV values mean
            json.dump(aov_legend(root), fh, indent=1)
        hashes = {f[:-5]: _sha1(os.path.join(tdir, f)) for f in sorted(os.listdir(tdir)) if f.endswith(".usda")}
        adir = os.path.join(out, "assets")
        problems, facts = publish_verify(root_file, stage, city_root, keep)
        man = dict(name=name, version=version, rev=b["rev"], progress=dict(b["progress"]), review=list(b.get("review", [])),
                   hda=hda, scope=scope, zone=zone_, camera=cam_, root=os.path.basename(root_file),
                   tiles=hashes, changed=sorted(t for t, h in hashes.items() if prev.get(t) != h),
                   removed=sorted(set(prev) - set(hashes)), previous=previous,
                   atmosphere={l: sorted("atmosphere/%s/%s" % (l, os.path.basename(f)) for f in fs) for l, fs in air.items()}
                   if air is not None else "not included (city / district scope)",
                   localized=sum(len(fs) for _, _, fs in os.walk(adir)) if localize and os.path.isdir(adir) else 0,
                   ok=not problems, problems=problems, **facts)
        traffic = stage.GetPrimAtPath(root).GetCustomDataByKey("metropolaris:traffic")
        if traffic:
            man["traffic"] = dict(traffic)
        with open(os.path.join(out, "manifest.json"), "w", encoding="utf-8") as fh:
            json.dump(man, fh, indent=1, sort_keys=True)
    except BaseException:
        import shutil
        shutil.rmtree(out, ignore_errors=True)  # a failed publish leaves no version behind
        raise
    return dict(man, root=root_file)


def _road_feat_props(props, r):
    """1.21: a road's Blueprint settings (w, cls, level, name, kind of an authored road or a road_edits entry) as
    feature props. level counts decks (x Level Height), as on plan roads."""
    p = dict(props)
    if "cls" in r and "id" not in r:  # a road_edits entry: the new class wins over an OSM highway tag
        p.update({"class": r["cls"], "highway": None})
    for k, pk in (("w", "width"), ("level", "level"), ("name", "name"), ("kind", "road_kind")):
        if k in r:
            p[pk] = r[k]
    return p


def _site_feats(site):
    """1.21 Blueprint Site: boundary, water (at its level) and protected areas as plan features."""
    out = [dict(id="site_boundary", kind="boundary", props={}, src="site:boundary",
                pts=[(x, None, z) for x, z in site["boundary"]])] if site["boundary"] else []
    out += [dict(id="site_water_%d" % i, kind="water", props={}, src="site:water",
                 pts=[(x, w["level"], z) for x, z in w["pts"]]) for i, w in enumerate(site["water"])]
    out += [dict(id="site_protected_%d" % i, kind="nobuild", props={}, src="site:protected",
                 pts=[(x, None, z) for x, z in p]) for i, p in enumerate(site["protected"])]
    return out


def _lot_index(root, lots, skip, lines=(), site=None, water=()):
    old = LOTS.get(root)
    allr = [(g["id"], [(q[0], q[2]) for q in g["pts"]], g["width"], str(g.get("src", "")).startswith("authored:"),
             str(g["props"].get("name") or ""), float(g.get("level") or 0.0), "rail" if g["kind"] == "rail" else str(g["props"].get("road_kind") or ""),
             str(g.get("src", "")).startswith("proposal:")) for g in lines if g["kind"] in ("road", "rail")]  # 1.37: a railway is on the map and a block edge
    roads = [r[:7] for r in allr if not r[7]]  # previews are not picked
    proposal_roads = [r[:7] for r in allr if r[7]]  # 1.25: but pin_resolution clears them
    site = site or _site_empty()
    site = {"boundary": [tuple(p) for p in site["boundary"]], "water": [[tuple(p) for p in w["pts"]] for w in site["water"]],
            "protected": [[tuple(p) for p in r] for r in site["protected"]]}
    LOTS[root] = dict(ids=[l["id"] for l in lots], c=np.array([l["c"] for l in lots], np.float64).reshape(-1, 2),
                      t=np.array([l["t"] for l in lots], np.float64).reshape(-1, 2),
                      wd=np.array([(l["w"], l["d"]) for l in lots], np.float64).reshape(-1, 2),
                      h=np.array([l["h"] for l in lots], np.float64), y0=np.array([l.get("y0", 0.0) for l in lots], np.float64),
                      zone=[l.get("zone") or "" for l in lots], fam=[l.get("fam", l["family"]) for l in lots],
                      style=[l.get("style", "") for l in lots],  # 1.17 Architecture Paint ("": the node's Region)
                      side=[int(l.get("side", 0)) for l in lots],  # 1.23 Pin: the side of the street it faces
                      gone=np.array([l["id"] in skip for l in lots], bool), row={l["id"]: i for i, l in enumerate(lots)},
                      ring={l["id"]: l["ring"] for l in lots if l.get("ring")},  # 1.32: a footprint building's outline, drawn on the map
                      water=[[(float(x), float(z)) for x, z in r] for r in water],  # 1.32: the water of a map (rivers, bays, the sea), drawn on the Blueprint map
                      serial=(old["serial"] + 1) if old else 1, roads=roads, proposal_roads=proposal_roads, site=site)


def build(stage, feats, P):
    """Author the city on `stage`. P: dict of HDA parameter values (see DEFAULTS). Returns a report dict."""
    P = dict(DEFAULTS, **P)
    timing, _lap = {}, [time.perf_counter()]

    def lap(name):  # seconds since the last lap: the Performance tab read-out and customData metropolaris:timing (1.12)
        now = time.perf_counter()
        timing[name] = round(timing.get(name, 0.0) + now - _lap[0], 2)
        _lap[0] = now
    root = P["city_root"].rstrip("/")
    if not Sdf.Path.IsValidPathString(root) or not Sdf.Path(root).IsAbsolutePath() or Sdf.Path(root).pathElementCount < 1:
        raise ValueError("City root %r is not a valid absolute prim path" % P["city_root"])
    if P["look"] not in LOOKS:
        raise ValueError("Unknown look %r" % P["look"])
    if P["region"] not in REGIONS:
        raise ValueError("Unknown region %r (use %s)" % (P["region"], ", ".join(REGIONS)))
    R = REGIONS[P["region"]]
    P["lot_frontage"] *= R.get("front", 1.0)
    if float(P["density"]) > 1.0:  # 1.33 overpopulated: a denser lot grid (never under 8 m, never above the set frontage), yards built too
        P["lot_frontage"] = min(P["lot_frontage"], max(8.0, P["lot_frontage"] / float(P["density"])))
        P["parcel_fill"] = 1
    P["lot_depth"] *= R.get("depth", 1.0)
    RZ = rules_zones(P.get("rules_zones", ""))  # 1.18 Zone Rules: win over the Region's and the painted styles' zones
    ZN = {z: dict(d, **dict(R.get("zones", {}).get(z, {}), **RZ.get(z, {}))) for z, d in ZONES.items()}  # area types with regional overrides
    rootp = Sdf.Path(root)
    top = "" if rootp.GetParentPath() == Sdf.Path.absoluteRootPath else str(rootp.GetParentPath())
    for p in rootp.GetPrefixes():
        UsdGeom.Xform.Define(stage, p)
    for s in ("Lights", "Cameras", "Render"):
        UsdGeom.Scope.Define(stage, "%s/%s" % (top, s))
    lyr = stage.GetEditTarget().GetLayer()  # in LOPs this is the active layer, not the root layer
    if not stage.HasDefaultPrim() and not lyr.defaultPrim:
        lyr.defaultPrim = rootp.GetPrefixes()[0].name
    lyr.pseudoRoot.SetInfo("upAxis", "Y")
    lyr.pseudoRoot.SetInfo("metersPerUnit", 1.0)

    # normalize: resolve elevation, widths, ramps
    A = authored_load(P["authored"])  # 1.14 Interactive Mode: painted zones and heights, demolished and locked buildings
    drawn = {r["id"] for r in A["roads"]}
    if P["bp_preview"]:  # 1.21 Blueprint on Accept: pending proposals shown in the viewport, not yet authored
        blueprint_apply(A, json.loads(P["bp_preview"]))
    AZ, AH, AL, acell = A["zones"], A["height"], A["locked"], A["cell"]
    skip = set(P["suppress_ids"].split()) | (set(A["demolished"]) - set(AL)) | set(A["roads_removed"])
    # 1.15 Road Draw; a road of a pending proposal is "proposal:" (built, but its id is not the artist's yet)
    feats = list(feats) + [dict(id=r["id"], kind="rail" if r.get("kind") == "rail" else "road", props=_road_feat_props({"class": r["cls"]}, r),
                                src=("authored:" if r["id"] in drawn else "proposal:") + r["id"],
                                pts=[(x, r["ys"][i] if r.get("ys") else None, z) for i, (x, z) in enumerate(r["pts"])])
                          for r in A["roads"]]  # 1.36: ys, the height of each point of a bridge or a ramp
    pedge = park_edge_roads(A["site"], P)  # 1.22: a Street-edge park's ring road, joined like a drawn road
    feats += pedge
    if A["road_edits"]:  # 1.21 Blueprint: plan roads widened, re-classed or named
        feats = [dict(f, props=_road_feat_props(f["props"], A["road_edits"][f["id"]])) if f["id"] in A["road_edits"] else f
                 for f in feats]
    feats += _site_feats(A["site"])
    feats += [dict(id=r["id"], kind="water", props={}, src="site:lake", pts=[(x, None, z) for x, z in r["pts"]])
              for r in A["site"].get("lakes", ())]  # 1.22 Blueprint lakes: the water surface of a plan lake
    F = []
    gone_fp = []  # 1.32: a demolished footprint stays a row of the lot index (marked gone), so Demolish can restore it
    for f in feats:
        if f["id"] in skip:
            if f["kind"] == "footprint" and len(f["pts"]) > 2:
                gone_fp.append(dict(f, ring=[(x, z) for x, _, z in f["pts"]]))
            continue
        lvl = _num(f["props"].get("level")) or 0.0
        F.append(dict(f, level=lvl, pts=[(x, lvl * P["level_height"] if y is None else y, z) for x, y, z in f["pts"]]))
    for f in F:  # widths first: a drawn road's end joins the road whose asphalt it touches (1.22)
        if f["kind"] in ("road", "rail", "walkway") and len(f["pts"]) > 1:
            f["width"], f["wsrc"] = _road_width(f, P["road_width"])
    if A["roads"] or pedge:  # drawn roads join the ground streets: a shared vertex (a junction) wherever they cross or end on one
        ground = [f for f in F if f["kind"] == "road" and len(f["pts"]) > 1 and max(q[1] for q in f["pts"]) <= .5]
        mine = {i for i, f in enumerate(ground) if str(f.get("src", "")).startswith(("authored:", "proposal:", "park:"))}
        join_road_ends(ground, mine)
        flat = _planarize([(f["id"], None, [(q[0], q[2]) for q in f["pts"]]) for f in ground], only=mine)
        for f, (_, _, pts2) in zip(ground, flat):
            if pts2 != [(round(q[0], 3), round(q[2], 3)) for q in f["pts"]]:
                f["pts"] = [(x, 0.0, z) for x, z in pts2]
    lines = sorted((f for f in F if f["kind"] in ("road", "rail", "walkway") and len(f["pts"]) > 1), key=lambda f: f["id"])
    for f in lines:
        f["elevated"] = max(y for _, y, _ in f["pts"]) > .5
        if f["kind"] == "walkway":  # access at both ends: ramp raised ends down to the ground
            for end, nxt in ((0, 1), (-1, -2)):
                a, b = f["pts"][end], f["pts"][nxt]
                if a[1] > .5:
                    l = math.hypot(a[0] - b[0], a[2] - b[2]) or 1.0
                    foot = (a[0] + (a[0] - b[0]) / l * a[1] * 2.5, 0.0, a[2] + (a[2] - b[2]) / l * a[1] * 2.5)
                    f["pts"] = [foot] + f["pts"] if end == 0 else f["pts"] + [foot]
    # terrain: heights so far are above ground; ground lines are cut to 10 m pieces so they follow the hills
    GROUND[root] = _terrain(P)  # the generated terrain, which the viewer state's Terrain Sculpt starts from
    hfun = terrain_with(GROUND[root], A["ground"], acell)  # 1.19 Terrain Sculpt: plus the sculpted offsets
    wl = P["water_level"] if hfun and P["lay_water"] else None

    def gy(x, z):  # built ground: terrain, never below the deck height over water
        if hfun is None:
            return 0.0
        y = float(hfun(x, z))
        return y if wl is None else max(y, wl + 1.2)

    if hfun:
        for f in lines:
            pts = f["pts"] if f["elevated"] else [(x, y, z) for x, y, z in _densify3(f["pts"], 10.0)]
            f["pts"] = [(x, y + gy(x, z), z) for x, y, z in pts]
    polys = [f for f in F if f["kind"] in ("footprint", "water", "nobuild", "boundary", "zone") and len(f["pts"]) > 2]
    for f in polys:
        f["ring"] = [(x, z) for x, _, z in f["pts"]]
    bounds = [f["ring"] for f in polys if f["kind"] == "boundary"]
    blockers = [f["ring"] for f in polys if f["kind"] not in ("boundary", "zone")]
    painted = []
    for f in polys:
        if f["kind"] == "zone":
            z = str(f["props"].get("zone", ""))
            if z not in ZONES:
                raise ValueError("Zone area %r: unknown zone %r (use %s)" % (f["id"], z, ", ".join(ZONES)))
            painted.append((z, f["ring"]))
    allpts = [p for f in lines + polys if not str(f.get("src", "")).startswith(("site:lake", "park:")) for p in f["pts"]]  # 1.22: a lake or park never moves the skyline
    flots = fill_lots(A["site"], P) if P["fill_on"] else None  # 1.21 Blueprint: the boundary filled with buildings
    if flots is not None:  # 1.22: re-laid in rows along the ground roads (pending roads preview their re-lay)
        flots = relay_lots(flots, lines, A["site"], P, fronts=park_fronts(A["site"], P))
    xlots = []  # 1.34 a converted city: the boundary and Fill added to it make lots beside the frozen ones
    if flots is None and A["site"].get("plan") and (A["site"].get("cells") or A["site"].get("areas")):
        xlots = fill_lots(A["site"], P)
        xlots = relay_lots(xlots, lines, A["site"], P, fronts=park_fronts(A["site"], P)) if xlots else []
    if flots is not None and not allpts:  # the city spans its filled lots; an empty boundary is an empty city
        allpts = [(q[0], 0.0, q[1]) for l in flots for q in l["box"]] or [(0.0, 0.0, 0.0)]
    if not allpts:
        raise ValueError("No usable features: need at least one road or polygon")
    lo = [min(p[i] for p in allpts) for i in range(3)]
    hi = [max(p[i] for p in allpts) for i in range(3)]
    ctr = [(lo[i] + hi[i]) / 2 for i in range(3)]

    lap("plan")
    # skyline: height falls off around anchors
    minh = P["min_height"]
    anchors = [(f["pts"][0], _num(f["props"].get("height")) or P["max_height"], _num(f["props"].get("radius")) or P["skyline_radius"])
               for f in F if f["kind"] == "anchor"] or [(ctr, P["max_height"], P["skyline_radius"])]

    AN = np.array([(a[0], a[2], h - minh, r) for a, h, r in anchors], np.float64)  # 1.12: all anchors at once

    def skyline(x, z, sid):
        k = float(np.max(np.exp(-(np.hypot(x - AN[:, 0], z - AN[:, 1]) / AN[:, 3]) ** 2) * AN[:, 2]))
        return minh + max(k, 0.0) * (.55 + .45 * _rand(P["seed_massing"], sid))

    lots = flots if flots is not None else _place_lots(lines, bounds, blockers, P) if P["infill"] else []
    if flots is None and lots and (A["site"].get("lakes") or A["site"].get("parks")):  # 1.32 a converted city: lakes and parks drawn on it take their lots
        lots = [l for l, w in zip(lots, _open_hits(A["site"], [l["box"] for l in lots], P["sidewalk"])) if not w]
    zlots = lots  # 1.34: the lots that decide how the city is zoned: the frozen ones, as before the boundary grew or a cut
    xids = set()
    if xlots:
        xlots = [dict(l, id="x_" + l["id"]) for l in _fresh_lots(xlots, lots)]  # x_: never the id of a frozen lot (the re-lay names lots by road)
        xids = {l["id"] for l in xlots}
        lots = lots + xlots
    lots = off_rails(_cut_lots(lots, A["site"]), lines, P["sidewalk"])  # 1.37: and the buildings stand clear of a railway
    zoning =P["zone_mode"] != "off" and (P["infill"] or painted)
    zc = dict({z: d["color"] for z, d in ZONES.items()}, **P["zone_colors"])
    gx, gz = P["zone_cell"]
    radius, zcache = max(hi[0] - lo[0], hi[2] - lo[2]) / 2 or 1.0, {}
    if xids:  # the extent covers the new lots too (terrain, cameras, fog); the skyline and the zoning keep the frozen centre and radius
        xb = [q for l in lots if l["id"] in xids for q in l["box"]]
        if xb:
            lo[0], lo[2] = min(lo[0], min(q[0] for q in xb)), min(lo[2], min(q[1] for q in xb))
            hi[0], hi[2] = max(hi[0], max(q[0] for q in xb)), max(hi[2], max(q[1] for q in xb))
    zs = P["seed_zone"]

    def zone_cell(ci, cj):
        if (ci, cj) in zcache:
            return zcache[ci, cj]
        z = zcache[ci, cj] = zone_point((ci + .5) * gx, (cj + .5) * gz, "%d,%d" % (ci, cj))
        return z

    painted_bb = [(n, ring, min(q[0] for q in ring), min(q[1] for q in ring), max(q[0] for q in ring), max(q[1] for q in ring))
                  for n, ring in painted]

    def zone_point(cx, cz, rk):
        z = next((n for n, ring, x0, z0, x1, z1 in painted_bb if x0 <= cx <= x1 and z0 <= cz <= z1 and _in_poly((cx, cz), ring)), None)
        if z is None and P["zone_mode"] == "painted":
            z = "residential"
        if z is None:
            # halfway between circular and square distance: a square city keeps its corners urban
            d = .5 * (math.hypot(cx - ctr[0], cz - ctr[2]) + max(abs(cx - ctr[0]), abs(cz - ctr[2]))) / radius
            d += (_vnoise(cx / 300, cz / 300, zs) - .5) * P["zone_noise"] * 1.2  # irregular rings
            core, far = P["core_size"], 1 - P["farm_ring"]
            if d < .95 and _rand(zs, "park" + rk) < P["park_amount"]:
                z = "park"
            elif P["industrial_amount"] > 0 and .3 <= d <= .95 and _vnoise(cx / 450, cz / 450, zs * 7 + 3) > .8 - P["industrial_amount"] * 1.2:
                z = "industrial"
            elif d < core:
                z = "skyscraper"
            elif d < min(core * 2, .6):
                z = "commercial"
            elif d < far - P["suburb_ring"]:
                z = "residential"
            elif d < far or not P["farm_ring"]:  # farm ring 0 means no farms at all, corners included
                z = "suburban"
            else:
                z = "farm"
        return z

    blocks, bzone, bgrid, bbb = [], {}, {}, []
    if zoning:
        ground_roads = [g for g in lines if g["kind"] == "road" and not g["elevated"]]
        blocks = _blocks(ground_roads) if ground_roads else []
        bbb = [(min(q[0] for q in b[1]), min(q[1] for q in b[1]), max(q[0] for q in b[1]), max(q[1] for q in b[1])) for b in blocks]
        for bi, (bid, ring, _) in enumerate(blocks):
            for i in range(math.floor(min(q[0] for q in ring) / 200), math.floor(max(q[0] for q in ring) / 200) + 1):
                for j in range(math.floor(min(q[1] for q in ring) / 200), math.floor(max(q[1] for q in ring) / 200) + 1):
                    bgrid.setdefault((i, j), []).append(bi)

    # the block of a lot centre: kept between cooks while the blocks are the same, so massing and street edits skip the polygon tests
    bfp = (len(blocks), hash(tuple(bbb)), round(sum(q[0] + 1.7 * q[1] for bl in blocks for q in bl[1]), 3))
    if _LOT_CACHE.get("bfp") != bfp:
        _LOT_CACHE.update(bfp=bfp, bmemo={})
    bmemo = _LOT_CACHE["bmemo"]

    def block_of(c):
        k = (c[0], c[1])
        if k not in bmemo:
            bmemo[k] = next((bi for bi in bgrid.get((math.floor(c[0] / 200), math.floor(c[1] / 200)), ())
                             if bbb[bi][0] <= c[0] <= bbb[bi][2] and bbb[bi][1] <= c[1] <= bbb[bi][3] and _in_poly(c, blocks[bi][1])), None)
        return bmemo[k]

    def zone_of(c):
        bi = block_of(c) if by_block else None
        if bi is None:
            return zone_cell(math.floor(c[0] / gx), math.floor(c[1] / gz))
        if bi not in bzone:
            ring = blocks[bi][1]
            bzone[bi] = zone_point(sum(q[0] for q in ring) / len(ring), sum(q[1] for q in ring) / len(ring), blocks[bi][0])
        return bzone[bi]

    # blocks drive zoning when the streets close into blocks around (nearly) every lot; an open legacy grid uses cells
    lap("lots+blocks")
    inside = sum(1 for l in zlots if block_of(l["c"]) is not None) if blocks else 0
    by_block = bool(blocks) and (inside >= .9 * len(zlots) if zlots else True)
    cutst = [r for r in A["site"].get("cuts", ()) if r.get("streets")]
    if cutst:  # 1.34 Cut with Also Cut Streets: the streets inside go, clipped last so the lots and the zoning outside the cut stay put
        lines = _cut_roads(lines, cutst)

    def akey(c):  # the authored cell of a lot centre
        return "%d,%d" % (math.floor(c[0] / acell), math.floor(c[1] / acell))

    def rkey(l):  # 1.16 Regional Regenerate: the key of a lot's random draws, salted by the variation of its cell
        n = A["reseed"].get(akey(l["c"])) if A["reseed"] else 0
        return l["id"] if not n else "%s~%d" % (l["id"], n)

    AS, zn_style = A["styles"], {P["region"]: ZN}

    def lstyle(c):  # 1.17 Architecture Paint: the style (a REGIONS preset) painted at c, else the node's Region
        return AS.get(akey(c), P["region"]) if AS else P["region"]

    def zns(style):  # area types with the zone overrides of a style
        if style not in zn_style:
            zo = REGIONS[style].get("zones", {})
            zn_style[style] = {z: dict(d, **dict(zo.get(z, {}), **RZ.get(z, {}))) for z, d in ZONES.items()}
        return zn_style[style]

    park_lots, zone_counts, substations = [], {}, []
    if zoning:
        base, lots = lots, []
        dzone = [None] * len(base)  # 1.16 District Draw: the zone of the latest district around each lot centre
        if A["districts"] and base:
            cx, cz = np.array([l0["c"][0] for l0 in base]), np.array([l0["c"][1] for l0 in base])
            for d in A["districts"]:
                for i in np.nonzero(_inside(d["pts"], cx, cz))[0]:
                    dzone[i] = d["zone"]
        AD = A["density"]
        for li, l0 in enumerate(base):  # copies: the layout cache is shared, zone and massing edits must not leak into it
            lk = AL.get(l0["id"])
            z = (lk or {}).get("zone") or AZ.get(akey(l0["c"])) or dzone[li] or (None if flots is not None else zone_of(l0["c"]))
            rid = rkey(l0)
            if z is None:  # 1.21 Blueprint: an uncoloured filled lot is plain mid-rise massing
                lots.append(dict(l0, zone=None, h=12.0 + 18.0 * _rand(P["seed_massing"], "h" + rid), family="block"))
                continue
            zn = zns(lstyle(l0["c"]))[z]
            zone_counts[z] = zone_counts.get(z, 0) + 1
            dens = 1.0 if lk or not AD else AD.get(akey(l0["c"]), 1.0)  # 1.16 Density Paint
            if not lk and _rand(zs, "keep" + rid) >= density_of(P, z, zn) * dens:  # left empty: a yard, a garden or a park
                if z == "industrial" and P["lay_utilities"] and _rand(zs, "sub" + rid) < .4:
                    substations.append(dict(l0, zone=z))  # an electrical substation on a spare industrial lot
                nt = zn["trees"]
                if nt[1]:
                    park_lots.append(dict(l0, zone=z, trees=nt[0] + int(_rand(zs, "nt" + rid) * (nt[1] - nt[0] + 1))))
                continue
            fp = zn["fp"] if dens == 1.0 else min(1.0, max(.2, zn["fp"] * dens))
            l = dict(l0, zone=z, w=l0["w"] * fp, d=l0["d"] * fp)
            if "poly" in l0:  # a custom shape shrinks with its footprint share too
                cx0, cz0 = l0["c"]
                l["poly"] = [(cx0 + (x - cx0) * fp, cz0 + (z0 - cz0) * fp) for x, z0 in l0["poly"]]
                l["box"] = _corners(l0["c"], l0["t"], l["w"], l["d"])
            lo_h, hi_h = (v * P["max_height"] for v in zn["h"]) if zn["rel"] else zn["h"]
            if zn["rel"]:  # anchors still shape the skyline, inside the zone's height band
                l["h"] = min(max(skyline(l["c"][0], l["c"][1], rid), lo_h), hi_h)
            else:
                l["h"] = lo_h + (hi_h - lo_h) * _rand(P["seed_massing"], "h" + rid)
            if not lk and l0["id"] not in A["edit"] and z in VAR_DISTRICTS:  # 1.33 Variation: an authored lot keeps its own height and turn
                l = vary_lot(P, z, rid, l, l0)
            l["fam"] = zn["fam"][int(_rand(P["seed_massing"], "f" + rid) * len(zn["fam"]))]
            l["family"] = l["fam"] if l["fam"] in FAMILIES else "block"
            lots.append(l)
    else:
        lots = [dict(l) for l in lots]
        for l in lots:  # heights are not part of the cached layout, so massing edits never re-place lots
            if flots is not None:  # 1.21 Blueprint without districts: plain mid-rise massing
                l["h"], l["family"] = 12.0 + 18.0 * _rand(P["seed_massing"], "h" + rkey(l)), "block"
                continue
            l["h"] = skyline(l["c"][0], l["c"][1], rkey(l))
            frac = (l["h"] - minh) / max(P["max_height"] - minh, 1e-6)
            l["family"] = FAMILIES[0 if frac < .2 else 1 if frac < .55 else 2]
    for l in lots:  # 1.14: locked buildings keep their recorded height and family; painted height factors scale the rest
        lk = AL.get(l["id"])
        if lk:
            l["h"] = float(lk["h"])
            fam = lk.get("fam") or l.get("fam", l["family"])
            if "fam" in l:
                l["fam"] = fam
            l["family"] = fam if fam in FAMILIES else l["family"] if "fam" not in l else "block"
        elif AH:
            l["h"] = max(3.0, l["h"] * AH.get(akey(l["c"]), 1.0))
    pins, conflicts = {i: lk for i, lk in AL.items() if "c" in lk}, []
    if pins:  # 1.23 Pin: a pinned building stands where and as it was pinned, whatever the fill makes now
        have = {l["id"]: l for l in lots}
        for i, lk in sorted(pins.items()):
            l = have.get(i)
            if l is None:  # a refill or a road change no longer makes this lot: it comes back as it was
                fam = lk.get("fam") or "block"
                l = dict(id=i, row=0, h=float(lk["h"]), zone=(lk.get("zone") or None) if zoning else None,
                         family=fam if fam in FAMILIES else "block", **({"fam": fam} if zoning else {}))
                lots.append(l)
            c, t = tuple(float(v) for v in lk["c"]), tuple(float(v) for v in lk["t"])
            l.update(c=c, t=t, n=(-t[1], t[0]), w=float(lk["w"]), d=float(lk["d"]), side=int(lk.get("side", 0)),
                     box=_corners(c, t, float(lk["w"]), float(lk["d"])), pinned=True, asset=lk.get("model") or None,
                     stretch=bool(lk.get("stretch")))
            l.pop("poly", None)
        pinned = [(l["c"], math.hypot(l["w"], l["d"]) / 2, l) for l in lots if l.get("pinned")]

        def unpinned(l):  # lots a pinned building now overlaps stay empty
            r = math.hypot(l["w"], l["d"]) / 2
            return not any(math.hypot(l["c"][0] - c[0], l["c"][1] - c[1]) < r + rr and _overlap(l["box"], p["box"])
                           for c, rr, p in pinned)
        lots = [l for l in lots if l.get("pinned") or unpinned(l)]
        park_lots = [l for l in park_lots if unpinned(l)]
        substations = [l for l in substations if unpinned(l)]
        gr = _ground_roads(lines) + [g for g in lines if g["kind"] == "rail" and not g["elevated"]]
        conflicts = [p["id"] for c, _, p in pinned  # a road over a pinned building: kept, and reported (1.25 shows it)
                     if any(float(_line_dists(np.array([c[0]]), np.array([c[1]]), g["pts"])[0])
                            < g["width"] / 2 + min(p["w"], p["d"]) / 2 for g in gr)]
    if P["deploy"] == "refill" and zoning and P["bank"]:  # 1.27 Refill: street spans re-cut to the assets' footprints
        rpool = {}  # district -> [(bank index, model as it stands)]; no deeper than a lot row, so rows never overlap
        for j, mdl in enumerate(P["bank"]):
            v = fit_view(mdl)
            if v["d"] <= P["lot_depth"] and mdl.get("weight", 1.0) > 0:
                rpool.setdefault(mdl["zone"], []).append((j, v))
        lots = refill_lots(lots, rpool, edited_ids(A), [stamp_box(s) for s in A["stamps"]], P["seed_layout"])
    if A["stamps"]:  # 1.17 Building Stamp: buildings placed by hand; the lots they overlap stay empty
        placed = []
        for s in A["stamps"]:
            yaw = math.radians(s["yaw"])
            t = (math.cos(yaw), -math.sin(yaw))
            if s.get("model"):
                mw, mh, md = model_size(s["model"])
                w, d, h, fam = s["size"] * mw, s["size"] * md, s["size"] * mh, "block"
            else:
                w, d, h, fam = s["w"], s["d"], s["h"], s["fam"]
            c = (s["x"], s["z"])
            placed.append(dict(id=s["id"], c=c, t=t, n=(-t[1], t[0]), w=w, d=d, h=h, box=_corners(c, t, w, d), row=0, side=0,
                               zone=STAMP_ZONE[fam] if zoning else None, fam=fam, family=fam if fam in FAMILIES else "block",
                               stamp=s, model=os.path.expandvars(s["model"]) if s.get("model") else ""))
        reach = [(p["c"], math.hypot(p["w"], p["d"]) / 2) for p in placed]

        def free(l):
            r = math.hypot(l["w"], l["d"]) / 2
            return not any(math.hypot(l["c"][0] - c[0], l["c"][1] - c[1]) < r + rr and _overlap(l["box"], p["box"])
                           for (c, rr), p in zip(reach, placed))
        lots = [l for l in lots if free(l)] + placed
        park_lots = [l for l in park_lots if free(l)]
        substations = [l for l in substations if free(l)]
    if AS:  # 1.17 Architecture Paint: lots in painted cells take that style's walls, facades, roofs and weathering
        for l in lots:  # (lots are copies here, so the layout cache never sees a style)
            s = lstyle(l["c"])
            if s != P["region"]:
                l["style"] = s
    for l in lots if A["overrides"] else ():  # 1.18 Manual Overrides: one building's height, type and style, set by hand
        o = A["overrides"].get(l["id"])
        if not o or l.get("stamp"):
            continue
        if l["id"] not in AL:  # a locked building keeps its recorded height and type
            if "h" in o:
                l["h"] = float(o["h"])
            if "fam" in o:
                if "fam" in l:
                    l["fam"] = o["fam"]
                l["family"] = o["fam"] if o["fam"] in FAMILIES else "block"
            if "model" in o:  # 1.23 Art Direct: the asset chosen by hand
                l["asset"] = o["model"]
            if "seed" in o:  # 1.23 Regenerate: the pick rerolled this many times
                l["reseed"] = int(o["seed"])
        if "style" in o:
            if o["style"] == P["region"]:
                l.pop("style", None)
            else:
                l["style"] = o["style"]

    lap("zoning+heights")
    if hfun:  # buildings stand on the lowest corner of their lot (the uphill side sits in the slope); none in water
        kept = []
        for l in lots:
            hs = [float(hfun(q[0], q[1])) for q in l["box"]]
            if wl is not None and min(hs) < wl + .5:
                continue
            l["y0"] = min(hs)
            kept.append(l)
        lots = kept
        park_lots = [l for l in park_lots if wl is None or float(hfun(*l["c"])) >= wl + .5]
    fplots = footprint_lots(polys + gone_fp, lines, skyline, A["overrides"], AL, hfun, lambda c: AZ.get(akey(c)))  # 1.32: GIS footprints are buildings of the index too
    gwater = [f["ring"] for f in polys if f["kind"] == "water" and f.get("src") != "site:lake"]  # 1.32: the water of a map
    _lot_index(root, lots + fplots, skip, lines, A["site"], gwater)
    FPLOTS = {l["id"]: l for l in fplots}
    LOTS[root]["conflicts"] = conflicts  # 1.23: pinned buildings a road now runs over
    for i, e in A["edit"].items():  # 1.32: a deployed asset keeps its own height: a pick (Deploy Asset, hover) reaches its top
        r = LOTS[root]["row"].get(i)
        if r is not None and e.get("model") and e.get("fit") == "keep":
            try:
                sz = asset_size(e["model"])
            except ValueError:
                continue
            w, d = LOTS[root]["wd"][r]
            LOTS[root]["h"][r] = max(LOTS[root]["h"][r], sz[1] * direct_fit(w, d, sz) * float(e.get("s", 1.0)))
    if not P["bp_preview"]:  # 1.25: what the impact of a preview compares with
        ACCEPTED[root] = LOTS[root]

    # tiles: a feature is owned by the tile holding its bbox centre
    size = P["tile_size"]

    def tile_of(pts):
        cx = (min(p[0] for p in pts) + max(p[0] for p in pts)) / 2
        cz = (min(p[-1] for p in pts) + max(p[-1] for p in pts)) / 2
        return math.floor(cx / size), math.floor(-cz / size)

    tiles = {}
    for key, items in (("lines", lines), ("polys", [f for f in polys if f["kind"] in ("footprint", "water")])):
        for f in items:
            tiles.setdefault(tile_of(f["pts"]), {}).setdefault(key, []).append(f)
    for l in lots:
        if l["id"] in skip:  # a suppressed lot still holds its ground, so neighbours do not shift
            continue
        tiles.setdefault(tile_of([l["c"]]), {}).setdefault("lots", []).append(l)

    for l in park_lots:
        tiles.setdefault(tile_of([l["c"]]), {}).setdefault("parks", []).append(l)
    osite = A["site"]  # 1.22 Blueprint lakes and parks: bands, lawns, walls, trees and bridges, by owner tile
    if osite.get("lakes") or osite.get("parks"):
        for r in osite.get("lakes", ()):
            tiles.setdefault(tile_of(r.get("beach") or r["pts"]), {}).setdefault("bands", []).append(r)
        for r in osite.get("parks", ()):
            tiles.setdefault(tile_of(r["pts"]), {}).setdefault("lawns", []).append(r)
        for k, s in enumerate(park_walls(osite, lines, P)):
            tiles.setdefault(tile_of(list(s)), {}).setdefault("pwalls", []).append(("pw_%d" % k, s))
        for it in open_trees(osite, lines, P):
            tiles.setdefault(tile_of([(it[1][0], it[1][2])]), {}).setdefault("otrees", []).append(it)
    if osite.get("lakes") or gwater:
        for k, (rid, piece, w) in enumerate(lake_bridges(lines, osite, gwater)):
            tiles.setdefault(tile_of(piece), {}).setdefault("bridges", []).append(("%s_br%d" % (rid, k), piece, w))
    for l in substations:
        if wl is None or float(hfun(*l["c"])) >= wl + .5:
            tiles.setdefault(tile_of([l["c"]]), {}).setdefault("substations", []).append(l)
    if P["infill"] and P["lot_method"] == "parcels" and flots is None:  # the parcels of the last placed plan
        for _, pr in _LOT_CACHE.get("parcels", ()):
            tiles.setdefault(tile_of(pr), {}).setdefault("parcels", []).append(pr)
    if P["park_density"] > 0 and zoning and P["infill"] and P["lot_method"] == "parcels" and flots is None:  # Park Trees: whole parcels
        for pid, pr in _LOT_CACHE.get("parcels", ()):
            mid = (sum(q[0] for q in pr) / len(pr), sum(q[1] for q in pr) / len(pr))
            if zone_of(mid) == "park" and (wl is None or float(hfun(*mid)) >= wl + .5):
                tiles.setdefault(tile_of([mid]), {}).setdefault("parkparcels", []).append((pid, pr))
    def pad_zone(bi, ring, mid):  # a drawn district (1.16) colours the blocks whose centre it holds
        dz = A["districts"] and authored_district_at(A, mid[0], mid[1])
        if dz:
            return next(d["zone"] for d in A["districts"] if d["id"] == dz)
        return zone_of(mid) if block_of(mid) == bi else bzone.get(bi) or zone_of(ring[0])

    if zoning and by_block:  # ground pads: the block itself, owned by the tile that holds its centre
        for bi, (bid, ring, area) in enumerate(blocks):
            mid = (sum(q[0] for q in ring) / len(ring), sum(q[1] for q in ring) / len(ring))
            tiles.setdefault(tile_of([mid]), {}).setdefault("blockpads", {}).setdefault(pad_zone(bi, ring, mid), []).append(ring)
    elif zoning and flots is None:  # ground pads: one rectangle per zone cell, owned by the tile that holds its centre
        for ci in range(math.floor(lo[0] / gx), math.floor(hi[0] / gx) + 1):
            for cj in range(math.floor(lo[2] / gz), math.floor(hi[2] / gz) + 1):
                r = (max(ci * gx, lo[0]), max(cj * gz, lo[2]), min((ci + 1) * gx, hi[0]), min((cj + 1) * gz, hi[2]))  # clamp to the city
                mid = ((r[0] + r[2]) / 2, (r[1] + r[3]) / 2)
                if r[2] - r[0] < 1 or r[3] - r[1] < 1 or (bounds and not any(_in_poly(mid, b) for b in bounds)):
                    continue
                tiles.setdefault(tile_of([mid]), {}).setdefault("pads", {}).setdefault(zone_cell(ci, cj), []).append(r)

    if xids and zoning and by_block:  # 1.36: a boundary drawn on a converted city carries its own ground (the plan's blocks have none there)
        for r in boundary_ground(A["site"]):
            mid = ((r[0] + r[2]) / 2, (r[1] + r[3]) / 2)
            if not any(_in_poly(mid, ring) for _, ring, _ in blocks):
                tiles.setdefault(tile_of([mid]), {}).setdefault("xpads", {}).setdefault(zone_of(mid), []).append(r)

    blk_zone = []
    if hfun and zoning and by_block:  # zone of each block, as its ground pad would get it
        for bi, (bid, ring, _) in enumerate(blocks):
            mid = (sum(q[0] for q in ring) / len(ring), sum(q[1] for q in ring) / len(ring))
            blk_zone.append(pad_zone(bi, ring, mid))
    water_polys = [(f["ring"], min(float(hfun(*q)) for q in f["ring"])) for f in polys if f["kind"] == "water"] if hfun else []
    lap("tile index")
    _looks(stage, root, top, dict(P, zone_colors=zc))

    def bind(path, mat):
        UsdShade.MaterialBindingAPI.Apply(stage.GetPrimAtPath(path)).Bind(UsdShade.Material.Get(stage, "%s/Looks/%s" % (root, mat)))

    def tag(prim, f, **extra):
        p = f["props"]
        prim.SetCustomDataByKey("metropolaris", dict(
            id=f["id"], sourceId=f["src"], name=str(p.get("name", "")), alias=str(p.get("name:en", "")),
            level=f["level"], **dict({k: str(p[k]) for k in ("oneway", "lanes", "bridge", "layer") if k in p}, **extra)))

    ground_bb = [(g, min(q[0] for q in g["pts"]) - g["width"] / 2 - 1, min(q[2] for q in g["pts"]) - g["width"] / 2 - 1,
                  max(q[0] for q in g["pts"]) + g["width"] / 2 + 1, max(q[2] for q in g["pts"]) + g["width"] / 2 + 1)
                 for g in lines if not g["elevated"]]  # for the pillar test below
    models = list(P["models"])  # (family, usd file, stretch)
    heroes = {h["id"]: h for h in P["heroes"]}  # id -> dict(t, ry, s, model, hide)
    for i, e in A["edit"].items():  # 1.26 Edit Building: an authored edit wins over a (pre-1.26) hero row
        heroes[i] = dict(id=i, hide=False, **dict(EDIT_NEUTRAL, **e))
    pats = P["tiles_loaded"].split() or ["*"]
    lib = list(P["library"])
    libkey = hash(tuple(m["name"] for m in lib))  # content, not identity: same library = same cached fits
    bank = list(P["bank"])  # Building Bank models: tried first, for the lots of their district and building type
    allm = lib + bank  # prototype index space: library models, then bank models
    bankkey = hash(tuple((m["name"], m["zone"], m["type"], m["weight"]) for m in bank))
    bank_rows = {}

    deploy = P["deploy"] != "off"  # 1.27: the bank is the Deploy snapshot

    def bank_fit(l, zone, typ):
        """Index into allm of the bank model that best fits lot l among the rows serving its district and type (typ
        None: any type of the district, 1.27 Match's stand-in)."""
        if (zone, typ) not in bank_rows:  # hand-made rows win; tagged assets serve only what no row covers
            serve = [j for j, m in enumerate(bank) if m["zone"] in ("any", zone) and (typ is None or m["type"] in ("any", typ))]
            bank_rows[zone, typ] = [j for j in serve if not bank[j].get("tag")] or serve
        idx = bank_rows[zone, typ]
        r = _fit([bank[j] for j in idx], (bankkey, zone, typ), l, P["seed_massing"]) if idx else None
        return None if r is None else len(lib) + idx[r]
    report = dict(tiles=[], loaded=[], buildings=0, heroes=0, streets=len(lines), fallbacks=0, bank=0, filled=0, zones=zone_counts,
                  pin_conflicts=len(conflicts), badModels=[])
    fill_pools = {}

    def fill_fit(l, zone):
        """Fill Unfitted Lots (1.10): index into allm of the model whose proportions are closest to lot l, from the bank
        rows of its district (any district when none, then the library). It is stretched to the lot, so no lot keeps a
        placeholder; a stable per-lot pick among the near-equal best three gives variety."""
        if zone not in fill_pools:
            live = [len(lib) + j for j, m in enumerate(bank) if m.get("weight", 1.0) > 0]
            fill_pools[zone] = [k for k in live if allm[k]["zone"] in ("any", zone)] or (
                [] if deploy else live or list(range(len(lib))))  # 1.27 Deploy: only the district's own assets
        pool = fill_pools[zone]
        if not pool:
            return None
        cost = sorted((abs(math.log(l["w"] / allm[k]["w"] * allm[k]["h"] / l["h"])) +
                       abs(math.log(l["d"] / allm[k]["d"] * allm[k]["h"] / l["h"])), k) for k in pool)
        near = [k for e, k in cost if e < cost[0][0] + .15][:3]
        return near[int(_rand(P["seed_massing"], "fill" + l["id"]) * len(near))]
    # camera bookmarks: pedestrian looking up the widest ground street, and the skyline
    ground = [f for f in lines if f["kind"] != "rail" and not f["elevated"]] or lines
    cam_eye = cam_dir = None
    if ground:  # longest ground way: real data is cut into short segments, the widest one is often a stub

        def plan_len(f):
            return sum(math.hypot(b[0] - a[0], b[2] - a[2]) for a, b in zip(f["pts"], f["pts"][1:]))

        # longest wins; among equals the one nearest the middle, so a grid does not pick its outer edge
        # the street nearest the middle among the long ones, so the bookmark looks down a central street,
        # not along a perimeter road or a stub
        dist = lambda f: math.hypot(sum(q[0] for q in f["pts"]) / len(f["pts"]) - ctr[0], sum(q[2] for q in f["pts"]) / len(f["pts"]) - ctr[2])
        longest = max(plan_len(f) for f in ground)
        main = min((f for f in ground if plan_len(f) >= min(150, longest * .5)), key=lambda f: (round(dist(f)), -round(plan_len(f)), f["id"]))
        (eye, d), = list(_walk(main["pts"], 1e9, plan_len(main) * .15))[:1]
        off = main["width"] / 2 + min(.5, P["sidewalk"] / 2)  # stand at the right-hand curb, not in a traffic lane
        eye = cam_eye = (eye[0] - d[1] * off, eye[1] + .2, eye[2] + d[0] * off)
        cam_dir = (d[0], d[1])
        _camera(stage, top + "/Cameras/Street", (eye[0], eye[1] + 1.7, eye[2]),  # looking up the street's centre line
                (eye[0] + d[0] * 60 + d[1] * off, eye[1] + 15, eye[2] + d[1] * 60 - d[0] * off))
    diag = math.hypot(hi[0] - lo[0], hi[2] - lo[2])
    g0 = gy(ctr[0], ctr[2])
    _camera(stage, top + "/Cameras/Skyline", (ctr[0] + diag * .4, g0 + max(P["max_height"] * .6, diag * .06), ctr[2] + diag * .5),
            (ctr[0], g0 + P["max_height"] * .3, ctr[2]))
    _camera(stage, top + "/Cameras/Plan", (ctr[0], diag * 2, ctr[2] + .001), (ctr[0], 0, ctr[2]))  # top-down zone plan
    for c in A["site"]["cameras"]:  # 1.21 Blueprint Site: the artist's shot cameras
        sp = "%s/Cameras/%s" % (top, shot_prim_name(c["name"]))
        _camera(stage, sp, c["pos"], c["target"])
        UsdGeom.Camera(stage.GetPrimAtPath(sp)).GetFocalLengthAttr().Set(c["focal"])
    pc = UsdGeom.Camera(stage.GetPrimAtPath(top + "/Cameras/Plan"))
    pc.CreateProjectionAttr("orthographic")
    pc.CreateHorizontalApertureAttr(max(hi[0] - lo[0], hi[2] - lo[2]) * 10.4 * 16 / 9)  # 16:9 frame, whole city tall
    pc.CreateVerticalApertureAttr(max(hi[0] - lo[0], hi[2] - lo[2]) * 10.4)
    pc.CreateClippingRangeAttr(Gf.Vec2f(1, diag * 4))
    if P["atmo_fog"] and not P.get("atmo_later"):  # the HDA authors it in its atmosphere node (cook_atmosphere)
        author_global_atmosphere(stage, top, P, lo, hi)
    rs = UsdRender.Settings.Define(stage, top + "/Render/Settings")
    rs.CreateResolutionAttr(Gf.Vec2i(1280, 720))
    rs.CreateCameraRel().SetTargets([top + "/Cameras/Skyline"])
    rs.CreateIncludedPurposesAttr(["default", "render"])  # 1.37: renders always take the full models, never the viewport proxies

    # ---- street level: sidewalks, markings, lights, furniture, trees, vehicles, people (cached; LOD filters after)
    lod = None
    if P["lod_camera"]:
        cp = stage.GetPrimAtPath(P["lod_camera"])
        if not cp:
            raise ValueError("Detail camera %r not found" % P["lod_camera"])
        lod = UsdGeom.Xformable(cp).ComputeLocalToWorldTransform(Usd.TimeCode.Default()).ExtractTranslation()

    def near(layer, q):
        r = LOD_DIST["vegetation" if layer.startswith("veg:") else "keyzones" if layer.startswith("kz:") else layer] * P["lod_scale"]
        return lod is None or (q[0] - lod[0]) ** 2 + (q[1] - lod[1]) ** 2 + (q[2] - lod[2]) ** 2 < r * r

    def kits(src, words, maxh=99.0, maxw=99.0):
        return [m for m in P[src] if any(w_ in m["name"] for w_ in words) and m["h"] <= maxh and max(m["w"], m["d"]) <= maxw]
    choice = dict(hydrant=[m["name"] for m in kits("props_lib", ("FireHydrant",))],
                  bin=[m["name"] for m in kits("props_lib", ("TrashBin",))],
                  props=[m["name"] for m in kits("props_lib", ("Crate", "CardboardBox", "Barrier", "Trashbag", "Tyre", "GasTank"), 1.5)],
                  roof=[m["name"] for m in P["roof_lib"] if m["h"] <= 6 and max(m["w"], m["d"]) <= 10])
    for k_, ms_ in sorted(P["street_lib"].items()):  # tagged assets fill the kinds the Model Library leaves empty
        choice[k_] = choice.get(k_) or [m["name"] for m in ms_ if k_ != "props" or m["h"] <= 3]
    specs = dict(PROXY)
    specs.update({m["name"]: m for m in list(P["props_lib"]) + list(P["roof_lib"]) + [m for ms_ in P["street_lib"].values() for m in ms_]})
    _LOT_CACHE["model_files"] = {k_: s_["file"] for k_, s_ in specs.items() if isinstance(s_, dict) and s_.get("file")}  # 1.37 Inspect
    skey = ("street", tuple((g["id"], tuple(g["pts"]), g["width"], road_lanes(g) if g["kind"] == "road" else ())
                            for g in lines),
            tuple(P[k] for k in ("sidewalk", "seed_dressing", "lay_roads", "view_paint", "lay_lights", "lay_furniture", "lay_trees",
                                 "lay_vehicles", "lay_people", "dens_vehicles", "dens_people", "dens_trees", "dens_furniture",
                                 "light_spacing", "zone_mode", "seed_zone", "core_size", "suburb_ring", "farm_ring",
                                 "park_amount", "industrial_amount", "zone_noise", "terrain_relief", "terrain_scale",
                                 "seed_terrain", "lay_water", "water_level", "region", "lay_utilities", "lay_roaddetail",
                                 "lay_weathering", "weather_amount", "seed_weather", "lay_micro",
                                 "lay_promenade", "promenade_spacing", "dress_curb")) +
            tuple(P["var_%s_%s" % (g, k)] for g in VAR_SCATTER for k in VAR_SCATTER_KEYS),  # 1.33 Variation
            tuple(sorted(choice.items(), key=str)),
            repr([(f["id"], f["ring"]) for f in polys if f["kind"] == "water"]) if P["lay_promenade"] else None,
            bool(zoning), len(painted), tuple(sorted(A["ground"].items())))  # 1.19: street life stands on the sculpted ground
    if _LOT_CACHE.get("skey") == skey:
        street = _LOT_CACHE["street"]
    else:
        street = _street_scatter(_road_spans(lines, P["sidewalk"]), P, zone_of if zoning else None, choice, gy)
        if P["lay_promenade"]:  # 1.23 11 Dress
            street["promenade"] = _promenade([(f["id"], f["ring"]) for f in polys if f["kind"] == "water"], P, gy,
                                             _ground_roads(lines))
        _LOT_CACHE.update(skey=skey, street=street)
    VG, planted = _vegetation(P, A, osite, park_lots, zone_of if zoning else None, flots, polys, lines, choice, gy, hfun, wl, skey)
    if VG:  # 1.37 Vegetation: the Plantings' layers are street layers "veg:<name>" (Dress, Demolish, swaps, Inspect, ID AOVs)
        street = dict(street, **VG)
    KZ, kzmeta = _keyzones(P, A, lines, lots, choice, specs, gy, skey)  # 1.39 Key Zones: layers "kz:<zone>:<layer>", merged like the Plantings'
    if KZ:
        street = kz_overlap_filter(dict(street, **KZ), kzmeta["zones"], kzmeta["ring"])  # a zone set to Replace / Exclude takes the city's items out
    report["kz_missing"], report["kz_stale"] = kzmeta["missing"], kzmeta["stale"]
    if kzmeta.get("warnings"):
        report.setdefault("warnings", []).extend(kzmeta["warnings"])
    DW = A["dress"]  # 1.23 11 Dress: painted weights thin a layer per cell; a stable draw per item, nothing else moves
    if DW:
        def kept(layer, it):
            wt = DW[layer].get(akey((it[2][0], it[2][2])), 1.0)
            return wt >= 1.0 or _rand(P["seed_dressing"], "dress:" + it[0]) < wt
        street = {k: ([it for it in v if kept(k, it)] if k in DW else v) for k, v in street.items()}
    RM = A["removed"]  # 1.36 Demolish: assets taken out one by one, by position
    if RM:
        street = {k: ([it for it in v if not any(abs(it[2][0] - x) < REMOVE_TOL and abs(it[2][2] - z) < REMOVE_TOL for x, z in RM[k])]
                      if k in RM and k not in NOT_ASSETS else v) for k, v in street.items()}
    SW = A["swapped"]  # 1.37 Deploy anything: items swapped one by one for a Library asset
    if SW:
        street = _apply_swaps(street, SW, specs)
    # street items sorted into tiles: cached too, so a look or massing edit on a huge city skips 100k+ lookups
    tkey = (skey, size, None if lod is None else tuple(lod), P["lod_scale"], cam_eye, cam_dir, repr(sorted(DW.items())),
            repr(sorted(RM.items())), repr(sorted(SW.items())), _LOT_CACHE.get("vkey"), _LOT_CACHE.get("kzkey"))

    def in_face(layer, q):
        """Nothing stands in the Street camera's face; no tree in the first 30 m of its view down the curb."""
        vx, vz = q[0] - cam_eye[0], q[2] - cam_eye[2]
        f = vx * cam_dir[0] + vz * cam_dir[1]
        return vx * vx + vz * vz < 49 or (layer == "trees" and 0 < f < 30 and abs(vx * cam_dir[1] - vz * cam_dir[0]) < 3.5)
    if _LOT_CACHE.get("tkey") == tkey:
        street_tiles = _LOT_CACHE["street_tiles"]
    else:
        street_tiles = {}
        for layer, items in street.items():
            for it in items:
                if layer in ("sidewalks", "cables"):  # lines: owned by the tile of their middle point
                    q = it[1][len(it[1]) // 2]
                    if layer == "sidewalks" or near(layer, q):
                        street_tiles.setdefault((math.floor(q[0] / size), math.floor(-q[-1] / size)), {}).setdefault(layer, []).append(it)
                elif near(layer, it[2]) and not (cam_eye and layer in ("trees", "lights", "furniture", "people") and
                                                 in_face(layer, it[2])):
                    street_tiles.setdefault((math.floor(it[2][0] / size), math.floor(-it[2][2] / size)), {}).setdefault(layer, []).append(it)
        _LOT_CACHE.update(tkey=tkey, street_tiles=street_tiles)
    report["scatter"] = {k: sum(len(v.get(k, ())) for v in street_tiles.values()) for k in street}
    ROOF = {"block": (1.0, 1.0), "setback": (1.0, .55), "factory": (.7, 1.0)}

    def roof_and_props(l, roof_out, prop_out):
        """Rooftop units on a placeholder building's roof, props in front of shops and factories."""
        rng = random.Random("%s:rp:%s" % (P["seed_dressing"], l["id"]))
        cx, cz, (t0, t1) = l["c"][0], l["c"][1], l["t"]
        world = lambda lx, lz, y: (cx + t0 * lx - t1 * lz, y + l.get("y0", 0.0), cz + t1 * lx + t0 * lz)
        fam = l.get("fam", l["family"])
        R = REGIONS[l.get("style", P["region"])]  # 1.17 Architecture Paint: the lot's painted style, else the Region
        if P["lay_rooftop"] and "tanks" in R.get("extras", ()) and fam in ("block", "setback") and rng.random() < .55:
            yf, wf = ROOF[fam]
            q = world(l["w"] * wf * (rng.random() - .5) * .5, l["d"] * wf * (rng.random() - .5) * .5, l["h"] * yf)
            if near("rooftop", q):  # timber water tank on legs
                roof_out.append(("%s_tank" % l["id"], "tank", q, rng.random() * 6.28, (1, 1, 1)))
        if P["lay_rooftop"] and R.get("roof_units", True) and fam in ROOF and rng.random() < .85:
            yf, wf = ROOF[fam]
            for k in range(min(6, max(1, int(l["w"] * l["d"] * wf * wf / 300)))):
                u, v = rng.random(), rng.random()
                if fam == "factory" and u > .6 and v > .6:
                    continue  # chimney corner
                q = world((u - .5) * l["w"] * wf * .75, (v - .5) * l["d"] * wf * .75, l["h"] * yf)
                if near("rooftop", q):
                    kind = rng.choice(choice["roof"] or ["ac"])
                    roof_out.append(("%s_r%d" % (l["id"], k), kind, q, math.atan2(-t1, t0) + rng.randrange(4) * math.pi / 2, (1, 1, 1)))
        if P["lay_props"] and l.get("zone") in STREET and rng.random() < STREET[l["zone"]]["props"]:
            nx, nz = l["n"]
            for k in range(2 + rng.randrange(3)):
                along = (rng.random() - .5) * l["w"] * .8
                px, pz = cx - nx * (l["d"] / 2 + .6) + t0 * along, cz - nz * (l["d"] / 2 + .6) + t1 * along
                q = (px, .2 + gy(px, pz), pz)
                if near("props", q):
                    prop_out.append(("%s_u%d" % (l["id"], k), rng.choice(choice["props"] or ["crate", "bag"]), q, rng.random() * 6.28, (1, 1, 1)))

    # Tiles depend on everything but the look: a look-only edit copies the last tiles back (one C++ copy of the
    # specs) instead of authoring 100k+ instances again. Zone Plan differs (wall colours, property line purpose).
    tile_key = (repr(sorted(((k, v) for k, v in P.items() if k not in LOOK_ONLY and k not in OPTIMIZE_ONLY and not atmo_only(k)), key=lambda kv: kv[0])), P["look"] == "plan",
                tuple((g["id"], tuple(g["pts"]), g["width"]) for g in lines), repr([f for f in F if f["kind"] not in ("road", "rail", "walkway")]),
                None if lod is None else tuple(lod), cam_eye, root)
    tiles_path = Sdf.Path(root + "/Tiles")
    reuse = _TILE_CACHE.get("key") == tile_key
    # Static parts (ground, water, roads, sidewalks, street life, utilities) do not depend on massing, dressing or
    # facades: a massing edit copies them from the last build and authors only the buildings.
    static_key = (skey, tuple((g["id"], tuple(g["pts"]), g["width"]) for g in lines), repr([f for f in F if f["kind"] not in ("road", "rail", "walkway")]),
                  tuple(P[k] for k in ("tile_size", "tiles_loaded", "zone_tint", "deck_thickness", "support_spacing", "level_height",
                                       "road_width", "lot_frontage", "lot_depth", "lot_rows", "lot_method", "seed_layout", "infill",
                                       "lay_rails", "rail_spacing")),
                  None if lod is None else tuple(lod), cam_eye, root,
                  None if flots is None else (tuple(sorted(tiles)), tuple(lo), tuple(hi)),  # the fill makes and drops tiles
                  repr(A["site"].get("parks")),  # 1.22: lawns live under Terrain (lakes are in F already)
                  repr([A["site"].get(k) for k in ("cell", "cells", "areas", "cuts")]) if xids else None,  # 1.36: the added boundary's ground
                  repr(sorted(DW.items())), repr(sorted(RM.items())), repr(sorted(A["swapped"].items())),
                  _LOT_CACHE.get("vkey"),  # 1.23 Dress
                  repr([(z, v["overlap"], v["priority"], tuple(v["targets"]), v["ring"]) for z, v in sorted(kzmeta["zones"].items())
                        if v["overlap"] in ("replace", "exclude")]))  # 1.39: a zone that cuts the city's street items changes the static dressing: painted weights thin the static dressing too; 1.36 removed assets
    static_hit = not reuse and _TILE_CACHE.get("static_key") == static_key
    street_spans = {}  # 1.35: ground street id -> {stretch: span}; None -> {id: cut vertices}; made at the first street ribbon
    atmo_lots, atmo_roof = [], []  # 1.28: buildings and rooftop units the atmosphere sources come from
    picks = {}  # 1.23 Populate: lot id -> (asset, source, palette key, no fit, reasons); explain_lot reads it
    if reuse:
        Sdf.CopySpec(_TILE_CACHE["layer"], tiles_path, lyr, tiles_path)
        report.update(json.loads(_TILE_CACHE["report"]))
        picks = _TILE_CACHE.get("picks", {})
        atmo_lots, atmo_roof = _TILE_CACHE.get("atmo", ([], []))
    pals, pools = ({} if P["deploy"] != "off" else A.get("palettes") or {}), {}  # 1.27: Deploy replaces the palettes
    rnames ={g["id"]: str(g["props"].get("name") or "") for g in lines}

    def pool(pk):  # the models a palette allows, once per build
        if pk not in pools:
            pools[pk] = palette_pool(allm, pals[pk])
        return pools[pk]

    stems = {}  # 1.23 Art Direct: asset name -> index into allm (the first of that name)
    for k, mdl in enumerate(allm):
        stems.setdefault(asset_stem(mdl), k)

    def plabel(pk):
        kind, _, v = pk.partition(":")
        return v if kind == "zone" else "street %s" % (rnames.get(v) or v)
    croads = []

    def is_corner(l):
        """1.23: a lot a second ground road passes close to (two, for a lot that faces no road). The lots of a crossing
        stop a lot depth short of the cross street (its own lots fill that strip), so the reach adds a lot depth."""
        if not croads:
            croads.extend((g, min(q[0] for q in g["pts"]), min(q[2] for q in g["pts"]), max(q[0] for q in g["pts"]),
                           max(q[2] for q in g["pts"])) for g in _ground_roads(lines))
        cx, cz = l["c"]
        reach, near_ = max(l["w"], l["d"]) / 2 + P["sidewalk"] + P["lot_depth"] + 2.0, 0
        for g, x0, z0, x1, z1 in croads:
            if g["id"] == l.get("road") or not (x0 - reach - g["width"] <= cx <= x1 + reach + g["width"]
                                                and z0 - reach - g["width"] <= cz <= z1 + reach + g["width"]):
                continue
            near_ += float(_line_dists(np.array([cx]), np.array([cz]), g["pts"])[0]) - g["width"] / 2 <= reach
        return near_ >= (1 if l.get("road") else 2)
    lap("setup")
    for (ix, iz) in (() if reuse else sorted(tiles)):
        t = tiles[(ix, iz)]
        name = ("T_%03d_%03d" % (ix, iz)).replace("-", "m")
        tp = "%s/Tiles/%s" % (root, name)
        prim = UsdGeom.Xform.Define(stage, tp).GetPrim()
        report["tiles"].append(name)
        if not any(fnmatch.fnmatch(name, p) for p in pats):
            prim.SetActive(False)  # unloaded: nothing below is generated
            continue
        report["loaded"].append(name)
        for s in ("Terrain", "Water", "Transport", "Blocks", "Structures", "Dressing"):
            UsdGeom.Scope.Define(stage, "%s/%s" % (tp, s))
        for s, m in (("Terrain", "ground"), ("Water", "water"), ("Transport", "road"), ("Blocks", "concrete"), ("Structures", "concrete")):
            bind("%s/%s" % (tp, s), m)
        x0, x1, z0, z1 = ix * size, (ix + 1) * size, -iz * size, -(iz + 1) * size
        if static_hit:
            pass  # ground, roads and street layers come from the static cache after the loop
        elif hfun:  # draped ground: one grid mesh per tile; area-type colours are face subsets
            n_ = max(8, int(size / 8))
            X, Z = np.meshgrid(np.linspace(x0, x1, n_ + 1), np.linspace(z0, z1, n_ + 1))
            Y = hfun(X, Z)
            for ring, lev in water_polys:  # lakes and rivers from the plan: carved below their surface
                if min(q[0] for q in ring) < x1 and max(q[0] for q in ring) > x0 and min(q[1] for q in ring) < z0 and max(q[1] for q in ring) > z1:
                    m_ = _pip(X, Z, ring)
                    Y[m_] = np.minimum(Y[m_], lev - 1.5)
            v = np.arange((n_ + 1) ** 2).reshape(n_ + 1, n_ + 1)[:-1, :-1].ravel()
            quads = np.stack([v, v + 1, v + n_ + 2, v + n_ + 1], 1).ravel()
            gp = tp + "/Terrain/ground"
            gm = UsdGeom.Mesh(_mesh(stage, gp, np.stack([X.ravel(), Y.ravel(), Z.ravel()], 1), np.full(n_ * n_, 4), quads, smooth=True))
            if zoning and flots is None:  # Blueprint: plain ground, the buildings carry the district colours
                fx, fz = ((X[:-1, :-1] + X[1:, 1:]) / 2).ravel(), ((Z[:-1, :-1] + Z[1:, 1:]) / 2).ravel()
                fzone = np.full(fx.shape, "", object)
                if by_block:
                    for (bid, ring, _), bz in zip(blocks, blk_zone):
                        if min(q[0] for q in ring) < x1 and max(q[0] for q in ring) > x0 and min(q[1] for q in ring) < z0 and max(q[1] for q in ring) > z1:
                            fzone[_pip(fx, fz, ring)] = bz
                else:
                    ci_, cj_ = np.floor(fx / gx).astype(int), np.floor(fz / gz).astype(int)
                    for c in set(zip(ci_.tolist(), cj_.tolist())):
                        fzone[(ci_ == c[0]) & (cj_ == c[1])] = zone_cell(*c)
                mb = UsdShade.MaterialBindingAPI.Apply(gm.GetPrim())
                for z in sorted(set(fzone.tolist()) - {""}):
                    sub = mb.CreateMaterialBindSubset(z, Vt.IntArray(np.nonzero(fzone == z)[0].tolist()), UsdGeom.Tokens.face)
                    UsdShade.MaterialBindingAPI.Apply(sub.GetPrim()).Bind(UsdShade.Material.Get(
                        stage, "%s/Looks/%s" % (root, ("zoneground_" + z) if P["zone_tint"] else "ground")))
            if wl is not None:  # open water up to the water level, under the deck height of causeways
                _mesh(stage, tp + "/Water/level", [(x0, wl, z0), (x1, wl, z0), (x1, wl, z1), (x0, wl, z1)], [4], [0, 1, 2, 3])
        elif zoning and flots is None:  # the land is the zone pads
            UsdGeom.Scope.Define(stage, tp + "/Terrain/Zones")
            for z, rings in t.get("blockpads", {}).items():
                pts, counts, idx = [], [], []
                for ring in rings:
                    o = len(pts)
                    pts += [(x, .02, zz) for x, zz in ring]
                    rk = (len(ring), ring[0], ring[len(ring) // 2])
                    if rk not in _TRI_CACHE:  # ear clipping is O(n^2): blocks keep their triangles across cooks
                        if len(_TRI_CACHE) > 50000:
                            _TRI_CACHE.clear()
                        _TRI_CACHE[rk] = _earclip(ring)
                    for tri in _TRI_CACHE[rk]:
                        counts.append(3)
                        idx += [o + i for i in tri]
                zp = "%s/Terrain/Zones/%s" % (tp, z)
                _mesh(stage, zp, pts, counts, idx)
                stage.GetPrimAtPath(zp).SetCustomDataByKey("metropolaris", dict(kind="zone", zone=z, cells=len(rings), ownerTile=name))
                bind(zp, ("zoneground_" + z) if P["zone_tint"] else "ground")
            for z, rects in t.get("pads", {}).items():
                pts = [q for r in rects for q in ((r[0], .02, r[1]), (r[2], .02, r[1]), (r[2], .02, r[3]), (r[0], .02, r[3]))]
                zp = "%s/Terrain/Zones/%s" % (tp, z)
                _mesh(stage, zp, pts, [4] * len(rects), list(range(len(pts))))
                stage.GetPrimAtPath(zp).SetCustomDataByKey("metropolaris", dict(kind="zone", zone=z, cells=len(rects), ownerTile=name))
                bind(zp, ("zoneground_" + z) if P["zone_tint"] else "ground")
            for z, rects in t.get("xpads", {}).items():  # 1.36: the ground of a boundary added to a converted city, just under the blocks' pads
                pts = [q for r in rects for q in ((r[0], .015, r[1]), (r[2], .015, r[1]), (r[2], .015, r[3]), (r[0], .015, r[3]))]
                zp = "%s/Terrain/Zones/x_%s" % (tp, z)
                _mesh(stage, zp, pts, [4] * len(rects), list(range(len(pts))))
                stage.GetPrimAtPath(zp).SetCustomDataByKey("metropolaris", dict(kind="zone", zone=z, cells=len(rects), ownerTile=name))
                bind(zp, ("zoneground_" + z) if P["zone_tint"] else "ground")
        else:
            _mesh(stage, tp + "/Terrain/ground", [(x0, 0, z0), (x1, 0, z0), (x1, 0, z1), (x0, 0, z1)], [4], [0, 1, 2, 3])
        for r in (() if static_hit else t.get("bands", ())):  # 1.22: a lake's green band, under its water at the shore
            if r["band"] > 0:
                bp = "%s/Terrain/LakeBands/%s" % (tp, r["id"])
                bline = r.get("beach") or r["pts"]  # 1.36: a shore's band is sand along its coast line only
                bshut = r.get("closed", not r.get("beach"))
                blift = .025 if r.get("beach") else .02
                _mesh(stage, bp, *_ribbon([(x, blift, z) for x, z in bline + (bline[:1] if bshut else [])], 2 * r["band"], 0.0,
                                          (lambda x, z, lift=blift: gy(x, z) + lift) if hfun else None))
                bind(bp, "sand" if r.get("beach") else "grass")
        for r in (() if static_hit else t.get("lawns", ())):  # 1.22: a park's lawn
            lp = "%s/Terrain/Parks/%s" % (tp, r["id"])
            tri = _earclip(r["pts"])  # never fails: a ring it cannot clip is fanned
            _mesh(stage, lp, [(x, gy(x, z) + .025, z) for x, z in r["pts"]], [3] * len(tri), [i for tr in tri for i in tr])
            bind(lp, "grass")
        if t.get("parcels"):  # property lines: rendered in the Zone Plan look, a viewport guide otherwise
            pc = UsdGeom.BasisCurves.Define(stage, tp + "/Terrain/Parcels")
            pc.CreateTypeAttr("linear")
            rings = [[(x, 0.0, z) for x, z in r + r[:1]] for r in t["parcels"]]
            if hfun:  # follow the ground between corners
                rings = [_densify3(r, 8.0) for r in rings]
            a = np.asarray([(x, .05 + gy(x, z), z) for r in rings for x, _, z in r], np.float32)
            pc.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(a))
            pc.CreateCurveVertexCountsAttr([len(r) for r in rings])
            pc.CreateWidthsAttr([.4])
            pc.SetWidthsInterpolation(UsdGeom.Tokens.constant)
            pc.CreateExtentAttr(Vt.Vec3fArray.FromNumpy(np.stack([a.min(0) - .2, a.max(0) + .2])))
            pc.CreatePurposeAttr("default" if P["look"] == "plan" else "guide")
            pc.GetPrim().SetCustomDataByKey("metropolaris", dict(kind="parcels", count=len(t["parcels"]), ownerTile=name))
            bind(tp + "/Terrain/Parcels", "paint")

        supports, hero_bands, sleepers = [], ([], []), []
        for f in (() if static_hit else t.get("lines", [])):
            scope = {"walkway": "Pedestrian", "rail": "Rail"}.get(f["kind"], "Elevated" if f["elevated"] else "Streets")
            thick = P["deck_thickness"] if f["elevated"] else 0.0
            path = "%s/Transport/%s/%s" % (tp, scope, f["id"])
            lift = .06 if f["elevated"] else .06 + _road_lift(f["width"])
            drape = (lambda x, z, lift=lift: gy(x, z) + lift) if hfun and not f["elevated"] else None
            tag(rp := _mesh(stage, path, *_ribbon([(x, y + lift, z) for x, y, z in f["pts"]], f["width"], thick, drape)), f,
                kind=f["kind"], width=f["width"], widthSource=f["wsrc"], ownerTile=name)
            if scope == "Streets":  # 1.35: the road material paints the lane lines, crosswalks and arrows from these
                if not street_spans:
                    cuts_ = {}
                    for sp_ in _road_spans(lines, P["sidewalk"], cuts_) if P["lay_roads"] else ():
                        street_spans.setdefault(sp_[0]["id"], {})[sp_[1]] = sp_
                    street_spans[None] = cuts_
                _street_primvars(rp, f, street_spans[None].get(f["id"], [0, len(f["pts"]) - 1]), street_spans.get(f["id"], {}))
            if scope == "Rail" and P["lay_rails"]:  # 1.37: the ribbon is the ballast bed; two rails on it, sleepers every rail_spacing m
                bind(path, "ballast")
                bed = [(x, y + lift, z) for x, y, z in f["pts"]]
                (rp_, rc_, ri_), sl_ = rail_parts(bed, f["width"], P["rail_spacing"])
                _mesh(stage, path + "_rails", rp_, rc_, ri_)
                bind(path + "_rails", "metal")
                sleepers += [("%s_%s" % (f["id"], s_[0]),) + s_[1:] for s_ in sl_ if near("rails", s_[2])]
            elif scope in ("Pedestrian", "Rail"):
                bind(path, "metal")
            if f["elevated"]:  # pillars, but never standing in a street below
                for k, (p, _) in enumerate(_walk(f["pts"], P["support_spacing"], P["support_spacing"] / 2)):
                    base = float(hfun(p[0], p[2])) if hfun else 0.0  # pillars reach the terrain, under water too
                    if p[1] - thick - base > 2 and not any(
                            x0 <= p[0] <= x1 and z0 <= p[2] <= z1 and _line_dist((p[0], p[2]), g["pts"]) < g["width"] / 2 + 1
                            for g, x0, z0, x1, z1 in ground_bb):
                        supports.append(("%s_s%02d" % (f["id"], k), 0, (p[0], base, p[2]), 0.0, (1.2, p[1] - thick - base, 1.2)))
        if sleepers:
            _cube_instancer(stage, tp + "/Transport/RailSleepers", sleepers)
            bind(tp + "/Transport/RailSleepers", "concrete")
        if supports:
            _cube_instancer(stage, tp + "/Structures/Supports", supports)
        if t.get("pwalls"):  # 1.22: park walls, 0.6 m thick, 1 m high
            items = []
            for wid, (a, b) in t["pwalls"]:
                mx, mz = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
                items.append((wid, 0, (mx, gy(mx, mz), mz), math.atan2(-(b[1] - a[1]), b[0] - a[0]),
                              (math.hypot(b[0] - a[0], b[1] - a[1]) + PARK_WALL, 1.0, PARK_WALL)))
            _cube_instancer(stage, tp + "/Structures/ParkWalls", items)
            bind(tp + "/Structures/ParkWalls", "stone")
        if t.get("bridges"):  # 1.22: a road over a lake: a deck under the street, a parapet each side
            items = []
            for bid, piece, w in t["bridges"]:
                for k, (a, b) in enumerate(zip(piece, piece[1:])):
                    l = math.hypot(b[0] - a[0], b[1] - a[1])
                    if l < 1e-3:
                        continue
                    mx, mz = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
                    nx, nz, yaw, y = -(b[1] - a[1]) / l, (b[0] - a[0]) / l, math.atan2(-(b[1] - a[1]), b[0] - a[0]), gy(mx, mz) + .06
                    items.append(("%s_d%d" % (bid, k), 0, (mx, y - .8, mz), yaw, (l, .8, w + 1.0)))
                    for s in (1, -1):
                        o = s * (w / 2 + .3)
                        items.append(("%s_p%d_%d" % (bid, k, s), 0, (mx + nx * o, y, mz + nz * o), yaw, (l, 1.0, .3)))
            if items:
                _cube_instancer(stage, tp + "/Structures/Bridges", items)
                bind(tp + "/Structures/Bridges", "concrete")

        for f in t.get("polys", []):
            if f["kind"] == "water" and static_hit:
                continue
            if f["kind"] == "water":
                tri = _earclip(f["ring"])
                lev = min(float(hfun(x, z)) for x, _, z in f["pts"]) if hfun else 0.0  # a level surface at its lowest shore
                tag(_mesh(stage, "%s/Water/%s" % (tp, f["id"]), [(x, lev + .03, z) for x, _, z in f["pts"]],
                          [3] * len(tri), [i for tr in tri for i in tr]), f, kind="water", ownerTile=name)
                continue
            fl = FPLOTS[f["id"]]  # 1.32: a footprint is a building of the index: Demolish, Override, Edit Building and Deploy Asset reach it
            ed = heroes.get(f["id"]) if P["edits_enable"] else None
            if f["id"] in skip or (ed and ed["hide"]):
                continue
            cx, cz = sum(q[0] for q in f["ring"]) / len(f["ring"]), sum(q[1] for q in f["ring"]) / len(f["ring"])
            h, fb = fl["h"], fl["y0"]
            hs = "override" if "h" in A["overrides"].get(f["id"], {}) and f["id"] not in AL else footprint_height(f, skyline)[1]
            moved = bool(ed and (tuple(ed["t"]) != (0, 0, 0) or ed["ry"] or ed["s"] != 1.0))
            kept = None
            swapped = bool(ed and ed["model"])
            if swapped and ed.get("fit") == "keep":  # Direct Deploy: its own proportions; a file that fails keeps the building
                try:
                    kept = asset_size(ed["model"])
                except ValueError:
                    swapped = False
                    report["badModels"].append(ed["model"])
            hp = "%s/Blocks/%s" % (tp, f["id"])
            if swapped:  # the asset stands on the footprint's bounding rectangle, its front toward the nearest street
                hx = UsdGeom.Xform.Define(stage, hp)
                yaw = math.atan2(-fl["t"][1], fl["t"][0])
                if kept:
                    yaw += math.pi if fl["side"] == 1 else 0.0
                    scale = (direct_fit(fl["w"], fl["d"], kept) * max(kept[0], kept[2]),) * 3
                    _custom_proto(stage, hp + "/model", ed["model"], False)
                else:
                    scale = (fl["w"], h, fl["d"])
                    _custom_proto(stage, hp + "/model", ed["model"], True)
                hx.AddTranslateOp().Set(Gf.Vec3d(fl["c"][0] + ed["t"][0], fb + ed["t"][1], fl["c"][1] + ed["t"][2]))
                hx.AddRotateYOp(UsdGeom.XformOp.PrecisionDouble).Set(math.degrees(yaw + math.radians(ed["ry"])))
                hx.AddScaleOp().Set(Gf.Vec3f(*[v * ed["s"] for v in scale]))
                tag(hx.GetPrim(), f, kind="hero", height=h, heightSource=hs, ownerTile=name, edited=moved)
                report["heroes"] += 1
                continue
            mp = _mesh(stage, hp, *_extrude([(x, fb, z) for x, _, z in f["pts"]], h))
            tag(mp, f, kind="footprint", height=h, heightSource=hs, ownerTile=name, edited=moved)
            if moved:  # moved, turned or scaled about the bounding rectangle's centre (no window bands: they are one merged mesh)
                xf_ = UsdGeom.Xformable(mp)
                xf_.AddTranslateOp().Set(Gf.Vec3d(fl["c"][0] + ed["t"][0], fb + ed["t"][1], fl["c"][1] + ed["t"][2]))
                xf_.AddRotateYOp(UsdGeom.XformOp.PrecisionDouble).Set(ed["ry"])
                xf_.AddScaleOp().Set(Gf.Vec3f(ed["s"], ed["s"], ed["s"]))
                xf_.AddTranslateOp(opSuffix="pivot").Set(Gf.Vec3d(-fl["c"][0], -fb, -fl["c"][1]))
            report["heroes"] += 1
            if moved:
                continue
            rng = random.Random("%s:%s" % (P["seed_dressing"], f["id"]))
            occ = lookdev_of(A, P, f["id"], None)[0]  # 1.24: a footprint's own Lookdev entry
            for b in range(int(h * .9 / 6)):  # window bands: wall strips just outside the footprint
                y = h * rng.uniform(.05, .95)
                if rng.random() < occ:
                    o, n = len(hero_bands[0]), len(f["ring"])
                    ring = [(cx + (x - cx) * 1.01, cz + (z - cz) * 1.01) for x, z in f["ring"]]
                    hero_bands[0].extend([(x, fb + y, z) for x, z in ring] + [(x, fb + y + 1.2, z) for x, z in ring])
                    for i in range(n):
                        hero_bands[1].extend([o + i, o + (i + 1) % n, o + n + (i + 1) % n, o + n + i])
        if hero_bands[0]:
            _mesh(stage, tp + "/Dressing/HeroWindows", hero_bands[0], [4] * (len(hero_bands[1]) // 4), hero_bands[1])
            bind(tp + "/Dressing/HeroWindows", "glass")

        roof_items, prop_items = [], []
        tl = t.get("lots", [])
        if tl:
            mp = tp + "/Blocks/Massing"
            protos = []
            for fam in FAMILIES:
                _mesh(stage, "%s/Prototypes/%s" % (mp, fam), *_boxes(TIERS[fam]))
                protos.append("%s/Prototypes/%s" % (mp, fam))
            zboxes = {}

            def zone_box(fam, z):  # a box family in the colour of its zone, authored on first use
                if (fam, z) not in zboxes:
                    pp = "%s/Prototypes/%s_%s" % (mp, fam, z)
                    _mesh(stage, pp, *_boxes(TIERS[fam]))
                    if P["zone_tint"]:
                        bind(pp, "zone_" + z)
                    protos.append(pp)
                    zboxes[fam, z] = len(protos) - 1
                return zboxes[fam, z]

            def wall_box(fam, k, st=None):  # st: a painted style (1.17), whose wall colours are materials of their own
                if (fam, st, k) not in zboxes:
                    pp = "%s/Prototypes/%s_wall%d" % (mp, fam, k) if st is None else "%s/Prototypes/%s_%s_wall%d" % (mp, fam, st, k)
                    _mesh(stage, pp, *_boxes(TIERS[fam]))
                    bind(pp, "region_wall_%d" % k if st is None else "style_%s_wall_%d" % (st, k))
                    protos.append(pp)
                    zboxes[fam, st, k] = len(protos) - 1
                return zboxes[fam, st, k]

            for k, (fam, usd_file, stretch) in enumerate(models):
                _custom_proto(stage, "%s/Prototypes/custom_%d" % (mp, k), usd_file, stretch)
                protos.append("%s/Prototypes/custom_%d" % (mp, k))
            if lib:
                models = []  # the library replaces per-family models
            inst, bands, signs, inst_zone, fac, wout, mout = [], [], ([], []), [], {}, {}, {}
            used, pending = {}, []

            def lib_proto(k):  # one prototype per library building actually used in this tile
                if k not in used:
                    m, pp = allm[k], "%s/Prototypes/%s" % (mp, allm[k]["name"])
                    pending.append((pp, m))  # authored after the loop, in one change block (1.12)
                    protos.append(pp)
                    used[k] = len(protos) - 1
                return used[k]

            shape_items = {}
            for l in tl:
                if "poly" in l:  # 1.21 Blueprint custom shape: extruded into the tile's Shapes meshes, one per zone
                    shape_items.setdefault(l["zone"] if zoning and l["zone"] else "plain", []).append(l)
                    continue
                yaw = math.atan2(-l["t"][1], l["t"][0])
                custom = [k for k, m in enumerate(models) if m[0] == l["family"]]
                scale = (l["w"], l["h"], l["d"])
                proto = FAMILIES.index(l["family"])
                pk = None
                if pals:  # 1.23 Assign Palettes: a street palette wins over its district's
                    pk = next((k for k in ("road:%s" % l.get("road"), "zone:%s" % l.get("zone")) if k in pals), None)
                    if pk and pals[pk]["style"] and pals[pk]["style"] != P["region"] and not l.get("style"):
                        l = dict(l, style=pals[pk]["style"])  # (its style_ materials: _looks)
                st = l.get("style")  # 1.17 Architecture Paint
                RL = REGIONS[st] if st else R
                zn = (zns(st) if st else ZN)[l["zone"]] if zoning and l["zone"] else None
                walls = RL.get("walls", ()) if P["look"] != "plan" else ()  # Zone Plan keeps the colour code
                stamped = l.get("model")  # 1.17: a stamped model is its own file, never a bank or library pick
                ov = None if stamped else l.get("asset")  # 1.23 Art Direct: an asset set by hand, or a pin's
                lp = dict(l, id="%s~%d" % (l["id"], l["reseed"])) if l.get("reseed") else l  # Regenerate: rerolled
                if ov:
                    fit = stems.get(ov.lower())
                    stretched = fit is not None and bool(l.get("stretch"))  # a pin of a stretched building
                    picks[l["id"]] = (ov if fit is not None else "", "pin" if l.get("pinned") else "override", "",
                                      fit is None, [("pinned with this asset" if l.get("pinned") else "asset set by hand")
                                                    + (", stretched to its lot" if stretched else "")]
                                      if fit is not None else ["the asset %s is not among this city's assets" % ov])
                    if zn and fit is None:
                        proto = zone_box(l["fam"], l["zone"])
                elif pk and not stamped:  # 1.23 Populate: only what the palette allows
                    if any(allm[k].get("corner") for k in pool(pk)):
                        lp = dict(lp, corner=is_corner(l))
                    fit, stretched, why = palette_pick(lp, allm, pool(pk), P["seed_massing"], P["lib_fill"], plabel(pk))
                    report["filled"] += stretched
                    picks[l["id"]] = (asset_stem(allm[fit]) if fit is not None else "", "palette", pk, fit is None, why)
                    if zn and fit is None:
                        proto = zone_box(l["fam"], l["zone"])
                else:
                    fit = (len(lib) + l["refill"] if l.get("refill") is not None else  # 1.27 Refill: the lot's own asset
                           bank_fit(lp, l["zone"] if zn else "any", l["fam"] if zn else l["family"]) if bank and not stamped else None)
                    if fit is None and deploy and zn and bank and not stamped:  # 1.27 Match: any asset of the district
                        fit = bank_fit(lp, l["zone"], None)
                    report["bank"] += fit is not None
                    use_lib = fit is None and bool(lib) and (zn is None or zn["lib"]) and not stamped
                    fit = fit if fit is not None else _fit(lib, libkey, lp, P["seed_massing"]) if use_lib else None
                    stretched = False
                    if fit is None and (P["lib_fill"] or deploy) and (bank or lib) and (zn is None or zn["lib"]) and not stamped:
                        fit = fill_fit(lp, l["zone"] if zn else "any")
                        stretched = fit is not None
                        report["filled"] += stretched
                    if zn and fit is None and (not zn["lib"] or not lib):
                        proto = zone_box(l["fam"], l["zone"])
                    if use_lib and fit is None:
                        report["fallbacks"] += 1  # nothing in the library suits this lot: keep the placeholder box
                        if zn:
                            proto = zone_box(l["fam"], l["zone"])
                    picks[l["id"]] = (asset_stem(allm[fit]) if fit is not None else "",
                                      "stamp" if stamped else "fill" if stretched else "generated" if fit is None
                                      else "bank" if fit >= len(lib) else "library", "", False, None)
                if fit is not None:
                    refilled = l.get("refill") is not None and not (pk or ov)
                    m = fit_view(allm[fit]) if pk or ov or refilled else allm[fit]  # 1.23: a palette pick stands as it was fitted
                    mg = P["bank_margin"] if fit >= len(lib) else 0.0  # Plinth Margin: bank models' modelled ground
                    cw, cd = max(m["w"] - 2 * mg, m["w"] * .5), max(m["d"] - 2 * mg, m["d"] * .5)
                    s = min(l["w"] / cw, l["d"] / cd)
                    proto, scale, custom = lib_proto(fit), (s, s, s), True
                    if refilled:  # 1.27 Refill: the lot was cut to the asset, which stands at its own size
                        scale = (1.0, 1.0, 1.0)
                    elif stretched:  # filled lot: the model takes the lot's width, height and depth
                        scale = (l["w"] / cw, l["h"] / m["h"], l["d"] / cd)
                    elif P["lot_cover"] > 0:  # Footprint Cover: wider toward the lot edges, the height keeps its scale
                        scale = (s + P["lot_cover"] * (l["w"] / cw - s), s, s + P["lot_cover"] * (l["d"] / cd - s))
                    if m.get("turn"):  # a side entrance turned a quarter: its own x runs across the lot
                        scale, yaw = (scale[2], scale[1], scale[0]), yaw + m["turn"]
                    yaw += math.pi if l["side"] == 1 else 0.0  # assets face +Z: turn the front toward the street
                elif custom and not lib and not zn:
                    k = custom[zlib.crc32(l["id"].encode()) % len(custom)]
                    proto = len(FAMILIES) + k
                    if not models[k][2]:
                        scale = (min(l["w"], l["d"]),) * 3
                else:
                    custom = False
                if stamped:  # true proportions at the stamp's footprint size, front (+Z) as placed
                    custom, scale = True, (l["stamp"]["size"],) * 3
                if not custom and walls:  # placeholder in a regional wall colour, picked per building
                    proto = wall_box(l.get("fam", l["family"]) if zn else l["family"], zlib.crc32(l["id"].encode()) % len(walls), st)
                # hero: an individually addressable prim instead of an instance; its row may carry edits
                hero = heroes.get(l["id"])
                ed = hero if hero and P["edits_enable"] else None
                hero = hero or l.get("stamp")  # 1.17: a stamped building is its own prim, like a hero
                if ed and ed["hide"]:
                    continue
                et, ry, es = (ed["t"], math.radians(ed["ry"]), ed["s"]) if ed else ((0, 0, 0), 0.0, 1.0)
                cx, cz = l["c"]
                base = l.get("y0", 0.0)  # ground under the lot

                def xf(q, cx=cx, cz=cz, et=et, ry=ry, es=es, base=base):  # generated point (y above ground) -> edited point
                    rx, rz = (q[0] - cx) * es, (q[2] - cz) * es
                    return (cx + rx * math.cos(ry) + rz * math.sin(ry) + et[0], base + q[1] * es + et[1],
                            cz - rx * math.sin(ry) + rz * math.cos(ry) + et[2])

                swapped = bool(ed and ed["model"])
                kept = None
                if swapped and ed.get("fit") == "keep":  # 1.32 Direct Deploy: own proportions; a file that fails keeps the box
                    try:
                        kept = asset_size(ed["model"])
                    except ValueError:
                        swapped = False
                        report["badModels"].append(ed["model"])
                if hero:
                    hp = "%s/Blocks/%s" % (tp, l["id"])
                    hx = UsdGeom.Xform.Define(stage, hp)
                    if kept:  # assets face +Z: toward the street on side -1 lots, turned on side 1; a Match turn does not apply
                        yaw = math.atan2(-l["t"][1], l["t"][0]) + (math.pi if l["side"] == 1 else 0.0)
                        scale = (direct_fit(l["w"], l["d"], kept) * max(kept[0], kept[2]),) * 3
                        _custom_proto(stage, hp + "/model", ed["model"], False)
                    elif swapped:
                        scale = (l["w"], l["h"], l["d"])
                        _custom_proto(stage, hp + "/model", ed["model"], True)
                    elif stamped:
                        _custom_proto(stage, hp + "/model", stamped, False)
                    else:
                        stage.DefinePrim(hp + "/model").GetReferences().AddInternalReference(protos[proto])
                    hx.AddTranslateOp().Set(Gf.Vec3d(*xf((cx, 0, cz))))
                    hx.AddRotateYOp(UsdGeom.XformOp.PrecisionDouble).Set(math.degrees(yaw + ry))
                    hx.AddScaleOp().Set(Gf.Vec3f(*[v * es for v in scale]))
                    hx.GetPrim().SetCustomDataByKey("metropolaris", dict(
                        id=l["id"], kind="hero", ownerTile=name, stamp="stamp" in l,
                        edited=bool(ed and (tuple(et) != (0, 0, 0) or ry or es != 1.0)),
                        genTranslate=Gf.Vec3d(cx, base, cz), genRotateY=math.degrees(yaw), genScale=Gf.Vec3f(*scale)))
                    report["heroes"] += 1
                else:
                    inst.append((l["id"], proto, (cx, base, cz), yaw, scale))
                    inst_zone.append(l["zone"] if zn else "")
                    if not custom and not swapped:
                        n0 = len(roof_items)
                        roof_and_props(l, roof_items, prop_items)
                        atmo_roof.extend((it[0], it[2]) for it in roof_items[n0:] if it[1] != "tank")
                # 1.28 atmosphere sources, heroes and edited buildings too (where the edit puts them)
                lib_fit = fit is not None and custom and not swapped
                q = xf((cx, 0, cz))
                tx, tz = l["t"]
                atmo_lots.append((l["id"], q[0], q[2], tx * math.cos(ry) + tz * math.sin(ry), -tx * math.sin(ry) + tz * math.cos(ry),
                                  l["w"] * es, l["d"] * es, l["h"] * es, q[1], l.get("zone"), l.get("fam", l["family"]),
                                  not custom and not swapped, allm[fit].get("atmo", "") if lib_fit else "",
                                  q[1] + (allm[fit]["h"] * scale[1] if lib_fit else l["h"]) * es))
                rng = random.Random("%s:%s" % (P["seed_dressing"], l["id"]))
                occ, lwear = lookdev_of(A, P, l["id"], l.get("zone"))  # 1.24 Lookdev per district / building
                if not custom and not swapped and (zn is None or zn["win"]) and P["lay_facades"]:
                    style = l["zone"] if zn else FAMILY_STYLE[l["family"]]
                    fo = {} if st else fac
                    _facade(l, dict(FACADE[style], **RL.get("facade", {}).get(style, {})), rng, fo, xf, yaw + ry, es,
                            occ, near("facade", (cx, base, cz)), P["seed_dressing"], RL.get("extras", ()))
                    for fk, fv in fo.items() if st else ():  # a style's trim and roofs keep its own colours
                        fac.setdefault(fk + "__" + st if fk in ("trim", "roof") else fk, []).extend(fv)
                elif not custom and not swapped and (zn is None or zn["win"]):
                    fw, y0, y1 = BANDS[l["family"]]
                    for b in range(int(l["h"] * (y1 - y0) / 6)):
                        y = l["h"] * rng.uniform(y0, y1)
                        if rng.random() < occ:
                            bands.append(("%s_w%02d" % (l["id"], b), 0, xf((cx, y, cz)), yaw + ry,
                                          ((l["w"] * fw + .4) * es, 1.2 * es, (l["d"] * fw + .4) * es)))
                if not custom and not swapped and (P["lay_weathering"] or P["lay_micro"]):
                    wz = STREET[l["zone"] if zn else FAMILY_STYLE.get(l["family"], "residential")]["wear"]
                    wear = (P["weather_amount"] * RL.get("age", 1.0) * wz * lwear * (.4 + 1.2 * _rand(P["seed_weather"], "age" + l["id"]))
                            if P["lay_weathering"] and near("weathering", (cx, base, cz)) else 0.0)
                    _wear(l, l.get("fam", l["family"]) if zn else l["family"], wout, mout, xf, yaw + ry, es, wear,
                          P["lay_micro"] and near("micro", (cx, base, cz)), P["seed_weather"])
                if P["signs"] and l["row"] == 0 and rng.random() < .5:
                    front = (cx - l["n"][0] * (l["d"] / 2 + .3), cz - l["n"][1] * (l["d"] / 2 + .3))
                    y, sw, sh = rng.uniform(4, max(5, min(l["h"] * .11, 16))), l["w"] * rng.uniform(.3, .6), rng.uniform(2, 4)
                    sg = rng.randrange(2)
                    if _rand(P["seed_dressing"], "ad" + l["id"] + "_sign") < P["dress_ads"]:  # 1.33 Ads amount, after every draw
                        signs[sg].append((l["id"] + "_sign", 0, xf((front[0], y, front[1])), yaw + ry, (sw * es, sh * es, .5 * es)))
            if pending:  # on the layer in one change block: the stage would recompose the prim (and open the kit file) per call
                if not lyr.GetPrimAtPath(mp + "/Prototypes"):
                    stage.DefinePrim(mp + "/Prototypes")  # a def parent: CreatePrimInLayer would make an over
                with Sdf.ChangeBlock():
                    for pp, m in pending:
                        pr = Sdf.CreatePrimInLayer(lyr, pp)
                        pr.specifier, pr.typeName = Sdf.SpecifierDef, "Xform"
                        pr.referenceList.Add(Sdf.Reference(m["file"]))
                        pr.variantSelections["representation"] = P["library_detail"]
                        pr.instanceable = True  # identical references share one prototype, across all tiles
                        pr.SetInfo("customData", _asset_tags(m))
            for zk, items in sorted(shape_items.items()):
                pts, counts, idx = [], [], []
                for l in items:
                    base = l.get("y0", 0.0)
                    p3, c3, i3 = _extrude([(x, base, z) for x, z in l["poly"]], l["h"])
                    idx += [i + len(pts) for i in i3]
                    pts += p3
                    counts += c3
                sp = "%s/Blocks/Shapes/%s" % (tp, zk)
                _mesh(stage, sp, pts, counts, idx)
                stage.GetPrimAtPath(sp).SetCustomDataByKey("metropolaris:ids", Vt.StringArray([l["id"] for l in items]))
                if zk != "plain" and P["zone_tint"]:
                    bind(sp, "zone_" + zk)
                report["buildings"] += len(items)
            ip = _instancer(stage, mp, protos, inst)
            if zoning:
                ip.CreateAttribute("metropolaris:instanceZones", Sdf.ValueTypeNames.StringArray).Set(inst_zone)
            report["buildings"] += len(inst)
            bands += fac.pop("lit", [])
            for si, sk in ((0, "sign_a"), (1, "sign_b")):  # 1.33 Ads amount thins the facade signs by their own id
                signs[si].extend(it for it in fac.pop(sk, []) if P["dress_ads"] >= 1 or _rand(P["seed_dressing"], "ad" + it[0]) < P["dress_ads"])
            dark = fac.pop("dark", [])
            if fac:
                report["scatter"]["facade"] = report["scatter"].get("facade", 0) + sum(map(len, fac.values()))
                UsdGeom.Scope.Define(stage, tp + "/Dressing/Facade")
            for path, items, mat in ((tp + "/Dressing/Windows", bands, "glass"), (tp + "/Dressing/WindowsDark", dark, "glass_dark"),
                                     (tp + "/Dressing/Signs_A", signs[0], "sign_a"), (tp + "/Dressing/Signs_B", signs[1], "sign_b"),
                                     *[(tp + "/Dressing/Facade/" + k.title().replace("_", ""), v, _facade_mat(k, R))
                                       for k, v in sorted(fac.items())]):
                if items:
                    _cube_instancer(stage, path, items)
                    bind(path, mat)
            for scope_, dd in (("Weathering", wout), ("Details", mout)):  # building weathering and micro-details
                if dd:
                    UsdGeom.Scope.Define(stage, "%s/Dressing/%s" % (tp, scope_))
                    key_ = "bldg_" + scope_.lower()
                    report["scatter"][key_] = report["scatter"].get(key_, 0) + sum(map(len, dd.values()))
                for k, v in sorted(dd.items()):
                    path = "%s/Dressing/%s/%s" % (tp, scope_, k.title().replace("_", ""))
                    _cube_instancer(stage, path, v)
                    bind(path, k)

        trees = []
        ptree = choice.get("park_tree") or choice.get("tree")  # 1.27: Park assets, else Street Dressing trees
        dens = P["park_density"] / 1000.0  # Park Trees (1.10): per square metre; 0 = the zone's trees per lot
        lakes = [(min(q[0] for q in f["ring"]), min(q[1] for q in f["ring"]), max(q[0] for q in f["ring"]),
                  max(q[1] for q in f["ring"]), f["ring"]) for f in polys if f["kind"] == "water"] if dens else []

        def wet(x, z):
            return any(x0 <= x <= x1 and z0 <= z <= z1 and _in_poly((x, z), r) for x0, z0, x1, z1, r in lakes)

        def plant(tid, q, u, r):
            q = (q[0], gy(q[0], q[2]), q[2])
            hgt = 5 + 6 * r
            if ptree:  # tagged tree models, picked by the same stable value
                kinds_ = ptree
                trees.append((tid, kinds_[int(u * 997) % len(kinds_)], q, r * 6.28, (hgt / 8,) * 3))
            else:
                trees.append((tid, 0, q, r * 6.28, (hgt * .7, hgt, hgt * .7)))

        for pid, pr in t.get("parkparcels", ()):  # Park Trees: the whole parcel at the given density, lakes kept clear
            if pid in planted:  # 1.37: its Planting dresses it
                continue
            bx = (min(q[0] for q in pr), min(q[1] for q in pr), max(q[0] for q in pr), max(q[1] for q in pr))
            for k in range(min(40000, int((bx[2] - bx[0]) * (bx[3] - bx[1]) * dens))):
                u, v, r = (_rand(zs, "tx%s%d" % (pid, k)), _rand(zs, "tz%s%d" % (pid, k)), _rand(zs, "ts%s%d" % (pid, k)))
                q = (bx[0] + u * (bx[2] - bx[0]), 0, bx[1] + v * (bx[3] - bx[1]))
                if _in_poly((q[0], q[2]), pr) and not wet(q[0], q[2]):
                    plant("%s_t%d" % (pid, k), q, u, r)
        for l in t_parks if (t_parks := t.get("parks")) else ():
            pr = l.get("parcel")
            if l["id"] in planted:  # 1.37: its Planting dresses it
                continue
            if dens and pr and zoning and P["infill"] and P["lot_method"] == "parcels":
                continue  # its whole parcel is planted above
            if pr:  # a whole parcel: trees over all of it, more on bigger parcels
                bx = (min(q[0] for q in pr), min(q[1] for q in pr), max(q[0] for q in pr), max(q[1] for q in pr))
                nt = min(40, int(l["trees"] * max(1.0, abs(_area(pr)) / (P["lot_frontage"] * P["lot_depth"]))))
            for k in range((int(l["w"] * l["d"] * dens) if dens else l["trees"]) if not pr else nt):
                u, v, r = (_rand(zs, "tx%s%d" % (l["id"], k)), _rand(zs, "tz%s%d" % (l["id"], k)), _rand(zs, "ts%s%d" % (l["id"], k)))
                q = (l["c"][0] + l["t"][0] * (u - .5) * l["w"] * .9 + l["n"][0] * (v - .5) * l["d"] * .9, 0,
                     l["c"][1] + l["t"][1] * (u - .5) * l["w"] * .9 + l["n"][1] * (v - .5) * l["d"] * .9)
                if pr:
                    q = (bx[0] + 2 + u * (bx[2] - bx[0] - 4), 0, bx[1] + 2 + v * (bx[3] - bx[1] - 4))
                    if not _in_poly((q[0], q[2]), pr):
                        continue
                if dens and wet(q[0], q[2]):
                    continue
                plant("%s_t%d" % (l["id"], k), q, u, r)
        for tid, q, u, r in t.get("otrees", ()):  # 1.22: park and lake band trees
            if not any(tid.startswith(a_ + "_") for a_ in planted):  # 1.37: a planted park has its Planting instead
                plant(tid, q, u, r)
        if trees and ptree:
            _author_scatter(stage, tp + "/Dressing/Trees", trees, specs, bind, P["library_detail"])
        elif trees:
            _tree_instancer(stage, tp + "/Dressing/Trees", trees)
            bind(tp + "/Dressing/Trees", "foliage")
        st = {} if static_hit else street_tiles.get((ix, iz), {})
        if st.get("sidewalks"):
            pts, counts, idx = [], [], []
            for _, line in st["sidewalks"]:
                if len(line) > 1:
                    Pm, cm, im = _ribbon(line, P["sidewalk"], .14, (lambda x, z: gy(x, z) + .2) if hfun else None)
                    idx += [i + len(pts) for i in im]
                    pts += Pm
                    counts += cm
            if pts:
                _mesh(stage, tp + "/Transport/Sidewalks", pts, counts, idx)
                bind(tp + "/Transport/Sidewalks", "concrete")
        for layer, path in STREET_PATHS:
            if st.get(layer):
                pi_ = _author_scatter(stage, tp + path, st[layer], specs, bind, P["library_detail"])
                if layer == "paint":  # 1.36: drawn by the viewport only; Karma paints with the road material
                    UsdGeom.Imageable(stage.GetPrimAtPath(tp + path)).CreatePurposeAttr(UsdGeom.Tokens.proxy)
        for layer in sorted(k_ for k_ in st if k_.startswith("veg:") and st[k_]):  # 1.37 Vegetation: one instancer per layer
            _author_scatter(stage, "%s/Dressing/Vegetation/Veg_%s" % (tp, _legal(layer[4:])), st[layer], specs, bind, P["library_detail"])
        # 1.39 Key Zones: one instancer per zone layer; never static (a facade or rooftop layer follows the massing)
        kzst = street_tiles.get((ix, iz), {}) if kzmeta["zones"] else {}
        for layer in sorted(k_ for k_ in kzst if k_.startswith("kz:") and kzst[k_]):
            zid, lname = layer[3:].split(":", 1)
            kp = "%s/Dressing/KeyZones/%s/%s" % (tp, _legal(zid), _legal(lname))
            if layer in kzmeta["decals"]:
                _author_decals(stage, kp, kzst[layer], kzmeta["decals"][layer], report.setdefault("warnings", []).append)
            else:
                _author_scatter(stage, kp, kzst[layer], specs, bind, kzmeta["detail"].get(layer, P["library_detail"]))
        subs_ = []
        for l in t.get("substations", ()):  # transformers inside a chain-link fence
            (t0_, t1_), (cx_, cz_), w_, d_ = l["t"], l["c"], l["w"] * .9, l["d"] * .9
            yb = gy(cx_, cz_)
            yaw_ = math.atan2(-t1_, t0_)
            wpt = lambda lx, lz: (cx_ + t0_ * lx - t1_ * lz, yb, cz_ + t1_ * lx + t0_ * lz)
            for k, (lx, lz, sx, sz) in enumerate(((0, d_ / 2, w_, .08), (0, -d_ / 2, w_, .08), (w_ / 2, 0, .08, d_), (-w_ / 2, 0, .08, d_))):
                subs_.append(("%s_fence%d" % (l["id"], k), 0, wpt(lx, lz), yaw_, (sx, 2.4, sz)))
            n_t = max(1, min(6, int(w_ * d_ / 250)))
            for k in range(n_t):
                lx = -w_ / 2 + (k + .5) * w_ / n_t
                subs_.append(("%s_tx%d" % (l["id"], k), 0, wpt(lx, 0), yaw_, (min(3.2, w_ / n_t * .6), 3.6, min(4.0, d_ * .4))))
        if subs_:
            _cube_instancer(stage, tp + "/Structures/Substations", subs_)
            bind(tp + "/Structures/Substations", "cabinet")
            report["scatter"]["substations"] = report["scatter"].get("substations", 0) + len(t["substations"])
        if st.get("cables"):  # overhead wires
            cc = UsdGeom.BasisCurves.Define(stage, tp + "/Dressing/Cables")
            cc.CreateTypeAttr("linear")
            a = np.asarray([q for _, line in st["cables"] for q in line], np.float32)
            cc.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(a))
            cc.CreateCurveVertexCountsAttr([len(line) for _, line in st["cables"]])
            cc.CreateWidthsAttr([.03])
            cc.SetWidthsInterpolation(UsdGeom.Tokens.constant)
            cc.CreateExtentAttr(Vt.Vec3fArray.FromNumpy(np.stack([a.min(0), a.max(0)])))
            bind(tp + "/Dressing/Cables", "iron")
        for items, path in ((roof_items, "/Dressing/Rooftop"), (prop_items, "/Dressing/Props")):
            if items:
                _author_scatter(stage, tp + path, items, specs, bind, P["library_detail"])
                report["scatter"][path.rsplit("/", 1)[1].lower()] = report["scatter"].get(path.rsplit("/", 1)[1].lower(), 0) + len(items)

    lap("author tiles")
    if static_hit:
        sl = _TILE_CACHE["static"]
        for name in report["loaded"]:
            for rel in _TILE_CACHE["static_paths"].get(name, ()):
                Sdf.CopySpec(sl, tiles_path.AppendPath(rel), lyr, tiles_path.AppendPath(rel))
    elif not reuse:
        sl, sp = Sdf.Layer.CreateAnonymous(), {}
        for name in report["loaded"]:
            for scope, keep in (("Terrain", lambda n: n != "Parcels"), ("Water", lambda n: True), ("Transport", lambda n: True),
                                ("Structures", lambda n: n == "Supports"), ("Dressing", lambda n: n in STATIC_DRESSING)):
                spec = lyr.GetPrimAtPath(tiles_path.AppendPath("%s/%s" % (name, scope)))
                for child in (spec.nameChildren if spec else ()):
                    if keep(child.name):
                        rel = Sdf.Path("%s/%s/%s" % (name, scope, child.name))
                        Sdf.CreatePrimInLayer(sl, tiles_path.AppendPath(rel).GetParentPath())
                        Sdf.CopySpec(lyr, tiles_path.AppendPath(rel), sl, tiles_path.AppendPath(rel))
                        sp.setdefault(name, []).append(rel)
        _TILE_CACHE.update(static_key=static_key, static=sl, static_paths=sp)
    if not reuse and lyr.GetPrimAtPath(tiles_path):
        cl = Sdf.Layer.CreateAnonymous()
        Sdf.CreatePrimInLayer(cl, tiles_path.GetParentPath())
        Sdf.CopySpec(lyr, tiles_path, cl, tiles_path)
        _TILE_CACHE.update(key=tile_key, layer=cl, picks=picks, atmo=(atmo_lots, atmo_roof), report=json.dumps({k: report[k] for k in ("tiles", "loaded", "buildings", "heroes", "fallbacks", "bank", "filled", "scatter")}))

    if root in LOTS:
        LOTS[root]["pick"] = picks  # 1.23: what each building's asset is and why (explain_lot)
    author_atmo_sources(stage, top, atmo_sources(atmo_lots, atmo_roof, P))  # 1.28: cheap, depends on the city only
    author_atmo_field(stage, top, atmo_field(LOTS.get(root), lo, hi, hfun, water_polys))
    lap("caches")
    # guide overlay of the source centrelines, as imported
    if lines:
        ov = UsdGeom.BasisCurves.Define(stage, root + "/Guides/SourceOverlay")
        ov.CreateTypeAttr("linear")
        ov.CreatePointsAttr([Gf.Vec3f(x, y + .5, z) for f in lines for x, y, z in f["pts"]])
        ov.CreateCurveVertexCountsAttr([len(f["pts"]) for f in lines])
        ov.CreatePurposeAttr("guide")

    # landmarks (1.10): a point feature of kind landmark places its model (props: model, yaw in degrees, scale = one
    # number or three) on the ground at the point. Clear its site with a nobuild polygon in the same plan.
    report["landmarks"] = 0
    for f in F:
        if f["kind"] != "landmark":
            continue
        model = str(f["props"].get("model") or "")
        if not model:
            raise ValueError("Landmark %r: no model (props.model = a USD file)" % f["id"])
        x, y, z = f["pts"][0]
        sc = f["props"].get("scale", 1.0)
        sc = [float(v) for v in sc] if isinstance(sc, (list, tuple)) else [float(sc)] * 3
        lx = UsdGeom.Xform.Define(stage, "%s/Landmarks/%s" % (root, _legal(f["props"].get("name") or f["id"])))
        lx.GetPrim().GetReferences().AddReference(model)
        lx.AddTranslateOp().Set(Gf.Vec3d(x, gy(x, z) + (y or 0.0), z))
        lx.AddRotateYOp().Set(float(_num(f["props"].get("yaw")) or 0.0))
        lx.AddScaleOp().Set(Gf.Vec3f(*sc))
        lx.GetPrim().SetCustomDataByKey("metropolaris", dict(id=f["id"], kind="landmark", sourceId=f["src"]))
        report["landmarks"] += 1

    stage.GetPrimAtPath(root).SetCustomDataByKey("metropolaris", dict(
        tiles=" ".join(report["tiles"]), loaded=" ".join(report["loaded"]), buildings=report["buildings"],
        heroes=report["heroes"], streets=report["streets"], look=P["look"], libraryFallbacks=report["fallbacks"], bankBuildings=report["bank"],
        filledBuildings=report["filled"], landmarks=report["landmarks"],
        blocks=len(blocks) if zoning and by_block else 0,
        bounds=Vt.DoubleArray(list(lo) + list(hi)),  # 1.28: for the atmosphere node (cook_atmosphere)
        scatterCounts=" ".join("%s=%d" % kv for kv in sorted(report.get("scatter", {}).items())), zoneCounts=" ".join("%s=%d" % kv for kv in sorted(zone_counts.items()))))
    if P["lay_vehicles"]:
        roads = [(g["id"], g["width"], road_lanes(g), g["pts"])
                 for g in lines if g["kind"] == "road"]
        stage.GetPrimAtPath(root).CreateAttribute("metropolaris:trafficRoads", Sdf.ValueTypeNames.String).Set(
            json.dumps(roads, separators=(",", ":")))
    lap("guides+landmarks")
    _display_colors(stage, root)
    lap("display colors")
    if not P.get("optimize_later"):  # the HDA runs them in its next node (cook_optimize), the pure API here
        optimize(stage, P, report)  # after the dict above: its read-out is metropolaris:camera inside it
        lap("camera+LOD")
        view_proxies(stage, P, report)  # after the LOD swap, so swapped levels stay as they are
        lap("viewport proxy")
    stage.GetPrimAtPath(root).SetCustomDataByKey("metropolaris:timing", " ".join("%s=%.1fs" % kv for kv in timing.items()))
    report["timing"] = timing
    return report


def _display_colors(stage, root):
    """displayColor on every gprim from the base_color of its bound <root>/Looks material (per face where geom subsets
    bind other materials), so a viewport that draws no MaterialX still shows the city's colours. Instanced models
    (references) keep their own."""
    col = {}
    for m in stage.GetPrimAtPath(root + "/Looks").GetChildren():
        a = m.GetPrimAtPath("surface").GetAttribute("inputs:base_color") if m.GetPrimAtPath("surface") else None
        if a and a.HasValue():
            col[m.GetPath()] = a.Get()
        elif m.GetCustomDataByKey("displayColor") is not None:  # a procedural material (the road): base_color is a network
            col[m.GetPath()] = Gf.Vec3f(*m.GetCustomDataByKey("displayColor"))
    prims = [p for p in Usd.PrimRange(stage.GetPrimAtPath(root)) if p.IsA(UsdGeom.Gprim)]
    mats = UsdShade.MaterialBindingAPI.ComputeBoundMaterials(prims)[0]
    for p, m in zip(prims, mats):
        c = col.get(m.GetPath()) if m else None
        subsets = UsdShade.MaterialBindingAPI(p).GetMaterialBindSubsets() if p.IsA(UsdGeom.Mesh) else []
        if subsets:
            n = len(UsdGeom.Mesh(p).GetFaceVertexCountsAttr().Get() or ())
            faces = [c or Gf.Vec3f(.5, .5, .5)] * n
            for s in subsets:
                sc = col.get(UsdShade.MaterialBindingAPI(s.GetPrim()).ComputeBoundMaterial()[0].GetPath())
                for i in (s.GetIndicesAttr().Get() or ()) if sc else ():
                    faces[i] = sc
            UsdGeom.Gprim(p).CreateDisplayColorPrimvar(UsdGeom.Tokens.uniform).Set(Vt.Vec3fArray(faces))
        elif c is not None:
            UsdGeom.Gprim(p).CreateDisplayColorPrimvar(UsdGeom.Tokens.constant).Set(Vt.Vec3fArray([c]))


# ---------------------------------------------------------------- optimisation: camera culling, LOD, proxy displays
# Same model as Arraytron: nothing is deleted (hidden instances go to invisibleIds), a level of detail is a change of
# protoIndices to extra prototypes added after the hero ones, and the proxy displays are guide-purpose copies. Runs
# after the tile caches are stored, so the caches always hold the full city.
LOD_SUFFIX = ("_lod1", "_lod2", "_proxy")  # library folder: <asset>_lod1.usd ... are levels of <asset>.usd
_PALETTE = [(.9, .35, .3), (.3, .7, .4), (.3, .5, .9), (.9, .75, .25), (.7, .4, .85), (.3, .8, .8), (.95, .55, .2), (.6, .6, .6)]


def _view_space(Pw, view):
    """World points (N,3) to camera space with a row-vector Gf view matrix: +x right, +y up, looking down -z."""
    return (np.column_stack([Pw, np.ones(len(Pw))]) @ view)[:, :3]


def _frustum_outside(v, r, hx, hy, near, far, margin=0.0, ortho=False):
    """Spheres (camera-space centres v, radii r) completely outside the frustum; side planes opened by margin."""
    depth, hx, hy = -v[:, 2], hx * (1 + margin), hy * (1 + margin)
    if ortho:
        out = (np.abs(v[:, 0]) > hx + r) | (np.abs(v[:, 1]) > hy + r)
    else:
        nx, ny = math.sqrt(1 + hx * hx), math.sqrt(1 + hy * hy)
        out = (((hx * depth - v[:, 0]) / nx < -r) | ((hx * depth + v[:, 0]) / nx < -r) |
               ((hy * depth - v[:, 1]) / ny < -r) | ((hy * depth + v[:, 1]) / ny < -r))
    return out | (depth + r < near) | (depth - r > far)


def _density_keep(d, near, far, minimum):
    """Share of instances kept at camera distance d: 1 up to near, falling linearly to minimum at far."""
    if far <= near:
        return np.where(d > near, minimum, 1.0)
    return 1.0 + (minimum - 1.0) * np.clip((d - near) / (far - near), 0.0, 1.0)


def _u01(ids, seed):
    """Stable 0..1 per instance id (splitmix64): a closer camera only ever adds instances back."""
    with np.errstate(over="ignore"):
        z = np.asarray(ids).astype(np.uint64) + np.uint64(seed + 1) * np.uint64(0x9E3779B97F4A7C15)
        z = (z ^ (z >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
        z = (z ^ (z >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
        z = z ^ (z >> np.uint64(31))
    return (z >> np.uint64(11)).astype(np.float64) / 9007199254740992.0


def _lod_levels(values, thresholds, screen):
    """Level per instance: the highest k (1, 2, 3 = proxy) whose threshold it has passed, 0 for the hero."""
    lv = np.zeros(len(values), np.int64)
    for k, t in enumerate(thresholds, 1):
        lv = np.where((values < t) if screen else (values >= t), k, lv)
    return lv


def _opt_camera(stage, path, time):
    cp = stage.GetPrimAtPath(path) if path else None
    if not cp or not cp.IsA(UsdGeom.Camera):
        raise ValueError("Optimisation camera %r not found (set Camera Prim, or keep Render Settings)" % path)
    fr = UsdGeom.Camera(cp).GetCamera(time).frustum  # window at distance 1 (perspective) or in metres (orthographic)
    w = fr.GetWindow()
    return dict(view=np.array(fr.ComputeViewMatrix(), np.float64), eye=np.array(fr.GetPosition(), np.float64),
                hx=max(abs(w.GetMin()[0]), abs(w.GetMax()[0])), hy=max(abs(w.GetMin()[1]), abs(w.GetMax()[1])),
                near=fr.GetNearFar().GetMin(), far=fr.GetNearFar().GetMax(), yy=float(fr.ComputeProjectionMatrix()[1][1]),
                ortho=fr.GetProjectionType() == Gf.Frustum.Orthographic, path=path)


# ---- LOD generator: quadric edge collapse (Garland-Heckbert) over every mesh of a model at once
# One queue for the whole model, so small parts (frames, sills, units) go first and walls last; edges on openings
# carry an extra boundary quadric; a collapse that would flip a face is refused. Vertices keep their original index
# (vertex primvars stay valid), triangles keep their source face and corners (uniform / faceVarying primvars, subsets).
LOD_BOUNDARY = 10.0  # weight of the boundary planes against the area-weighted face planes
LOD_VERSION = 3  # part of the generated file names: bump when the generator changes, so old files are not reused


def _lod_triangulate(counts, indices):
    per = np.maximum(counts - 2, 0)
    starts = np.concatenate([[0], np.cumsum(counts)[:-1]])
    face = np.repeat(np.arange(len(counts)), per)
    j = np.arange(len(face)) - (np.cumsum(per) - per)[face]
    s = starts[face]
    corner = np.stack([s, s + j + 1, s + j + 2], axis=1) if len(face) else np.zeros((0, 3), np.int64)
    return indices[corner], corner, face


def _q_add(q, a, b, c, d, w):
    q[0] += w * a * a; q[1] += w * a * b; q[2] += w * a * c; q[3] += w * a * d; q[4] += w * b * b
    q[5] += w * b * c; q[6] += w * b * d; q[7] += w * c * c; q[8] += w * c * d; q[9] += w * d * d


def _q_err(q, x, y, z):
    return (q[0] * x * x + 2 * q[1] * x * y + 2 * q[2] * x * z + 2 * q[3] * x + q[4] * y * y + 2 * q[5] * y * z
            + 2 * q[6] * y + q[7] * z * z + 2 * q[8] * z + q[9])


def _lod_qem(Pw, tri, target):
    """Collapse edges until at most target triangles are alive. Pw: world points (list of [x, y, z]); tri: list of
    [a, b, c] (vertex ids never shared between meshes). Returns (positions, alive triangle ids)."""
    P = [list(map(float, p)) for p in Pw]
    T = [list(t) for t in tri]
    nv, alive_n = len(P), len(T)
    alive = [True] * len(T)
    vt = [set() for _ in range(nv)]
    Q = [[0.0] * 10 for _ in range(nv)]
    edges = {}
    for i, (a, b, c) in enumerate(T):
        for v in (a, b, c):
            vt[v].add(i)
        pa, pb, pc = P[a], P[b], P[c]
        ux, uy, uz = pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]
        vx, vy, vz = pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        ln = math.sqrt(nx * nx + ny * ny + nz * nz)
        if ln < 1e-12:
            continue
        nx, ny, nz = nx / ln, ny / ln, nz / ln
        d = -(nx * pa[0] + ny * pa[1] + nz * pa[2])
        for v in (a, b, c):
            _q_add(Q[v], nx, ny, nz, d, ln * .5)
        for e0, e1 in ((a, b), (b, c), (c, a)):
            k = (e0, e1) if e0 < e1 else (e1, e0)
            edges.setdefault(k, []).append((i, nx, ny, nz))
    for (e0, e1), fl in edges.items():  # boundary edges: a plane through the edge, perpendicular to its face
        if len(fl) != 1:
            continue
        _, nx, ny, nz = fl[0]
        p0, p1 = P[e0], P[e1]
        ex, ey, ez = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
        bx, by, bz = ey * nz - ez * ny, ez * nx - ex * nz, ex * ny - ey * nx
        ln = math.sqrt(bx * bx + by * by + bz * bz)
        if ln < 1e-12:
            continue
        bx, by, bz = bx / ln, by / ln, bz / ln
        d = -(bx * p0[0] + by * p0[1] + bz * p0[2])
        w = LOD_BOUNDARY * (ex * ex + ey * ey + ez * ez)
        _q_add(Q[e0], bx, by, bz, d, w)
        _q_add(Q[e1], bx, by, bz, d, w)
    stamp = [0] * nv

    def cost(u, v):
        q = [x + y for x, y in zip(Q[u], Q[v])]
        best = None
        for p in (P[u], P[v], [(P[u][0] + P[v][0]) / 2, (P[u][1] + P[v][1]) / 2, (P[u][2] + P[v][2]) / 2]):
            e = _q_err(q, *p)
            if best is None or e < best[0]:
                best = (e, p)
        return best[0], best[1], q

    heap = []
    for (u, v) in edges:
        c, _, _ = cost(u, v)
        heap.append((c, u, v, 0, 0))
    heapq.heapify(heap)

    def normal(a, b, c):
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        return uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx

    while heap and alive_n > target:
        c, u, v, su, sv = heapq.heappop(heap)
        if su != stamp[u] or sv != stamp[v] or not vt[u] or not vt[v] or not (vt[u] & vt[v]):
            continue
        c, p, q = cost(u, v)
        ok = True
        for t in (vt[u] | vt[v]) - (vt[u] & vt[v]):  # faces that stay: none may flip
            a, b, cc = T[t]
            before = normal(P[a], P[b], P[cc])
            pts = [p if x in (u, v) else P[x] for x in (a, b, cc)]
            after = normal(*pts)
            if before[0] * after[0] + before[1] * after[1] + before[2] * after[2] <= 0:
                ok = False
                break
        if not ok:
            continue
        P[u], Q[u] = p, q
        for t in list(vt[v]):
            if u in T[t]:
                alive[t] = False
                alive_n -= 1
                for x in T[t]:
                    vt[x].discard(t)
            else:
                T[t][T[t].index(v)] = u
                vt[u].add(t)
        vt[v].clear()
        stamp[u] += 1
        stamp[v] += 1
        for w in {x for t in vt[u] for x in T[t]} - {u}:
            c2, _, _ = cost(u, w)
            heapq.heappush(heap, (c2, min(u, w), max(u, w), stamp[min(u, w)], stamp[max(u, w)]))
    return P, [i for i in range(len(T)) if alive[i]], T


def _lod_write(prim, res):
    """Write a reduced mesh in place (flattened copy): points, topology, normals, primvars and face subsets."""
    m = UsdGeom.Mesh(prim)
    counts = np.array(m.GetFaceVertexCountsAttr().Get() or [], np.int64)
    pts, tri = res["points"], res["tri"]
    pvs = [(pv, pv.GetInterpolation(), pv.ComputeFlattened()) for pv in UsdGeom.PrimvarsAPI(prim).GetAuthoredPrimvars()
           if pv.GetPrimvarName() != "normals"]
    for pv, interp, flat in pvs:
        if flat is None:
            continue
        v = np.array(flat)
        v = (v if interp == "constant" else v[res["src_face"]] if interp == "uniform" else
             v[res["src_corner"].reshape(-1)] if interp == "faceVarying" else v[res["vertex_src"]])
        if pv.IsIndexed():
            pv.BlockIndices()
        try:
            pv.GetAttr().Set(type(flat).FromNumpy(np.ascontiguousarray(v)))
        except Exception:
            pv.GetAttr().Set(type(flat)(v.tolist()))
    for sub in UsdGeom.Subset.GetAllGeomSubsets(m):  # a material per face group keeps its faces
        if str(sub.GetElementTypeAttr().Get() or "face") != "face":
            continue
        idx = np.array(sub.GetIndicesAttr().Get() or [], np.int64)
        member = np.zeros(max(len(counts), int(idx.max()) + 1 if len(idx) else 0), bool)
        member[idx] = True
        sub.GetIndicesAttr().Set(Vt.IntArray.FromNumpy(np.nonzero(member[res["src_face"]])[0].astype(np.int32)))
    for name in ("holeIndices", "cornerIndices", "cornerSharpnesses", "creaseIndices", "creaseLengths", "creaseSharpnesses"):
        a = prim.GetAttribute(name)
        if a and a.HasAuthoredValue():
            prim.RemoveProperty(name)
    m.GetPointsAttr().Set(Vt.Vec3fArray.FromNumpy(pts.astype(np.float32)))
    m.GetFaceVertexCountsAttr().Set(Vt.IntArray.FromNumpy(np.full(len(tri), 3, np.int32)))
    m.GetFaceVertexIndicesAttr().Set(Vt.IntArray.FromNumpy(tri.reshape(-1).astype(np.int32)))
    m.CreateSubdivisionSchemeAttr().Set("none")
    nrm = UsdGeom.PrimvarsAPI(prim).GetPrimvar("normals")
    if (m.GetNormalsAttr().HasAuthoredValue() or nrm) and len(tri):
        n = np.cross(pts[tri[:, 1]] - pts[tri[:, 0]], pts[tri[:, 2]] - pts[tri[:, 0]])
        vn = np.zeros_like(pts)
        for k in range(3):
            np.add.at(vn, tri[:, k], n)
        ln = np.linalg.norm(vn, axis=1)
        vn[ln > 0] /= ln[ln > 0, None]
        if str(m.GetOrientationAttr().Get() or "rightHanded") == "leftHanded":
            vn = -vn  # Houdini's meshes wind the other way
        if nrm:
            if nrm.IsIndexed():
                nrm.BlockIndices()
            nrm.SetInterpolation("vertex")
            nrm.Set(Vt.Vec3fArray.FromNumpy(vn.astype(np.float32)))
        else:
            m.GetNormalsAttr().Set(Vt.Vec3fArray.FromNumpy(vn.astype(np.float32)))
            m.SetNormalsInterpolation("vertex")
    if len(pts):
        m.CreateExtentAttr().Set(Vt.Vec3fArray.FromNumpy(np.stack([pts.min(0), pts.max(0)]).astype(np.float32)))


def _stacked_boxes(Pw, tris, bands=24, tol=.02):
    """Proxy outline: the XZ bound of the geometry per height band, equal neighbours merged. Returns boxes
    (x0, x1, y0, y1, z0, z1) in world space."""
    P = np.asarray(Pw, np.float64)
    T = np.asarray(tris, np.int64)
    ty = P[T][:, :, 1]
    lo_y, hi_y = float(P[:, 1].min()), float(P[:, 1].max())
    if hi_y - lo_y < 1e-6:
        return []
    edges = np.linspace(lo_y, hi_y, bands + 1)
    tlo, thi = ty.min(1), ty.max(1)
    boxes = []
    for b in range(bands):
        sel = (thi > edges[b] + 1e-6) & (tlo < edges[b + 1] - 1e-6)
        if not sel.any():
            continue
        q = P[np.unique(T[sel])]
        box = [q[:, 0].min(), q[:, 0].max(), edges[b], edges[b + 1], q[:, 2].min(), q[:, 2].max()]
        size = max(box[1] - box[0], box[5] - box[4], 12.5)  # a setback of 2% of the footprint (0.25 m at least) is kept
        if boxes and boxes[-1][3] == box[2] and all(abs(boxes[-1][i] - box[i]) < tol * size for i in (0, 1, 4, 5)):
            boxes[-1][3] = box[3]
        else:
            boxes.append(box)
    return boxes


_TEX_COLOR = {}  # texture file -> average colour (linear), for proxy boxes


def _srgb_to_linear(c):
    c = np.asarray(c, np.float64)
    return np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)


def _material_color(mt):
    """Average base colour (linear) of a material's UsdPreviewSurface: its diffuse texture at one texel (PIL, which ships with
    Houdini), else the constant. None when it cannot be read."""
    try:
        sh = mt.ComputeSurfaceSource()[0]
        inp = sh.GetInput("diffuseColor") if sh else None
        if inp is None:
            return None
        conn = inp.GetConnectedSource()
        if not conn:
            v = inp.Get()
            return np.array(v[:3], np.float64) if v is not None else None
        tex = UsdShade.Shader(conn[0].GetPrim())
        path = tex.GetInput("file").Get()
        path = (path.resolvedPath or path.path) if path else ""
        if path not in _TEX_COLOR:
            from PIL import Image
            box = getattr(getattr(Image, "Resampling", Image), "BOX")
            _TEX_COLOR[path] = _srgb_to_linear(np.array(Image.open(path).convert("RGB").resize((1, 1), box).getpixel((0, 0))) / 255.0)
        c = _TEX_COLOR[path]
        sc = tex.GetInput("scale").Get() if tex.GetInput("scale") else None
        return np.clip(c * np.array(sc[:3], np.float64), 0, 1) if sc is not None else c
    except Exception:
        return None


def _facade_color(parts, area):
    """Average base colour of a model's walls: each material weighted by its vertical triangle area (area, per triangle of all
    parts), None when no material colour can be read."""
    weight = {}
    for prim, off, nv, t0, nt, corner, face, inv in parts:
        a, left = area[t0:t0 + nt], np.ones(nt, bool)
        for sub in UsdGeom.Subset.GetAllGeomSubsets(UsdGeom.Mesh(prim)):
            mk = np.isin(face, np.asarray(sub.GetIndicesAttr().Get() or [], np.int64))
            mt = UsdShade.MaterialBindingAPI(sub.GetPrim()).ComputeBoundMaterial()[0]
            if mt:
                weight[mt.GetPath()] = (mt, weight.get(mt.GetPath(), (None, 0.0))[1] + float(a[mk].sum()))
            left &= ~mk
        mt = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()[0]
        if mt and left.any():
            weight[mt.GetPath()] = (mt, weight.get(mt.GetPath(), (None, 0.0))[1] + float(a[left].sum()))
    total = sum(w for _, w in weight.values())
    acc, got = np.zeros(3), 0.0
    for mt, w in weight.values():
        c = _material_color(mt) if w > .02 * total else None
        if c is not None:
            acc, got = acc + c * w, got + w
    return acc / got if got > 0 else None


def _lod_level_file(asset, k, pct, P, made):
    """File of reduced level k (1, 2, or 3 with Proxy = Reduced) of a model. Each level is reduced from the nearest finer
    level that has more triangles (its file), not from the model: the heavy kit models take about half the time."""
    if (asset, k) not in made:
        prev = next((j for j in range(k - 1, 0, -1) if pct[j - 1] > pct[k - 1]), 0)
        base = _lod_level_file(asset, prev, pct, P, made) if prev else None
        made[asset, k] = lod_file(asset, pct[k - 1] / pct[prev - 1] * 100 if prev else pct[k - 1], P.get("lodg_min", 12),
                                  P.get("lod_dir", ""), False, base=base, label=pct[k - 1] if prev else None)
    return made[asset, k]


def lod_file(src, percent, min_tris, folder, boxes=False, base=None, label=None):
    """A reduced copy of a model USD (percent of its triangles over all its meshes), or with boxes=True a proxy of
    stacked boxes in the model's main material. Written once and reused: the file name holds a hash of the source
    path, time, size and settings. Materials and textures (paths made absolute by Flatten) come along. Static meshes
    (default time) only. base (1.12): an earlier, larger level of the same model, reduced instead of src with `percent`
    of ITS triangles (a chain of levels costs about one reduction of the heaviest model instead of one per level);
    label names that level in the file (share of the model, e.g. 2.5)."""
    import tempfile
    folder = folder or os.path.join(tempfile.gettempdir(), "metropolaris_lod")
    origin = base or src
    st = os.stat(origin)
    h = hashlib.blake2b(("%s|%s|%s|%s|%s|qem%s|%s|v%d" % (os.path.abspath(origin), st.st_mtime, st.st_size, percent, min_tris, LOD_BOUNDARY,
                                                          boxes and "boxes2",  # 1.12: boxes in the average facade colour
                                                          LOD_VERSION)).encode(),
                        digest_size=6).hexdigest()
    tag = "boxes" if boxes else "%gpc" % label if label is not None else "%dpc" % percent
    out = os.path.join(folder, "%s_%s_%s.usdc" % (os.path.splitext(os.path.basename(src))[0], tag, h)).replace("\\", "/")
    if os.path.isfile(out):
        return out
    os.makedirs(folder, exist_ok=True)
    s = Usd.Stage.Open(origin)  # keep the stage in a variable: its layers die with it
    flat = s.Flatten()
    fs = Usd.Stage.Open(flat)
    paths = []
    flat.Traverse(flat.pseudoRoot.path, lambda p: paths.append(p) if p.IsPrimPath() and flat.GetPrimAtPath(p).typeName == "Mesh" else None)
    xc = UsdGeom.XformCache()
    Pw, tris, parts = [], [], []
    for p in paths:  # also the meshes of flattened instance prototypes
        prim = fs.GetPrimAtPath(p)
        m = UsdGeom.Mesh(prim)
        P = np.array(m.GetPointsAttr().Get() or [], np.float64).reshape(-1, 3)
        counts = np.array(m.GetFaceVertexCountsAttr().Get() or [], np.int64)
        indices = np.array(m.GetFaceVertexIndicesAttr().Get() or [], np.int64)
        if not len(P) or not len(counts):
            continue
        tri, corner, face = _lod_triangulate(counts, indices)
        M = np.array(xc.GetLocalToWorldTransform(prim), np.float64)
        off, t0 = len(Pw), len(tris)
        Pw.extend((np.column_stack([P, np.ones(len(P))]) @ M)[:, :3].tolist())
        tris.extend((tri + off).tolist())
        parts.append((prim, off, len(P), t0, len(tri), corner, face, np.linalg.inv(M)))
    if tris and boxes:  # proxy: every mesh replaced by one box mesh bound to the material with the most area
        Pa = np.asarray(Pw)
        Ta = np.asarray(tris)
        nrm = np.cross(Pa[Ta[:, 1]] - Pa[Ta[:, 0]], Pa[Ta[:, 2]] - Pa[Ta[:, 0]])
        area = np.abs(np.hypot(nrm[:, 0], nrm[:, 2]))  # facade area (the vertical share): walls or glass, not roofs
        main = max(parts, key=lambda pt: area[pt[3]:pt[3] + pt[4]].sum())[0]
        mat = UsdShade.MaterialBindingAPI(main).ComputeBoundMaterial()[0]
        col = _facade_color(parts, area)
        bx = _stacked_boxes(Pw, tris)
        dp = fs.GetDefaultPrim() or next(iter(fs.GetPseudoRoot().GetChildren()))
        for pt in parts:
            fs.RemovePrim(pt[0].GetPath())
        inv = np.linalg.inv(np.array(xc.GetLocalToWorldTransform(dp), np.float64))
        V, idx = [], []
        for x0, x1, y0, y1, z0, z1 in bx:
            o = len(V)
            C = [(x, y, z) for y in (y0, y1) for x, z in ((x0, z0), (x1, z0), (x1, z1), (x0, z1))]
            for f in ((0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)):
                V += [C[i] for i in f]  # own corners per face; _mesh adds a flat normal per face
            idx += list(range(o, o + 24))
        if V:
            local = (np.column_stack([np.array(V), np.ones(len(V))]) @ inv)[:, :3]
            pm = _mesh(fs, str(dp.GetPath().AppendChild("proxy")), local, [4] * (len(idx) // 4), idx)  # flat normals
            if col is not None:  # a plain material in the average facade colour: the kit's own materials are bound per face group
                mp = dp.GetPath().AppendPath("Looks/proxy_color")  # (and textured boxes without UVs were grey)
                pmat = UsdShade.Material.Define(fs, mp)
                psh = UsdShade.Shader.Define(fs, mp.AppendChild("preview"))
                psh.CreateIdAttr("UsdPreviewSurface")
                psh.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*[float(x) for x in col]))
                psh.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(.7)
                pmat.CreateSurfaceOutput().ConnectToSource(psh.ConnectableAPI(), "surface")
                UsdShade.MaterialBindingAPI.Apply(pm).Bind(pmat)
                UsdGeom.Gprim(pm).CreateDisplayColorAttr([Gf.Vec3f(*[float(x) for x in col])])
            elif mat:
                UsdShade.MaterialBindingAPI.Apply(pm).Bind(mat)
    elif tris:
        target = int(max(min_tris, math.ceil(percent / 100.0 * len(tris))))
        if target < len(tris):
            Pn, keep, T = _lod_qem(Pw, tris, target)
            keep = np.array(keep, np.int64)
            Pn = np.array(Pn, np.float64)
            T = np.array(T, np.int64)
            for prim, off, nv, t0, nt, corner, face, inv in parts:
                k = keep[(keep >= t0) & (keep < t0 + nt)]
                ti = T[k] - off  # vertices never cross meshes, so they stay in this mesh's range
                used = np.unique(ti)
                remap = np.full(nv, -1, np.int64)
                remap[used] = np.arange(len(used))
                local = (np.column_stack([Pn[used + off], np.ones(len(used))]) @ inv)[:, :3]
                _lod_write(prim, dict(points=local, tri=remap[ti], src_corner=corner[k - t0], src_face=face[k - t0], vertex_src=used))
    tmp = out[:-5] + ".tmp.usdc"
    if not flat.Export(tmp):
        raise ValueError("LOD generator: could not write %s" % tmp)
    os.replace(tmp, out)
    return out


def optimize(stage, P, report=None):
    """Camera Optimisation, Level Of Detail and Display over every PointInstancer under <city>/Tiles.
    Writes invisibleIds, LOD prototypes and protoIndices, guides under <city>/View, and a read-out in the city
    prim's customData 'metropolaris:camera'."""
    root, disp = P["city_root"], P.get("display", "instances")
    if not (P.get("cam_on") or P.get("lod_on") or disp != "instances"):
        return None
    time = Usd.TimeCode(P["cam_frame"]) if P.get("cam_frame") is not None else Usd.TimeCode.Default()
    cam = None
    if P.get("cam_on") or P.get("lod_on"):
        path = P.get("cam_prim") or ""
        if not path:  # the render settings camera
            rs = stage.GetPrimAtPath(root.rsplit("/", 1)[0] + "/Render/Settings")
            tg = UsdRender.Settings(rs).GetCameraRel().GetTargets() if rs else []
            path = str(tg[0]) if tg else ""
        cam = _opt_camera(stage, path, time)
    tiles = stage.GetPrimAtPath(root + "/Tiles")
    if not tiles:
        return None
    bc = UsdGeom.BBoxCache(time, ["default", "render", "proxy"], True)
    st = dict(total=0, visible=0, frustum=0, far=0, density=0, behind=0, lod=[0, 0, 0, 0], lodFiles=0)
    lodgen, bound_of = {}, {}
    pct = (P.get("lodg_1", 50), P.get("lodg_2", 20), P.get("lodg_3", 5))
    proxy = P.get("lodg_proxy", "boxes")
    for prim in [p for p in Usd.PrimRange(tiles) if p.IsA(UsdGeom.PointInstancer)]:  # listed first: LOD prototypes are added below
        pi = UsdGeom.PointInstancer(prim)
        pos = np.array(pi.GetPositionsAttr().Get(time) or [], np.float64).reshape(-1, 3)
        n = len(pos)
        if not n:
            continue
        idx = np.array(pi.GetProtoIndicesAttr().Get(time), np.int64)
        sc = pi.GetScalesAttr().Get(time)
        sc = np.array(sc, np.float64).reshape(-1, 3) if sc and len(sc) == n else np.ones((n, 3))
        ids = np.array(pi.GetIdsAttr().Get(time) or range(n), np.int64)
        protos = list(pi.GetPrototypesRel().GetTargets())
        pprims = [stage.GetPrimAtPath(p) for p in protos]
        bounds = []
        for pp in pprims:  # the same model has the same bound in every tile: computed once (1.12)
            a_ = pp.GetCustomDataByKey("metropolaris:asset") if pp else None
            if a_ and a_ in bound_of:
                bounds.append(bound_of[a_])
                continue
            bounds.append(bc.ComputeRelativeBound(pp, prim).ComputeAlignedRange())
            if a_:
                bound_of[a_] = bounds[-1]
        rad = np.array([0.0 if b.IsEmpty() else math.sqrt(sum(max(b.GetMin()[i] ** 2, b.GetMax()[i] ** 2) for i in range(3)))
                        for b in bounds] or [0.0])
        xf = np.array(UsdGeom.Xformable(prim).ComputeLocalToWorldTransform(time), np.float64)
        Wp = (np.column_stack([pos, np.ones(n)]) @ xf)[:, :3]
        r = rad[np.clip(idx, 0, len(rad) - 1)] * np.abs(sc).max(axis=1) * float(np.abs(xf[:3, :3]).max() or 1.0)
        st["total"] += n
        hide = np.zeros(n, bool)
        if cam:
            v = _view_space(Wp, cam["view"])
            depth, dist = -v[:, 2], np.linalg.norm(Wp - cam["eye"], axis=1)
        if P.get("cam_on"):
            u = _u01(ids, P.get("cam_seed", 1))
            behind = depth + r < 0
            why = [("behind", behind & ((P["cam_behind"] == "hide") | ((P["cam_behind"] == "reduce") & (u >= P["cam_behind_keep"])))),
                   ("frustum", ~behind & _frustum_outside(v, r, cam["hx"], cam["hy"], cam["near"], cam["far"], P["cam_margin"], cam["ortho"])
                    if P["cam_frustum"] else np.zeros(n, bool)),
                   ("far", dist > P["cam_maxdist"] if P["cam_distcull"] else np.zeros(n, bool)),
                   ("density", u >= _density_keep(dist, P["cam_dnear"], P["cam_dfar"], P["cam_dmin"]) if P["cam_density"] else np.zeros(n, bool))]
            for k, mask in why:
                st[k] += int((mask & ~hide).sum())
                hide |= mask
            if hide.any():
                old = pi.GetInvisibleIdsAttr().Get(time) or []
                pi.CreateInvisibleIdsAttr().Set(Vt.Int64Array.FromNumpy(np.union1d(np.array(old, np.int64), ids[hide])))
        st["visible"] += int((~hide).sum())
        if P.get("lod_on"):
            screen = P["lod_by"] == "screen"
            # behind the camera (depth <= 0, the ones Behind Camera = Reduce keeps) a building is as small as it gets: dividing
            # by a clamped depth made them the biggest on screen, so they got the full model (1.12 fix)
            vals = (r * cam["yy"] if cam["ortho"] else np.where(depth > 1e-9, r * cam["yy"] / np.maximum(depth, 1e-9), 0.0)) if screen else dist
            level = _lod_levels(vals, (P["lod_s1"], P["lod_s2"], P["lod_s3"]) if screen else (P["lod_d1"], P["lod_d2"], P["lod_d3"]), screen)
            new_idx, applied, lodable = idx.copy(), np.zeros(n, np.int64), np.zeros(n, bool)
            for k, pp in enumerate(pprims[:len(protos)]):  # the hero prototypes; LOD ones are appended below
                asset = pp.GetCustomDataByKey("metropolaris:asset") if pp else None
                sel = np.nonzero(idx == k)[0]
                if not asset or not len(sel):
                    continue
                lodable[sel] = True
                own = list(pp.GetCustomDataByKey("metropolaris:lods") or ("", "", ""))
                have = {lv: own[lv - 1] or ("gen" if P.get("lodg_on") and pct[lv - 1] > 0 else "") for lv in (1, 2, 3)}
                if not own[2]:
                    have[3] = "gen" if P.get("lodg_on") and (proxy == "boxes" or proxy == "reduce" and pct[2] > 0) else ""
                for lv in np.unique(level[sel]):
                    use = next((l for l in range(int(lv), 0, -1) if have[l]), 0)  # a missing level falls back to a finer one
                    if not use:
                        continue
                    f = have[use]
                    if f == "gen":
                        if use == 3 and proxy == "boxes":
                            if (asset, "boxes") not in lodgen:
                                lodgen[asset, "boxes"] = lod_file(asset, 0, 1, P.get("lod_dir", ""), True)  # as the viewport boxes: one file
                            f = lodgen[asset, "boxes"]
                        else:
                            f = _lod_level_file(asset, use, pct, P, lodgen)
                    lp = "%s_%s" % (protos[k], "PROXY" if use == 3 else "LOD%d" % use)
                    if lp not in protos:
                        lpr = stage.DefinePrim(lp, "Xform")
                        lpr.GetReferences().AddReference(f)
                        lpr.SetInstanceable(True)
                        if use < 3 or proxy == "reduce":  # Viewport Proxy splits it: this file for renders, the model's own proxy
                            lpr.SetCustomDataByKey("metropolaris:asset", asset)  # for the viewport (a level is heavier than that)
                            lpr.SetCustomDataByKey("metropolaris:render", f)
                            if pp.GetCustomDataByKey("metropolaris:tris"):
                                lpr.SetCustomDataByKey("metropolaris:tris", pp.GetCustomDataByKey("metropolaris:tris"))
                        protos.append(lp)
                        pprims.append(lpr)
                    msk = sel[level[sel] == lv]
                    new_idx[msk], applied[msk] = protos.index(lp), use
            if applied.any():
                pi.GetPrototypesRel().SetTargets(protos)
                pi.GetProtoIndicesAttr().Set(Vt.IntArray.FromNumpy(new_idx.astype(np.int32)))
            for k in range(4):  # counts of the visible instances that have levels (library buildings, kit props)
                st["lod"][k] += int(((applied == k) & lodable & ~hide).sum())
            if P.get("lod_primvar"):
                UsdGeom.PrimvarsAPI(prim).CreatePrimvar("metropolaris_lod", Sdf.ValueTypeNames.IntArray, "vertex").Set(
                    Vt.IntArray.FromNumpy(applied.astype(np.int32)))
        if disp != "instances":  # guides that show the layout without the models; the instancer is hidden
            gp = root + "/View" + str(prim.GetPath())[len(root):]
            # every id hidden, as Arraytron does: toggling the instancer's visibility left the Houdini VK viewport
            # without instances after switching back to Instances
            cam_hidden = pi.GetInvisibleIdsAttr().Get(time)  # the guides hide only what the camera pass hid
            pi.CreateInvisibleIdsAttr().Set(Vt.Int64Array.FromNumpy(np.unique(ids)))
            if disp == "points":
                g = UsdGeom.Points.Define(stage, gp)
                g.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(Wp[~hide].astype(np.float32)))
                g.CreateWidthsAttr([max(.3, float(np.median(r)) * .3)])
                g.SetWidthsInterpolation("constant")
                g.CreateDisplayColorPrimvar("vertex").Set(Vt.Vec3fArray([Gf.Vec3f(*_PALETTE[k % len(_PALETTE)]) for k in idx[~hide]]))
            else:
                g = UsdGeom.PointInstancer.Define(stage, gp)
                g.AddTransformOp().Set(Gf.Matrix4d(xf.tolist()))
                gpro = []
                for k, b in enumerate(bounds):  # explicit meshes: implicit Cube prototypes drew as cylinders in Houdini VK
                    lo = np.array(b.GetMin() if not b.IsEmpty() else (-.5, 0, -.5), np.float64)
                    hi = np.array(b.GetMax() if not b.IsEmpty() else (.5, 1, .5), np.float64)
                    if disp == "boxes":
                        C = [(x, y, z) for y in (lo[1], hi[1]) for x, z in ((lo[0], lo[2]), (hi[0], lo[2]), (hi[0], hi[2]), (lo[0], hi[2]))]
                        V = [C[i] for f in ((0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)) for i in f]
                        fi, fc = list(range(24)), [4] * 6  # own corners per face: flat shading (shared ones looked round)
                    else:  # the bounding sphere, 12 x 6 facets
                        c, R = (lo + hi) / 2, max(float(np.linalg.norm(hi - lo)) / 2, 1e-3)
                        V = [tuple(c + R * np.array((math.sin(t) * math.cos(f), math.cos(t), math.sin(t) * math.sin(f))))
                             for t in np.linspace(0, math.pi, 7) for f in np.linspace(0, 2 * math.pi, 12, endpoint=False)]
                        fi = [i for r in range(6) for s in range(12) for i in (r * 12 + s, r * 12 + (s + 1) % 12, (r + 1) * 12 + (s + 1) % 12, (r + 1) * 12 + s)]
                        fc = [4] * 72
                    shape = UsdGeom.Mesh(_mesh(stage, "%s/Prototypes/p%d" % (gp, k), V, fc, fi))
                    shape.CreateDisplayColorAttr([Gf.Vec3f(*_PALETTE[k % len(_PALETTE)])])
                    shape.CreatePurposeAttr("guide")
                    gpro.append(shape.GetPath())
                g.CreatePrototypesRel().SetTargets(gpro)
                for a in ("positions", "orientations", "scales", "ids"):
                    src = prim.GetAttribute(a)
                    if src.HasValue():
                        g.GetPrim().CreateAttribute(a, src.GetTypeName()).Set(src.Get(time))
                if cam_hidden:
                    g.CreateInvisibleIdsAttr().Set(cam_hidden)
                g.CreateProtoIndicesAttr(Vt.IntArray.FromNumpy(idx.astype(np.int32)))
            g.CreatePurposeAttr("guide")
    st["lodFiles"] = len(lodgen)
    st.update(hidden=st["total"] - st["visible"], display=disp, camera=cam["path"] if cam else "")
    stage.GetPrimAtPath(root).SetCustomDataByKey("metropolaris:camera", dict(st, lod=Vt.IntArray(st["lod"])))
    if report is not None:
        report["camera"] = st
    return st


VIEW_MIN_TRIS = 1000  # a Reduced Copy keeps at least this many triangles: light models collapsed into shards below it
VIEW_BOX_UNDER = 60000  # Reduced Copy: models lighter than this (e.g. Building HDA exports) get Stacked Boxes instead
_TRIS = {}  # (file, mtime) -> triangles over the model's meshes


def _model_tris(f):
    k = (f, os.path.getmtime(f) if os.path.isfile(f) else 0)
    if k not in _TRIS:
        s, n = Usd.Stage.Open(f), 0
        for p in Usd.PrimRange(s.GetPseudoRoot(), Usd.TraverseInstanceProxies()):
            if p.IsA(UsdGeom.Mesh):
                c = UsdGeom.Mesh(p).GetFaceVertexCountsAttr().Get() or []
                n += int(sum(c) - 2 * len(c))
        _TRIS[k] = n
    return _TRIS[k]


def view_proxies(stage, P, report=None):
    """Viewport Proxy (1.10): every library prototype under <city>/Tiles becomes an Xform with a 'render' child (the
    model, render purpose: Karma and husk) and a 'proxy' child (proxy purpose: what the viewport draws), either stacked
    boxes in the model's main material or a reduced copy (View Reduce %), both made once by lod_file. Thousands of kit
    buildings at full detail stalled or crashed Houdini VK. LOD levels swapped in by optimize() (1.12) are split the same
    way: their file for renders, the model's own proxy for the viewport, so Level Of Detail never makes the viewport
    heavier. With Level Of Detail on, a Reduced Copy is made from the nearest generated level (a chain)."""
    mode = P.get("view_proxy", "off")
    tiles = stage.GetPrimAtPath(P["city_root"].rstrip("/") + "/Tiles") if mode != "off" else None
    if not tiles:
        return 0
    made, chain, jobs = {}, {}, []
    protos = [pr for p in Usd.PrimRange(tiles) if p.GetName() == "Prototypes" for pr in p.GetChildren()
              if pr.GetCustomDataByKey("metropolaris:asset") and not pr.GetCustomDataByKey("metropolaris:landmark")]
    vp = max(float(P.get("view_pct", 1.0)), .01)
    pct = (P.get("lodg_1", 50), P.get("lodg_2", 20), P.get("lodg_3", 5))
    k = next((j for j in (2, 1) if pct[j - 1] > vp), 0) if P.get("lod_on") and P.get("lodg_on") else 0  # chain base level
    for prim in protos:
        f = prim.GetCustomDataByKey("metropolaris:asset")
        if f not in made:
            tris = prim.GetCustomDataByKey("metropolaris:tris") or _model_tris(f)  # known from the library index
            made[f] = (lod_file(f, 0, 1, P.get("lod_dir", ""), True) if mode == "boxes" or tris < VIEW_BOX_UNDER else
                       lod_file(f, vp / pct[k - 1] * 100 if k else vp, VIEW_MIN_TRIS, P.get("lod_dir", ""),
                                base=_lod_level_file(f, k, pct, P, chain) if k else None, label=vp if k else None))
        jobs.append((prim.GetPath(), prim.GetCustomDataByKey("metropolaris:render") or f, made[f],
                     prim.GetVariantSets().GetVariantSet("representation").GetVariantSelection()))
    # authored on the layer inside one change block (1.12): USD recomposes once, not once per prim (8.5 s -> ~1 s for 3,700)
    lyr = stage.GetEditTarget().GetLayer()
    with Sdf.ChangeBlock():
        for path, render_src, proxy_src, rep in jobs:
            spec = Sdf.CreatePrimInLayer(lyr, path)  # an over when the previous node (the generator) defined the prim
            spec.referenceList.ClearEditsAndMakeExplicit()  # an explicit empty list also blocks the generator's reference: the model moves to the children
            spec.instanceable = False
            for name, src in (("render", render_src), ("proxy", proxy_src)):
                cs = Sdf.PrimSpec(spec, name, Sdf.SpecifierDef, "Xform")
                cs.referenceList.Add(Sdf.Reference(src))
                if name == "render" and rep:
                    cs.variantSelections["representation"] = rep
                cs.instanceable = True  # identical references share one prototype across all tiles
                Sdf.AttributeSpec(cs, "purpose", Sdf.ValueTypeNames.Token, Sdf.VariabilityUniform).default = name
    n = len(jobs)
    info = dict(mode=mode, prototypes=n, files=len(made))
    stage.GetPrimAtPath(P["city_root"].rstrip("/")).SetCustomDataByKey("metropolaris:viewProxy", info)
    if report is not None:
        report["viewProxy"] = info
    return n


def _refs(prim):
    """The references composed on a prim, strongest first, honouring explicit lists (view_proxies blocks the generator's)."""
    out = []
    for spec in prim.GetPrimStack():
        rl = spec.referenceList
        out += list(rl.GetAddedOrExplicitItems())
        if rl.isExplicit:
            break
    return out


def _val_key(v):
    try:
        return np.asarray(v).tobytes()
    except Exception:
        return repr(v)


def _proto_sig(pr, bind):
    """Hashable description of a prototype subtree (references, variants, authored values, material), so the same model in
    another tile is recognised. Instanceable children are not entered: their references say it all."""
    base = len(str(pr.GetPath()))
    out = [bind]
    for p in Usd.PrimRange(pr):
        vs = p.GetVariantSets()
        out.append((str(p.GetPath())[base:], p.GetTypeName(), p.IsInstanceable(),
                    tuple((r.assetPath, str(r.primPath)) for r in _refs(p)),
                    tuple((n, vs.GetVariantSet(n).GetVariantSelection()) for n in vs.GetNames()),
                    tuple((a.GetName(), _val_key(a.Get())) for a in p.GetAuthoredAttributes() if a.HasAuthoredValue()),
                    tuple((r.GetName(), tuple(map(str, r.GetTargets()))) for r in p.GetAuthoredRelationships())))
    return hash(repr(out))


def _clone_proto(lyr, src, dst):
    """Copy a composed prototype subtree to a new path in `lyr` (inside a change block)."""
    spec = Sdf.CreatePrimInLayer(lyr, dst)
    spec.specifier, spec.typeName = Sdf.SpecifierDef, src.GetTypeName()
    refs = _refs(src)
    if refs:
        spec.referenceList.ClearEditsAndMakeExplicit()
        for r in refs:
            spec.referenceList.Add(r)
    vs = src.GetVariantSets()
    for n in vs.GetNames():
        spec.variantSelections[n] = vs.GetVariantSet(n).GetVariantSelection()
    if src.IsInstanceable():
        spec.instanceable = True
    cd = src.GetCustomData()
    if cd:
        spec.customData = cd
    for a in src.GetAuthoredAttributes():
        if not a.HasAuthoredValue():
            continue
        s = Sdf.AttributeSpec(spec, a.GetName(), a.GetTypeName(), a.GetVariability())
        s.default = a.Get()
        itp = a.GetMetadata("interpolation")
        if itp:
            s.interpolation = itp
    for r in src.GetAuthoredRelationships():
        s = Sdf.RelationshipSpec(spec, r.GetName())
        for t in r.GetTargets():
            s.targetPathList.Add(t)
    for c in src.GetChildren():
        _clone_proto(lyr, c, dst + "/" + c.GetName())


def merge_instancers(stage, P, report=None):
    """Instancer Merge (1.13): every PointInstancer of one kind under <city>/Tiles (all the Massing instancers, all the Trees ...)
    becomes ONE instancer under <city>/Merged, with the prototypes of identical models shared. The visible instances are written
    in world space, hidden ones are dropped, the tile instancers are deactivated. Karma and Hydra pay per instancer and per
    prototype slot, not per instance: Manhattan's 192 Massing instancers with 6,181 prototype slots (164 distinct models) took
    4:38 to load, one instancer with 164 prototypes 6 s. Needs the viewport proxies and LODs already authored."""
    root = P["city_root"].rstrip("/")
    tiles = stage.GetPrimAtPath(root + "/Tiles")
    if not tiles or P.get("display", "instances") != "instances":
        return 0
    t0 = time.perf_counter()
    groups = {}
    for prim in Usd.PrimRange(tiles):
        if prim.GetTypeName() == "PointInstancer":
            pi = UsdGeom.PointInstancer(prim)
            if pi.GetProtoIndicesAttr().Get():
                groups.setdefault((prim.GetName(), pi.GetPurposeAttr().Get() or "default"), []).append(prim)
    lyr = stage.GetEditTarget().GetLayer()
    eye = np.eye(3)
    plan, ops = [], []
    for (name, purpose), prims in sorted(groups.items()):
        sig_of, protos, pos, ori, scl, idx, ids, names, ext, used = {}, [], [], [], [], [], [], [], [], []
        for prim in prims:
            xf = np.array(UsdGeom.Xformable(prim).ComputeLocalToWorldTransform(Usd.TimeCode.Default()), np.float64)
            if not np.allclose(xf[:3, :3], eye, atol=1e-6):
                continue  # rotated or scaled tile: left as it is
            pi = UsdGeom.PointInstancer(prim)
            p_ = np.array(pi.GetPositionsAttr().Get() or [], np.float32).reshape(-1, 3)
            n = len(p_)
            pidx = np.array(pi.GetProtoIndicesAttr().Get(), np.int64)
            if not n or len(pidx) != n:
                continue
            m = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()[0]  # what an ancestor scope binds: a prototype without
            bind = str(m.GetPath()) if m else ""  # its own binding inherits it, so it becomes the clone's own binding
            remap = []
            for t in pi.GetPrototypesRel().GetTargets():
                pr = stage.GetPrimAtPath(t)
                if not pr:
                    remap.append(-1)
                    continue
                sig = _proto_sig(pr, bind)
                if sig not in sig_of:
                    sig_of[sig] = len(protos)
                    protos.append((pr, bind))
                remap.append(sig_of[sig])
            hid = pi.GetInvisibleIdsAttr().Get()
            pid = np.array(pi.GetIdsAttr().Get() or range(n), np.int64)
            q = pi.GetOrientationsAttr().Get()
            q = (np.array([(*v.GetImaginary(), v.GetReal()) for v in q], np.float16) if q and len(q) == n
                 else np.tile(np.array([0, 0, 0, 1], np.float16), (n, 1)))
            s = pi.GetScalesAttr().Get()
            s = np.array(s, np.float32).reshape(-1, 3) if s and len(s) == n else np.ones((n, 3), np.float32)
            new = np.array(remap, np.int64)[pidx] if remap else np.full(n, -1)
            keep = (new >= 0) & ~np.isin(pid, np.array(hid or [], np.int64))
            if not keep.any():
                ops.append(prim.GetPath())
                continue
            sel_ = [int(i) for i in np.nonzero(keep)[0]]
            idx.append(new[keep]); pos.append(p_[keep] + xf[3, :3].astype(np.float32)); ori.append(q[keep]); scl.append(s[keep]); ids.append(pid[keep])
            names.append({a.GetName(): [a.Get()[i] for i in sel_] for a in prim.GetAttributes()  # per-instance strings: building ids, zones
                          if a.GetName().startswith("metropolaris:instance") and a.Get() and len(a.Get()) == n})
            e = pi.GetExtentAttr().Get()
            ext.append(None if not e else (np.array(e[0], np.float64) + xf[3, :3], np.array(e[1], np.float64) + xf[3, :3]))
            ops.append(prim.GetPath())
        if idx:
            plan.append((name, purpose, protos, idx, pos, ori, scl, ids, names, ext))
    if not plan:
        return 0
    made, count = {}, 0
    with Sdf.ChangeBlock():
        for path in ops:
            Sdf.CreatePrimInLayer(lyr, path).active = False
        for name, purpose, protos, *_ in plan:
            base = "%s/Merged/%s%s" % (root, name, "" if purpose == "default" else "_" + purpose)
            pn, used = [], set()  # the model's own name (the selection and the census read it), numbered on a clash
            for k, (pr, bind) in enumerate(protos):
                pn.append(pr.GetName() if pr.GetName() not in used else "%s_%d" % (pr.GetName(), k))
                used.add(pn[-1])
            made[name, purpose] = (base, pn)
            for pth, ty in ((root + "/Merged", "Scope"), (base, "PointInstancer"), (base + "/Prototypes", "Scope")):
                sp = Sdf.CreatePrimInLayer(lyr, pth)  # created as an over: its children would not be defined prims
                sp.specifier, sp.typeName = Sdf.SpecifierDef, ty
            for k, (pr, bind) in enumerate(protos):
                _clone_proto(lyr, pr, "%s/Prototypes/%s" % (base, pn[k]))
    for name, purpose, protos, idx, pos, ori, scl, ids, names, ext in plan:
        base, pn = made[name, purpose]
        pi = UsdGeom.PointInstancer.Define(stage, base)
        pi.GetPrim().SetCustomDataByKey("metropolaris:merged", len(idx))
        if purpose != "default":
            pi.CreatePurposeAttr(purpose)
        for k, (pr, bind) in enumerate(protos):
            cp = stage.GetPrimAtPath("%s/Prototypes/%s" % (base, pn[k]))
            mat = stage.GetPrimAtPath(bind) if bind else None
            if mat and mat.IsA(UsdShade.Material) and not UsdShade.MaterialBindingAPI(cp).GetDirectBindingRel().GetTargets():
                UsdShade.MaterialBindingAPI.Apply(cp).Bind(UsdShade.Material(mat))
        pi.CreatePrototypesRel().SetTargets(["%s/Prototypes/%s" % (base, n) for n in pn])
        n_ = sum(len(a) for a in idx)
        allid = np.concatenate(ids)
        if len(np.unique(allid)) != len(allid):
            allid = np.arange(len(allid), dtype=np.int64)
        pi.CreateProtoIndicesAttr(Vt.IntArray.FromNumpy(np.concatenate(idx).astype(np.int32)))
        pi.CreatePositionsAttr(Vt.Vec3fArray.FromNumpy(np.concatenate(pos).astype(np.float32)))
        pi.CreateOrientationsAttr(Vt.QuathArray.FromNumpy(np.concatenate(ori).astype(np.float16)))
        pi.CreateScalesAttr(Vt.Vec3fArray.FromNumpy(np.concatenate(scl).astype(np.float32)))
        pi.CreateIdsAttr(Vt.Int64Array.FromNumpy(allid))
        for key in set.intersection(*[set(x) for x in names]):  # only the ones every merged instancer had
            pi.GetPrim().CreateAttribute(key, Sdf.ValueTypeNames.StringArray).Set([s for x in names for s in x[key]])
        if all(e is not None for e in ext):
            pi.CreateExtentAttr(Vt.Vec3fArray.FromNumpy(np.stack([np.min([e[0] for e in ext], axis=0), np.max([e[1] for e in ext], axis=0)]).astype(np.float32)))
        else:
            pa = np.concatenate(pos)
            pi.CreateExtentAttr(Vt.Vec3fArray.FromNumpy(np.stack([pa.min(0) - 100, pa.max(0) + 100]).astype(np.float32)))
        count += n_
    info = dict(instancers=len(ops), merged=len(plan), instances=count, prototypes=sum(len(p[2]) for p in plan),
                seconds=round(time.perf_counter() - t0, 1))
    stage.GetPrimAtPath(root).SetCustomDataByKey("metropolaris:merge", info)
    if report is not None:
        report["merge"] = info
    return count


def optimize_info(node):
    """Read-out text for the Performance tab: what the last cook hid and switched, and where its time went."""
    try:
        city = node.stage().GetPrimAtPath(node.evalParm("city_root"))
        timing = city.GetCustomDataByKey("metropolaris:timing") if city else None
        tail = "\nLast cook by phase: %s." % timing if timing else ""
        mg = city.GetCustomDataByKey("metropolaris:merge") if city else None
        if mg:
            tail = "\nMerged %d instancers into %d (%d instances, %d prototypes)." % (mg["instancers"], mg["merged"], mg["instances"], mg["prototypes"]) + tail
        if not (node.evalParm("cam_on") or node.evalParm("lod_on") or node.parm("display").evalAsString() != "instances"):
            return "Camera optimisation, LOD and proxy display are off." + tail
        d = city.GetCustomDataByKey("metropolaris:camera")
    except Exception as e:
        return "Cannot read the stage: %s" % e
    if not d:
        return "No data yet."
    t = "%d of %d instances visible (%d hidden: %d outside the frustum, %d too far, %d thinned by distance, %d behind " \
        "the camera). Camera: %s." % (d["visible"], d["total"], d["hidden"], d["frustum"], d["far"], d["density"], d["behind"], d["camera"] or "-")
    if node.evalParm("lod_on"):
        t += " LOD: hero %d, LOD 1 %d, LOD 2 %d, proxy %d (%d generated files)." % (tuple(d["lod"]) + (d["lodFiles"],))
    if d["display"] != "instances":
        t += " Display: %s (guides only; the render shows no instances)." % d["display"]
    return t + tail


# ---------------------------------------------------------------- publish
def _localize(layer, outdir, base, done, src_dir=None):
    """1.37 proper publish: copy every file `layer` points at (absolute paths; with `src_dir`, relative ones too) into
    <outdir>/assets/<name>_<hash>/ and rewrite the path relative to `base`, the folder the layer is written to. A copied USD file
    is localized the same way, recursively, so a model keeps its textures. `done` maps an original file to its copy across layers.
    (UsdUtils.LocalizeAsset writes truncated .usdc files in 20.5, so the copy is made here.)"""
    import shutil

    def fix(p):
        q = p if p and os.path.isabs(p) else os.path.join(src_dir, p) if p and src_dir else None
        if not q or not os.path.isfile(q):
            return p
        k = os.path.normcase(os.path.abspath(q))
        if k not in done:
            stem, ext = os.path.splitext(os.path.basename(q))
            d = os.path.join(outdir, "assets", "%s_%s" % (stem, hashlib.blake2b(k.encode(), digest_size=4).hexdigest()))
            os.makedirs(d, exist_ok=True)
            done[k] = os.path.join(d, os.path.basename(q))
            shutil.copy2(q, done[k])
            lyr = Sdf.Layer.FindOrOpen(done[k]) if ext.lower() in (".usd", ".usda", ".usdc") else None
            if lyr:
                _localize(lyr, outdir, d, done, os.path.dirname(q))
                lyr.Save()
        rel = os.path.relpath(done[k], base).replace("\\", "/")
        return rel if rel.startswith(".") else "./" + rel
    UsdUtils.ModifyAssetPaths(layer, fix)

def publish_stage(stage, outdir, city_root="/World/City", tiles=None, atmosphere=None, localize=False):
    """Write root.usda plus one payload layer per tile, with relative paths; `tiles` (1.25): only these tile names
    (None: all). `atmosphere` (1.28): {layer: [cached .vdb files]} copied to atmosphere/<layer>/ and referenced
    relatively (a shot publish); the other layers, the sources and their AOVs stay out (None: all of them; Global
    Atmosphere stays). `localize` (1.37): the models, their LOD / proxy files and the textures are copied into outdir/assets/
    and referenced relatively, so the folder opens on any machine. Returns the root file path."""
    root = UsdUtils.FlattenLayerStack(stage)
    done = {}  # layers only: references to kit assets stay references
    publish_atmosphere(root, outdir, Sdf.Path(city_root).GetParentPath(), atmosphere)
    for junk in ("/HoudiniLayerInfo",):
        if root.GetPrimAtPath(junk):
            del root.pseudoRoot.nameChildren[junk[1:]]
    root.pseudoRoot.SetInfo("upAxis", "Y")
    root.pseudoRoot.SetInfo("metersPerUnit", 1.0)
    root.defaultPrim = Sdf.Path(city_root).GetPrefixes()[0].name
    settings = Sdf.Path(city_root).GetParentPath().AppendPath("Render/Settings")
    if root.GetPrimAtPath(settings):
        root.pseudoRoot.SetInfo("renderSettingsPrimPath", str(settings))  # so husk finds camera and resolution
    os.makedirs(os.path.join(outdir, "tiles"), exist_ok=True)
    written = []
    edits = Sdf.Layer.CreateAnonymous(".usda")

    def split(spec):  # edited hero transforms go to edits.usda; the tile keeps the generated transform
        cd = spec.customData.get("metropolaris") or {}
        if cd.get("edited"):
            over = Sdf.CreatePrimInLayer(edits, spec.path)
            for attr, key in (("xformOp:translate", "genTranslate"), ("xformOp:rotateY", "genRotateY"), ("xformOp:scale", "genScale")):
                a = spec.attributes[attr]
                Sdf.AttributeSpec(over, attr, a.typeName).default = a.default
                a.default = cd[key]
        for c in spec.nameChildren:
            split(c)

    def strip(spec, base):  # tile layer: drop bindings that point outside the tile
        rel = spec.relationships.get("material:binding")
        if rel and not any(t.HasPrefix(base) for t in rel.targetPathList.GetAddedOrExplicitItems()):
            spec.RemoveProperty(rel)
        for c in spec.nameChildren:
            strip(c, base)

    def overs(spec, base):  # root layer: keep only those outward bindings, as overs
        keep = False
        for prop in list(spec.properties):
            if prop.name == "material:binding" and not any(
                    t.HasPrefix(base) for t in prop.targetPathList.GetAddedOrExplicitItems()):
                keep = True
            else:
                spec.RemoveProperty(prop)
        for c in list(spec.nameChildren):
            if overs(c, base):
                keep = True
            else:
                del spec.nameChildren[c.name]
        for key in spec.ListInfoKeys():
            if key not in ("specifier", "apiSchemas"):
                spec.ClearInfo(key)
        spec.specifier = Sdf.SpecifierOver
        return keep

    keep, tiles = tiles, root.GetPrimAtPath(Sdf.Path(city_root).AppendChild("Tiles"))
    if tiles and keep is not None:  # 1.25 district / shot publish: the other tiles stay out
        for spec in list(tiles.nameChildren):
            if spec.name not in keep:
                del tiles.nameChildren[spec.name]
    if tiles:
        split(tiles)
    if edits.rootPrims:
        root.subLayerPaths.insert(0, "./edits.usda")  # artist edits above generated defaults
        written.append((edits, os.path.join(outdir, "edits.usda")))
    for spec in (list(tiles.nameChildren) if tiles else []):
        tl = Sdf.Layer.CreateAnonymous(".usda")
        tl.pseudoRoot.SetInfo("upAxis", "Y")
        tl.pseudoRoot.SetInfo("metersPerUnit", 1.0)
        dst = Sdf.Path("/" + spec.name)
        Sdf.CopySpec(root, spec.path, tl, dst)
        tl.defaultPrim = spec.name
        strip(tl.GetPrimAtPath(dst), dst)
        if localize:
            _localize(tl, outdir, os.path.join(outdir, "tiles"), done)
        for c in list(spec.nameChildren):
            if not overs(c, spec.path):
                del spec.nameChildren[c.name]
        spec.payloadList.Prepend(Sdf.Payload("./tiles/%s.usda" % spec.name))
        written.append((tl, os.path.join(outdir, "tiles", spec.name + ".usda")))
    root_file = os.path.join(outdir, "metropolaris_root.usda")
    if localize:
        _localize(root, outdir, outdir, done)
    written.append((root, root_file))
    for layer, path in written:  # export beside the target, then swap, so a failed publish leaves the old files
        tmp = path[:-5] + ".tmp.usda"
        if not layer.Export(tmp):
            raise RuntimeError("Could not write %s" % tmp)
    for layer, path in written:
        os.replace(path[:-5] + ".tmp.usda", path)
    return root_file


def publish_atmosphere(root, outdir, top, atmosphere):
    """1.28 publish_stage's air, on the flattened layer `root`: keeps Global Atmosphere, and with `atmosphere`
    {layer: [files]} that shot's layer volumes, their looks and AOVs, the files copied into outdir/atmosphere/<layer>/
    and the volume fields pointed there (./atmosphere/...). Everything else under <top>/Atmosphere goes."""
    import shutil
    air = root.GetPrimAtPath(top.AppendChild("Atmosphere"))
    atmosphere = atmosphere or {}
    keep = {"Fog", "FogVolume"}
    if atmosphere:
        keep |= {"Looks"} | {ATMO_PRIMS[l] + t for l in atmosphere for t in ATMO_TIER_NAMES}
    for spec in list(air.nameChildren) if air else ():
        if spec.name not in keep:
            del air.nameChildren[spec.name]
    aov = root.GetPrimAtPath(top.AppendPath("Render/Atmosphere"))
    if aov and not atmosphere:  # the AOVs of the layers left out
        apath = aov.path
        del aov.nameParent.nameChildren["Atmosphere"]
        rs = root.GetPrimAtPath(top.AppendPath("Render/Settings"))
        rel = rs.relationships.get("products") if rs else None
        if rel:  # 1.37: the ID AOV product stays
            left = [t for t in rel.targetPathList.GetAddedOrExplicitItems() if not t.HasPrefix(apath)]
            if left:
                rel.targetPathList.explicitItems = left
            else:
                rs.RemoveProperty(rel)
    moved = {}
    for l, files in atmosphere.items():
        d = os.path.join(outdir, "atmosphere", l)
        os.makedirs(d, exist_ok=True)
        for f in files:
            shutil.copy2(f, d)
            moved[os.path.normcase(os.path.abspath(f))] = "./atmosphere/%s/%s" % (l, os.path.basename(f))

    def move(spec):
        for a in spec.attributes:
            if a.name == "filePath":
                if isinstance(a.default, Sdf.AssetPath):
                    a.default = Sdf.AssetPath(moved.get(os.path.normcase(os.path.abspath(a.default.path)), a.default.path))
                for t in root.ListTimeSamplesForPath(a.path):
                    v = root.QueryTimeSample(a.path, t)
                    root.SetTimeSample(a.path, t, Sdf.AssetPath(moved.get(os.path.normcase(os.path.abspath(v.path)), v.path)))
        for c in spec.nameChildren:
            move(c)
    if air and moved:
        move(air)


TOWER_MIN = 60.0  # 1.28: a building this tall gets a tower point (Skyscraper Clouds thicken around them)
ATMO_NOTE = ("No automatic sources in this city: no factory chimneys, no roof vents and no assets tagged smoke or steam. "
             "Industrial Smoke and Rooftop Emissions need emitters (the Emitter tool).")


def atmo_sources(lots, roof_units, P):
    """1.28: the atmosphere's sources from the buildings build placed. lots: (id, cx, cz, t0, t1, w, d, h, y0, zone,
    fam, placeholder, tag, top) per instanced building (tag 'smoke' / 'steam' from a Deploy asset, top the height of its
    model's top); roof_units: (id, (x, y, z)) rooftop units (no tanks). Returns dict(kind, p (n, 3), id, zone, h, y0,
    size): a chimney at the top of each generated factory's chimney tier, a vent per rooftop unit (else, without
    Rooftop Utilities, on a seeded quarter of commercial and industrial flat roofs), a tower on each building at least
    TOWER_MIN tall, an emitter_smoke / emitter_steam at the top centre of a tagged asset."""
    out = dict(kind=[], p=[], id=[], zone=[], h=[], y0=[], size=[])

    def add(kind, q, i, z, h, y0, size):
        for k, v in zip(("kind", "p", "id", "zone", "h", "y0", "size"), (kind, q, i, z, h, y0, size)):
            out[k].append(v)
    cw, _, cy1, cox, coz = TIERS["factory"][1]
    for i, cx, cz, t0, t1, w, d, h, y0, z, fam, ph, tag, top in lots:
        z = z or ""
        if ph and fam == "factory":
            lx, lz = cox * w, coz * d
            add("chimney", (cx + t0 * lx - t1 * lz, y0 + h * cy1, cz + t1 * lx + t0 * lz), i, z, h, y0, cw * (w + d) / 2)
        if (ph and not P["lay_rooftop"] and fam in ("block", "factory") and z in ("commercial", "industrial")
                and random.Random("%s:atmo_vent:%s" % (P["seed_dressing"], i)).random() < .25):
            add("vent", (cx, y0 + h * (.7 if fam == "factory" else 1.0), cz), i, z, h, y0, 1.5)
        if top - y0 >= TOWER_MIN:
            add("tower", (cx, top, cz), i, z, h, y0, max(w, d))
        if tag:
            add("emitter_" + tag, (cx, top, cz), i, z, h, y0, min(w, d) * .2)
    for i, q in roof_units:
        add("vent", tuple(q), i, "", 0.0, q[1], 1.5)
    out["p"] = np.array(out["p"], np.float64).reshape(-1, 3)
    return out


def author_atmo_sources(stage, top, src):
    """1.28: the sources as a guide Points prim <top>/Atmosphere/Sources (beside the city root, where the air lives)
    with primvars kind, id, zone (strings), h, y0, size; widths = size. Returns the point count."""
    pts = UsdGeom.Points.Define(stage, top + "/Atmosphere/Sources")
    pts.CreatePurposeAttr(UsdGeom.Tokens.guide)
    pts.CreateVisibilityAttr(UsdGeom.Tokens.invisible)  # data for the atmosphere network, never drawn
    pts.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(np.asarray(src["p"], np.float32).reshape(-1, 3)))
    pts.CreateWidthsAttr(Vt.FloatArray([float(v) for v in src["size"]]))
    pv = UsdGeom.PrimvarsAPI(pts)
    for name in ("kind", "id", "zone"):
        pv.CreatePrimvar(name, Sdf.ValueTypeNames.StringArray, UsdGeom.Tokens.vertex).Set(Vt.StringArray(list(src[name])))
    for name in ("h", "y0", "size"):
        pv.CreatePrimvar(name, Sdf.ValueTypeNames.FloatArray, UsdGeom.Tokens.vertex).Set(Vt.FloatArray([float(v) for v in src[name]]))
    return len(src["kind"])


def atmo_source_note(kinds):
    """1.28: '' when the city has automatic smoke or steam sources (chimney, vent, a tagged asset), else ATMO_NOTE."""
    return "" if set(kinds) & {"chimney", "vent", "emitter_smoke", "emitter_steam"} else ATMO_NOTE


def _atmo_dims(lo, hi, cell):
    return max(1, int(math.ceil((hi[0] - lo[0]) / cell - 1e-9))), max(1, int(math.ceil((hi[2] - lo[2]) / cell - 1e-9)))


def _atmo_blur(A, r):
    """Box blur of a 2D array, radius r cells, edges extended."""
    if r < 1:
        return A
    E = np.pad(A, r, mode="edge")
    out = np.zeros(A.shape)
    for dz in range(2 * r + 1):
        for dx in range(2 * r + 1):
            out += E[dz:dz + A.shape[0], dx:dx + A.shape[1]]
    return out / (2 * r + 1) ** 2


def atmo_density_mask(ix, lo, hi, cell=50.0):
    """1.28: the city density raster (nz, nx) over lo..hi in x and z, cells of `cell` metres: built area x height x
    district weight (ATMO_ZONE_W), blurred and scaled to 0..1 (1 the densest cell). Multiplies Urban Haze."""
    nx, nz = _atmo_dims(lo, hi, cell)
    M = np.zeros((nz, nx))
    if ix and len(ix["ids"]):
        keep = ~np.asarray(ix["gone"], bool)
        c, wd = np.asarray(ix["c"], np.float64)[keep], np.asarray(ix["wd"], np.float64)[keep]
        h = np.asarray(ix["h"], np.float64)[keep]
        w = np.array([ATMO_ZONE_W.get(z or "", .5) for z, k in zip(ix["zone"], keep) if k], np.float64)
        i = np.clip(((c[:, 0] - lo[0]) / cell).astype(np.int64), 0, nx - 1)
        k = np.clip(((c[:, 1] - lo[2]) / cell).astype(np.int64), 0, nz - 1)
        a = wd[:, 0] * wd[:, 1]
        area, hs, ws = np.zeros((nz, nx)), np.zeros((nz, nx)), np.zeros((nz, nx))
        np.add.at(area, (k, i), a)
        np.add.at(hs, (k, i), a * h)
        np.add.at(ws, (k, i), a * w)
        b = area > 0
        M[b] = np.sqrt(np.clip(area[b] / cell ** 2, 0, 1)) * np.clip(hs[b] / area[b] / 60.0, .2, 1.0) * ws[b] / area[b]
    M = _atmo_blur(_atmo_blur(M, 1), 1)
    return M / M.max() if M.max() > 0 else M


def atmo_field(ix, lo, hi, ground=None, water=(), cell=None):
    """1.28: the 2D rasters the volume layers read: ground height (the terrain, the water surface over water), mask
    (atmo_density_mask) and pool (0..1: low ground against its surroundings, near water, along ground-level streets).
    ground: h(x, z) on numpy arrays, or None (flat at 0); water: [(ring [(x, z)], level)]. Cells of `cell` metres
    (default: 25 m, coarser past ATMO_FIELD_N cells a side). Returns dict(x0, z0, cell, nx, nz, ground, mask, pool),
    arrays (nz, nx) over cell centres x0 + (i + .5) * cell, z0 + (k + .5) * cell."""
    if cell is None:
        cell = max(25.0, max(hi[0] - lo[0], hi[2] - lo[2]) / ATMO_FIELD_N)
    nx, nz = _atmo_dims(lo, hi, cell)
    X, Z = np.meshgrid(lo[0] + (np.arange(nx) + .5) * cell, lo[2] + (np.arange(nz) + .5) * cell)
    G = np.asarray(ground(X, Z), np.float64) * np.ones(X.shape) if ground else np.zeros(X.shape)
    wet = np.zeros(X.shape, bool)
    for ring, level in water:
        inside = _pip(X, Z, ring)
        G = np.where(inside, np.maximum(G, level), G)
        wet |= inside
    streets = np.zeros(X.shape)
    for r in (ix or {}).get("roads", ()):
        pts = r[1]
        if r[5] or len(pts) < 2:  # decks: no fog pools under them
            continue
        for (ax, az), (bx, bz) in zip(pts[:-1], pts[1:]):
            n = max(2, int(math.hypot(bx - ax, bz - az) / (cell / 2)) + 1)
            t = np.linspace(0, 1, n)
            i = np.clip(((ax + (bx - ax) * t - lo[0]) / cell).astype(np.int64), 0, nx - 1)
            k = np.clip(((az + (bz - az) * t - lo[2]) / cell).astype(np.int64), 0, nz - 1)
            streets[k, i] = 1.0
    low = np.clip((_atmo_blur(G, 4) - G) / 10.0, 0, 1)  # 10 m below its surroundings: a full pool
    near = np.clip(_atmo_blur(wet.astype(np.float64), 2) * 2, 0, 1)
    pool = np.maximum(np.maximum(low, near), .5 * np.clip(_atmo_blur(streets, 1) * 3, 0, 1))
    return dict(x0=float(lo[0]), z0=float(lo[2]), cell=float(cell), nx=nx, nz=nz, ground=G,
                mask=atmo_density_mask(ix, lo, hi, cell), pool=pool)


def author_atmo_field(stage, top, fld):
    """1.28: the Field rasters as an invisible Points prim <top>/Atmosphere/Field, one point per cell at the ground,
    primvars ground, mask, pool (vertex), rows along x. The atmosphere network reads it (_atmo_read)."""
    pts = UsdGeom.Points.Define(stage, top + "/Atmosphere/Field")
    pts.CreatePurposeAttr(UsdGeom.Tokens.guide)
    pts.CreateVisibilityAttr(UsdGeom.Tokens.invisible)
    nx, nz, c = fld["nx"], fld["nz"], fld["cell"]
    X, Z = np.meshgrid(fld["x0"] + (np.arange(nx) + .5) * c, fld["z0"] + (np.arange(nz) + .5) * c)
    pts.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(np.stack([X, fld["ground"], Z], -1).reshape(-1, 3).astype(np.float32)))
    pv = UsdGeom.PrimvarsAPI(pts)
    for name in ("ground", "mask", "pool"):
        pv.CreatePrimvar(name, Sdf.ValueTypeNames.FloatArray, UsdGeom.Tokens.vertex).Set(
            Vt.FloatArray.FromNumpy(np.asarray(fld[name], np.float32).ravel()))


ATMO_RECIPE_BASE = dict(  # every parameter the city sets on a layer asset (vectors as tuples)
    atype=0, srctype=0, primshape=5, size=(1.0, 1.0, 1.0), t=(0.0, 0.0, 0.0), density=1.0, softness=1.0, seed=0,
    voxelsize=1.0, quality_source=1, quality_vp=2, max_voxels=50.0, curve_radius=1.0, curve_var=.2, curve_spacing=.5,
    pt_radius=1.0, coverage=1.0, base_flatten=.3, variation=.15, puff_enable=0, ground_y=0.0, falloff_h=10.0,
    patchiness=0.0, rise_dir=(0.0, 1.0, 0.0), rise_speed=1.0, expansion=0.0, dissipation=0.0, curl=.5, stretch=1.0,
    n0_amp=1.0, n0_size=10.0, n0_dir=(1.0, 1.0, 1.0), n0_warp=0.0, n1_enable=1, n1_type=0, n1_amp=.5, n1_size=3.0,
    n1_warp=0.0, n2_enable=1, n2_amp=.5, n2_size=1.0, carve_enable=0, terrain_on=0, terrain_h=50.0, pool=0.0,
    mask_on=0, plume_fade=0.0, lod_on=0, lod_near=0.0, lod_far=0.0, lod_overlap=ATMO_LOD_OVERLAP, anim_enable=0,
    out_vel=0, wind_dir=(1.0, 0.0, 0.0), wind_speed=0.0)
ATMO_SEED = 1  # 1.28: the atmosphere's random streams ("%s:atmo_<layer>:%s" % (ATMO_SEED, id)); noise seeds per layer


def atmo_recipe(layer, src, field, P, ui=False, cams=None, tier=0):
    """1.28: what the layer asset cooks for one volume layer: dict(parms {layer asset parameter: value} (every key of
    ATMO_RECIPE_BASE), curves [[(x, y, z), ...]] (smoke, rooftop), points [((x, y, z), pscale)] (clouds), campath
    [x, y, z, ...] (LOD), count (the sources used; 0: nothing to cook)). src: atmo_sources' dict; field: atmo_field's
    dict (ground at least); P: the atmosphere parameters (DEFAULTS keys); ui: Auto quality is Preview. cams: the shot's
    cameras (shot_cameras) for LOD, tier 0 / 1 / 2 the part of the layer this instance cooks (None: one tier)."""
    S = lambda k: P[atmo_layer_parm(layer, k)]  # noqa: E731
    preview = P["atmo_quality"] == "preview" or (P["atmo_quality"] == "auto" and ui)
    vs = max(S("voxel"), 1e-3) * (2.0 if preview else 1.0)
    noise, br, th, hgt, cov = S("noise"), S("breakup"), S("thickness"), S("height"), S("coverage")
    x0, z0, c = field["x0"], field["z0"], field["cell"]
    x1, z1 = x0 + field["nx"] * c, z0 + field["nz"] * c
    lod = bool(cams) and layer in ATMO_TIERED
    if not lod and tier:
        return dict(parms=dict(ATMO_RECIPE_BASE), curves=[], points=[], campath=[], count=0)
    if lod:  # this tier's band of distances from the camera path, its region, its voxels
        eyes = np.array([cm["eye"] for cm in cams], np.float64)
        a_, b_ = ((0.0,) + ATMO_LOD)[tier], ATMO_LOD[tier]
        reach = b_ + ATMO_LOD_OVERLAP / 2 + (th if layer == "sky_clouds" else 0.0)
        x0, z0 = max(x0, eyes[:, 0].min() - reach), max(z0, eyes[:, 2].min() - reach)
        x1, z1 = min(x1, eyes[:, 0].max() + reach), min(z1, eyes[:, 2].max() + reach)
        vs *= ATMO_TIER_VOXEL[tier]
        if layer in ("ground_fog", "sky_clouds") and (x1 <= x0 or z1 <= z0):
            return dict(parms=dict(ATMO_RECIPE_BASE), curves=[], points=[], campath=[], count=0)
    G = np.asarray(field["ground"], np.float64)
    g0, g1 = float(G.min()), float(G.max())
    turb = P["atmo_turbulence"]
    a = math.radians(P["atmo_wind_dir"])
    wx, wz = math.cos(a), -math.sin(a)  # 0 east, 90 north (-Z)
    anim = int(bool(P["atmo_animate"]))  # the layer's Animation Time follows the frame only then (build_metropolaris)
    rp = dict(ATMO_RECIPE_BASE, seed=ATMO_LAYERS.index(layer) * 17 + 3, voxelsize=vs, n0_size=noise,
              n1_size=noise / 4, n2_amp=br, n2_size=noise / 16, n0_warp=turb * .5, n1_warp=turb * .5,
              max_voxels=ATMO_BUDGET["preview" if preview else "production"], anim_enable=anim, out_vel=anim,
              wind_dir=(wx, 0.0, wz), wind_speed=float(P["atmo_wind_speed"]))
    out = dict(parms=rp, curves=[], points=[], campath=[], count=1)
    if lod and layer in ("ground_fog", "sky_clouds"):  # crossfade with the neighbouring tiers by distance to the path
        rp.update(lod_on=1, lod_near=a_, lod_far=b_)
        out["campath"] = [float(v) for v in eyes.ravel()]
    if layer in ("ground_fog", "urban_haze"):  # one slab over the city, falloff from the terrain
        rp.update(atype=1 if layer == "ground_fog" else 3, srctype=0, primshape=5,
                  size=(x1 - x0, g1 - g0 + th + vs, z1 - z0), t=((x0 + x1) / 2, g0 - vs, (z0 + z1) / 2),
                  softness=max(th * (.1 if layer == "ground_fog" else .25), 2 * vs), ground_y=g0, falloff_h=hgt,
                  terrain_on=1, terrain_h=th, patchiness=1.0 - cov, n0_amp=th * (.15 if layer == "ground_fog" else .1),
                  n1_amp=th * .05)
        if layer == "ground_fog":
            rp.update(pool=1.5)
        else:
            rp.update(mask_on=1, n1_enable=0, n2_enable=0)
    elif layer == "sky_clouds":  # a lattice of puffs at the altitude, thicker around the towers that reach it
        # one lattice for every tier (anchored at the Field, spacing from the Near voxels, a random stream per cell),
        # so the tiers crossfade over the same clouds; puffs at least two of this tier's voxels across
        sp = max(th * 1.2, 2 * vs / (ATMO_TIER_VOXEL[tier] if lod else 1.0))
        for i in range(int(math.floor((x0 - field["x0"]) / sp)), int(math.ceil((x1 - field["x0"]) / sp))):
            for k in range(int(math.floor((z0 - field["z0"]) / sp)), int(math.ceil((z1 - field["z0"]) / sp))):
                x, z = field["x0"] + (i + .5) * sp, field["z0"] + (k + .5) * sp
                if not (x0 <= x <= x1 and z0 <= z <= z1):
                    continue
                rnd = random.Random("%s:atmo_sky_clouds:%d:%d" % (ATMO_SEED, i, k))
                out["points"].append(((x + rnd.uniform(-.3, .3) * sp, hgt + rnd.uniform(-.1, .1) * th,
                                       z + rnd.uniform(-.3, .3) * sp), max(th * .6, 2 * vs)))
        for k, q, sz in zip(src["kind"], src["p"], src["size"]):
            if k == "tower" and q[1] >= hgt - th and x0 <= q[0] <= x1 and z0 <= q[2] <= z1:
                out["points"].append(((float(q[0]), hgt, float(q[2])), max(th * .9 + sz * .5, 2 * vs)))
        out["count"] = len(out["points"])
        rp.update(atype=0, srctype=3, pt_radius=1.0, coverage=cov, base_flatten=.3, variation=.2,
                  softness=max(th * .2, 2 * vs), n0_amp=th * .4, n0_dir=(1.0, .3, 1.0), n1_type=3, n1_amp=th * .15,
                  n1_size=noise / 5, n2_size=noise / 20)
    else:  # smoke, rooftop: a curve per source, rising and bending downwind, fading into wisps
        drift = min(P["atmo_wind_speed"] / 6.0, 1.5) * hgt
        keep = np.ones(len(src["kind"]), bool)
        if lod:  # whole plumes by tier: the plume's middle, its half length plus its width as the radius
            q_ = np.asarray(src["p"], np.float64).reshape(-1, 3) + (0.0, hgt / 2, 0.0)
            keep = atmo_tiers(q_, np.full(len(q_), hgt / 2 + th), cams, *ATMO_LOD, ATMO_LOD_MARGIN) == tier
        st = src.get("strength") or [1.0] * len(src["kind"])  # manual emitters: their strength scales the plume
        for k, q, i, kp, s in zip(src["kind"], src["p"], src["id"], keep, st):
            if kp and k in ATMO_SOURCE_KINDS[layer] and (k.startswith("manual_") or random.Random(
                    "%s:atmo_%s:%s" % (ATMO_SEED, layer, i)).random() < cov):
                out["curves"].append([(float(q[0]) + wx * drift * s * u * u, float(q[1]) + hgt * s * u,
                                       float(q[2]) + wz * drift * s * u * u) for u in np.linspace(0, 1, 9)])
        out["count"] = len(out["curves"])
        rp.update(atype=2, srctype=2, curve_radius=max(th, 2 * vs), curve_var=.2, curve_spacing=max(th * .08, vs * .5),
                  rise_dir=(0.0, 1.0, 0.0), rise_speed=1.5, curl=turb, stretch=1.5, plume_fade=1.5,
                  softness=max(th * .15, 1.5 * vs), n0_amp=th * .35, n1_type=3, n1_amp=th * .15, n1_size=noise / 3,
                  n2_size=noise / 10)
    return out


def atmo_parms(hda, layer=None):
    """1.28: the atmosphere parameters of the city node `hda` (atmo_only, the pure-API ones) over DEFAULTS: menus as
    tokens, size-1 tuples as scalars. layer: only that layer's and the shared air's (ATMO_AIR), so a layer's source
    SOP does not depend on the other layers."""
    import hou
    P = {}
    for t in hda.parmTuples():
        pt = t.parmTemplate()
        if layer and not (t.name() in ATMO_AIR or t.name().startswith("atmo_%s_" % layer)):
            continue
        if atmo_only(t.name()) and t.name() in DEFAULTS and not isinstance(pt, (
                hou.ButtonParmTemplate, hou.SeparatorParmTemplate, hou.LabelParmTemplate, hou.FolderParmTemplate)):
            P[t.name()] = t[0].evalAsString() if isinstance(pt, hou.MenuParmTemplate) else (
                t.eval()[0] if len(t) == 1 else tuple(t.eval()))
    return dict(DEFAULTS, **P)


def atmo_top(hda):
    """Where the air lives: the parent of the city root ('' for a root at the top), as build's top."""
    root = Sdf.Path(hda.evalParm("city_root").rstrip("/") or "/World/City")
    return "" if root.GetParentPath() == Sdf.Path.absoluteRootPath else str(root.GetParentPath())


def atmo_import_pattern(sop):
    """The LOP Import SOP's pattern (atmo_net/IMPORT): the city's Sources and Field prims."""
    top = atmo_top(sop.parent().parent())
    return "%s/Atmosphere/Sources %s/Atmosphere/Field" % (top, top)


def _atmo_read(geo):
    """Sources and Field from the unpacked LOP Import (points with the prim path in path): (src dict as atmo_sources,
    field dict or None)."""
    if not geo.points():
        return dict(kind=[], p=np.zeros((0, 3)), id=[], size=[]), None
    path = np.array(geo.pointStringAttribValues("path")) if geo.findPointAttrib("path") else np.array([""] * len(geo.points()))
    P_ = np.array(geo.pointFloatAttribValues("P"), np.float64).reshape(-1, 3)

    def col(name, m, str_=False):
        if not geo.findPointAttrib(name):
            return [] if str_ else np.zeros(int(m.sum()))
        v = geo.pointStringAttribValues(name) if str_ else geo.pointFloatAttribValues(name)
        return [x for x, k in zip(v, m) if k] if str_ else np.asarray(v, np.float64)[m]
    ms = np.char.endswith(path.astype(str), "/Sources")
    src = dict(kind=col("kind", ms, True), id=col("id", ms, True), size=col("size", ms), p=P_[ms])
    mf = np.char.endswith(path.astype(str), "/Field")
    if not mf.any():
        return src, None
    xs, zs = np.unique(np.round(P_[mf][:, 0], 2)), np.unique(np.round(P_[mf][:, 2], 2))  # cell centres, row-major
    nx, nz = len(xs), len(zs)
    cell = float(np.median(np.diff(xs))) if nx > 1 else float(np.median(np.diff(zs))) if nz > 1 else 25.0
    fld = dict(x0=float(xs[0]) - cell / 2, z0=float(zs[0]) - cell / 2, cell=cell, nx=nx, nz=nz, ground=P_[mf][:, 1].reshape(nz, nx),
               mask=col("mask", mf).reshape(nz, nx), pool=col("pool", mf).reshape(nz, nx))
    return src, fld


def atmo_field_sop(sop):
    """1.28 Python SOP atmo_net/FIELD: the Field rasters as 2D volumes atmo_ground, atmo_mask, atmo_pool (one voxel
    from y = -.5 to .5; the layer kernel samples them at y = 0)."""
    import hou
    geo = sop.geometry()
    _, fld = _atmo_read(sop.inputs()[0].geometry())
    geo.clear()
    if fld is None:
        return
    geo.addAttrib(hou.attribType.Prim, "name", "")
    c = fld["cell"]
    bb = hou.BoundingBox(fld["x0"], -.5, fld["z0"], fld["x0"] + fld["nx"] * c, .5, fld["z0"] + fld["nz"] * c)
    for name in ("ground", "mask", "pool"):
        v = geo.createVolume(fld["nx"], 1, fld["nz"], bb)
        v.setAllVoxels(np.asarray(fld[name], np.float64).ravel().tolist())  # x fastest, then z
        v.setAttribValue("name", "atmo_" + name)


def atmo_source_sop(sop, layer, tier=0):
    """1.28 Python SOP atmo_net/SRC_<layer>[_mid|_far]: the layer's source geometry (curves or points with pscale) for
    LOD tier `tier` and its recipe as detail attributes (the layer asset's parameters read them), atmo_path (its
    Volume prim), atmo_count and atmo_campath. Not time dependent: the shot's cameras are sampled over its range."""
    hda = sop.parent().parent()
    geo = sop.geometry()
    up = sop.inputs()[0].geometry()
    geo.clear()
    rec = ATMO_NO_RECIPE if atmo_cache_used(hda, layer) else atmo_layer_recipe(hda, layer, tier, up)
    _atmo_write(geo, rec, "%s/Atmosphere/%s%s" % (atmo_top(hda), ATMO_PRIMS[layer], ATMO_TIER_NAMES[tier]))


ATMO_NO_RECIPE = dict(parms=dict(ATMO_RECIPE_BASE), curves=[], points=[], campath=[], count=0)


# 1.28 Emitters: manual emitters live in atmo_emitters (JSON, never in the authored data); the automatic kinds switch
# off by kind on the tab. Smoke and steam emitters add plumes, a fog emitter pools Ground Fog around it (POOL SOP).
ATMO_EMITTER_KINDS = ("smoke", "steam", "fog")
ATMO_AUTO = {"chimney": "atmo_auto_chimney", "vent": "atmo_auto_vent", "emitter_smoke": "atmo_auto_tagged",
             "emitter_steam": "atmo_auto_tagged"}
ATMO_MANUAL = {"smoke": "manual_smoke", "steam": "manual_steam"}
ATMO_FOG_POCKET = 40.0  # metres a fog emitter of strength 1 reaches


def emitters_load(text):
    """1.28: the manual emitters of atmo_emitters: [{"id": "e1", "kind": smoke | steam | fog, "p": [x, y, z],
    "strength": 1.0}]. ValueError on bad data."""
    if not (text or "").strip():
        return []
    data = json.loads(text)
    if not isinstance(data, list):
        raise ValueError("Emitters: a list of emitters expected")
    out = []
    for e in data:
        if not (isinstance(e, dict) and isinstance(e.get("id"), str) and e.get("kind") in ATMO_EMITTER_KINDS
                and len(e.get("p") or ()) == 3):
            raise ValueError("Emitters: not an emitter: %r" % (e,))
        out.append(dict(id=e["id"], kind=e["kind"], p=[float(v) for v in e["p"]], strength=max(float(e.get("strength", 1.0)), 0.0)))
    return out


def emitters_dump(ems):
    return json.dumps(ems, indent=1) if ems else ""


def emitters_add(ems, kind, p, strength=1.0):
    """Appends an emitter to the list (id e<n>, one more than the largest); returns its id."""
    if kind not in ATMO_EMITTER_KINDS:
        raise ValueError("Emitters: kind %r is not one of %s" % (kind, ", ".join(ATMO_EMITTER_KINDS)))
    n = max([int(e["id"][1:]) for e in ems if e["id"][1:].isdigit()] + [0]) + 1
    ems.append(dict(id="e%d" % n, kind=kind, p=[float(v) for v in p], strength=max(float(strength), 0.0)))
    return "e%d" % n


def atmo_emitters(node):
    """1.28: the city node's manual emitters (emitters_load of atmo_emitters)."""
    return emitters_load(node.evalParm("atmo_emitters"))


def emitter_apply(node):
    """1.28 Emitter tool fields (Interactive tab): Kind and Strength change the selected emitter (one undo step)."""
    import hou
    ems, i = atmo_emitters(node), node.evalParm("ia_em_sel")
    for e in ems:
        if e["id"] == i:
            e.update(kind=node.parm("ia_em_kind").evalAsString(), strength=max(node.evalParm("ia_em_strength"), 0.0))
            with hou.undos.group("Metropolaris Emitter"):
                node.parm("atmo_emitters").set(emitters_dump(ems))


def emitters_summary(node):
    """1.28: the Emitters line of the Atmosphere tab."""
    try:
        ems = atmo_emitters(node)
    except ValueError as e:
        return str(e)
    if not ems:
        out = "No manual emitters (Place Emitters: the Emitter tool, M)."
    else:
        out = "%d manual: %s" % (len(ems), ", ".join("%d %s" % (sum(e["kind"] == k for e in ems), k) for k in ATMO_EMITTER_KINDS
                                                     if any(e["kind"] == k for e in ems)))
    unp = node.node("atmo_net/UNPACK")
    if node.evalParm("atmo_on") and unp is not None and not unp.needsToCook():  # the label never cooks the city
        note = atmo_source_note(_atmo_read(unp.geometry())[0]["kind"])
        out += ("\n" + note) if note else ""
    return out


def interactive_tool(node, mode=None):
    """The Interactive Mode with the tool `mode` (None: the node's tool) on this node, in the first Scene Viewer (the Emitter
    and District Paint buttons; the Library panel when an asset is dragged out, so the viewport takes the drop)."""
    import hou
    if mode:
        node.parm("ia_mode").set(mode)
    was = node.isCurrent()
    node.setCurrent(True, clear_all_selected=True)
    sv = hou.ui.paneTabOfType(hou.paneTabType.SceneViewer)
    state = node.type().definition().sections()["DefaultState"].contents().strip()
    if sv is not None and (mode or not was or sv.currentState() != state):  # already in the tool: leave it as it is
        sv.setCurrentState(state)


def emitters_tool(node):
    """1.28 Place Emitters: the Emitter tool."""
    interactive_tool(node, "emitter")


def atmo_live_sources(hda, src, layer):
    """1.28: a plume layer's sources as the atmosphere branch sees them: its kinds only, the automatic kinds switched
    off on the tab left out, the manual emitters of its kind added (kind manual_<kind>; strength scales the plume)."""
    kinds = ATMO_SOURCE_KINDS[layer]
    on = {k: hda.evalParm(p) for k, p in ATMO_AUTO.items() if k in kinds}
    keep = np.array([i for i, k in enumerate(src["kind"]) if k in kinds and on.get(k, 1)], np.int64)
    p = np.asarray(src["p"], np.float64).reshape(-1, 3)[keep]
    out = dict(kind=[src["kind"][i] for i in keep], id=[src["id"][i] for i in keep],
               size=list(np.asarray(src["size"], np.float64)[keep]) if len(src["size"]) else [0.0] * len(keep),
               strength=[1.0] * len(keep))
    man = [e for e in atmo_emitters(hda) if ATMO_MANUAL.get(e["kind"]) in kinds and e["strength"] > 0]
    for e in man:
        out["kind"].append(ATMO_MANUAL[e["kind"]])
        out["id"].append(e["id"])
        out["size"].append(0.0)
        out["strength"].append(e["strength"])
    out["p"] = np.vstack([p] + [np.array([e["p"]], np.float64) for e in man]) if man else p
    return out


def atmo_pool_sop(sop):
    """1.28 Python SOP atmo_net/POOL, Ground Fog's field: the Field volumes with atmo_pool raised around each fog
    emitter (its strength at the centre, nothing at ATMO_FOG_POCKET metres x strength)."""
    import hou
    geo = sop.geometry()
    fog = [e for e in atmo_emitters(sop.parent().parent()) if e["kind"] == "fog" and e["strength"] > 0]
    vol = next((v for v in geo.prims() if isinstance(v, hou.Volume) and v.attribValue("name") == "atmo_pool"), None)
    if not fog or vol is None:
        return
    nx, _, nz = vol.resolution()
    lo, sz = vol.boundingBox().minvec(), vol.boundingBox().sizevec()
    X, Z = np.meshgrid(lo[0] + (np.arange(nx) + .5) * sz[0] / nx, lo[2] + (np.arange(nz) + .5) * sz[2] / nz)
    v = np.asarray(vol.allVoxels(), np.float64).reshape(nz, nx)  # x fastest, then z
    for e in fog:
        r = ATMO_FOG_POCKET * max(e["strength"], .1)
        v += e["strength"] * np.clip(1.0 - np.hypot(X - e["p"][0], Z - e["p"][2]) / r, 0, 1) ** 2
    vol.setAllVoxels(v.ravel().tolist())


def atmo_layer_recipe(hda, layer, tier=0, geo=None):
    """1.28: atmo_recipe for one LOD tier of a layer of the city node `hda`, from the city's Sources and Field (geo:
    atmo_net/UNPACK's geometry) and the shot's cameras. The source SOPs cook it; the cache key hashes it."""
    import hou
    src, fld = _atmo_read(geo or hda.node("atmo_net/UNPACK").geometry())
    if not fld:
        return ATMO_NO_RECIPE
    if layer in ATMO_SOURCE_KINDS:
        src = atmo_live_sources(hda, src, layer)
    cams = None
    shot = atmo_shot(hda)
    if shot["camera"] and layer in ATMO_TIERED:
        try:
            cams = shot_cameras(hda.node("generate").stage(), shot["camera"], shot["f1"], shot["f2"])
        except ValueError:  # a deleted camera: LOD off (the atmosphere node warns)
            cams = None
    rec = atmo_recipe(layer, src, fld, atmo_parms(hda, layer), hou.isUIAvailable(), cams, tier)
    return dict(rec, frames=[shot["f1"], shot["f2"]]) if cams else rec  # the range the cameras were sampled over


def atmo_sync_shot(node):
    """1.28: the source SOPs whose cameras were sampled over another range than the shot's (a playbar range change
    does not dirty them) cook again. Returns their names. Save, Regenerate and, in the GUI, a playbar range change
    (atmo_watch_range) run it."""
    sh, out = atmo_shot(node), []
    for c in node.node("atmo_net").children():
        g = c.geometry() if c.name().startswith("SRC_") else None
        if g is not None and g.findGlobalAttrib("atmo_frames") and tuple(g.attribValue("atmo_frames")) != (sh["f1"], sh["f2"]):
            c.cook(force=True)
            out.append(c.name())
    return out


def _atmo_range_cb(event, frame):
    import hou
    if event != hou.playbarEvent.GlobalFrameRangeChanged:
        return
    t = hou.nodeType(hou.lopNodeTypeCategory(), "metropolaris::city::1.41")
    for n in t.instances() if t else ():
        if n.evalParm("atmo_on") and not n.evalParm("atmo_shot_range"):
            atmo_sync_shot(n)


def atmo_watch_range():
    """1.28 (GUI only, from OnCreated / OnLoaded): a playbar range change remakes the layers' level of detail."""
    import hou
    if hou.isUIAvailable() and not any(getattr(c, "__name__", "") == "_atmo_range_cb" for c in hou.playbar.eventCallbacks()):
        hou.playbar.addEventCallback(_atmo_range_cb)


# 1.28 caches: per layer and shot, <Cache Folder>/<node name>/<shot>/<layer>/v###/ holds <Prim><Tier>[.####].vdb and
# params.json (key, shot, frames, the fields and bounds per tier). Load From Disk (atmo_<layer>_disk) renders them.
ATMO_STATE_TEXT = dict(fresh="Cache up to date", stale="Cache stale: saved before the last edit (Save Layer again)",
                       none="Not cached: generated live", missing="No cache for this shot here: generated live")


def _atmo_cache_base(node, layer, shot=None):
    return "%s/%s/%s/%s" % (node.evalParm("atmo_cache_root").replace("\\", "/").rstrip("/"), node.name(),
                            shot or atmo_shot(node)["name"], layer)


def atmo_cache_dir(node, layer, shot=None):
    """1.28: a layer's cache folder for a shot (default the Shot Camera's, 'all' without one): the latest
    <root>/<node name>/<shot>/<layer>/v### with a params.json (a folder without one is a save that failed), v001 when
    there is none."""
    base = _atmo_cache_base(node, layer, shot)
    vs = [v for v in _atmo_versions(base) if os.path.isfile("%s/v%03d/params.json" % (base, v))]
    return "%s/v%03d" % (base, vs[-1] if vs else 1)


def _atmo_versions(base):
    """The v### numbers in a layer's cache folder, sorted."""
    return sorted(int(d[1:]) for d in (os.listdir(base) if os.path.isdir(base) else ()) if re.match(r"v\d{3}$", d))


def _atmo_cache_info(node, layer):
    """(folder, its params.json as a dict, or None without one)."""
    d = atmo_cache_dir(node, layer)
    try:
        with open(d + "/params.json", encoding="utf-8") as fh:
            return d, json.load(fh)
    except (OSError, ValueError):
        return d, None


def atmo_cache_used(node, layer):
    """1.28: the cache a layer renders from (Load From Disk on and a cache for this shot): (folder, info) or None."""
    if not node.evalParm(atmo_layer_parm(layer, "disk")):
        return None
    d, info = _atmo_cache_info(node, layer)
    return (d, info) if info else None


def atmo_layer_key(node, layer):
    """1.28: what a layer's voxels depend on, as a sha1: its recipe for every LOD tier (its own and the shared settings,
    the city's sources and field, the shot's cameras, the quality) and, when animated, the frame range. Density and
    colour are on the material and do not count."""
    sh = atmo_shot(node)
    anim = bool(node.evalParm("atmo_animate"))
    recs = [atmo_layer_recipe(node, layer, t) for t in range(3 if layer in ATMO_TIERED else 1)]
    fog = [e for e in atmo_emitters(node) if e["kind"] == "fog" and e["strength"] > 0] if layer == "ground_fog" else []
    return hashlib.sha1(json.dumps(dict(recs=recs, frames=(sh["f1"], sh["f2"]) if anim else None, fog=fog), sort_keys=True,
                                   default=float).encode()).hexdigest()


def atmo_cache_state(node, layers=ATMO_LAYERS):
    """1.28: per layer: fresh (a cache of the current settings), stale (saved before an edit), none (no cache:
    generated live) or missing (Load From Disk, but this shot's cache is not there: generated live)."""
    out = {}
    for l in layers:
        _, info = _atmo_cache_info(node, l)
        if info is None:
            out[l] = "missing" if node.evalParm(atmo_layer_parm(l, "disk")) else "none"
        else:
            out[l] = "fresh" if info.get("key") == atmo_layer_key(node, l) else "stale"
    return out


def atmo_cache_text(node, layer):
    """1.28: the Cache line of a layer's folder, in plain words."""
    if not (node.evalParm("atmo_on") and node.evalParm(atmo_layer_parm(layer, "on"))):
        return ""
    try:
        st = atmo_cache_state(node, (layer,))[layer]
        d, info = _atmo_cache_info(node, layer)
    except Exception as e:  # the label never breaks the parameter pane
        return "Cache state unknown: %s" % e
    if info is None:
        return ATMO_STATE_TEXT[st] + _atmo_memory_text(node, layer)
    fr = info.get("frames")
    return "%s (%s, %s%s)" % (ATMO_STATE_TEXT[st], d.rsplit("/", 1)[-1], "frames %d-%d" % tuple(fr) if fr else "static",
                              ", loaded" if node.evalParm(atmo_layer_parm(layer, "disk")) else ", not loaded")


def _atmo_memory_text(node, layer):
    """', 1.2 M voxels, 34 MB' for a live layer whose volumes are cooked (every tier), '' otherwise (the label never
    cooks them)."""
    import hou
    vox = mem = 0
    for t in range(3 if layer in ATMO_TIERED else 1):
        nm = layer + ("", "_mid", "_far")[t]
        src, out = node.node("atmo_net/SRC_" + nm), node.node("atmo_net/L_%s/OUT_RENDER" % nm)
        if src is None or out is None or src.needsToCook():
            return ""
        if not src.geometry().attribValue("atmo_count"):
            continue
        if out.needsToCook():
            return ""
        for p in out.geometry().prims():
            if isinstance(p, hou.VDB):
                vox += p.activeVoxelCount()
                mem += p.intrinsicValue("memoryusage")
    return " (%.2f M voxels, %.0f MB)" % (vox / 1e6, mem / 2.0 ** 20) if vox else ""


def atmo_save(node, layers=None):
    """1.28 Save Layer / Save All: writes each layer's volumes (every LOD tier it cooks) as .vdb files, one per frame of
    the shot when animated, into a new version folder, with params.json, then turns its Load From Disk on. layers:
    default every enabled layer. Returns {layer: folder}."""
    import hou
    layers = [l for l in ATMO_LAYERS if node.evalParm(atmo_layer_parm(l, "on"))] if layers is None else list(layers)
    sh, anim = atmo_shot(node), bool(node.evalParm("atmo_animate"))
    frames = list(range(int(sh["f1"]), int(sh["f2"]) + 1)) if anim else [None]
    f0, out = hou.frame(), {}
    atmo_sync_shot(node)
    try:
        for l in layers:
            disk = node.parm(atmo_layer_parm(l, "disk"))
            was = disk.eval()
            try:  # a failed save leaves Load From Disk as it was (the folder, without params.json, is never read)
                disk.set(0)  # cook it live
                base = _atmo_cache_base(node, l)
                d = "%s/v%03d" % (base, (_atmo_versions(base) or [0])[-1] + 1)
                os.makedirs(d)  # a new version: never into a folder that exists
                tiers = {}
                for t in range(3 if l in ATMO_TIERED else 1):
                    nm = l + ("", "_mid", "_far")[t]
                    if not node.node("atmo_net/SRC_" + nm).geometry().attribValue("atmo_count"):
                        continue
                    name, bb, lay = ATMO_PRIMS[l] + ATMO_TIER_NAMES[t], hou.BoundingBox(), node.node("atmo_net/L_%s/OUT_RENDER" % nm)
                    for f in frames:
                        if f is not None:
                            hou.setFrame(f)
                        g = lay.geometry()
                        g.saveToFile("%s/%s%s.vdb" % (d, name, "" if f is None else ".%04d" % f))
                        bb.enlargeToContain(g.boundingBox())
                    tiers[name] = dict(fields=[p.attribValue("name") for p in g.prims()],
                                       bounds=list(bb.minvec()) + list(bb.maxvec()))
                with open(d + "/params.json", "w", encoding="utf-8") as fh:
                    json.dump(dict(key=atmo_layer_key(node, l), shot=sh["name"],
                                   frames=[frames[0], frames[-1]] if anim else None, tiers=tiers), fh, indent=1)
            except Exception:
                disk.set(was)
                raise
            disk.set(1)
            out[l] = d
    finally:
        hou.setFrame(f0)
    return out


def atmo_load(node):
    """1.28 Load All: Load From Disk on for every enabled layer that has a cache for this shot."""
    for l in ATMO_LAYERS:
        if node.evalParm(atmo_layer_parm(l, "on")) and _atmo_cache_info(node, l)[1]:
            node.parm(atmo_layer_parm(l, "disk")).set(1)


def atmo_regenerate(node, layer=None):
    """1.28 Regenerate: the layer (default every layer) is generated live again, over the shot's current range; its
    cache files stay on disk."""
    for l in ATMO_LAYERS if layer is None else (layer,):
        node.parm(atmo_layer_parm(l, "disk")).set(0)
    atmo_sync_shot(node)


def author_atmo_cache(stage, top, layer, d, info):
    """1.28 Load From Disk: the layer's Volume prims (one per cached LOD tier) whose fields are the cached .vdb files,
    one time sample per frame when animated (cook_atmosphere binds them to the layer's look, as live volumes)."""
    fr = info.get("frames")
    for name, t in info["tiers"].items():
        vol = UsdVol.Volume.Define(stage, "%s/Atmosphere/%s" % (top, name))
        vol.CreateExtentAttr([Gf.Vec3f(*t["bounds"][:3]), Gf.Vec3f(*t["bounds"][3:])])
        for fld in t["fields"]:
            a = UsdVol.OpenVDBAsset.Define(stage, vol.GetPath().AppendChild(fld))
            a.CreateFieldNameAttr(fld)
            fp = a.CreateFilePathAttr()
            if fr:
                for f in range(fr[0], fr[1] + 1):
                    fp.Set(Sdf.AssetPath("%s/%s.%04d.vdb" % (d, name, f)), Usd.TimeCode(f))
            else:
                fp.Set(Sdf.AssetPath("%s/%s.vdb" % (d, name)))
            vol.CreateFieldRelationship(fld, a.GetPath())


def atmo_shot(node):
    """1.28: the shot the atmosphere is made for: dict(camera (prim path, '' for None), f1, f2, name (the camera's
    prim name, 'all' without one)). Shot Camera: Performance Camera (the Performance tab's Camera Prim), a Site
    camera (shot:<name>) or None; the range is the playbar's unless Shot Range is on."""
    import hou
    tok = node.evalParm("atmo_shot_cam")
    if tok == "perf":
        cam = node.evalParm("cam_prim").strip()
    elif tok.startswith("shot:"):
        cam = "%s/Cameras/%s" % (atmo_top(node), shot_prim_name(tok[5:]))
    else:
        cam = ""
    f1, f2 = node.parmTuple("atmo_frames").eval() if node.evalParm("atmo_shot_range") else hou.playbar.frameRange()
    return dict(camera=cam, f1=float(f1), f2=float(max(f1, f2)), name=cam.rsplit("/", 1)[-1] if cam else "all")


def atmo_shot_menu(node):
    """1.28 Shot Camera menu: Performance Camera, the Blueprint Site cameras, None."""
    items = ["perf", "Performance Camera"]
    for c in authored_load(node.evalParm("authored")).get("site", {}).get("cameras", []):
        items += ["shot:" + c["name"], "Site: " + c["name"]]
    return items + ["none", "None"]


def shot_cameras(stage, path, f1, f2, step=4):
    """1.28: the camera `path` sampled over frames f1..f2 every `step` frames and at f2 (at most 32 samples), each as
    the optimisation camera (_opt_camera: view, eye, hx, hy, near, far, ortho). ValueError when it is missing."""
    fr = list(np.arange(f1, f2, step)) + [f2]
    if len(fr) > 32:
        fr = list(np.linspace(f1, f2, 32))
    return [_opt_camera(stage, path, Usd.TimeCode(float(f))) for f in fr]


def atmo_tiers(points, radii, cams, near, mid, far, margin):
    """1.28: the LOD tier of spheres (centres (n, 3), radii (n,)) over a shot: 0 within `near` metres of the camera
    path, 1 within `mid`, 2 within `far`; -1 outside every frustum of the shot (sides opened by `margin`) or beyond
    `far`. The same for every frame of the shot, so nothing pops."""
    points, radii = np.asarray(points, np.float64).reshape(-1, 3), np.asarray(radii, np.float64)
    seen, dist = np.zeros(len(points), bool), np.full(len(points), np.inf)
    for cm in cams:
        v = _view_space(points, cm["view"])
        seen |= ~_frustum_outside(v, radii, cm["hx"], cm["hy"], cm["near"], cm["far"], margin, cm["ortho"])
        dist = np.minimum(dist, np.linalg.norm(points - cm["eye"], axis=1) - radii)
    t = np.where(dist < near, 0, np.where(dist < mid, 1, np.where(dist < far, 2, -1)))
    return np.where(seen, t, -1)


def _atmo_write(geo, rec, path):
    """An atmo_recipe into a SOP geometry: the curves, the points with pscale, the parms as detail attributes,
    atmo_count and atmo_path."""
    import hou
    for crv in rec["curves"]:
        poly = geo.createPolygon(is_closed=False)
        for q in crv:
            pt = geo.createPoint()
            pt.setPosition(q)
            poly.addVertex(pt)
    if rec["points"]:
        pts = geo.createPoints([q for q, _ in rec["points"]])
        geo.addAttrib(hou.attribType.Point, "pscale", 1.0)
        geo.setPointFloatAttribValues("pscale", [float(r) for _, r in rec["points"]])
        del pts
    for k, v in rec["parms"].items():
        geo.addAttrib(hou.attribType.Global, k, tuple(float(x) for x in v) if isinstance(v, tuple) else float(v))
        geo.setGlobalAttribValue(k, tuple(float(x) for x in v) if isinstance(v, tuple) else float(v))
    if rec.get("campath"):
        geo.addArrayAttrib(hou.attribType.Global, "atmo_campath", hou.attribData.Float)
        geo.setGlobalAttribValue("atmo_campath", rec["campath"])
    if rec.get("frames"):
        geo.addAttrib(hou.attribType.Global, "atmo_frames", (0.0, 0.0))
        geo.setGlobalAttribValue("atmo_frames", tuple(float(f) for f in rec["frames"]))
    geo.addAttrib(hou.attribType.Global, "atmo_count", 0)
    geo.setGlobalAttribValue("atmo_count", int(rec["count"]))
    geo.addAttrib(hou.attribType.Global, "atmo_path", "")
    geo.setGlobalAttribValue("atmo_path", path)


def author_global_atmosphere(stage, top, P, lo, hi):
    """1.6 fog, 1.28 Global Atmosphere: aerial haze, a uniform Karma volume over the city (what the Karma Fog Box LOP
    authors), extinction from Fog Visibility times Atmosphere Intensity."""
    ctr = [(lo[i] + hi[i]) / 2 for i in range(3)]
    sigma = 3.0 * P["atmo_intensity"] / max(P["fog_visibility"], 1.0)  # extinction for which contrast falls to 5% at that distance
    fb = top + "/Atmosphere"
    UsdGeom.Xform.Define(stage, fb)
    g0_ = lo[1] - 20
    cube = UsdGeom.Cube.Define(stage, fb + "/Fog")
    cube.CreateSizeAttr(1.0)
    cube.AddTranslateOp().Set(Gf.Vec3d(ctr[0], g0_ + P["fog_height"] / 2, ctr[2]))
    cube.AddScaleOp().Set(Gf.Vec3f(hi[0] - lo[0] + 3000, P["fog_height"], hi[2] - lo[2] + 3000))
    cube.CreatePurposeAttr("render")  # never a box in the viewport
    pv = UsdGeom.PrimvarsAPI(cube)
    pv.CreatePrimvar("karma:object:volumeuniform", Sdf.ValueTypeNames.BoolArray, UsdGeom.Tokens.constant).Set([True])
    pv.CreatePrimvar("karma:object:volumeuniformdensity", Sdf.ValueTypeNames.FloatArray, UsdGeom.Tokens.constant).Set([1.0])
    pv.CreatePrimvar("karma:object:volumesteprate", Sdf.ValueTypeNames.FloatArray, UsdGeom.Tokens.constant).Set([.02])
    mat = UsdShade.Material.Define(stage, fb + "/FogVolume")
    sh = UsdShade.Shader.Define(stage, fb + "/FogVolume/volume")
    sh.CreateIdAttr("kma_volume")
    sh.CreateInput("scattering", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*[sigma * c for c in P["fog_color"]]))
    sh.CreateInput("absorption", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*[sigma * (1 - c) for c in P["fog_color"]]))
    sh.CreateInput("anisotropy", Sdf.ValueTypeNames.Float).Set(.3)
    sh.CreateOutput("out", Sdf.ValueTypeNames.Token)
    mat.CreateOutput("kma:volume", Sdf.ValueTypeNames.Token).ConnectToSource(sh.ConnectableAPI(), "out")
    UsdShade.MaterialBindingAPI.Apply(cube.GetPrim()).Bind(mat)


# ---------------------------------------------------------------- HDA glue
PLAN = {}  # city root -> the plan features of the last cook with a live plan (Convert to Blueprint freezes them)


def convert_plan(node):
    """1.32 Convert to Blueprint: the plan this city builds from (grid, curves, GIS File ...) is stored in the authored data
    (site.plan) and Plan becomes Blueprint, in one undo step. Nothing is rebuilt differently: the same features feed build()
    from the node instead of from their source, so ids, streets and buildings stay. Returns the feature count."""
    import hou
    if node.parm("plan_source").evalAsString() == "blueprint":
        raise ValueError("Convert: this city is already a Blueprint (set Plan back to its source to convert it again).")
    root = node.evalParm("city_root").rstrip("/")
    PLAN.pop(root, None)
    try:
        node.node("generate").cook(force=True)  # the cook that sees the plan (the node itself may be cached)
    except hou.OperationFailed:  # an empty plan does not cook either
        pass
    p = PLAN.get(root)
    if not p or not p["feats"]:
        raise ValueError("Convert: there is no plan to convert. Set Plan to a street grid or curves, or a GIS File, first.")
    a = authored_load(node.evalParm("authored"))
    a["site"]["plan"] = _plan_value(p)
    with hou.undos.group("Metropolaris Convert to Blueprint"):
        node.parm("authored").set(authored_dump(a))
        node.parm("plan_source").set("blueprint")
        node.parm("bp_detail").set("built")
    return len(p["feats"])


def convert_press(node):
    """The Convert to Blueprint button: asks before it replaces a stored plan, then opens the Blueprint window."""
    import hou
    a = authored_load(node.evalParm("authored"))
    if a["site"].get("plan") and hou.isUIAvailable() and not hou.ui.displayConfirmation(
            "This city holds a frozen plan already. Convert replaces it with the current Plan.", severity=hou.severityType.Warning):
        return
    try:
        convert_plan(node)
    except ValueError as e:
        if hou.isUIAvailable():
            hou.ui.displayMessage(str(e), severity=hou.severityType.Warning)
            return
        raise
    if hou.isUIAvailable():
        open_blueprint(node)


# ---------------------------------------------------------------- 1.35 big maps: Detail Area in full, the rest boxes and flat streets
FAR_STATS = {"parsed": 0, "hits": 0, "detail_parsed": 0}  # far tiles read from disk / served from the cache; detail tiles read
_FAR_CACHE, _TILE_FEATS = {}, {}  # (tile file, mtime, ...) -> arrays of a far tile / features of a detail tile
FAR_HEIGHT = 12.8  # a far box without a height or levels tag: 4 levels of 3.2 m
FAR_KEEP = 400  # tiles kept in each cache (a 20 km map in 2 km tiles has 100)


def _tile_key(folder, entry, *extra):
    st = os.stat(os.path.join(folder, entry["file"]))
    return (os.path.abspath(os.path.join(folder, entry["file"])), st.st_mtime_ns, st.st_size) + extra


def _remember(cache, key, value):
    if len(cache) >= FAR_KEEP:
        cache.pop(next(iter(cache)))
    cache[key] = value
    return value


def load_tiled(folder, P):
    """1.35: the cook's view of a tiled map folder: (features of the tiles in the Detail Area, [(tile (i, j), tile entry)] of the
    other tiles). With the Detail Area off a map is built whole, unless it holds more buildings than the Detail Limit. A rectangle
    above the limit is refused (one tile is always allowed). Detail tiles' features are kept by file, so editing parameters never
    reads the files again."""
    osm = osm_module()
    index = osm.tiled_index(folder)
    grid = osm.tile_grid(index) if index else {}
    if not grid:
        raise ValueError("%s holds no finished map tile." % folder)
    limit = int(P["detail_limit"])
    if P["detail_on"]:
        rect = osm.rect_of_m(index, [P["detail_x0"], P["detail_z0"], P["detail_x1"], P["detail_z1"]])
        if rect is None:
            raise ValueError("Detail Area: the rectangle holds no tile of the map. Use Get Map From OpenStreetMap... to place it.")
        inside = {k for k in grid if rect[0] <= k[0] <= rect[2] and rect[1] <= k[1] <= rect[3]}
    else:
        inside = set(grid)
    n = sum(grid[k]["buildings"] for k in inside)
    if n > limit and len(inside) > 1:
        raise ValueError("This map holds %d buildings in the part to build in full: the Detail Limit is %d. Turn on Detail Area "
                         "(Plan tab) and place the green rectangle on the part you need." % (n, limit))
    feats = []
    for k in sorted(inside):
        key = _tile_key(folder, grid[k], "feats")
        if key not in _TILE_FEATS:
            with open(os.path.join(folder, grid[k]["file"]), encoding="utf-8") as fh:
                _remember(_TILE_FEATS, key, load_features(json.load(fh), "gis"))
            FAR_STATS["detail_parsed"] += 1
        feats += _TILE_FEATS[key]
    return feats, [(k, grid[k]) for k in sorted(grid) if k not in inside]


def far_arrays(folder, entry, P):
    """1.35: a far tile as arrays: boxes (n, 6) = x, z, yaw, long side, short side, height of the oriented bounding rectangle of each
    footprint (its source height, 3.2 m a level, else FAR_HEIGHT); roads = (points, face counts, indices) of one flat ribbon per street,
    as wide as the full build makes it (_road_width) and cut and joined at the same points. Cached by file."""
    key = _tile_key(folder, entry, float(P["road_width"]))
    hit = _FAR_CACHE.get(key)
    if hit is not None:
        FAR_STATS["hits"] += 1
        return hit
    with open(os.path.join(folder, entry["file"]), encoding="utf-8") as fh:
        feats = load_features(json.load(fh), "gis")
    FAR_STATS["parsed"] += 1
    boxes, pts, counts, idx = [], [], [], []
    for f in feats:
        if f["kind"] == "footprint" and len(f["pts"]) >= 3:
            c, u, w, d = _obb([(x, z) for x, _, z in f["pts"]])
            p = f["props"]
            h = _num(p.get("height")) or (_num(p.get("building:levels")) or 0) * 3.2 or FAR_HEIGHT
            boxes.append((c[0], c[1], math.atan2(-u[1], u[0]), w, d, max(h, 1.0)))
        elif f["kind"] == "road" and len(f["pts"]) > 1:
            Pr, cr, ir = _ribbon([(x, .05, z) for x, _, z in f["pts"]], _road_width(f, P["road_width"])[0], 0.0)
            idx += [i + len(pts) for i in ir]
            pts += Pr
            counts += cr
    return _remember(_FAR_CACHE, key, {"boxes": np.array(boxes, np.float64).reshape(-1, 6),
                                       "roads": (np.array(pts, np.float32).reshape(-1, 3), np.array(counts, np.int32), np.array(idx, np.int32))})


def author_far(stage, root, folder, far, P):
    """1.35: <root>/Far/T_<i>_<j> for each far tile: Boxes (a PointInstancer of one unit cube, the concrete material) and Roads (one
    flat mesh, the road material). No dressing, markings or structures: boxes and streets only."""
    t0 = time.perf_counter()
    UsdGeom.Scope.Define(stage, root + "/Far")
    mats = {n: UsdShade.Material(stage.GetPrimAtPath("%s/Looks/%s" % (root, n))) for n in ("concrete", "road")}
    for (i, j), entry in far:
        a = far_arrays(folder, entry, P)
        base = "%s/Far/T_%d_%d" % (root, i, j)
        UsdGeom.Scope.Define(stage, base)
        n = len(a["boxes"])
        if n:
            proto = _mesh(stage, base + "/Boxes/Prototypes/box", *_prism([(-.5, .5, 0, 1, -.5, .5)]))
            UsdShade.MaterialBindingAPI.Apply(proto).Bind(mats["concrete"])
            pi = UsdGeom.PointInstancer.Define(stage, base + "/Boxes")
            pi.CreatePrototypesRel().SetTargets([base + "/Boxes/Prototypes/box"])
            b = a["boxes"]
            pos = np.column_stack([b[:, 0], np.zeros(n), b[:, 1]]).astype(np.float32)
            q = np.zeros((n, 4), np.float16)  # a turn about Y, in USD's (i, j, k, real) order
            q[:, 1], q[:, 3] = np.sin(b[:, 2] / 2), np.cos(b[:, 2] / 2)
            pi.CreateProtoIndicesAttr(Vt.IntArray.FromNumpy(np.zeros(n, np.int32)))
            pi.CreatePositionsAttr(Vt.Vec3fArray.FromNumpy(pos))
            pi.CreateOrientationsAttr(Vt.QuathArray.FromNumpy(q))
            pi.CreateScalesAttr(Vt.Vec3fArray.FromNumpy(np.column_stack([b[:, 3], b[:, 5], b[:, 4]]).astype(np.float32)))
            r = float(b[:, 3].max())
            pi.CreateExtentAttr(Vt.Vec3fArray.FromNumpy(np.stack([pos.min(0) - [r, 0, r], pos.max(0) + [r, float(b[:, 5].max()), r]]).astype(np.float32)))
        pts, counts, idx = a["roads"]
        if len(counts):
            UsdShade.MaterialBindingAPI.Apply(_mesh(stage, base + "/Roads", pts, counts, idx)).Bind(mats["road"])
    stage.GetPrimAtPath(root + "/Far").SetCustomDataByKey("metropolaris:farTiles", len(far))
    FAR_STATS["author_s"] = time.perf_counter() - t0


def cook(lop):
    """Called by the Python LOP inside the HDA."""
    import hou
    hda = lop.parent()
    # 1.38: a tab, section or group folder holds only which one is open: reading it made opening a section cook the city
    P = {p.name(): (p.evalAsString() if isinstance(p.parmTemplate(), hou.MenuParmTemplate) else p.eval())
         for p in hda.parms() if not isinstance(p.parmTemplate(), (hou.ButtonParmTemplate, hou.SeparatorParmTemplate, hou.LabelParmTemplate,
                                                                    hou.FolderSetParmTemplate))
         and p.name() not in OPTIMIZE_ONLY and p.name() not in UI_ONLY and not atmo_only(p.name())
         and not p.name().startswith("traffic_")}
    # 1.12: the camera, LOD, display and viewport-proxy parameters are read by the next node (cook_optimize), so editing them
    # or scrubbing the frame never re-cooks the city
    P["optimize_later"] = 1
    P["atmo_later"] = 1  # 1.28: the atmosphere node (cook_atmosphere) authors the air after optimize
    P["models"] = [(P["model_family%d" % i], P["model_file%d" % i], P["model_stretch%d" % i])
                   for i in range(1, P["models"] + 1) if P["model_file%d" % i]]
    P["zone_cell"] = tuple(hda.parmTuple("grid_block" if P["plan_source"] == "grid" else "zone_cell").eval())
    P["zone_colors"] = {z: tuple(hda.parmTuple("zone_color_" + z).eval()) for z in ZONES}
    P["atmo_sky"] = 1  # 1.6 dropped the Look and Weathering tabs: daylight with the physical sky; no haze, weathering
                       # or micro-details (DEFAULTS)
    csv_on = P["library_csv"] and P["deploy"] == "off"  # 1.27: Deploy replaces the Model Library CSV too
    P["library"] = load_library(P["library_csv"], P["library_kits"], P["library_max_tris"]) if csv_on else []
    P["bank"] = load_bank([dict(file=P["bank_file%d" % i], zone=P["bank_zone%d" % i], type=P["bank_type%d" % i],
                                weight=P["bank_weight%d" % i], lods=(P["bank_lod1%d" % i], P["bank_lod2%d" % i], P["bank_proxy%d" % i]))
                           for i in range(1, P["bank"] + 1) if P["bank_on%d" % i] and P["bank_file%d" % i]
                           and P["deploy"] == "off"], P["library_max_tris"])  # 1.27: Deploy replaces the Bank rows
    if P["tags_on"] and P["deploy"] == "off":  # tagged assets: buildings fill the districts no Bank row serves, the rest replace placeholders
        lib_json = os.path.join(os.environ.get("METROPOLARIS_LIBRARY") or os.path.join(  # as src/metropolaris_library.py
            os.path.expanduser("~"), "Documents", "Metropolaris", "library"), "library.json") if P["tags_library"] else ""
        tb, P["street_lib"] = load_tagged(tagged_entries(lib_json, P["tags_path"]), P["library_max_tris"], P["prop_max_tris"])
        P["bank"] = list(P["bank"]) + tb
    P["props_lib"] = load_library(P["library_csv"], "", P["prop_max_tris"], "Prop") if csv_on else []
    P["roof_lib"] = load_library(P["library_csv"], "", P["prop_max_tris"], "Rooftop") if csv_on else []
    P["deploy_assets"] = json.loads(P["deploy_assets"] or "[]")
    P["street_tex"] = street_tex_dir(hda.type().definition().libraryFilePath())  # 1.35: the road material's baked textures
    P["plantings"] = plantings_of(hda) + [g for g in (master_group(hda),) if g]  # 1.37 Vegetation; 1.38 the Master Park last
    P["kzones"] = kzones_of(hda)  # 1.39 Key Zones
    # 1.38 Solo: read here, never through the generic loop (UI_ONLY), so a selection changed while Solo is off cooks nothing
    missing = []
    if P["deploy"] != "off":  # 1.27: only the Deploy snapshot places buildings and street dressing; library.json is not read
        P["library"], P["models"] = [], []
        P["bank"], P["street_lib"], missing = deploy_models(P["deploy_assets"])
    P["heroes"] = [dict(id=P["hero_id%d" % i], t=tuple(hda.parmTuple("hero_t%d" % i).eval()), ry=P["hero_ry%d" % i],
                        s=P["hero_s%d" % i], model=P["hero_model%d" % i], hide=P["hero_hide%d" % i])
                   for i in range(1, P["heroes"] + 1) if P["hero_id%d" % i]]
    far, tiled = [], None
    try:
        feats = []
        if P["plan_source"] == "demo":
            feats += load_features(json.loads(hda.type().definition().sections()["demo_plan.geojson"].contents()), "plan")
        elif P["plan_source"] == "grid":
            feats += street_plan(P["street_pattern"], *hda.parmTuple("grid_size").eval(), *hda.parmTuple("grid_block").eval(),
                                 shape=P["city_shape"], rings=P["rings"], spokes=P["spokes"], diagonals=P["diagonals"],
                                 warp=P["street_warp"], merge=P["block_merge"], seed=P["seed_layout"], sides=P["city_sides"])
        elif P["plan_source"] == "blueprint":  # 1.21: the boundary fills with buildings; plain massing while planning
            P["fill_on"] = 1
            if P.get("bp_detail") != "built":  # 1.23: Built shows the Look settings on the same plan
                P.update(lay_facades=0, lay_rooftop=0, lay_props=0, lay_roaddetail=0, signs=0,
                         lay_vehicles=0, lay_trees=0, lay_lights=0, lay_furniture=0, lay_people=0,  # 1.22: light streets
                         lay_promenade=0)
        elif P["plan_source"] == "sop":
            if P["soppath"]:
                sop = hda.node(P["soppath"])
                if not sop or not hasattr(sop, "geometry"):
                    raise ValueError("Plan Curves: %r is not a SOP node" % P["soppath"])
                feats += features_from_sop(sop.geometry())
            # plan prims on the input (a SOP Create / SOP Import LOP): read, then deactivated so they never render
            infeats, used = features_from_stage(lop.editableStage(), (P["city_root"],))
            feats += infeats
            for p in used:
                lop.editableStage().GetPrimAtPath(p).SetActive(False)
            if not feats and not P["gis_file"]:
                raise ValueError("Plan Curves: pick a SOP or wire a SOP Create LOP with curves into the input")
        stored = _plan_value(authored_load(P["authored"])["site"].get("plan")) if P["plan_source"] == "blueprint" else {}
        if stored:  # 1.32 Convert to Blueprint: the frozen plan feeds the generator, the source is not read again
            feats, P["zone_cell"], P["fill_on"] = [dict(f) for f in stored["feats"]], stored["zone_cell"], 0
            if stored["source"].startswith("sop"):  # the input's plan prims stay out of the render, as before the Convert
                for p in features_from_stage(lop.editableStage(), (P["city_root"],))[1]:
                    lop.editableStage().GetPrimAtPath(p).SetActive(False)
        elif tiled_folder(P["gis_file"]):  # 1.35 a big map: the Detail Area in full, the other tiles as boxes (author_far, below)
            tiled = tiled_folder(P["gis_file"])
            detail, far = load_tiled(tiled, P)
            feats += detail
        elif P["gis_file"]:
            with open(P["gis_file"], encoding="utf-8") as fh:
                feats += load_features(json.load(fh), "gis")
        if P["plan_source"] != "blueprint":
            PLAN[P["city_root"].rstrip("/")] = dict(feats=feats, zone_cell=tuple(P["zone_cell"]), file=P["gis_file"],
                                                    source=P["plan_source"] + ("+gis" if P["gis_file"] else ""))
        rep = build(lop.editableStage(), feats, P)
        if far:
            author_far(lop.editableStage(), P["city_root"].rstrip("/"), tiled, far, P)  # tiled: the map folder, set above
    except (ValueError, OSError) as e:
        raise hou.NodeError(str(e))
    if rep and rep.get("badModels"):  # 1.32 Direct Deploy: the box stays where an asset file does not open
        raise hou.NodeWarning("Direct Deploy: %d asset file(s) did not open, the building box stays: %s"
                              % (len(set(rep["badModels"])), ", ".join(sorted(set(rep["badModels"])))))
    if missing:
        raise hou.NodeWarning("Deploy: %d asset file(s) not found on this computer, left out: %s"
                              % (len(missing), ", ".join(sorted(set(missing)))))


def cook_optimize(lop):
    """Second node of the HDA (1.12): Camera Optimisation, Level Of Detail, Display and Viewport Proxy over the generated city.
    It reads only its own parameters (and the frame while the camera matters), so changing them recooks this node alone."""
    import hou
    hda = lop.parent()
    P = {p.name(): (p.evalAsString() if isinstance(p.parmTemplate(), hou.MenuParmTemplate) else p.eval())
         for p in hda.parms() if p.name() in OPTIMIZE_ONLY and p.name() not in ("cam_frame", "cam_info", "optimize_later")}
    P["city_root"] = hda.evalParm("city_root")
    # the frame ($FF) only while the camera matters, so the node is not time dependent otherwise
    P["cam_frame"] = hda.evalParm("cam_frame") if P.get("cam_on") or P.get("lod_on") else None
    P = dict(DEFAULTS, **P)
    stage, report, t0 = lop.editableStage(), {}, time.perf_counter()
    try:
        optimize(stage, P, report)
        t1 = time.perf_counter()
        view_proxies(stage, P, report)
        t1b = time.perf_counter()
        if P.get("merge_on"):
            merge_instancers(stage, P, report)
        if P.get("aov_ids") or P.get("aov_light"):
            report["aovIds"] = author_id_aovs(stage, P["city_root"].rstrip("/"), bool(P.get("aov_ids")), bool(P.get("aov_light")))
    except (ValueError, OSError) as e:
        raise hou.NodeError(str(e))
    t2 = time.perf_counter()
    city = stage.GetPrimAtPath(P["city_root"].rstrip("/"))
    if city:
        old = city.GetCustomDataByKey("metropolaris:timing") or ""
        city.SetCustomDataByKey("metropolaris:timing", (old + " " if old else "") + "camera+LOD=%.1fs viewport proxy=%.1fs merge=%.1fs" % (t1 - t0, t1b - t1, t2 - t1b))


def _render_var(stage, path, name, lpe, color4=False):
    """An LPE RenderVar husk writes as AOV `name` (the aov:* names for 20.5, aov:husk:* for 22)."""
    v = UsdRender.Var.Define(stage, path)
    v.CreateDataTypeAttr("color4f" if color4 else "color3f")
    v.CreateSourceTypeAttr("lpe")
    v.CreateSourceNameAttr(lpe)
    p = v.GetPrim()
    for k in ("aov", "aov:husk"):
        p.CreateAttribute("driver:parameters:%s:name" % k, Sdf.ValueTypeNames.String).Set(name)
        p.CreateAttribute("driver:parameters:%s:format" % k, Sdf.ValueTypeNames.Token).Set("color4h" if color4 else "color3h")
    p.CreateAttribute("driver:parameters:aov:husk:multiSampled", Sdf.ValueTypeNames.Bool).Set(True)
    return v.GetPath()


def author_atmo_aovs(stage, top, layers, animate):
    """1.28 Karma: each layer's volumes carry the LPE tag atmo_<layer> (Global Atmosphere: atmo_global) and, when
    animated, velocity blur (the vel field); <top>/Render/Atmosphere holds the beauty, one AOV per layer
    (C<V.'atmo_<layer>'>.*L: light scattered first in that layer) and the combined atmosphere (CV.*L), as the render
    settings' product (Karma CPU and XPU, 20.5 and 22)."""
    tags = [(ATMO_PRIMS[l] + t, "atmo_" + l) for l in layers for t in ATMO_TIER_NAMES] + [("Fog", "atmo_global")]
    used = []
    for name, tag in tags:
        pr = stage.GetPrimAtPath("%s/Atmosphere/%s" % (top, name))
        if not pr:
            continue
        pv = UsdGeom.PrimvarsAPI(pr)
        pv.CreatePrimvar("karma:object:lpetag", Sdf.ValueTypeNames.String, UsdGeom.Tokens.constant).Set(tag)
        if pr.IsA(UsdVol.Volume):
            pv.CreatePrimvar("karma:object:vblur", Sdf.ValueTypeNames.Int, UsdGeom.Tokens.constant).Set(1 if animate else 0)
        used += [tag] if tag not in used else []
    rs = UsdRender.Settings(stage.GetPrimAtPath(top + "/Render/Settings"))
    if not (used and rs):
        return
    base = top + "/Render/Atmosphere"
    vars_ = [_render_var(stage, base + "/C", "C", "C.*[LO]", True), _render_var(stage, base + "/atmosphere", "atmosphere", "CV.*L")]
    vars_ += [_render_var(stage, "%s/%s" % (base, t), t, "C<V.'%s'>.*L" % t) for t in used]
    pd = UsdRender.Product.Define(stage, base + "/Product")
    pd.CreateProductNameAttr("render/atmosphere.$F4.exr")
    pd.CreateOrderedVarsRel().SetTargets(vars_)
    rel = rs.CreateProductsRel()  # 1.37: beside the ID AOV product
    rel.SetTargets([t for t in rel.GetTargets() if t != pd.GetPath()] + [pd.GetPath()])


def cook_atmosphere(lop):
    """Third node of the HDA (1.28): the Atmosphere tab over the optimised city. It reads only the atmosphere parameters
    (atmo_only) and the city bounds generate stored, so editing the air never re-cooks the city."""
    import hou
    hda = lop.parent()
    P = atmo_parms(hda)
    if not P["atmo_on"]:
        return
    stage = lop.editableStage()
    root = Sdf.Path(hda.evalParm("city_root").rstrip("/"))
    top = atmo_top(hda)
    warn = []
    for l in ATMO_LAYERS:  # Load From Disk: the cache's Volume prims (the layer's source SOPs cooked nothing)
        if not (P[atmo_layer_parm(l, "on")] and hda.evalParm(atmo_layer_parm(l, "disk"))):
            continue
        used, label = atmo_cache_used(hda, l), ATMO_LAYER_SPECS[l]["label"]
        if used is None:
            warn.append("%s: cache missing for shot %s (%s); generated live." % (
                label, atmo_shot(hda)["name"], atmo_cache_dir(hda, l)))
            continue
        author_atmo_cache(stage, top, l, *used)
        if used[1].get("key") != atmo_layer_key(hda, l):
            warn.append("%s: cache stale (saved before the last edit); it still renders. Save Layer to update it." % label)
    for l, tn in ((l, tn) for l in ATMO_LAYERS for tn in ATMO_TIER_NAMES):  # volumes from atmo_net; Display: viewport
        vol = stage.GetPrimAtPath("%s/Atmosphere/%s%s" % (top, ATMO_PRIMS[l], tn))
        mat = UsdShade.Material(stage.GetPrimAtPath("%s/Atmosphere/Looks/%s" % (top, ATMO_PRIMS[l])))
        if vol and mat:  # the layer's look (atmo_looks), live or cached
            UsdShade.MaterialBindingAPI.Apply(vol).Bind(mat)
        how = P[atmo_layer_parm(l, "display")]
        if vol and how != "volume":
            UsdGeom.Imageable(vol).CreatePurposeAttr(UsdGeom.Tokens.render)  # Karma renders it, the viewport does not
            if how == "bounds":
                bb = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.render]).ComputeWorldBound(vol).ComputeAlignedRange()
                if not bb.IsEmpty():
                    a, b = bb.GetMin(), bb.GetMax()
                    box = UsdGeom.BasisCurves.Define(stage, "%s/Atmosphere/View/%s%s" % (top, ATMO_PRIMS[l], tn))
                    box.CreateTypeAttr("linear")
                    box.CreatePurposeAttr(UsdGeom.Tokens.guide)
                    c = [Gf.Vec3f(a[0] if i & 1 == 0 else b[0], a[1] if i & 2 == 0 else b[1], a[2] if i & 4 == 0 else b[2]) for i in range(8)]
                    e = (0, 1, 2, 3, 4, 5, 6, 7, 0, 2, 1, 3, 4, 6, 5, 7, 0, 4, 1, 5, 2, 6, 3, 7)
                    box.CreatePointsAttr([c[i] for i in e])
                    box.CreateCurveVertexCountsAttr([2] * 12)
    city = stage.GetPrimAtPath(root)
    b = city.GetCustomDataByKey("metropolaris:bounds") if city else None
    if b and P["atmo_fog"]:
        author_global_atmosphere(stage, top, P, list(b[:3]), list(b[3:]))
    author_atmo_aovs(stage, top, [l for l in ATMO_LAYERS if P[atmo_layer_parm(l, "on")]], P["atmo_animate"])
    sh = atmo_shot(hda)
    cam = sh["camera"]
    cp = stage.GetPrimAtPath(cam) if cam else None
    if cam and not (cp and cp.IsA(UsdGeom.Camera)):
        warn.append("Shot Camera %s not found; level of detail is off (every layer at its voxel size). Pick another "
                    "Shot Camera or None." % cam)
    elif not cam and hda.evalParm("atmo_shot_cam") == "perf":
        warn.append("Shot Camera is the Performance Camera, but the Performance tab's Camera Prim is empty; level of "
                    "detail is off. Set the Camera Prim, or pick a Site camera or None.")
    for c in hda.node("atmo_net").children():  # a playbar range change does not re-cook the source SOPs
        g = c.geometry() if c.name().startswith("SRC_") else None
        fr = tuple(g.attribValue("atmo_frames")) if g is not None and g.findGlobalAttrib("atmo_frames") else None
        if fr and fr != (sh["f1"], sh["f2"]):
            warn.append("The shot's frame range is now %g-%g; the level of detail was made for %g-%g. Regenerate All "
                        "(or a save) makes it again." % (sh["f1"], sh["f2"], fr[0], fr[1]))
            break
    if warn:
        raise hou.NodeWarning("Atmosphere: " + " ".join(warn))


def publish(node):
    """Publish button callback."""
    import hou
    try:
        out = publish_stage(node.stage(), node.evalParm("publish_dir"), node.evalParm("city_root"))
    except Exception as e:
        hou.ui.displayMessage("Publish failed: %s" % e, severity=hou.severityType.Error)
        return
    hou.ui.displayMessage("Published %s" % out)


def promote(node, ids):
    """Add a Hero Buildings row per building ID that has none yet. Returns the IDs added."""
    have = {node.evalParm("hero_id%d" % i) for i in range(1, node.evalParm("heroes") + 1)}
    added = [i for i in dict.fromkeys(ids) if i and i not in have]
    for i in added:
        n = node.evalParm("heroes") + 1
        node.parm("heroes").set(n)
        node.parm("hero_id%d" % n).set(i)
    return added


def heroes_to_authored(node):
    """1.26: the Hero Buildings rows of the old Edits tab become Edit Building edits in the authored data (Hide:
    demolished; a building that already has an authored edit keeps it), and the rows are emptied, in one undo step.
    Runs from OnCreated / OnLoaded. Returns the rows converted."""
    import hou
    n = node.evalParm("heroes") if node.parm("heroes") else 0
    if not n:
        return 0
    a = authored_load(node.evalParm("authored"))
    for i in range(1, n + 1):
        hid = node.evalParm("hero_id%d" % i).strip()
        if not hid or hid in a["edit"]:
            continue
        if node.evalParm("hero_hide%d" % i):
            authored_set(a, "demolished", [hid], True)
        else:
            authored_edit(a, hid, t=node.parmTuple("hero_t%d" % i).eval(), ry=node.evalParm("hero_ry%d" % i),
                          s=node.evalParm("hero_s%d" % i), model=node.evalParm("hero_model%d" % i))
    with hou.undos.group("Metropolaris: hero rows to Edit Building"):
        node.parm("authored").set(authored_dump(a))
        node.parm("heroes").set(0)
    return n


def ids_from_selection(stage, paths):
    """Viewer instance selections -> stable building IDs. Forms: '<instancer>[3]' or '[3,7]' (instance indices), and
    '<instancer>[754442691:<prototype part path>]' (Houdini's pick of a nested, instanceable model: the number is the
    instance's id from the PointInstancer's ids attribute; any part picked stands for the whole building)."""
    import re
    ids = []
    for path in paths:
        m = re.match(r"(.*/(?:Blocks|Merged)/Massing)\[(.+)\]$", path)  # Merged: 1.13 Merge Instancers
        prim = stage.GetPrimAtPath(m.group(1)) if m else None
        names = prim.GetAttribute("metropolaris:instanceIds").Get() if prim else None
        if not names:
            continue
        inst_ids = UsdGeom.PointInstancer(prim).GetIdsAttr().Get()
        by_id = {int(v): i for i, v in enumerate(inst_ids)} if inst_ids is not None else {}
        for token in re.split(r",(?=\s*\d)", m.group(2)):  # commas between entries, not inside a part path
            num, sep, _ = token.strip().partition(":")
            if not num.isdigit():
                continue
            k = by_id.get(int(num)) if sep else int(num)  # 'id:path' names the id, a bare number the index
            if k is not None and k < len(names):
                ids.append(names[k])
    return list(dict.fromkeys(ids))


_PICKING = [False]  # a pick prompt is open: a second press must not start another (Houdini: recursion in parm callback)


def promote_selection(node):
    """Promote Selection button. Uses building instances already selected in the viewport, else asks for a pick
    (started after the button's callback returns, limited to this node's city)."""
    import hou
    viewer = hou.ui.paneTabOfType(hou.paneTabType.SceneViewer) if hou.isUIAvailable() else None
    if not viewer or _PICKING[0]:
        return
    # instance picks live on the viewer; the LOP network selection never holds them
    ids = ids_from_selection(node.stage(), viewer.currentSceneGraphSelection())
    if ids:
        return _promoted(node, ids)

    def pick():
        _PICKING[0] = True
        try:
            picked = viewer.selectSceneGraphInstances(prompt="Click buildings to promote (Shift adds), then press Enter",
                                                      use_existing_selection=False, instance_level=0,
                                                      path_prefix_mask=node.evalParm("city_root").rstrip("/") + "/Tiles")
        except hou.OperationFailed:  # Escape
            return
        finally:
            _PICKING[0] = False
        _promoted(node, ids_from_selection(node.stage(), picked))
    import hdefereval
    hdefereval.executeDeferred(pick)


def _promoted(node, ids):
    import hou
    added = promote(node, ids)
    hou.ui.setStatusMessage("Metropolaris promoted: %s" % " ".join(added) if added else
                            "Metropolaris: no new buildings of %s were selected" % node.name())
    return added


# ---------------------------------------------------------------- 1.18 rule presets
RULES_FORMAT = 1  # the "metropolaris_rules" number of a rules file; a newer one is refused
# the node parameters a rule preset holds: zoning, lots, heights and streets (not seeds, plan, dressing or look)
RULE_PARMS = ("zone_mode", "core_size", "suburb_ring", "farm_ring", "park_amount", "park_density", "industrial_amount",
              "zone_noise", "zone_cell", "region", "infill", "lot_method", "parcel_fill", "lot_frontage", "lot_depth", "lot_rows",
              "min_height", "max_height", "skyline_radius", "road_width", "sidewalk")
# built-in presets: parms (missing ones go back to their defaults) and Zone Rules
RULE_PRESETS = {
    "defaults": dict(),
    "downtown": dict(parms=dict(zone_mode="auto", core_size=.35, park_amount=.06, industrial_amount=.05, lot_method="parcels",
                                lot_frontage=30, lot_depth=34, min_height=20, max_height=260),
                     zones=dict(commercial=dict(h=[.3, .65], rel=True), residential=dict(h=[.15, .4], rel=True, fp=1.0))),
    "garden_suburb": dict(parms=dict(zone_mode="auto", core_size=.06, suburb_ring=.4, farm_ring=.1, park_amount=.2,
                                     max_height=60, lot_frontage=22),
                          zones=dict(suburban=dict(keep=.85, trees=[2, 4]), residential=dict(h=[10, 16], fam=["block"]))),
    "haussmann": dict(parms=dict(zone_mode="auto", region="paris", core_size=.1, park_amount=.1, industrial_amount=.04,
                                 lot_method="parcels", max_height=40),
                      zones=dict(skyscraper=dict(h=[24, 30], fam=["block", "setback"]))),
}
RULE_KEYS = ("keep", "fp", "h", "rel", "fam", "trees")


def rules_zones(text):
    """Zone Rules (1.18): JSON {zone: {keep, fp, h, rel, fam, trees}} over the built-in area types (ZONES), parsed and
    checked. keep: share of lots built (0-1); fp: footprint share of the lot (0.05-1); h: [low, high] metres, or shares
    of Max Height with rel true; fam: building types (TIERS); trees: [min, max] on lots left empty. '' : no rules."""
    if isinstance(text, dict):
        z = text
    else:
        try:
            z = json.loads(text) if text and text.strip() else {}
        except ValueError as e:
            raise ValueError("Zone Rules are not valid JSON: %s" % e)
    if not isinstance(z, dict):
        raise ValueError("Zone Rules: write a JSON object {zone: {rule: value}}")
    out = {}

    def bad(zone, what):
        raise ValueError("Zone Rules, %s: %s" % (zone, what))
    for zone, r in z.items():
        if zone not in ZONES:
            raise ValueError("Zone Rules: unknown zone %r (use %s)" % (zone, ", ".join(ZONES)))
        if not isinstance(r, dict) or set(r) - set(RULE_KEYS):
            bad(zone, "only %s" % ", ".join(RULE_KEYS))
        o = {}
        try:
            if "keep" in r:
                o["keep"] = float(r["keep"])
                0 <= o["keep"] <= 1 or bad(zone, "keep is a share from 0 to 1")
            if "fp" in r:
                o["fp"] = float(r["fp"])
                .05 <= o["fp"] <= 1 or bad(zone, "fp is a share from 0.05 to 1")
            if "h" in r:
                lo, hi = (float(v) for v in r["h"])
                0 <= lo <= hi or bad(zone, "h is [low, high] with 0 <= low <= high")
                o["h"], o["rel"] = (lo, hi), bool(r.get("rel", False))  # metres unless rel is true
            elif "rel" in r:
                bad(zone, "rel goes with h")
            if "fam" in r:
                o["fam"] = tuple(r["fam"]) if isinstance(r["fam"], (list, tuple)) else (r["fam"],)
                o["fam"] and not set(o["fam"]) - set(TIERS) or bad(zone, "fam is a list of %s" % ", ".join(TIERS))
            if "trees" in r:
                a, b = (int(v) for v in r["trees"])
                0 <= a <= b or bad(zone, "trees is [min, max] with 0 <= min <= max")
                o["trees"] = (a, b)
        except (TypeError, ValueError) as e:
            if str(e).startswith("Zone Rules"):
                raise
            bad(zone, "a value has the wrong form (%s)" % e)
        out[zone] = o
    return out


def rules_data(node, name=""):
    """The rule preset of a city node's parameters: {"metropolaris_rules", "name", "parms", "zones"}."""
    import hou
    parms = {}
    for n in RULE_PARMS:
        t = node.parmTuple(n)
        v = [p.evalAsString() if isinstance(p.parmTemplate(), hou.MenuParmTemplate) else p.eval() for p in t]
        parms[n] = v if len(v) > 1 else v[0]
    text = node.evalParm("rules_zones")
    return {"metropolaris_rules": RULES_FORMAT, "name": name, "metropolaris": node.type().name().rsplit("::", 1)[-1],
            "parms": parms, "zones": json.loads(text) if text.strip() else {}}


def rules_check(data):
    """A rule preset checked before anything is set: a dict with known parms and valid Zone Rules. Returns it."""
    if not isinstance(data, dict) or not isinstance(data.get("parms", {}), dict):
        raise ValueError("A rules file is a JSON object with parms and zones")
    if int(data.get("metropolaris_rules", RULES_FORMAT)) > RULES_FORMAT:
        raise ValueError("Rules format %s is newer than this Metropolaris (%d)" % (data.get("metropolaris_rules"), RULES_FORMAT))
    unknown = sorted(set(data.get("parms", {})) - set(RULE_PARMS))
    if unknown:
        raise ValueError("Rules: unknown parameters %s (a preset holds %s)" % (", ".join(unknown), ", ".join(RULE_PARMS)))
    rules_zones(data.get("zones", {}))
    return data


def rules_apply(node, data):
    """Set a city node's rule parameters from a preset, as one undo step. Parameters the preset leaves out go back to
    their defaults, so a preset always gives the same city."""
    import hou
    rules_check(data)
    sets = []  # every value checked before the first is set
    for n, v in data.get("parms", {}).items():
        t = node.parmTuple(n)
        vals = list(v) if isinstance(v, (list, tuple)) else [v]
        if len(vals) != len(t):
            raise ValueError("Rules: %s takes %d values" % (n, len(t)))
        for p, x in zip(t, vals):
            if isinstance(p.parmTemplate(), hou.MenuParmTemplate) and x not in p.menuItems():
                raise ValueError("Rules: %s %r is not one of %s" % (n, x, ", ".join(p.menuItems())))
            sets.append((p, x))
    with hou.undos.group("Metropolaris rules %s" % (data.get("name") or "")):
        for n in RULE_PARMS:
            node.parmTuple(n).revertToDefaults()
        for p, x in sets:
            p.set(x)
        z = data.get("zones", {})
        node.parm("rules_zones").set(json.dumps(z, indent=1, sort_keys=True) if z else "")


def rules_save(node, path, name=None):
    """Write the node's rules to a JSON file. Saving over a rules file of the same name raises its version by one.
    Returns the version written."""
    path = os.path.expandvars(path)
    name = name or os.path.splitext(os.path.basename(path))[0]
    data = rules_data(node, name)
    old = 0
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as fh:
                prev = json.load(fh)
            old = int(prev.get("version", 0)) if prev.get("name") == name else 0
        except (ValueError, OSError, AttributeError):
            old = 0
    data["version"] = old + 1
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, sort_keys=True)
    node.parm("rules_loaded").set("%s v%d (%s)" % (name, data["version"], path))
    return data["version"]


def rules_load(node, path):
    path = os.path.expandvars(path)
    with open(path, encoding="utf-8") as fh:
        try:
            data = json.load(fh)
        except ValueError as e:
            raise ValueError("%s is not valid JSON: %s" % (path, e))
    rules_apply(node, data)
    node.parm("rules_loaded").set("%s v%s (%s)" % (data.get("name") or os.path.basename(path), data.get("version", 1), path))
    return data


def rules_button(node, action):
    """Rules tab buttons: 'preset' applies the built-in preset, 'load' / 'save' the Rules File. Errors go to a dialog."""
    import hou
    try:
        if action == "preset":
            name = node.parm("rules_preset").evalAsString()
            rules_apply(node, dict(RULE_PRESETS[name], name=name))
            node.parm("rules_loaded").set("%s (built-in)" % name)
        elif action == "load":
            rules_load(node, node.evalParm("rules_file"))
        else:
            v = rules_save(node, node.evalParm("rules_file"))
            if hou.isUIAvailable():
                hou.ui.setStatusMessage("Metropolaris: rules saved, version %d" % v)
    except (ValueError, OSError) as e:
        if hou.isUIAvailable():
            hou.ui.displayMessage("Metropolaris rules: %s" % e, severity=hou.severityType.Error)
        else:
            raise


def randomize(node):
    """Randomize button: new layout, massing, dressing and zone seeds."""
    r = random.Random()
    for n in ("seed_layout", "seed_massing", "seed_dressing", "seed_zone"):
        node.parm(n).set(r.randrange(10000))


_PARM_PANEL_DONE = set()


def install_parm_panel(node_type):
    """Show the Asset Library above the city node's parameters: the HDA section LibraryPanel.py
    (src/library_panel.py) registered as a Python Panel with showInParametersPane for this node type, like Arraytron's.
    Runs from the OnCreated / OnLoaded scripts. METROPOLARIS_NO_PARM_PANEL=1 keeps Houdini's plain parameter dialog."""
    import tempfile
    import hou
    if os.environ.get("METROPOLARIS_NO_PARM_PANEL") or not hou.isUIAvailable():
        return False
    name = node_type.nameWithCategory()
    if name in _PARM_PANEL_DONE:
        return True
    section = node_type.definition().sections().get("LibraryPanel.py")
    if section is None:
        return False
    tag = "".join(ch if ch.isalnum() else "_" for ch in node_type.name())
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<pythonPanelDocument>\n  <interface name="metropolaris_parms_%s" '
           'label="Metropolaris Parameters" icon="MISC_python" showNetworkNavigationBar="false" help_url="">\n'
           '    <script><![CDATA[%s]]></script>\n    <showInParametersPane optype="%s"/>\n  </interface>\n'
           '</pythonPanelDocument>\n') % (tag, section.contents(), name)
    path = os.path.join(tempfile.gettempdir(), "metropolaris_parms_%s.pypanel" % tag)
    with open(path, "w", encoding="utf8") as handle:
        handle.write(xml)
    hou.pypanel.installFile(path)
    _PARM_PANEL_DONE.add(name)
    return True


def install_legend(node_type):
    """1.27: start the colour legend overlay of the Scene Viewer once per session: the HDA section LegendOverlay.py
    (src/legend_overlay.py). The running overlay is kept in sys.modules, so a reloaded HDA module never starts a second;
    1.28: an overlay an older version started is stopped and replaced (a 1.27 node loaded first kept the 1.27 overlay
    for the whole session). Same guard as install_parm_panel; False without UI."""
    import sys
    import types
    import hou
    if os.environ.get("METROPOLARIS_NO_PARM_PANEL") or not hou.isUIAvailable():
        return False
    holder = sys.modules.setdefault("metropolaris_legend_overlay", types.ModuleType("metropolaris_legend_overlay"))
    version = tuple(int(x) for x in node_type.nameComponents()[3].split("."))
    old = getattr(holder, "overlay", None)
    if old is not None:
        if getattr(holder, "version", (0,)) >= version:  # 1.27 recorded no version
            return True
        old.timer.stop()
        old.hide()
        try:
            if old.label is not None:
                old.label.deleteLater()
        except RuntimeError:  # deleted with its pane
            pass
        holder.overlay = None
    section = node_type.definition().sections().get("LegendOverlay.py")
    if section is None:
        return False
    exec(compile(section.contents(), "LegendOverlay.py", "exec"), holder.__dict__)
    holder.overlay, holder.version = holder.LegendOverlay(), version
    return True


def _install_window(node_type, section_name, kind, label):
    """Register an HDA section (a Qt window's source) as the Python Panel interface metropolaris_<kind>_<type>. Same
    guard as install_parm_panel; False without UI."""
    import tempfile
    import hou
    if os.environ.get("METROPOLARIS_NO_PARM_PANEL") or not hou.isUIAvailable():
        return False
    tag = "metropolaris_%s_%s" % (kind, "".join(ch if ch.isalnum() else "_" for ch in node_type.name()))
    if tag in _PARM_PANEL_DONE:
        return True
    section = node_type.definition().sections().get(section_name)
    if section is None:
        return False
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<pythonPanelDocument>\n  <interface name="%s" '
           'label="%s" icon="MISC_python" showNetworkNavigationBar="false" help_url="">\n'
           '    <script><![CDATA[%s]]></script>\n  </interface>\n</pythonPanelDocument>\n') % (tag, label, section.contents())
    path = os.path.join(tempfile.gettempdir(), tag + ".pypanel")
    with open(path, "w", encoding="utf8") as handle:
        handle.write(xml)
    hou.pypanel.installFile(path)
    _PARM_PANEL_DONE.add(tag)
    return True


def _open_window(node, section_name, kind, label, size):
    """A floating window with the section's panel bound to `node`."""
    import hou
    if not _install_window(node.type(), section_name, kind, label):
        raise hou.Error("The %s window needs the Houdini UI." % label)
    name = "metropolaris_%s_%s" % (kind, "".join(ch if ch.isalnum() else "_" for ch in node.type().name()))
    iface = hou.pypanel.interfaceByName(name)
    # python_panel_interface takes the interface name (an object raises TypeError, found in the 1.21 GUI check)
    fp = hou.ui.curDesktop().createFloatingPanel(hou.paneTabType.PythonPanel, size=size, python_panel_interface=name)
    fp.setName(label)
    tab = fp.paneTabs()[0]
    tab.setActiveInterface(iface)
    w = tab.activeInterfaceRootWidget()
    if w is not None and hasattr(w, "bind"):
        w.bind(node)
    return fp


def install_blueprint_panel(node_type):
    """1.21: register the Blueprint window, the HDA section BlueprintPanel.py (src/blueprint_panel.py)."""
    return _install_window(node_type, "BlueprintPanel.py", "blueprint", "Metropolaris Blueprint")


def open_blueprint(node):
    """1.21 Open Blueprint: a floating window (layout A, 1600 x 900) with the Blueprint panel bound to `node`."""
    return _open_window(node, "BlueprintPanel.py", "blueprint", "Metropolaris Blueprint", (1600, 900))


def open_map(node):
    """1.31 Get Map: the Map window (src/map_panel.py, section MapPanel.py) bound to `node`."""
    return _open_window(node, "MapPanel.py", "map", "Metropolaris Map", (1100, 680))


def map_apply(node, path):
    """1.31: use a downloaded GeoJSON on a city node: Plan = None and GIS File = path, in one undo step."""
    import hou
    with hou.undos.group("Metropolaris: use map"):
        node.parm("plan_source").set("none")
        node.parm("gis_file").set(path.replace("\\", "/"))


_OSMMOD = []


def osm_module():
    """src/osm_import.py as its own module: imported beside this file, or (in the HDA) made from the source the build embeds as
    _OSM_SRC (1.35: the cook reads tiled maps with it, the Map window downloads them)."""
    if not _OSMMOD:
        src = globals().get("_OSM_SRC")
        if src is None:
            import osm_import as mod
        else:
            import types
            mod = types.ModuleType("osm_import")
            exec(compile(src, "osm_import.py", "exec"), mod.__dict__)
        _OSMMOD.append(mod)
    return _OSMMOD[0]


def tiled_folder(path):
    """1.35: the folder of a tiled map when `path` is its index.json (or the folder), else None."""
    if not path:
        return None
    folder = path if os.path.isdir(path) else os.path.dirname(path) if os.path.basename(path) == "index.json" else None
    return folder if folder and os.path.isfile(os.path.join(folder, "index.json")) else None


def _detail_set(node, box):
    for name, value in zip(("detail_x0", "detail_z0", "detail_x1", "detail_z1"), box):
        node.parm(name).set(value)


def map_apply_tiled(node, folder):
    """1.35: use a tiled map (a folder with index.json, from the Map window) on a city node: Plan = None, GIS File = its index.json,
    the Detail Area on at the biggest rectangle around the middle that holds at most Detail Limit buildings, in one undo step.
    Returns ((i0, j0, i1, j1), [x0, z0, x1, z1])."""
    import hou
    osm = osm_module()
    index = osm.tiled_index(folder)
    if index is None or not any(t["done"] for t in index["tiles"]):
        raise ValueError("%s holds no finished map tile." % folder)
    rect = osm.detail_default(index, node.evalParm("detail_limit"))
    box = osm.rect_m(index, rect)
    with hou.undos.group("Metropolaris: use big map"):
        node.parm("plan_source").set("none")
        node.parm("gis_file").set(os.path.join(folder, "index.json").replace("\\", "/"))
        node.parm("detail_on").set(1)
        _detail_set(node, box)
    return rect, box


def detail_apply(node, rect):
    """1.35: set the Detail Area of a city that reads a tiled map to the tile rectangle (i0, j0, i1, j1). A rectangle above the
    Detail Limit is refused (one tile is always allowed: it cannot be made smaller)."""
    import hou
    folder = tiled_folder(node.evalParm("gis_file"))
    if folder is None:
        raise ValueError("The GIS File is not a tiled map.")
    osm = osm_module()
    index = osm.tiled_index(folder)
    n, limit = osm.rect_buildings(index, rect), node.evalParm("detail_limit")
    if n > limit and (rect[0] != rect[2] or rect[1] != rect[3]):
        raise ValueError("That area holds %d buildings: the Detail Limit is %d." % (n, limit))
    box = osm.rect_m(index, rect)
    with hou.undos.group("Metropolaris: move Detail Area"):
        node.parm("detail_on").set(1)
        _detail_set(node, box)
    return box


def _bp_state(node):
    """The node's Blueprint state; stage and live follow the Stage and Live Edits parms."""
    b = blueprint_load(node.evalParm("blueprint"))
    b.update(stage=node.parm("bp_stage").evalAsString(), live=bool(node.evalParm("bp_live")))
    return b


def _bp_write(node, b, a=None):
    if a is not None:
        node.parm("authored").set(authored_dump(a))
    node.parm("blueprint").set(blueprint_dump(b))
    node.parm("bp_preview").set(json.dumps(b["proposals"], sort_keys=True, separators=(",", ":")) if b["proposals"] else "")


def blueprint_commit(node, kind, data, propose=False):
    """Every Blueprint edit goes here. Live Edits on: applied to the authored data at once (one undo step) and the
    revision rises; returns 'applied'. Off, or `propose` (Structure > Propose): a pending proposal, previewed by the
    cook; returns its id."""
    return blueprint_commit_all(node, kind, [data], propose)[0]


def blueprint_commit_all(node, kind, datas, propose=False):
    """blueprint_commit for several edits of one kind (the streets of Structure > Propose): one undo step, one write,
    nothing written when any of them fails. Returns 'applied' or the proposal id per edit."""
    import hou
    b = _bp_state(node)
    with hou.undos.group("Blueprint: %s" % kind.replace("_", " ")):
        if b["live"] and not propose:
            a = authored_load(node.evalParm("authored"))
            for data in datas:
                _apply_proposal(a, kind, json.loads(json.dumps(data)))
            b["rev"] += 1
            _bp_write(node, b, a)
            return ["applied"] * len(datas)
        pids = [blueprint_propose(b, kind, data) for data in datas]
        _bp_write(node, b)
        return pids


def blueprint_set_progress(node, zone, value):
    """1.23: set a district's progress on the node (blueprint_progress), one undo step."""
    import hou
    b = _bp_state(node)
    with hou.undos.group("Blueprint: progress"):
        blueprint_progress(b, zone, value)
        _bp_write(node, b)


def blueprint_button(node, action, ids=None):
    """Accept Proposals / Reject Proposals (all, or the listed ids). Accept returns (applied ids, messages) and shows the
    messages of skipped proposals; Reject returns ([], [])."""
    import hou
    b = _bp_state(node)
    with hou.undos.group("Blueprint: %s proposals" % action):
        if action == "accept":
            a = authored_load(node.evalParm("authored"))
            sel = [q for q in b["proposals"] if ids is None or q["id"] in ids]
            if len(sel) != len(b["proposals"]):  # 1.25: the impact of the accepted proposals only
                node.parm("bp_preview").set(json.dumps(sel, sort_keys=True, separators=(",", ":")) if sel else "")
            try:
                node.cook()  # 1.25: the preview cook, so the impact is what the artist saw
                impact = None if node.errors() else blueprint_impact(node.evalParm("city_root"))
            except hou.Error:
                impact = None
            done, msgs = blueprint_accept(b, a, ids)
            if done and impact:
                blueprint_review(b, impact)  # changed districts drop one progress step and wait for review
            _bp_write(node, b, a if done else None)
            if msgs and hou.isUIAvailable():
                hou.ui.displayMessage("\n".join(msgs), title="Metropolaris Blueprint", severity=hou.severityType.Warning)
            return done, msgs
        blueprint_reject(b, ids)
        _bp_write(node, b)
        return [], []


def blueprint_publish(node, name=None, scope="city", zone=None, camera=None):
    """1.25 Publish button of 13 Publish: publish_version of the node's stage to the Publish Folder (bp_publish_dir),
    named `name` (default the node name), with the Blueprint state. A shot publish takes the Site camera named
    `camera`. Refused while proposals are pending. Returns the manifest."""
    b = _bp_state(node)
    if b["proposals"]:
        raise ValueError("Accept or reject the pending proposals before a publish")
    cam = None
    if scope == "shot":
        cams = {c["name"]: c for c in authored_load(node.evalParm("authored"))["site"]["cameras"]}
        if camera not in cams:
            raise ValueError("A shot publish needs one of the Site cameras (%s)" % (", ".join(sorted(cams)) or "none yet"))
        cam = cams[camera]
    air = atmo_publish_files(node, camera) if scope == "shot" else None
    node.cook()
    return publish_version(node.stage(), node.evalParm("bp_publish_dir"), name or node.name(), b, scope, zone, cam,
                           node.evalParm("city_root"), node.evalParm("tile_size"), node.type().name().split("::")[-1], air)


def atmo_publish_files(node, camera):
    """1.28: the cached .vdb files a publish of Site camera `camera` carries, {layer: [files]} for every enabled layer
    ({} with Atmosphere off). ValueError when the atmosphere is made for another shot, or a layer is not saved (or
    stale, or not loaded)."""
    on = [l for l in ATMO_LAYERS if node.evalParm("atmo_on") and node.evalParm(atmo_layer_parm(l, "on"))]
    if not on:
        return {}
    sh = atmo_shot(node)["name"]
    if sh != shot_prim_name(camera):
        raise ValueError("The atmosphere is made for shot %s: set the Atmosphere tab's Shot Camera to Site: %s and save "
                         "its layers before publishing this shot" % (sh, camera))
    st = atmo_cache_state(node, on)
    bad = [l for l in on if st[l] != "fresh" or atmo_cache_used(node, l) is None]
    if bad:
        raise ValueError("Save these layers first: %s (Atmosphere tab, Save Layer); a shot publish carries its cached "
                         "atmosphere" % ", ".join(ATMO_LAYER_SPECS[l]["label"] for l in bad))
    out = {}
    for l in on:
        d = atmo_cache_used(node, l)[0]
        out[l] = sorted("%s/%s" % (d, f) for f in os.listdir(d) if f.endswith(".vdb"))
    return out


def blueprint_converted(a):
    """1.32: the authored data `a` holds a frozen plan (Convert to Blueprint). 1.34: its layout stays as it is; a boundary drawn on it
    and the Fill add lots beside it, and cuts take parts away."""
    return bool(a["site"].get("plan"))


def blueprint_info(node):
    """The Blueprint tab's read-out: revision, pending proposals, progress per district."""
    try:
        b = _bp_state(node)
    except ValueError as e:
        return str(e)
    out = "revision %d, %d pending proposals, %s" % (b["rev"], len(b["proposals"]), "Live Edits" if b["live"] else "on Accept")
    if blueprint_converted(authored_load(node.evalParm("authored"))):
        out += "\nConverted city: the frozen layout stays; Boundary and Fill add to it, cuts take parts away (Plan back restores the original layout; the edits since stay)."
    for d, p in sorted(b["progress"].items()):
        out += "\n%s: %s%s" % (d, p.replace("_", " "), " (to review)" if d in b["review"] else "")
    return out


def blueprint_start(node):
    """New Blueprint City: Plan = Blueprint, painted districts, no boundary yet, step Boundary. Existing authored data
    is replaced only after the artist agrees (refused without UI)."""
    import hou
    if node.evalParm("authored").strip():
        if not hou.isUIAvailable() or hou.ui.displayMessage(
                "Start a new Blueprint city? This replaces the authored data of %s." % node.path(),
                buttons=("New City", "Cancel"), default_choice=1, close_choice=1, title="Metropolaris Blueprint") != 0:
            raise hou.Error("New Blueprint City: the node has authored data; nothing changed.")
    with hou.undos.group("Blueprint: new city"):
        node.parm("plan_source").set("blueprint")
        node.parm("zone_mode").set("painted")
        node.parm("bp_stage").set("boundary")
        _bp_write(node, blueprint_load(""), authored_load(""))
