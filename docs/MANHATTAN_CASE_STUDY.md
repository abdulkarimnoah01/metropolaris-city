# Case study: lower and mid Manhattan, 21,263 buildings, light enough to use

![Midtown aerial with the Empire State Building, the KitBash3D scene](images/manhattan_hero.webp)

The numbers below are for the kit scene (the picture). [`demos/metropolaris_manhattan.hip`](../demos/metropolaris_manhattan.hip)
is the same plan with generated buildings instead of the kit: 21,263 buildings, 0 placeholders, 7 landmark sites, 93,315 park
trees, 1.4 M triangles in the viewport, 37 M in a render, a cold cook of 154 s (it writes the LOD files) in Houdini 22.0.368.

What was built, how, what it cost, and how to get the same result on another machine. The commands are in
[MANHATTAN.md](MANHATTAN.md); this page is the reasoning, the measurements and the checklist.

## Result

| | |
|---|---|
| Area | Manhattan Island from the Battery to about 120th Street (the green area of the brief), from OpenStreetMap |
| Buildings | 21,263, every one visible; 0 placeholders: KitBash3D Manhattan kit models (96 assemblies), 36 buildings made with the Building HDA for the lots the kit does not fit |
| Landmarks | 7 at their real sites: Empire State Building (Skyscraper C, 431 m), Grand Central, Madison Square Garden, the Met, the Natural History Museum, Lincoln Center, the Javits Center |
| Park trees | 93,315 |
| Scene | native Solaris nodes and the Metropolaris city HDA only, no Python LOP in the scene |
| Houdini | 22.0.368 and 20.5.445, same census in both (the kit scene was built and measured with both) |
| Render, from `Midtown_Aerial` | 865 M triangles instead of the 9,649 M of the full models; the kit's facade textures show down to buildings about 100 px tall |
| Viewport | 2.5 M triangles for the buildings (the full kit would be 24.7 M) |
| Cook | about 30 s once the LOD files exist; 9-14 s for a massing or street edit; 3.5 s for a camera or LOD edit |

## Method

### 1. A plan from real data, not a drawing
`tools/manhattan_plan.py` reads five OpenStreetMap Overpass snapshots (cached) and writes one GeoJSON in metres with the
Empire State Building at the origin: the island outline, about 6,900 street pieces, parks over 5,000 m2, water, and
districts. Districts come from the real tall buildings per 240 m cell (two of 150 m+ = skyscraper, one of 100 m+ or four
of 60 m+ = commercial, the rest residential), plus one skyline anchor per cell, so the heights follow the real skyline
without copying any building. The seven landmarks are plan features with a no-build site each.

### 2. The kit as a tagged library
`tools/manhattan_library.py` puts the 96 kit assemblies into the Metropolaris Asset Library with a role (Skyscraper,
Commercial, Residential, plus props and rooftop pieces that are not buildings) and tags (also written to
`fixtures/manhattan_tags.csv`). `Add to Bank` turns the 23 building rows into Building Bank rows, so each district only
draws models of its own type.

### 3. Every lot gets a building
Parcels subdivide each block with street frontage; the Bank picks the closest-proportioned model per lot. What the kit
does not fit is handled in three steps instead of leaving boxes: *Fill Unfitted Lots* stretches the closest model to the
lot (925 of them), *Footprint Cover* widens every kit model toward its lot edges, and *Build On Every Parcel* builds on
block interiors. A second tier, 36 pre-war Manhattan buildings made with the Building HDA (`tools/manhattan_buildings.py`),
takes the lots no kit model suits. Result: full blocks and no placeholders (the build script asserts it).

### 4. Light to use: nothing hidden, everything cheap until it matters
Version 1.12 of the HDA added three things, all measured on this scene (1.13 adds section 6):

- **Levels by size on screen.** Each building's apparent size picks its level: 25% of its triangles below one frame
  height, 12% below 0.12 of the frame, a box in its average facade colour below 0.03 (the full model only above four
  frames). The 25% level is reduced from the model, the 12% level from the 25% one. Below about 10% the reduction removes
  a tower's glass panes first and the facade turns into a see-through skeleton, so 12% is the floor. Textures are
  materials, not geometry, so they survive the reduction.
- **Nothing is culled.** Frustum culling is off and Behind Camera = Keep All, so any viewport camera sees every building;
  the Camera Prim only decides the levels (behind it the cheapest).
- **Two representations per model.** The viewport draws the proxy purpose (the coloured boxes), the renderer draws the
  render purpose (the levels). The kit's 24.7 M triangles never reach the viewport.

The ladder was chosen from census runs on the same scene, `Midtown_Aerial`: the box threshold sets the cost far more
than the level percentages (0.03 gave 1,426 M triangles, 0.12 gave 865 M; using the full model below one frame height
gave 1,573 full models and 1,700 M).

### 5. Light to edit: the cook, not only the triangles
Profiling the HDA cook (`metropolaris:timing`, shown as "Last cook by phase" on the Performance tab) found the time:

