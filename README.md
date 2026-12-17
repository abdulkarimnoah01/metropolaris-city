> **Metropolaris has moved to [Metropolaris_Cities](https://github.com/abdulkarimnoah01/Metropolaris_Cities).** This repository is archived at 1.58. Releases from 1.59 on, the full history and all new work are there. To update an installed 1.58 copy, download 1.59 from [the new releases page](https://github.com/abdulkarimnoah01/Metropolaris_Cities/releases/latest) and run its installer.

<p align="center"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/metropolaris_logo_dark.png">
  <img src="docs/images/metropolaris_logo.png" alt="Metropolaris - Procedural City System" width="320">
</picture></p>

# Metropolaris

[Development handoff and two-PC setup](docs/HANDOFF.md) · [Manhattan Live 1.43 archive](docs/handoff/Manhattan_Live_143.md)

[Manhattan Live v007 for Houdini 22](demos/Manhattan_Project/Public/README.md) includes the editable Midtown Aerial layout and a local library control for the Manhattan, Tokyo and London kits.

Procedural cities for Houdini Solaris. Two digital assets, one USD city: streets, districts, parcels, buildings, street
life, lighting and atmosphere, planned on a map or drawn in the viewport, from a street grid or from real OpenStreetMap data.

![Midtown Manhattan from the air, the Empire State Building in the centre](docs/images/manhattan_hero.webp)

*Lower and mid Manhattan, 21,263 buildings, rendered in Karma from one Solaris scene.*
*Buildings: the KitBash3D Manhattan kit (not included). The streets, parks, districts and the 36 extra buildings are generated.*

## What's new in 1.58 for Houdini 22

In **Standard**, the same clock controls drivers, pedestrian crossing checks and red, amber and green lenses. Active signals emit light in Karma. Limit direct lights for wide shots and switch to Proxy for a lighter viewport. The ZIP includes the signal model, materials and all 16 runtime textures.

Use **Open Signals 1.58.cmd** beside the otls folder or open [Signals v002](h22/metropolaris_signals_v002.hip) with City 1.58 loaded. Display **Review_Cameras** and pick **/World/Cameras/Sign**. Compare frames **1**, **73** and **121**. Use **Head** for the lens detail.

[Traffic → Signals & Street Names](docs/REFERENCE.md#signals-and-street-names) controls the light output and name seed. The Plan tab now groups Blueprint, Ground & Water and Street Defaults & Paving. Use **F6 → E** to draw roads.

## Roads and infrastructure in 1.57

Open [Roadways v001](h22/metropolaris_roadways_v001.hip) in **Houdini 22**. Select `/stage/Roadways`, press **Enter** in Solaris and choose **Plan / Layout → Roads → Infrastructure**.

- Draw highways, elevate viaducts and connect existing roads with ramps. Edit the profile, tangents, lanes and merge points before applying a change.
- Place six [interchange presets or a custom junction](docs/REFERENCE.md#roads-and-infrastructure-in-city-157-houdini-22). Edit each spine or ramp after placement.
- Build girder, arch, truss, suspension and cable-stayed bridges. Use **Default + Proxy** for placement and **Default + Render** for deck details.
- City and Building ship together at 1.57. Building generation is unchanged. Existing nodes keep their saved versions.

### Also available since 1.56

- **Buildings respect the roads.** Deployed Library assets stay inside their lots, even when Footprint Cover stretches them. Lots that a road runs into shrink to clear it, or are left out.
- **Partial kits work.** The Manhattan Live scene cooks with any of the three KitBash kits. A missing model draws the closest local model of the same type, never a procedural box.
- City and Building 1.56 require **Houdini 22**. Building generation is unchanged. Older nodes keep their saved versions.

### Also available since 1.55

**[Plan / Layout](docs/REFERENCE.md#plan-155)** now has seven tools. Select City 1.58 in Solaris, press **Enter** over the viewport and click a tool. Press **F6** to use the keys below.

| Q | W | E | R | T | Y | U |
|---|---|---|---|---|---|---|
| Inspect / Select | Zoning | Roads | Buildings | Place | Demolish | Railways |

- Drag across buildings to select a group. **Shift** adds and **Ctrl** subtracts. Edit properties, copy and paste a look, replace a model or lock the selection.
- In **Zoning → Develop**, set occupancy, coverage, subdivision and floor limits without changing the zone. **Randomize** adds repeatable variation. Restore procedural development to remove the local rules.
- City and Building 1.55 require **Houdini 22**. Building generation is unchanged. Older nodes keep their saved versions. Try the new tools on a copy of your scene.

### Also available since 1.54

**[Animated crowd characters](docs/CROWDS.md)** are available in City 1.54 for **Houdini 22 only**. Select **Crowds → Ambient** or **Intelligent** to start with Houdini's built-in Electra. Use **Pull Agents** in the parameters or Crowds HUD to choose your own rigged USD characters from the Asset Library or Solaris Asset Gallery.

- **Lightweight Character Proxies** shows animated silhouettes and sampled clothing colors in Solaris **Proxy** purpose. Toggle **Lite Proxy** in the HUD to switch back to generic figures without rerunning the simulation.
- Use **Render** purpose for the full meshes. The adapter reads idle and walk clips and can generate motion for compatible humanoid rigs. **Relaxed Street Arms** is optional.
- The 1.54 release included City and Building 1.54. Existing demos retain their saved versions. Update a copy of a scene to try the new controls. No private characters, galleries or baked animations are bundled.

### Also available since 1.51

**[Whole City crowds](docs/CROWDS.md#populate-the-whole-city-151)** fill every sidewalk without brushing. Open **Crowds** and choose **Population → Whole City**, or press **Populate City** in the Crowds HUD (**Enter**, **F6**, **C**).

- **Crowd Density** is pedestrians per 100 m of sidewalk. District and building height weight where they walk, so downtown is busier than industrial edges. Time of Day scales the count, and raising the density keeps everyone already placed.
- Crowd cooks are about three times faster: 24,600 pedestrians over 82 km of sidewalk cook in about 10 s (Ambient). Population Target and painted zones work as before.

### Also available since 1.50

**[Zoning Mode](docs/REFERENCE.md#zoning-mode-in-150)** lets you paint generated parcels directly in Solaris. Select City 1.50 and press **Enter** in the viewer. Click **Plan / Layout → Zoning** or press **F6**, then **W**.

- Choose a color and brush over the map, outline a region or select a whole block. **Shift** adds parcels and **Ctrl** subtracts them. Locked and individually edited parcels stay protected.
- Preview a replacement or percentage mix in 2D Blueprint, 2.5D Planning or 3D City. Use **Apply** for one undoable change. **Erase** reveals the previous zoning.
- Define custom zones with a building selection, height, footprint and density. Planning colors leave render materials unchanged.

### Also available since 1.49

- **Advanced City Plan** repairs imported roads, divides oversized blocks and automatically places downtown, commercial, residential, industrial and park districts. [Adjust the layout](docs/REFERENCE.md#advanced-city-plan-in-149) before deploying assets.
- **Street Trees** picked with Pull Assets now use the same uniform sizing as deployed trees. Reset any manual per-axis correction you added for this issue.
- **Generated parks** now use the same textured grass as drawn vegetation areas in Karma. Adjust **Vegetation → Lawn** for both. Zone Plan keeps district colors.

### Also available since 1.48

- Load a GeoJSON map in **Plan** and choose **OSM Adaptation → Full City Plan** to connect streets and regenerate parcels. **Connect Roads** joins two picked locations in Edit Mode.
- On level GIS maps, **Automatic** now builds detailed sidewalks across the whole import. Use **Proxy** in Solaris for layout and **Render** in Karma for beveled slabs, curbs and hardware.
- Choose **Pull Assets** per Key Zone or Vegetation layer, under **Dressing → Scatter Layer Assets**, or in **Crowds**. Multiple models can share a layer. Clearing and applying restores its defaults.

[Controls and limitations](docs/REFERENCE.md#map-and-scatter-controls-in-148) · [Release history](docs/CHANGELOG.md)

## Manhattan Live · Houdini 22

For the aerial shot, open [Manhattan Live v007](demos/Manhattan_Project/Public/README.md). For the street benchmark, [open v004](h22/metropolaris_manhattan_live_v004.hip) after installing the release. Choose **/World/Cameras/Fifth_34th** in Solaris and play frames **1–240**. For a view from the curb, switch to **/World/Cameras/Crosswalk**. [Shot setup and performance](docs/MANHATTAN.md)

The existing v004 scene retains City 1.46. Create a 1.58 City to try the new features. The scene uses 19,165 buildings, 718 drivers and 920 pedestrians. All six sections use the amber HUD. The City node generates the sidewalks. Use **Plan & Layout → Roads / Streets → Sidewalk Detail** to move the focus area or extend it to the whole city. Use **Proxy** in the viewport and **Render** in Karma for beveled paving, tactile panels and grates.

## Earlier shortcuts in v1.50

Select a v1.50 City node and press Enter over the Solaris viewport. Press **F6** or click **Edit Mode** once.
Use **J** for Traffic or **C** for Crowds. **Esc** cancels a draft first, then exits Edit Mode. Press **Shift+F9** to show or hide the HUD.
[Full shortcut list](docs/REFERENCE.md#interactive-shortcuts-in-150)

## Original Manhattan case study

The Battery to 120th Street, from OpenStreetMap, built with the city HDA and native Solaris nodes only (no Python LOP in the scene).

| | |
|---|---|
| Buildings | 21,263, every one visible, 0 placeholders |
| Landmarks | 7 at their real sites (Empire State Building at 431 m, Grand Central, Madison Square Garden, the Met, ...) |
| Park trees | 93,315 |
| Render, from the aerial camera | 865 M triangles instead of 9,649 M for the full models, the kit's textures still show |
| Viewport | 2.5 M triangles for the buildings (the full kit would be 24.7 M) |
| Cook | about 30 s once the level-of-detail files exist; 9 to 14 s for a massing or street edit |

- **Run it without the kit:** [`h22/metropolaris_manhattan.hip`](h22/metropolaris_manhattan.hip) is the same plan and the same
  districts with the 36 generated pre-war buildings in [`buildings/manhattan`](buildings/manhattan): 21,263 buildings,
  1.4 M viewport triangles.
- **The method and the measurements:** [docs/MANHATTAN_CASE_STUDY.md](docs/MANHATTAN_CASE_STUDY.md).
- **Build it yourself, step by step** (plan from OpenStreetMap, the kit as a tagged library, the scene): [docs/MANHATTAN.md](docs/MANHATTAN.md).

## What is inside

- **Metropolaris City** (`metropolaris::city::1.58`, Solaris LOP): a tiled USD city from a street pattern, drawn curves, a
  GeoJSON file or a Blueprint. Terrain, zoning, parcels, buildings, street dressing, utilities, lookdev, atmosphere, camera
  culling and level of detail, versioned publishes.
- **Metropolaris Building** (`metropolaris::building::1.58`, SOP): a detailed building from native SOP nodes and one VEX
  wrangle, exported as a USD model for the city's Asset Library.

Highlights of version 1.50

- **Crowds** adds a pedestrian section and a dedicated viewport HUD. Press **C** in Edit Mode to change the population, paint local demand and inspect walking routes. Intelligent mode checks signals and vehicle paths at crossings.
- Open the [Houdini 22 crowd demo](h22/metropolaris_crowds_v003.hip) for 320 pedestrians and Standard traffic. The scene uses animated proxies. The [Crowds guide](docs/CROWDS.md) explains how to build a local Electra library and retarget your own FBX clips.
- **Edit Mode** enables single-key viewport tools while active. Press F6 to toggle it or use the HUD button. Existing scenes retain their saved asset version.
- **Street surfaces** add lane-aware tyre tracks, cracked paint, oil stains and reflective puddles. Use Dressing to adjust the finish or supply a scanned asphalt folder. Parallel parking marks follow the 6.5 m vehicle spacing.
- **Detailed sidewalks** in the [Houdini 22 streets demo](h22/metropolaris_streets_v003.hip) add beveled slabs, segmented curbs, tactile panels, covers and grates. Every new City includes the planner and procedural materials. In 1.58 choose Plan & Layout → Plan → Street Defaults & Paving → Sidewalk Detail. Earlier releases use Roads / Streets. [Street controls and layout changes](docs/REFERENCE.md#streets-in-141)

- **Traffic** adds native Off, Lite and Standard modes. Open Traffic in the parameter pane or press J in Edit Mode. Lite follows connected lanes. Standard adds following distances, queues at red lights, acceleration, braking and merge reservations. Existing vehicle placements supply the IDs and Library prototypes. Parked cars stay at the curb.
- **Street dimensions** follow the travel and parking lanes. A default residential street is 11 m wide, with two 3.25 m moving lanes and a 2.25 m parking strip on either side. A primary street is 13 m wide with four moving lanes. Explicit widths take precedence. Wider streets affect setbacks when an old plan is regenerated with 1.40.
- **Shot playback** uses shared USD PointInstancers and sampled transforms. Set the shot frames, cruise speed, route seed and signal phase in Traffic. A Shot Cache Folder enables disk reuse. Standard starts from the existing scatter and holds its endpoint poses outside the shot range. Open the 12-second example in [the traffic demo](h22/metropolaris_traffic_v003.hip).
- **Key Zones**: a place you dress at high detail. Pick the area (polygon, freehand, exclusion holes, paint masks), give it layers of Library assets
  or flat decals (paint, stains, cracks) on a target surface (sidewalk, road, curb, facade, rooftop, entrance, terrain, intersection, railway) in a
  mode (scatter, surface, brush, mask, line); zones overlap by Add, Replace or Exclude and a higher Priority wins. Save Zone, templates and camera rules.
- **Section HUDs**: a switch (Plan / Layout, Key Zones, Vegetation, Atmosphere, Traffic) sits on top of the viewport in every tool. Key Zones and Vegetation
  have their own tool bar, inspector and library picker; Atmosphere shows the Emitter tool for now. The Plan rail no
  longer lists Emitter, Vegetation and Key Zone (keys D, G and K still work).

- **Park groups**: select parks (in the list or with Shift+click in the viewport), press Scatter Selected and they become a named group with its own
  scatter layers; only grouped parks scatter. Remove a group on its own, Promote To Template and Apply Template copy a group to other parks, and
  Master Park scatters every park that is in no group. The parameter pane is three collapsible sections (Plan & Layout, Vegetation & Parks,
  Lookdev & Atmosphere), and the lawn can be mixed from two scanned surface folders.

- **Vegetation**: a Vegetation tab with named Plantings (layered scatter of trees, understory, shrubs, flowers, grass, rocks and hedges) for
  parks and any green area you draw, a Vegetation tool in the Interactive Mode (key G), and a realistic grass texture on every lawn by default.

- **Inspect and Deploy anything**: Inspect shows the full card of any building, street asset or plant (district, Asset Library category and type,
  asset, AOV ids). Drag a Library asset onto a street item or a plant to swap just that one.

- **OSM Terminal**: Get Map From OpenStreetMap is now a terminal: search a place, select with Box, Polygon, Lasso, Brush, Paint, Erase, Districts,
  Admin Areas or Real City, choose the layers and download only what lies inside the selection.

- **Shores, bridges and interchanges**: draw a coast (Points, Freehand, Bezier, Grid Snap) with a sand beach, or an island ringed by sea; draw bridges and
  multi-level highway interchanges, in the Blueprint and in the viewport. **Demolish** takes any building or street asset, and the street paint now shows in the viewport.

- **Railways, a proper publish and full AOVs**: a Railway tool in the Interactive Mode (key F) draws two-rail track on a ballast bed, and buildings keep clear of it like roads. A Blueprint publish copies the models, proxies and textures into the version with relative paths: viewport proxies in Solaris, full models in a Karma render. The render product carries building, district, category and type ID planes, Cryptomatte layers, and lighting AOVs (direct and indirect diffuse and specular, transmission, emission, sun and sky groups, albedo, depth, N, P).

- **Textured streets and a new HUD**: lane lines, stop lines, crosswalks and arrows are painted by the road material over baked textures (no marking geometry);
  the Interactive Mode has one heads-up display with a tool rail and the keys Q W E R T Y U I O P A S D.

- **Blueprint**: plan a city on a map, buildings first: boundary, districts, roads, lakes and parks, buildings, cameras, assets, publish.
  A converted city is a full Blueprint (add boundaries and fill, cut parts out), roads can be drawn freehand or as Bezier curves, and the
  window has five colour styles.
- **Interactive Mode**: draw roads, paint districts and density, stamp buildings, edit a building, all in the viewport.
- **Density and Variation**: Density from 0 to 3 for the whole city and per district; random or fixed heights per district;
  turned buildings that stay inside their lot; scale and rotation variation for trees, furniture, vehicles, people and lights.
- **Asset Library**: your USD buildings with one category and one type each, deployed onto the city with *Match* or *Refill*, or dragged onto a building.
- **Map window**: search a place, drag a rectangle (up to 25 km a side, with a Detail Area for big maps), get its streets, buildings, parks and water from OpenStreetMap.
- **Lookdev and Atmosphere**: day, dusk, night, haze, clay and a zone plan; volumetric smog, fog and clouds; a master switch to use your own lights.
- **Light to use**: level of detail by size on screen, viewport proxies, merged instancers, tile caches.

Every tab, tool and parameter is in [docs/REFERENCE.md](docs/REFERENCE.md); what each release added is in [docs/CHANGELOG.md](docs/CHANGELOG.md).

## Install

Requires Houdini 22. Tested with Houdini 22.0.368. The installer and updater target Houdini 22.x.

**From a clone** (the Update button then pulls with git):

```powershell
git clone https://github.com/abdulkarimnoah01/metropolaris-city.git
cd metropolaris-city
$p = "$env:USERPROFILE\Documents\houdini22.0\packages"; New-Item -Force -ItemType Directory $p | Out-Null
'{"hpath": "' + ((Get-Location).Path -replace '\\','/') + '"}' | Set-Content "$p\metropolaris.json"
```

This puts the repository on Houdini's path, so `otls/` loads.

**From a release:** unpack `Metropolaris-<version>.zip` from the Releases page and run *Install Metropolaris.cmd*. It writes the same
kind of package and adds a **Metropolaris** menu.

Restart Houdini, open a Solaris network, press Tab and type *Metropolaris*.

## Try it

Open any scene in [`h22/`](h22) (Houdini 22). Select `/stage/Metropolaris` and open its tabs. Start with:

| Scene | What it shows |
|---|---|
| [`metropolaris_manhattan_live_v004.hip`](h22/metropolaris_manhattan_live_v004.hip) | Midtown street benchmark with moving traffic, crowds and paving |
| [`metropolaris_manhattan.hip`](h22/metropolaris_manhattan.hip) | lower and mid Manhattan, 21,263 buildings |
| [`metropolaris_variation.hip`](h22/metropolaris_variation.hip) | Density above 1, random skyscraper heights, turned blocks, varied trees, ads at 0.6, dusk |
| [`metropolaris_blueprint.hip`](h22/metropolaris_blueprint.hip) | a master plan drawn on the Blueprint map |
| [`metropolaris_atmosphere.hip`](h22/metropolaris_atmosphere.hip) | industrial smog at dusk, an animated shot |

The scenes are listed in [h22/README.md](h22/README.md).

## Repository layout

```
otls/            Houdini 22 City and Building HDAs, including earlier releases
h22/             Houdini 22 scenes (the installer also includes demos/ for older paths)
tests/           crowd, Midtown and release checks
textures/        street and grass textures
src/             the generator (metropolaris.py), the Library and Map panels, the viewport state, the updater
tools/           build scripts for the HDAs and the release, the Manhattan tools
buildings/       generated USD buildings used by the demos (manhattan, houses, industry)
assets/          tagged demo assets and CSV files
fixtures/        plans as GeoJSON (Manhattan, Dotonbori, a district fixture)
rules/           a rule preset
docs/            reference, Manhattan, plan schema, design decisions, version history
installer/       the release installer and the Metropolaris menu
```

## Build from source

Edit `src/` and run `hython tools/build_metropolaris.py` and `hython tools/build_building.py`; never edit an HDA by hand
(see [docs/REFERENCE.md](docs/REFERENCE.md#build-from-source)). Non-obvious findings are in [docs/DECISIONS.md](docs/DECISIONS.md).

## Credits and data

- Street, park, water and building data in `fixtures/` comes from [OpenStreetMap](https://www.openstreetmap.org/copyright), © OpenStreetMap contributors, ODbL.
- The KitBash3D Manhattan kit seen in the picture is a paid product of KitBash3D and is not part of this repository.
- Houdini, Solaris and Karma are products of SideFX; this project needs a Houdini license.

## License

[MIT](LICENSE).
