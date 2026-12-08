# Manhattan: lower and mid Manhattan, 21,263 buildings

Two scenes make the same city, from the same plan, with the Metropolaris city HDA and nothing else:

| Scene | Buildings | Needs |
|---|---|---|
| [`demos/metropolaris_manhattan.hip`](../demos/metropolaris_manhattan.hip) | 21,263 lots drawn from the 36 pre-war Manhattan buildings of [`buildings/manhattan`](../buildings/manhattan), made with the Metropolaris Building HDA | nothing: it is in this repository |
| the kit scene, built by you (below) | the same lots drawn from the 96 assemblies of the KitBash3D Manhattan kit, the 36 buildings for the lots the kit does not fit, the Empire State Building and six more landmarks at their real sites | your own copy of the kit |

The picture at the top of the [README](../README.md) is the kit scene. The KitBash3D kit is a paid asset and is not part of
this repository: this guide assumes your own copy, converted to USD components with an Asset Catalog (see *What the kit
folder must hold*). Without it, open the first scene and stop here: it is the same plan, the same districts and the same
levels of detail, with generated buildings instead of the kit's. Real streets, parks and districts come from
OpenStreetMap, Central Park is full of trees, and every building stays visible.

The rest of this page builds the kit scene, step by step.
## What you need

- Houdini 22.0 (a scene saved by 22 does not open in 20.5; for 20.5 build the scene with 20.5's hython and
  `METROPOLARIS_OTLS_DIR=<folder>/h20.5/otls`).
- Metropolaris 1.33: a git clone of this repository or the installed release. Run every command below from the repository folder.
- `hython` = `C:\Program Files\Side Effects Software\Houdini 22.0.368\bin\hython.exe`; `python` = any Python 3.
- Internet once, for step 1 (OpenStreetMap). A GPU with 8 GB or more is comfortable.

### What the kit folder must hold

The tools read the kit as one folder (default `KitBash3D/USDs`; set the environment variable
`MANHATTAN_KIT` to use another one, e.g. `set MANHATTAN_KIT=L:/3D/Kitbash/USDs`):

| Path | What |
|---|---|
| `Manhattan/KB3D_MIM_*.usdc` | the 96 kit assemblies as USD components (Y-up, metres, pivot at the bottom centre, a `representation` variant `full` / `bounds`) |
| `Manhattan.db` | the Asset Catalog of those components (Solaris Asset Catalog / Asset Gallery database) |
| `Building_Index.csv` | one row per asset: `kit, asset, width_m, height_m, depth_m, triangles, usd, scatter_role` |
| `Textures/Manhattan/` | the kit's textures, found by the components through relative paths |

## 1. The plan: streets, parks, districts and landmarks from OpenStreetMap

```
python tools/manhattan_plan.py
```

Writes `fixtures/manhattan.geojson` (metres, the Empire State Building at the origin). It downloads five Overpass
snapshots once into `cache/osm_manhattan/` (delete the folder for fresh data; busy servers are retried on mirrors) and
keeps only Manhattan Island south of ~120th Street:

- the island outline (lots only inside it), ~6,900 street pieces (tunnels and service roads dropped);
- parks over 5,000 m2 as park districts, ponds and reservoirs as water;
- districts per 240 m cell along the street grid from the real tall buildings: two of 150 m+ = skyscraper, one of
  100 m+ or four of 60 m+ = commercial, the rest residential; one skyline anchor per cell at the 80th-percentile height;
- seven `landmark` features with a `nobuild` site each: the Empire State Building (Skyscraper C, scaled to 431 m;
  West 33rd Street between the avenues is removed under it), Grand Central (Central Train Station), Madison Square
  Garden (Sports Arena), the Met (Cultural Center), the Natural History Museum, Lincoln Center (Opera) and the Javits
  Center (Performing Arts Center).

To change the area, edit `CUT` (the north edge) at the top of the script; landmarks are the `LANDMARKS` table.

## 2. The kit in the Asset Library, tagged

```
hython tools/manhattan_library.py
```

(or `hython tools/manhattan_library.py D:/path/to/Manhattan.db`). Imports all 96 items of `Manhattan.db` into the Asset
Library (`Documents/Metropolaris/library/library.json`, backed up once as `library.json.bak-manhattan`) and sorts them:

| Category | Assets | Used as |
|---|---|---|
| Skyscraper | Skyscraper A, B, D, E, F; Office Tower A, C; Media Company, Hotel and Residential Tower; Office Building B, C | Building Bank, skyscraper districts |
| Commercial | Office Tower B; Office Building A; Financial Building; Office Plaza; Shopping Center; Broadway Theater; Multimedia Building | Building Bank, commercial districts |
| Residential | Apartment Building A, B; Embassy; Upscale Hotel | Building Bank, residential districts |
| Landmark | Skyscraper C (Empire State), Central Train Station, Cultural Center, History Museum, Opera, Performing Arts Center, Sports Arena | placed once by the plan (step 1), never scattered |
| Rooftop, Signage, Infrastructure, Facade Detail | AC units, antennas, water tower, billboards, fire stairs, flags, lamps ... | kept for dressing; none is placed automatically |