| Edit | before | after |
|---|---|---|
| cold cook | 72 s | 30 s |
| camera, LOD or frame | 12-16 s | 3.5 s |
| Max Height / Park Trees | 22-23 s | 9 s |
| Light Spacing | 32 s | 14 s |

What changed: the camera, LOD, display and viewport-proxy parameters are read by a second Python LOP inside the HDA, so
editing them no longer recooks the city; library prototypes and the viewport split are authored in one Sdf change block
(the stage recomposed per prim, and opened the kit file each time); the block of each lot is remembered between cooks;
the ear-clipping and skyline loops use numpy. Timings are headless (hython) on one machine; the Qt Asset Library panel and
viewport frame rate were not measured.

### 6. Light to load: fewer instancers, not fewer instances (1.13)
The same scene was compared in husk with the Arraytron stacked scene (50,000 instances of 17 models, one instancer),
both as `UsdUtils.FlattenLayerStack` exports, 1600 x 900, 8 pixel samples, camera `Midtown_Aerial`, Houdini 22.0.368 on
one machine:

| Scene | PointInstancers | Load | Render, total | Peak memory |
|---|---|---|---|---|
| Arraytron stacked | 1 (17 prototypes) | 4.4 s | 1:45 | 20.2 GB |
| Manhattan, one instancer per tile | 850 (6,181 Massing prototype slots) | 4:38 | 8:16 | 27.1 GB |
| Manhattan, Merge Instancers | 11 (180 prototypes) | 14.8 s | 4:18 | 19.9 GB |
| same, `--sizes=8,2,.25` (more boxes) | 11 | 9.1 s | 3:28 | 19.0 GB |

Karma loads and syncs per instancer and per prototype slot, so 192 Massing instancers with 6,181 slots (164 distinct models)
cost minutes before the first sample. *Merge Instancers* (Performance tab) runs last in the Performance node: one instancer
per kind under `<city>/Merged`, identical models sharing a prototype, the visible instances in world space, the tile
instancers deactivated. It takes 2-4 s in a cook; the test suite checks that every instance keeps its position, model and
material. The render is still slower than Arraytron's because the camera sees 21,263 textured buildings, not 50,000 copies of
17 models; the box threshold remains the quality / speed dial (the third row has visibly more grey boxes). Load-time and memory
now match. The viewport frame rate was not measured (needs the interactive app): the viewport draws the same 2.5 M proxy
triangles through 11 instancers instead of 850.

## Findings worth knowing

- The kit binds materials per GeomSubset, so a box proxy needs its own colour material (`proxy_color`), or it renders grey.
- Karma and Storm in Houdini 20.5 cannot wire the kit's MaterialX normal-map node (`ND_normalmap_float`): kit buildings
  shade darker there. The census is identical; the look is not.
- husk writes JPGs without gamma, so test renders look about 2.2 times too dark: write EXR or apply gamma 2.2.
- Karma XPU never draws guide-purpose prims: check the viewport proxies with Houdini GL / VK.
- A Python LOP is not needed in the scene: the scene is Camera LOPs, the city HDA and one Cube LOP for the harbour.

## Same result on another PC

The repository holds the HDAs, the scenes, the tools and the plan. It does **not** hold the KitBash3D kit or its
textures (paid asset), the generated LOD files, or the OpenStreetMap cache.

1. Houdini 22.0.368 (or 20.5.445). Install Metropolaris 1.33 (see the README, *Install*).
2. The kit folder with `Manhattan/*.usdc`, `Manhattan.db`, `Building_Index.csv` and `Textures/Manhattan/`. If the textures
   were packed with `hython tools/pack_textures.py` (2048 px, same names, 830 MB), unzip `Manhattan_Textures_2K.zip` into
   the kit's `USDs` folder; the materials are unchanged, only the resolution is half.
3. Set `MANHATTAN_KIT` to the kit folder and run steps 1 to 4 of [MANHATTAN.md](MANHATTAN.md) once; the last one is
   `hython tools/build_manhattan.py --out=demos/metropolaris_manhattan_kit.hip` (defaults: `--sizes=4,1,.12 --pcts=25,12`, merge on).
   For 20.5 use 20.5's hython, `METROPOLARIS_OTLS_DIR=<folder>/h20.5/otls` and `--out=h20.5/<file>.hip`.
4. The first cook writes the LOD files into `$HIP/cache/lod`: about 10 minutes on H22 (the 20.5 scene did it in 12
   minutes), once per Houdini version. Afterwards the cook is about 30 s.
5. Check the printed census against this page: 21,263 buildings, 0 placeholders, 7 landmarks, 93,315 park trees, 865 M
   render triangles, 2.5 M viewport triangles, 145,698 instances visible with the levels 298 / 1,275 / 8,411 / 11,279
   (full / 25% / 12% / box).
6. Switch the Scene Viewer to Houdini GL before opening the file (Karma XPU would load the full kit for the viewport),
   look through `/World/Cameras/Midtown_Aerial`, and set the Camera Prim to your render camera.

What may differ: the OpenStreetMap snapshot (delete `cache/osm_manhattan` for fresh data, so the plan can change slightly;
the committed `fixtures/manhattan.geojson` is the one used here), a different kit version, and wall-clock times.
