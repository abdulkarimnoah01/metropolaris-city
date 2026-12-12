# Demo scenes

Houdini 22 scenes, each with the city node at `/stage/Metropolaris` (or `/stage/city`). They find the HDAs through the
package described in the [README](../README.md#install), and the buildings, fixtures and assets one folder up (`$HIP/../`).
Scenes write their caches to `demos/cache/`, which git ignores.

| Scene | What it shows |
|---|---|
| `metropolaris_streets.hip` | Wet asphalt, worn crossings, parking bays and Standard traffic. Display Metropolaris_Sidewalks and use Karma for paving detail. |
| `metropolaris_traffic.hip` | Standard traffic, a 12-second shot with 199 moving cars, parking, signals and queues. Press J to change modes. |
| `metropolaris_manhattan.hip` | lower and mid Manhattan, 21,263 buildings from the 36 generated buildings of `buildings/manhattan`; see [docs/MANHATTAN.md](../docs/MANHATTAN.md) |
| `metropolaris_variation.hip` | Density 1.5, random skyscraper heights, turned residential blocks, varied trees, ads at 0.6, dusk (the Variation tab) |
| `metropolaris_blueprint.hip` | a master plan on the Blueprint map: cells, areas, a custom shape, districts, roads, a lake, parks, building edits, cameras |
| `metropolaris_blueprint_expanded.hip` | 1.34: a converted grid city with an area added beside it, a cut taking a block and its streets, a Bezier highway, Blueprint Blue style |
| `metropolaris_markings.hip` | 1.35: textured streets, lane lines, stop lines, crosswalks and arrows painted by the road material, no marking geometry |
| `metropolaris_shores.hip` | 1.36: a Blueprint city with a sand-beach shore on its south side, a stack interchange, a 9 m bridge and a few Demolish edits |
| `metropolaris_rails.hip` | 1.36: Railway roads (ballast bed, rails, sleepers): a double-track main line and a branch |
| `metropolaris_publish.hip` | 1.36: a city with Building Bank buildings, published (relative paths, proxies and full models) and rendered with ID AOVs and Cryptomatte |
| `metropolaris_aov.hip` | 1.36: lighting AOVs, ID AOVs and Cryptomatte at dusk, with Karma Render Settings and a USD Render ROP so the Karma viewport lists every plane |
| `metropolaris_vegetation.hip` | 1.38: a street grid with two drawn green areas and no park group yet; press G (Vegetation tool), Shift+click a park, then Scatter Selected on the Vegetation & Parks section |
| `metropolaris_keyzones.hip` | 1.39: a 1.2 km street grid with two Key Zones, Hero Street (Replace overlap) and Back Alley (with a hole); press K (Key Zone tool), click a zone, and edit its layers in the Key Zones HUD. The layers use the built-in stand-in until Library assets are deployed |
| `metropolaris_build.hip` | the Blueprint's Build stage: palettes, populate, art direction, dressing |
| `metropolaris_waterfront.hip` | a waterfront block with a pinned shop at dusk, ready to publish, widen the avenue and republish |
| `metropolaris_atmosphere.hip` | industrial smog at dusk, an animated shot |
| `metropolaris_convert.hip` | Convert To Blueprint on an OpenStreetMap plan of Dotonbori |
| `metropolaris_deploy.hip` | Deploy: Library assets matched to the buildings |
| `metropolaris_direct.hip` | Deploy Asset by dragging a Library asset onto a building |
| `metropolaris_city.hip` | the built-in demo plan |
| `metropolaris_showcase.hip` | buildings made with the Building HDA in a city |
| `metropolaris_sopplan.hip` | a plan drawn as SOP curves |
| `metropolaris_dotonbori.hip` | a study of Dotonbori, Osaka, from OpenStreetMap |
| `metropolaris_bank.hip` | the Building Bank: houses and industry from the Building HDA |
| `metropolaris_tags.hip` | tagged assets placed by their tags |
| `metropolaris_tiles.hip` | the same city at 250, 500 and 1000 m tiles |
| `metropolaris_lod.hip` | level of detail by distance |
| `metropolaris_polygon.hip` | a hexagon-shaped city with 12 spokes |
| `metropolaris_roads.hip` | Road Draw: a diagonal avenue, a bypass and a service lane on a grid |
| `metropolaris_districtpaint.hip` | an empty grid city for District Paint (Districts tab) |
| `metropolaris_stamps.hip` | Building Stamp: a landmark tower, setback towers and a factory |
| `metropolaris_styles.hip` | Architecture Paint: a Paris quarter, a Tokyo strip and a Gulf corner on a Manhattan grid |
| `metropolaris_overrides.hip` | Override and rule presets: the Downtown preset with taller commercial rules |
| `metropolaris_terrain.hip` | Terrain Sculpt: a hill, a terraced slope and a lake basin |