It also writes **`fixtures/manhattan_tags.csv`** (in the release too): every kit asset and every building from step 3
with its file, category, the tags that place it (`skyscraper`, `commercial`, `residential`; the dressing and the
landmarks get their category, which places nothing) and the descriptive labels. Use it to retag by hand, or skip the
Bank and let tags place the kit: *Asset Library & Bank > Place Tagged Assets* on, *Tagged Folder Or CSV* =
`$HIP/fixtures/manhattan_tags.csv`. The kit paths in the shipped file start with the placeholder `KIT`: run this step again on your machine to write real paths.

The same by hand: open the city node's Asset Library, *Import > Asset Catalog...*, pick `Manhattan.db`, then set the
Category and Tags columns as in the table (tags `skyscraper` / `commercial` / `residential` place a building in that
district; keep words like `lamp`, `prop` or `office` off the dressing, or it lands on the street).

## 3. Buildings for every lot the kit does not fit (the Building HDA)

```
hython tools/manhattan_buildings.py
```

The kit's buildings are big (26 to 270 m wide), so narrow lots, corners and block interiors stay empty with the kit
alone. This makes 36 pre-war Manhattan buildings with the **Metropolaris Building** SOP HDA in the footprints the kit
lacks and exports them to `buildings/manhattan/` (existing files are kept):

- `mh_res_00` .. `mh_res_19`: brick walk-ups and apartment blocks, 9 to 40 m wide, 15 to 40 m deep, 5 to 16 floors,
  water tanks, shops on some ground floors;
- `mh_com_00` .. `mh_com_15`: limestone and brick office blocks, 18 to 46 m wide, 12 to 34 floors, setbacks.

They are added to the Asset Library (Residential / Commercial, tags `manhattan generated pre-war`). To make more or
different ones, edit the `jobs` lists (any parameter of the Building HDA) and run it again, or build them by hand: a
Metropolaris Building node in `/obj`, set Width, Depth, Floors, Style, Wall Colour..., then *Export USD* into
`buildings/manhattan/`.

## 4. The scene

```
hython tools/build_manhattan.py --out=demos/metropolaris_manhattan_kit.hip
```

(`--out` is required and the file must not exist). Keep the HIP in `demos/`: its paths read `$HIP/../fixtures` and
`$HIP/../buildings`, and Houdini finds the HDAs through the package (see the README, *Install*). Add `--nokit` to build
the scene of this repository from the generated buildings only (no Asset Library rows needed). For Houdini 20.5 run it
with 20.5's `hython` and `METROPOLARIS_OTLS_DIR=<this folder>/h20.5/otls`. It cooks the city once (the first time it also
generates the LOD files, about 10 minutes with the kit, 2.5 minutes without), prints a census and saves.
`--lod=0` builds it without culling and LODs, `--cam=<name>` picks the camera they use, `--merge=0` keeps one instancer
per tile. The network is native
Solaris nodes plus the city HDA:

`cam_aerial_south -> cam_midtown_aerial -> cam_skyline_east -> Metropolaris -> harbor_water`

The city node's settings, so you can set them by hand on any city node:

| Tab | Parameter | Value | Why |
|---|---|---|---|
| Plan | Plan / GIS File | None / `$HIP/../fixtures/manhattan.geojson` | the plan from step 1 |
| Asset Library & Bank | Building Bank | one row per Skyscraper / Commercial / Residential kit asset (select them in the Asset Library, *Add to Bank*: the category sets the District) | the kit wins every lot it fits |
| Asset Library & Bank | Model Library | `$HIP/../buildings/manhattan`, Library Kits empty | the Building HDA buildings take the lots no kit model fits |
| Asset Library & Bank | Max Triangles | 2,000,000 | kit models are up to 1.5M triangles |
| Asset Library & Bank | Fill Unfitted Lots | on | anything still unfitted gets the closest-proportioned model, stretched: no placeholder boxes |
| Asset Library & Bank | Plinth Margin | 4 | the kit models 3-6 m of sidewalk around each building; the building itself then fills its lot |
| Asset Library & Bank | Footprint Cover | 1 | buildings widen to their whole lot (heights kept) |
| Asset Library & Bank | Place Tagged Assets | off | the Bank and the Model Library place everything |
| Districts | Zoning / Zone Cell / Zone Colors | Painted Areas Only / 60 x 60 / off | districts from the plan; no colour-coded ground in renders |
| Districts | Park Trees | 20 | trees per 1,000 m2: dense parks, lakes kept clear |
| Architecture | Lots / Build On Every Parcel | Parcels / on | block interiors, corners and back yards get lots (14 m lots on what a parcel's lot leaves) |
| Architecture | Region / Lot Frontage / Lot Depth / Max Height | Generic / 42 / 55 / 300 | lots that fit the kit; skyscraper districts 165-300 m |
| Performance | Merge Instancers | on | one instancer per kind instead of one per tile and kind: the scene loads in seconds instead of minutes (850 instancers to 11) |
| Performance | Detail Camera | `/World/Cameras/Midtown_Aerial` | street life (cars, people, lamps) only near it |
| Performance | Viewport Proxy | Stacked Boxes | the viewport draws boxes in each building's average facade colour (LOD levels too), renders the real models; Reduced Copy is the nicer, heavier option |
| Performance | Camera Optimisation / Camera Prim | on / `/World/Cameras/Midtown_Aerial` | Frustum Culling off and Behind Camera = Keep All: every building stays visible; the camera only picks the levels (behind it the cheapest) |
| Performance | Level Of Detail / LOD By | on / Screen Size | each building by its size on screen |
| Performance | LOD 1 / 2 / Proxy Screen Size | 4 / 1.0 / 0.12 | below 1.0 of the frame height each building is 25% of its triangles (textures intact), below 0.12 it is 12%, and below 0.03 a coloured box (the full model only above 4 frames) |
| Performance | LOD 1 / LOD 2 Triangles (%) / Proxy | 25 / 12 / Stacked Boxes | no 3% level: below about 10% a tower's glass panes are the first thing the reduction removes and the facade turns into a see-through skeleton |

Expected census: about 21,000 buildings (15,000 kit, 6,000 Building HDA), 0 placeholders, 7 landmarks, ~93,000 park
trees. Seen from `Midtown_Aerial` with the Performance settings above all 21,263 buildings stay visible (145,698
instances with the props): 298 in full, 1,275 at 25%, 8,411 at 12% and 11,279 as boxes: **865 M triangles to render
instead of 9,649 M (11 times fewer), 2.5 M for the buildings in the viewport instead of 24.7 M**. The cook takes
about 30 s once the levels exist. A render shows the kit's facade textures down to buildings about 100 pixels tall
(Karma, 1600 x 900, from Midtown_Aerial; husk writes JPGs without gamma, so they look dark: use EXR or apply 2.2). The levels are files in `$HIP/cache/lod`, written once.

### Cameras, culling and LODs

The **Camera Prim** decides which level every building gets (nothing is hidden: Frustum Culling is off): set it to the
camera you render (Performance tab; a change recooks the Performance node only, a few seconds, the city itself is
cached). From any other camera or the Persp view the buildings far from the Camera Prim show their cheaper levels, but
none is missing. For the full models everywhere turn *Level Of Detail* off (the viewport still draws the proxies:
~2 M triangles with Stacked Boxes, ~25 M with a Reduced Copy). With the camera pass on the node follows the frame
number; scrubbing recooks only that node.
To make LODs for a camera of your own: add a Camera LOP before the city, set its path as Camera Prim and Detail Camera.

## 5. Open it

1. Start Houdini, switch the Scene Viewer's renderer to **Houdini GL** (the Persp menu) *before* opening the file:
   Karma XPU would load the full kit (9 billion instanced triangles) for the viewport.
2. Open the HIP. The first cook takes about 1.5 minutes, the viewport about 1.5 more; on a new machine the first open
   also writes the LOD levels and the viewport proxies into `$HIP/cache/lod` (~10 minutes, once).
3. Look through `/World/Cameras/Midtown_Aerial` (the Camera Prim). For another camera, change the Camera Prim.
4. Want the real models in the viewport near you? Performance > Viewport Proxy = **Reduced Copy** (about 25 M triangles
   with the camera pass off). Display Options > Guides off hides the parcel outlines.

## 6. Render

Karma renders the real models (the render purpose; the LOD level of each building, full model only near the camera)
with the kit's textures. Set the **Camera Prim** to the render camera first. Add a Karma Render Settings and a USD
Render ROP after `harbor_water`. Nothing is hidden, so reflections and shadows from outside the frame stay.

## Troubleshooting

| You see | Do |
|---|---|
| the node errors "Building Bank row N: folder not found" | the kit is not where the rows point: run steps 2 and 4 with `MANHATTAN_KIT` set |
| grey buildings in the viewport | the viewport draws no MaterialX (e.g. `HOUDINI_GL_USE_MATERIALX=0` in a studio package): the city's displayColor still colours them; renders are unaffected |
| a few bare patches | parcels under 14 m wide (slivers) stay ground |
| Houdini stops answering while opening | the first cook / proxy generation is still running (an autosave dialog can also block the interface) |
| the kit looks untextured in renders | `Textures/Manhattan` is missing beside the components |
| Houdini 20.5: kit buildings dark, Karma prints "Unhandled node type ... ND_normalmap_float" | the kit's MaterialX materials use nodes that 20.5's MaterialX library lacks: those buildings render with incomplete shading (the boxes and everything else are fine). Houdini 22 is the version for final renders |
| a tower looks like a see-through skeleton | a reduced copy below about 10%: use 12% or more for Level 1, or the boxes |
