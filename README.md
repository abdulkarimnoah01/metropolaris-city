<p align="center"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/metropolaris_logo_dark.png">
  <img src="docs/images/metropolaris_logo.png" alt="Metropolaris - Procedural City System" width="320">
</picture></p>

# Metropolaris

Procedural cities for Houdini Solaris. Two digital assets, one USD city: streets, districts, parcels, buildings, street
life, lighting and atmosphere, planned on a map or drawn in the viewport, from a street grid or from real OpenStreetMap data.

![Midtown Manhattan from the air, the Empire State Building in the centre](docs/images/manhattan_hero.webp)

*Lower and mid Manhattan, 21,263 buildings, rendered in Karma from one Solaris scene.*
*Buildings: the KitBash3D Manhattan kit (not included). The streets, parks, districts and the 36 extra buildings are generated.*

## Case study: Manhattan

The Battery to 120th Street, from OpenStreetMap, built with the city HDA and native Solaris nodes only (no Python LOP in the scene).

| | |
|---|---|
| Buildings | 21,263, every one visible, 0 placeholders |
| Landmarks | 7 at their real sites (Empire State Building at 431 m, Grand Central, Madison Square Garden, the Met, ...) |
| Park trees | 93,315 |
| Render, from the aerial camera | 865 M triangles instead of 9,649 M for the full models, the kit's textures still show |
| Viewport | 2.5 M triangles for the buildings (the full kit would be 24.7 M) |
| Cook | about 30 s once the level-of-detail files exist; 9 to 14 s for a massing or street edit |

- **Run it without the kit:** [`demos/metropolaris_manhattan.hip`](demos/metropolaris_manhattan.hip) is the same plan and the same
  districts with the 36 generated pre-war buildings in [`buildings/manhattan`](buildings/manhattan): 21,263 buildings,
  1.4 M viewport triangles.
- **The method and the measurements:** [docs/MANHATTAN_CASE_STUDY.md](docs/MANHATTAN_CASE_STUDY.md).
- **Build it yourself, step by step** (plan from OpenStreetMap, the kit as a tagged library, the scene): [docs/MANHATTAN.md](docs/MANHATTAN.md).

## What is inside

- **Metropolaris City** (`metropolaris::city::1.41`, Solaris LOP): a tiled USD city from a street pattern, drawn curves, a
  GeoJSON file or a Blueprint. Terrain, zoning, parcels, buildings, street dressing, utilities, lookdev, atmosphere, camera
  culling and level of detail, versioned publishes.
- **Metropolaris Building** (`metropolaris::building::1.41`, SOP): a detailed building from native SOP nodes and one VEX
  wrangle, exported as a USD model for the city's Asset Library.

Highlights of version 1.41

- **Street surfaces** add lane-aware tyre tracks, cracked paint, oil stains and reflective puddles. Use Dressing to adjust the finish or supply a scanned asphalt folder. Parallel parking marks follow the 6.5 m vehicle spacing.
- **Detailed sidewalks** in the [Houdini 22 streets demo](demos/metropolaris_streets.hip) add beveled slabs, segmented curbs, tactile panels, covers and grates. The scene includes its pavement layout and procedural materials. [Street controls and layout changes](docs/REFERENCE.md#streets-in-141)

- **Traffic** adds native Off, Lite and Standard modes. Open Traffic in the parameter pane or press J in the interactive viewport. Lite follows connected lanes. Standard adds following distances, queues at red lights, acceleration, braking and merge reservations. Existing vehicle placements supply the IDs and Library prototypes. Parked cars stay at the curb.
- **Street dimensions** follow the travel and parking lanes. A default residential street is 11 m wide, with two 3.25 m moving lanes and a 2.25 m parking strip on either side. A primary street is 13 m wide with four moving lanes. Explicit widths take precedence. Wider streets affect setbacks when an old plan is regenerated with 1.40.
- **Shot playback** uses shared USD PointInstancers and sampled transforms. Set the shot frames, cruise speed, route seed and signal phase in Traffic. A Shot Cache Folder enables disk reuse. Standard starts from the existing scatter and holds its endpoint poses outside the shot range. Open the 12-second example in [the traffic demo](demos/metropolaris_traffic.hip).
- **Key Zones**: a place you dress at high detail. Pick the area (polygon, freehand, exclusion holes, paint masks), give it layers of Library assets
  or flat decals (paint, stains, cracks) on a target surface (sidewalk, road, curb, facade, rooftop, entrance, terrain, intersection, railway) in a
  mode (scatter, surface, brush, mask, line); zones overlap by Add, Replace or Exclude and a higher Priority wins. Save Zone, templates and camera rules.
- **Section HUDs**: a switch (Plan / Layout, Key Zones, Vegetation, Atmosphere, Traffic) sits on top of the viewport in every tool. Key Zones and Vegetation
  have their own tool bar, inspector and asset picker (Library or the Solaris Asset Gallery); Atmosphere shows the Emitter tool for now. The Plan rail no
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

Needs Houdini 22.0.368 (Houdini 20.5.445 has its own build in `h20.5/otls`). No other dependencies: numpy and pxr come with Houdini.

**From a clone** (the Update button then pulls with git):

```powershell
git clone https://github.com/abdulkarimnoah01/metropolaris-city.git
cd metropolaris-city
$p = "$env:USERPROFILE\Documents\houdini22.0\packages"; New-Item -Force -ItemType Directory $p | Out-Null
'{"hpath": "' + ((Get-Location).Path -replace '\\','/') + '"}' | Set-Content "$p\metropolaris.json"
```

This puts the repository on Houdini's path, so `otls/` loads. For Houdini 20.5 use `houdini20.5\packages` and add `/h20.5` to the path.

**From a release:** unpack `Metropolaris-<version>.zip` from the Releases page and run *Install Metropolaris.cmd*. It writes the same
kind of package and adds a **Metropolaris** menu.

Restart Houdini, open a Solaris network, press Tab and type *Metropolaris*.

## Try it

Open any scene in [`demos/`](demos) (Houdini 22). Select `/stage/Metropolaris` and open its tabs. Start with:

| Scene | What it shows |
|---|---|
| [`metropolaris_manhattan.hip`](demos/metropolaris_manhattan.hip) | lower and mid Manhattan, 21,263 buildings |
| [`metropolaris_variation.hip`](demos/metropolaris_variation.hip) | Density above 1, random skyscraper heights, turned blocks, varied trees, ads at 0.6, dusk |
| [`metropolaris_blueprint.hip`](demos/metropolaris_blueprint.hip) | a master plan drawn on the Blueprint map |
| [`metropolaris_atmosphere.hip`](demos/metropolaris_atmosphere.hip) | industrial smog at dusk, an animated shot |

The scenes are listed in [demos/README.md](demos/README.md).

## Repository layout

```
otls/            the two HDAs of the current version (Houdini 22); h20.5/otls/ for Houdini 20.5
demos/           the demo scenes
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
