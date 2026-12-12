# Metropolaris reference

Every feature, tab and tool of the two assets. Start with the [README](../README.md); the Manhattan case study is in [MANHATTAN_CASE_STUDY.md](MANHATTAN_CASE_STUDY.md).


## Streets in 1.41

On the City node, open **Dressing** and enable **Sidewalks & Markings**. Use Karma to see the MaterialX surface. **Viewport Paint** draws simplified proxy stripes for layout.

| Control | Effect |
| --- | --- |
| Asphalt Surface | Empty uses the supplied asphalt. Select a local scanned surface folder for albedo, roughness, normal and ambient occlusion. The material repeats a scan over 3 m. |
| Paint Wear | 0 keeps the lines intact. The default 0.45 chips the paint. Higher values leave fragments. |
| Cracks and Stains | Controls fractures, oil darkening and changes to roughness. |
| Wheel Tracks | Controls paired tyre paths per travel lane and additional abrasion where tyres cross paint. |
| Wetness | Try 0 for dry roads or 0.56 for wet patches. Low areas collect reflective water first. |

Parallel parking limits sit halfway between the 6.5 m vehicle positions. Paint uses the street lane profile. Asphalt and water use world coordinates so adjacent ribbons share the same pattern.

Open `demos/metropolaris_streets.hip` in Houdini 22. The separate **Metropolaris_Sidewalks** Python LOP reads the ground streets from its City input. The included layout opens with the supplied materials. Use Proxy purpose for the viewport and Render purpose for beveled paving, rounded corners and tactile studs. The detailed layout supports level streets.

After changing the layout, the node falls back to City sidewalks. To regenerate detailed paving, set **Python with Shapely 2.1** to a Python executable with Shapely 2.1 and NumPy available in isolated mode. Keep **Sidewalk Planner** pointed to the supplied `src/paving_plan.py`. The planner runs when the street geometry or sidewalk width changes. Bypass the node for the standard City result.

## Traffic

Open the Traffic section on the city node or press **J** in the Interactive viewer state. The HUD provides Off, Lite and Standard. Dressing > Vehicles controls the source population. Library assets categorized as Street Dressing / car use the same assignments during motion.

| Control | Effect |
| --- | --- |
| Simulation | Off shows the authored static dressing. Lite follows connected lanes. Standard also follows the car ahead, queues at signals, accelerates, brakes and reserves merges. |
| Cruise Speed | Target speed in km/h. Each driver gets a deterministic speed spread. |
| Signal Phase | Seconds per approach phase including amber and all-red clearance. |
| Route Seed | Changes route choices and the speed spread. |
| First / Last Frame | Shot sample interval. Playback holds the first or last pose beyond it. |
| Sample Every | Frames between USD transform samples. The solver runs at 12 ticks per second. Use a stride of 1 for close corners. |
| Shot Cache Folder | Empty keeps the latest shot in memory. Set a folder to write reusable, content-keyed USD layers. |

Travel lanes, street paint, curb parking and traffic share the carriageway profile. Explicit source widths win. Default residential streets have two 3.25 m lanes and two 2.25 m parking strips outside them. Primary streets have four travel lanes across 13 m. Sidewalks are additional width. Wider defaults change parcel setbacks when a plan is regenerated in 1.40.

The shot starts with the city's existing driving placements and stock or deployed vehicle prototypes. Parked cars keep their scatter positions. Traffic samples appear on the existing tiled or merged Vehicles instancers. Standard signal lamps appear under the city at `Traffic/Lamps`. Merged and tiled shots can both be published with subframe transform samples.


## Use it

1. Open `demos/metropolaris_city.hip` (the HDA loads from `otls/` beside it, or from the installed copy), or drop
   **Metropolaris** in `/stage`.
2. **Plan**: a new node uses *Street Grid*; grow the city with *City Size* and *Block Size*. Taller or wider
   skyline: *Architecture > Max Height* and *Skyline Radius*. *Performance > Tile Size* (demo: `demos/metropolaris_tiles.hip`, the same city at 250, 500 and 1000 m tiles with each tile
   outlined; the node comments give tiles, prims and cook times) only changes how the city is cut into
   loadable tiles, not its extent. For your own layout set *Plan* to *SOP Curves* and point *Plan Curves* at your drawn
   curves, or wire a *SOP Create* LOP holding them into the node's input (example: `demos/metropolaris_sopplan.hip`). Add a GeoJSON in *GIS File* to merge real footprints and streets, or press *Get Map From OpenStreetMap...* (1.31): search a place, drag a rectangle over the part you want and press *Download And Use This Area* (no code; up to 25 km a side since 1.35, downloaded in 2 km tiles into a folder in `maps/` beside the scene, with a Detail Area for the big ones; about 1 to 2 km needs no Detail Area). Schema: [SCHEMA.md](SCHEMA.md).
   **Convert To Blueprint** (1.32, Plan tab): a city laid out from a grid, curves or a GeoJSON file becomes a Blueprint.
   The plan's streets, footprints and zone areas are frozen into the node (`authored["site"]["plan"]`) and Plan
   switches to *Blueprint*: every building and street keeps its id, position, height and zone, old locks and edits
   still hit, and the Blueprint window opens on it. Since 1.34 steps 1 Boundary and 2 Fill stay open: a boundary drawn beside the frozen layout fills with new
   buildings (the converted ones never move) and a Cut takes parts away, see [Blueprint 1.34](#blueprint-134);
   Districts, Roads, Lakes & Parks, Buildings, Cameras, Assets, Dress, Lookdev and Publish work. The source file is not
   read again. Plan back to Street Grid / GIS File brings the original layout back (Blueprint edits made since, such as roads, lakes and building edits, stay in the node and keep applying).
   One undo step. A lake or park added afterwards removes the buildings it overlaps, as a drawn road does. Demo:
   `demos/metropolaris_convert.hip`.
2b. **Districts** (zoning, on by default for new nodes): every ground cell becomes one area type, colour-coded on
   the ground and on placeholder buildings. Automatic rings run skyscraper core > commercial > residential >
   suburban > farm, broken up by *Irregularity*, with scattered parks and clustered industry. Tune *Skyscraper
   Core*, *Suburban Ring*, *Farm Ring*, *Parks*, *Industry*; edit any colour; *Zone Seed* reshuffles areas,
   *Randomize Seeds* rolls layout, massing, dressing and zone seeds at once. Camera `/World/Cameras/Plan` is a top-down view. Paint your own areas with polygons
   (`kind=zone`, `zone=<type>`, [SCHEMA.md](SCHEMA.md)); they always win over the automatic plan.

   | Area type | Colour | Built | Height | Buildings |
   |---|---|---|---|---|
   | skyscraper | crimson | all lots | 55-100% of Max Height | kit towers, else tower boxes |
   | commercial | blue | all lots | 20-50% | kit, else setback / block boxes |
   | residential | yellow | all lots | 10-28% | kit, else block / setback boxes |
   | suburban | orange | 60%, 55% footprint | 7-10 m | houses, a few trees |
   | industrial | purple | 85% | 10-20 m | factories with chimneys |
   | park | green | none | | trees only |
   | farm | tan | 12%, 60% footprint | 5-9 m | barns |

3. **Assets > Model Library**: point it at a kit index CSV (e.g.
   `<kit folder>\Building_Index.csv`), name the kits (*Library Kits*, e.g. `SciFi`) and cap
   *Max Triangles*. Every lot gets the building whose height and footprint fit it best, scaled uniformly, front to
   the street. *Library Detail* = Bounding Boxes shows envelopes only (fastest viewport, same placement).
   Nothing fits a lot: it keeps a placeholder box (counted in `libraryFallbacks` on `/World/City`).
   Per-family **Custom Models**: add a row, pick the height family (low / mid / tall) and a USD file.
   Several rows per family are mixed per building. *Stretch To Lot* off keeps the model's proportions.
4. Edit one building (1.26: **Interactive > Edit Building**, key U in the [Interactive Mode](#interactive-mode)):
   click a building in the viewport; a handle moves, turns and scales it, or type *Move*, *Rotate Y*, *Scale* and
   *Replace Model* on the Interactive tab; *Reset Building* and *Delete Building* undo or demolish it. The building
   leaves the instancer and becomes its own prim at `<tile>/Blocks/<id>`; windows and sign follow. The edit lives in
   the authored data (`edit`), so it survives regeneration, save and reopen. Before 1.26 this was the Edits tab's
   *Hero Buildings* rows: a scene that has them gets them converted on load (*Hide* becomes demolished).
   *Enable Edits* off returns every edited building to its generated state. *Override Layer* composes a USD file (a
   shot layer) above everything. Strength: override layer > building edits > generated.
   GIS footprints are already separate prims under `Blocks/`; hide them with *Architecture > Suppress IDs*.
5. **Performance > Loaded Tiles** takes patterns such as `T_000_*`.
6. **Publish > Publish USD** writes `usd/metropolaris_root.usda`, one payload per tile in `usd/tiles/`, and
   `usd/edits.usda` holding hero transform edits (mute it to get the generated transforms back).
   Hidden heroes and model swaps are baked into the tile layers, not into `edits.usda`.

Render: `husk -R BRAY_HdKarma -o out.png usd/metropolaris_root.usda` (camera `/World/Cameras/Skyline`;
add `-c /World/Cameras/Street` for the pedestrian view).

## Blueprint

1.21. The *Blueprint* tab (first on the city node) plans a city on a paper map, buildings first. *New Blueprint City*
switches the node to Plan = *Blueprint* (painted districts, no boundary yet; it asks before it replaces authored
data); *Open Blueprint* opens the Blueprint window beside the Scene Viewer. With any other Plan the window shows one
button, *Start A Blueprint City*. The window has the steps on the left (4 Roads and 5 Lakes & Parks since 1.22), the map in the middle, the active step's
settings and a line of what it does on the right, and a status line (areas, hectares, buildings, Live Edits) at the
bottom. Middle drag pans, the wheel zooms, F fits. While planning, the viewport shows plain massing (no facades,
rooftop items, props or road detail; streets without vehicles, trees, lights, furniture or people).

- **1 Boundary**: "Click cells to add them; touching cells form one area. Free and Grid draw an area: click points,
  Enter closes. Ctrl-click removes." *Cells* adds the square under the click (Cell Size, default 100 m; it cannot change
  while cells exist), *Free* draws a polygon, *Grid* draws one snapped to the cell corners. Ctrl-click removes the cell
  under the cursor, else the drawn area or cut there. 1.34 *Cut* (see Blueprint 1.34 below) takes a part out of the city.
- **2 Fill**: "The boundary fills with buildings. Change the settings to re-roll; draw a shape to mix it in." Each cell
  is cut into a mosaic of footprints between *Smallest* and *Largest Footprint* with a *Gap* between them; *Density*
  (buildings per hectare) keeps that share and leaves the rest open ground (the sizes win: above what they allow, the
  whole mosaic is built). *Seed* re-rolls. *Draw Shape* adds a custom footprint (L, T, hexagon, ...); *Shape Mix* is
  the share of buildings that take a drawn shape, scaled and turned to fit. Every cell has its own random stream, so
  adding a cell changes only the buildings in it. Buildings with no district are plain 12-30 m blocks.
- **3 Districts**: "Pick a colour, select buildings, Apply. Colours stay on the ground when the fill changes." Click a
  building, drag a box or Alt-drag a lasso (Shift adds); *Apply* paints the 10 m ground cells under them with the
  district, which applies its full zone rules (park and farm included: a park keeps no buildings). *none* clears.
- **4 Roads** (1.22; 1.34 Mode Points / Freehand / Bezier): "Pick Highway or Road, click points, Enter finishes. Ctrl-click a road removes it; Shift-click
  selects it to set its width. Blocks a road closes re-lay into rows." Shift-click any road (drawn or of the plan),
  set *Width* and press *Apply Width* (1.25): one `road_edit`, a proposal while Live Edits is off. *Highway* is 30 m wide (four lanes, a centre divider), *Road* 12 m (two lanes). Points snap
  to road ends, junctions and streets within 10 px, or to the cell grid with *Grid Snap*; Backspace removes the last
  point, Esc cancels. The map draws each road as a simplified street (curbs, a dashed centre line; a highway's double
  divider and lane lines), the viewport as a plain street. Roads that touch join: an end within 2 m of another road's
  curb (or on its asphalt) moves onto that road's centre line, a junction. On the map roads that meet merge into one
  surface (curbs around it; at a T the through road's lines carry on and the side road's stop at its edge, at a crossing
  both stop); in the viewport the wider street's surface shows
  where two overlap. Buildings under a ground road go. A road whose two ends
  meet the boundary edge (or lie outside it) or another road closes the blocks beside it. A block whose edge is mostly
  closing road re-lays whole, in rows facing its streets, each building lined up with the road nearest to it. Any other
  road (a dead end, or one that only clips a corner or grazes a block with its end) re-lays a band of two rows each
  side. Blocks no road touches keep their Fill mosaic, and removing the last road of a block gives its
  exact mosaic back. Row buildings take their sizes, Density, Seed and Shape Mix from the Fill. The status line counts
  Demolish / Override / Lock marks whose building a road removed.
- **5 Lakes & Parks** (1.22; River and Sea 1.32): "Pick Lake or Park; drag freehand or click points, Enter finishes. Ctrl-click a lake or
  park removes it. Buildings inside go; two rows face a park." **River**: draw its line, set *Width* (default 60 m) and *Band*;
  the water follows the line, runs on 400 m past both ends (so it enters and leaves the city) and streets cross it on
  bridges; a line that bends back too sharply for its width is refused. **Sea**: draw the coast line and pick *Water Side*
  (Right or Left, looking along the way you drew it); the water reaches 6 km out past both ends and away from the shore,
  so it takes every building on its side. A river and a sea are lakes of the site: Ctrl-click removes them, Undo works.
  The map download (1.31) now brings OpenStreetMap rivers, canals, riverbank areas and the coast with it (as water).
  A *Lake* always gets a smooth shoreline; *Band* (default
  25 m) is the ring of grass and scattered trees between the water and the buildings. A *Park* keeps the corners you
  click (smoothed when drawn freehand): a lawn with clumps of trees, a low stone wall (0.6 m thick, 1 m high) with a
  row of trees inside it. *Edge*: *Street* runs a 12 m road around the park, which joins the roads it touches;
  *Sidewalk* puts the buildings right behind the wall. Every building in a lake, its band or a park goes. Around a park
  a band of two rows faces it; a park inside a block that roads close re-lays the whole block, each building facing the
  park or the road, whichever is nearer. A lake's shore counts as an edge, like the boundary: a road ending there
  closes its blocks. A road through a park cuts it and the wall follows both sides of the road; a road over a lake is a
  bridge (a deck and two parapets). Lakes and parks may run past the boundary. Removing one gives the city back exactly.
  The map draws the water blue inside its green band, a park as lawn inside a stone-coloured wall line.
1.27 retired 6 Buildings, 8 Assets, 9 Palettes and 10 Populate (described below for older scenes): the Interactive
tools (Override, Demolish, Lock, Edit Building) edit one building, the Asset Library holds the assets, the district
categories replace palettes and Deploy places them. The remaining steps are 1 Boundary, 2 Fill, 3 Districts, 4 Roads,
5 Lakes & Parks, 6 Cameras, 7 Dress, 8 Lookdev and 9 Publish; *Progress* moved to 9 Publish.
- **6 Buildings** (1.22): "Select buildings (click, box, Alt-drag lasso; Shift adds), then set their height, type or
  style, or demolish or lock them." One building selected shows its id, district, height and type and whether it is
  overridden, locked or demolished. *Apply* sets the ticked *Height* and the *Type* / *Style* that are not *auto* (the
  Manual Overrides of the Interactive Mode, the same data); *Reset* clears them. *Demolish* / *Restore* (removed
  buildings can be picked, drawn dotted); *Lock* records the building's district, height and type so later edits leave
  it as it is, *Unlock*. The map outlines overridden buildings pink and locked ones dashed. When a re-roll or a road
  no longer makes a marked building, *Forget N Marks* drops those marks (they stay inactive until then, and come back
  if the building does). Art Direct (1.23): *Asset* (an asset name, its file name without extension) swaps the
  building's asset on *Apply*; *Regenerate* gives the selected buildings a new pick and leaves every other building as
  it is; *Lock* / *Unlock* became *Pin* / *Unpin*: a pin also records the asset and the footprint, so a refill or a new
  road keeps the building where and as it was (the lots it now overlaps stay empty). A pinned building a road now runs
  over is kept and reported ("a road runs over it"; `lot_index()["conflicts"]`).
- **7 Cameras** (1.22): "Drag from where a camera stands to what it looks at. Pick Street, Rooftop or Aerial first.
  Ctrl-click a camera removes it." *Street* stands 1.7 m up and looks at 10 m, *Rooftop* 60 m and 20 m, *Aerial* 300 m
  and the ground; *Height*, *Look Height* (metres above the flat Blueprint ground) and *Focal* (mm, 36 mm film) can be
  changed before a drag. Cameras are named shot_01, shot_02, ... and built as `/World/Cameras/Shot_<name>` (the Site
  cameras of 1.21). The map draws each as a dot and its field of view out to what it looks at; the list has *Look
  Through* (puts the Scene Viewer on that camera) and *Delete*. To change a camera, delete it and drag it again.
- **8 Assets** (1.23): "Pick an asset, then its tags, the street front it takes, whether it suits a corner and where
  its door is." The list is the Asset Library (the panel above the node's parameters), with a search field. *Tags*,
  *Frontage* (metres of street front the asset takes; *its width* by default), *Corner* (it suits a corner lot: on a
  palette lot it goes first on corner lots and on no other lot, unless the palette has nothing else) and *Entrance*
  (*front*: the door faces +Z; *side*: the door is on its +X side, so the asset is turned a quarter to face the street).
  *Apply* saves the library and recooks the city. A corner lot is one a second street passes within a lot depth of.
- **9 Palettes** (1.23): "Pick a district colour, or click a street, then the tags and assets that may build there and
  a style. A street's palette wins along it." *District* picks a colour, a click on a street picks it (*Street*).
  *Tags* (Asset Library tags such as commercial, house, office) and *Assets* (file names without extension) say which
  assets may build there; *Style* sets the Region style of its buildings. *Apply* stores the palette, *Clear* removes
  it; the list shows them all. Only tagged assets carry tags (Place Tagged Assets); Bank and Model Library assets are
  named in *Assets*. Without a palette the lots pick as before (Bank, library, tags).
- **10 Populate** (1.23): "Click a building to see why it has its asset." A palette lot takes the asset of its
  palette that fits its footprint and height best (the same fit as the Model Library: a uniform scale kept near 1); with
  *Fill Unfitted Lots* on, the closest proportions are stretched to the lot. A lot no palette asset fits keeps its
  placeholder block, is hatched red on the map, counted in the status line and listed here with the reason ("no
  commercial asset fits a 32 m wide, 25 m deep, 40 m tall lot (assets 10-20 m wide)"). The explanation comes from the
  build itself (`explain_lot(root, id)`), so it is what was built. *Progress* sets a district colour's progress
  (planned, massing, populated, art directed, dressed, lookdev, final) in the Blueprint state; the Blueprint tab's
  read-out lists it, and it travels with the publish.
- **11 Dress** (1.23): "Pick a layer, then drag on the map: Erase thins it there, Paint brings it back." One layer at a
  time (Street Lights, Street Trees, Furniture, Vehicles, Pedestrians, Promenade): *On*, its *Spacing* or *Density*,
  and *Curb Offset* (metres the lights, trees, hydrants and bins step back from the curb). The brush (*Erase* /
  *Paint*, *Radius*, *Falloff*) paints the layer's weights on the 10 m cells, drawn purple on the map (darker = fewer
  items); a drag is one edit; *Clear Layer* drops them. A weight only removes items, by a stable draw per item, so
  nothing else moves. *Promenade* (new, Dressing tab: *Promenade*, *Promenade Spacing*) runs along every water edge: a
  railing at the water, lamps with their arm over the water, benches facing it; nothing stands on a road. Dressing
  shows with *Detail* = *Built*.
- **12 Lookdev** (1.24): "Pick the light, then occupancy and wear for a district colour or the selected buildings."
  *Light* (Day, Dusk, Night, Haze, Clay, Zone Plan) sets the `look` parm. *Occupancy* (lit windows, 0-1) and *Wear*
  (grime, 0-3) apply to a district colour or the selected buildings; a building's own values win over its district's.
  *Locate* takes a prim path from a viewport or Karma render pick (`/World/.../Instancer[12]`) and selects that
  building on the map, or opens 11 Dress on the dressing layer.
- **13 Publish** (1.25): "Publish writes the next version to the Publish Folder and checks it in a clean stage."
  *Name* (the node name by default), *City* / *District* / *Shot* (the tiles holding a district's lots, or the tiles
  a Site camera's view reaches within 2 km), and *Publish*: `<Publish Folder>/<name>/v001`, `v002`, ... each with
  `metropolaris_root.usda`, the tiles and `manifest.json` (Blueprint revision, progress per district, a hash per tile,
  the tiles changed since the last version, assets and missing ones, material bindings, prim counts, `ok` and the
  problems). A publish is refused while proposals wait. With Live Edits off, *Changes* lists the parcels the pending
  proposals add, remove or move, per district, and the map cross-hatches them; *Conflicts* lists pinned buildings a
  road runs over: *Move* pushes the footprint clear of the road, *Shrink* scales it about its centre (refused under a
  quarter of its size), *Release* unpins it; each is a Blueprint edit. Accepting proposals that change a district's
  parcels drops its progress one step and marks it *to review* until its progress is set again.
- **Detail** (1.23, beside Live Edits; *Detail* on the Blueprint tab): *Planning* shows plain massing and light streets
  while you plan; *Built* cooks the same plan with the Look settings (facades or assets, rooftop items, props, street
  dressing and life). The plan (the lots) is the same in both.
- **Live Edits** on: every edit is applied at once (one undo step). Off: edits wait as dashed proposals, previewed in
  the viewport, until *Accept* (the selected ones, or all) or *Reject*.
- An Inspect click in the viewport selects the building on the map, and a pick on the map gives it its selection box
  in the Interactive Mode.
- What the Blueprint plans is authored data (`authored`: `site` cells, cell size, areas, shapes; `zones`); its
  workflow state (revision, pending proposals) is the `blueprint` parm; drawn roads are `roads` (1.22). Lakes and
  parks, per-building edits and cameras come in later pieces (the data for site water, protected areas, entries, cameras and drawn roads is kept).

## Interactive Mode
1.14. Select the city node, move the mouse into the viewport and press Enter: the viewer state *Metropolaris Interactive*
takes over the viewport and its HUD lists the keys. Twelve tools (also *Interactive > Tool*, which shows the
active tool's settings; 1.26 removed A Architecture Paint and T Terrain Sculpt, described below for older scenes:
what they painted keeps building, and `authored_paint_style` / `authored_sculpt` still write it):

- **E Edit Building** (1.26): click a building to select it (also selected on the Blueprint map); the xform handle
  moves, turns (about Y) and scales it (uniformly: the axis dragged decides). The Interactive tab's *Move*, *Rotate
  Y*, *Scale* and *Replace Model* fields follow the handle and edit it too; *Reset Building* and *Delete Building*
  (demolish). A drag writes once, on release: one undo step. Edited buildings are picked where they stand.

- **Q Inspect**: the HUD names the building under the mouse (ID, zone, family, height, tile, locked or demolished); a
  click selects it and prints the same line.
- **Z Zone Paint**: drag to paint the zone (1 - 7 chooses skyscraper ... farm, or *Paint Zone*); Ctrl + drag erases
  back to the procedural zone. Painted zones win over automatic zoning and the painted areas of the plan; they need
  *Districts > Zoning* Automatic or Painted.
- **N District Paint** (1.31, replaces District Draw): set *Districts > District Paint* (Paint Zone, Pick = Whole Street
  Block or Single Building) and press *Start District Paint*, or press E in the Interactive Mode. Click or drag over the
  laid-out buildings: each building (or its whole street block) gives its zone cells to the Paint Zone (1 - 7 chooses
  it). Ctrl + click clears them. Districts drawn with the old District Draw in saved scenes still build. Needs
  *Districts > Zoning* Automatic or Painted.
- **D Density Paint** (1.16): drag to multiply the share of lots built under the brush (and, up to the whole lot, the
  share a building covers) by 1 + *Brush Strength*, once per stroke; Ctrl + drag divides, Shift + drag resets. Fewer
  lots means more yards and gardens; a zone that builds every lot (skyscraper, commercial) can only lose buildings.
  Needs zoning, like District Paint. Locked buildings are kept.
- **G Regional Regenerate** (1.16): click or drag: the buildings under the brush are drawn again (built or left empty,
  height, family), each stroke a new variation, while the rest of the city stays as it is. Ctrl + drag goes back to
  the original buildings. Locked buildings are kept. Zones, roads and lots do not move.
- **B Building Stamp** (1.17): a ghost box follows the mouse; a click places the building. *Stamp Source*: a
  *Procedural Building* (*Stamp Type* tower ... barn, *Width*, *Depth*, *Height*; its zone follows the type) or a *USD
  Model* (*Stamp Models*: a file, a folder or a pattern such as `$HIP/buildings/gen_*.usd`; *Model Pick* random or
  sequential; *Model Size* is the footprint, the height keeps the model's proportions). With *Align To Street* the
  stamp turns its front (a model's +Z, the tick on the ghost) to the nearest street and stands at the sidewalk edge;
  *Stamp Rotation* is added. The ghost is green when free, red where it would cross a street, another stamp or a
  locked building (the click is refused), orange with *Allow Overlap*. Ctrl + mousewheel rotates 15 degrees, Shift +
  mousewheel scales, Ctrl + click deletes a stamped building. The lots a stamp covers stay empty; nothing else moves.
  A stamp is its own prim at `<tile>/Blocks/as_###`, like a hero building.
- **Deploy Asset by drag** (1.32): select a building in the Asset Library panel (thumbnail or name) and drag it into
  the viewport. The building under the cursor gets a green box; drop, and the asset replaces it. The asset keeps its
  own proportions, stands centred on the lot with its +Z front to the street, and is shrunk evenly when it is wider or
  deeper than the lot (never enlarged, never stretched). Dropping on empty ground does nothing. With several assets
  selected, the first one is dropped. One undo step per drop (Ctrl + Z). The choice is the building's Edit Building
  record (`model` + `fit: keep`), so Edit Building's move, turn and scale still apply on top, Reset clears it, and
  Deploy Match and Refill never overwrite it. A file that is gone keeps the box (the prompt says so). Works on any
  plan, in the perspective viewport (the drag starts the Interactive Mode if it is not on). Demo:
  `demos/metropolaris_direct.hip`.
  GIS / GeoJSON footprints are buildings like any other: the Blueprint map draws them and every tool reaches them.
- **A Architecture Paint** (1.17): drag to paint an architectural style, one of the *Region* presets (*Paint Style*,
  1 - 5 chooses it); Ctrl + drag erases back to the node's *Region*. A building whose lot centre is painted takes that
  style's wall, trim and roof colours, facade grammar (floor height, glass, fins, balconies, shopfronts), regional
  pieces (mansards, blade signs, air conditioners, water tanks), rooftop units, zone heights and families (Paris: 17 -
  24 m blocks) and weathering age. Lot sizes, streets and street-level dressing keep the node's Region. Works with
  zoning on or off. Inspect shows a building's painted style.
- **O Override** (1.18): click or drag over buildings to give each the *Override* values: *Height* (metres; the HUD
  shows the floors at *Level Height*), *Override Type* (block ... barn: the massing) and *Override Style* (a Region
  preset, as Architecture Paint gives an area); *Keep Generated* (or *Override Height* off) leaves that value to the
  generator. Overridden buildings show orange boxes. Ctrl + click or drag clears the overrides, Shift + click copies a
  building's height, type and style into the *Override* parameters. Locked buildings keep their recorded values and
  stamps are edited in Building Stamp: both are left out (the prompt says so). An override wins over the zone, height
  paint, regeneration and the seeds; lots do not move.
- **T Terrain Sculpt** (1.19): drag to shape the ground (1 - 5 chooses *Sculpt*; its settings are in *Terrain >
  Terrain Sculpt*): *Raise* / *Lower* by
  *Sculpt Amount* metres in the middle of the brush, *Flatten* to the height where the stroke started, *Smooth*, and
  *Terrace* into steps of *Terrace Step* metres. Ctrl swaps Raise and Lower, Shift + drag resets to the generated
  terrain, Ctrl + mousewheel scales the amount. Each stroke changes a 10 m cell once (-150 to +400 m). The offsets are
  added to the *Terrain* relief (on its own with Relief 0); roads, sidewalks, parks and buildings follow, and with
  *Water* on, lots whose ground lies below *Level* (metres above y = 0) stay empty, so a basin dug below it becomes a
  lake. Lots and streets do not move. Raised cells show orange points, lowered ones blue.
- **H Height Paint**: drag to multiply the height of the buildings under the brush by 1 + *Brush Strength* (once per
  stroke, so the speed of the mouse does not matter); Ctrl + drag divides, Shift + drag resets.
- **X Demolish**: click or drag over buildings to remove them (their lot stays, so neighbours do not move); demolished
  footprints show red, and a click on one restores it.
- **L Lock**: click or drag to lock buildings (blue boxes): a locked building keeps its zone, height and family when
  you repaint or change the seeds; a click on a locked building unlocks it.
- **R Road Draw** (1.15): click points to lay a road of the class in *Road Class* (primary 12 m ... service 4 m); a
  ghost shows its width. Clicks snap to street ends and junctions, then to the nearest point of a street, within *Snap
  Distance*; Shift snaps the direction to 15 degree steps. Enter builds the road, Backspace removes the last point, Esc
  drops them. Every crossing with an existing street becomes a junction, and the buildings move out of the new
  corridor. Ctrl + click a street to delete it: a drawn road is removed, a street of the plan is suppressed (kept in
  the data, so a reseed does not bring it back).

Shift / Ctrl + mousewheel (or [ ] and - =) change the brush radius and strength; Esc cancels a stroke. Each stroke or
click writes *Edits > Authored City Data* once, as one undo step (Ctrl+Z), and only the buildings are generated again:
ground, roads and street life come from the tile cache. The brush settings are read by no node, so changing them never
cooks. A drawn or deleted road also rebuilds the streets and street life, as a change of the plan does. The data is JSON (zones, density and height
factors, regenerated variations and ground offsets per 10 m cell, districts, demolished and locked building IDs, drawn roads and deleted streets, stamps and overrides); *Clear Authored
Data* forgets it. The brushes paint on the ground: the plane y = 0, or since 1.19 the terrain (relief plus sculpt). The
keys are Houdini hotkeys (Hotkey Editor, *metropolaris_city_1_16*: one context per version; 1.14 uses *metropolaris_city*). The pure API reads the same data: `build(stage, feats,
dict(authored=text))`, with `authored_paint_zone`, `authored_paint_height`, `authored_paint_density`, `authored_set`,
`authored_add_road`, `authored_remove_road`, `authored_add_district`, `authored_remove_district`, `authored_paint_reseed`,
`authored_override`, `authored_sculpt` and `lot_index` in `src/metropolaris.py`.

## Blueprint 1.34
- **A converted city is a full Blueprint.** Boundary and Fill stay open after Convert To Blueprint. Draw cells, a Free or Grid area
  beside the frozen layout and it fills with new buildings; the converted buildings, districts and streets stay exactly where they
  were. **Cut** (step 1, next to Cells / Free / Grid): click points, Enter takes that part out of the city, buildings whose centre
  is inside go; tick **Also Cut Streets** and the streets inside go too, clipped at the cut's edge. Ctrl-click a cut removes it.
- **Roads: Points, Freehand, Bezier** (step 4 Mode). Freehand: drag a stroke, it is simplified and smoothed. Bezier: click an anchor,
  drag to pull its handle (the other side mirrors it), Enter commits the curve. Highway and Road apply to all three; the road stays
  an ordinary polyline (at most 400 points), so Width, Remove and every other edit work on it.
- **Asset Library, several assets at once.** Select rows (or tiles); the Category and Type menus above the table set every selected
  asset (the Type menu lists the types all of them allow).
- **Styles.** Style menu at the bottom of the window: Classic, Blueprint Blue, Charcoal, Midnight, Neon. It changes the window only
  (`bp_style`; nothing cooks). A small colour legend sits under the map.
- **A steadier window.** A redraw keeps your zoom and pan, the view is remembered for each city node, and the north arrow and
  scale bar are gone.

## HUD, big maps and textured streets (1.35)
Demo `demos/metropolaris_markings.hip`.

- **Interactive HUD.** One overlay replaces the old text block: a rail of the thirteen tools (the active one lit), the active
  tool's name, a card with its settings and one-line hint, the edit counter, and an *i* button that folds the key hints. Shift+F1
  hides it. The keys now run along the keyboard: **Q** Inspect, **W** Zoning, **E** Districts, **R** Density, **T** Road,
  **Y** Height, **U** Building, **I** Override, **O** Stamp, **P** Lock, **A** Demolish, **S** Regenerate, **D** Emitter. The key
  letters written in the Interactive Mode section below are the pre-1.35 ones.
- **Big maps.** *Get Map From OpenStreetMap* downloads a selection up to 25 km a side (a whole 20 km city): the area is cut into 2 km tiles,
  fetched on a background thread with a progress bar and a Cancel button, and saved as a folder `maps/<name>_<hash>/` (`index.json`
  + one GeoJSON per tile) that *GIS File* accepts. Re-downloading the same box reuses the finished tiles. A map over about 1 km a
  side asks for a **Detail Area** (the green rectangle in the window, `detail_on`, `detail_x0/z0/x1/z1`, limit `detail_limit`, about
  20 000 buildings): inside it the generator builds everything; outside it draws one proxy box per building and the streets
  (`/World/City/Far/T_i_j/{Boxes,Roads}`), lined up with the detailed part.
- **Textured streets.** The streets carry no marking geometry any more (`Transport/Markings` and the stripe layer are gone). Each
  street ribbon has `st` (metres along and across) and per-span `mk_d` / `mk_f` primvars, and the MaterialX road material
  (`Looks/road`, Karma) paints the lane dividers, centre and edge lines, stop lines, crosswalks and lane arrows from them over
  baked asphalt, sidewalk and wear textures (`textures/street/`, made by `tools/build_street_textures.py` with COP VEX and shipped in
  the release). *Sidewalks & Markings* switches the paint, **Paint Wear** (`road_wear`, look only: no recook of the tiles) fades and
  cracks it. The viewport uses lightweight proxy stripes. Karma shades the detailed paint.

## Key Zones (1.39)
Demo `demos/metropolaris_keyzones.hip`. A Key Zone is a place you dress at high detail: you pick the area, give it dressing layers of Library
assets (and ground decals), and the zone keeps them apart from the city's own street dressing.

- **Section Key Zones** (before Vegetation & Parks): **Zones** (Add Zone, the list of zones, each with On, Type, Detail, Overlap, Priority,
  Falloff, Saved, Locked and its Layers), **Master**, **Files**, **Templates** and **Rules**. Add Zone starts a zone with the layer stack of
  the New Zone Type (Hero Street, Back Alley, Commercial, Rooftop, Industrial, Public Space, Construction, Custom); the zone keeps no link to it.
- **Key Zone tool** (Interactive tab, key K). Select Zone (click inside it); Polygon or Freehand Boundary (click corners and Enter, or drag a
  ring; Shift adds a second ring; with no zone selected the ring makes a new zone); Exclusion Hole; Paint Mask (the selected layer; Ctrl erases;
  `[` `]` change the radius); Stamp Item; Erase Item. Every edit is one undo step; edits are kept by instance id, so a new seed or a
  neighbouring change does not move what you placed.
- **Layers.** Each layer is `asset` (Library models) or `decal` (a flat picture of paint, stains, cracks lifted 1.5 cm over a flat surface),
  with a target (sidewalk, road, curb, facade, rooftop, entrance, terrain, intersection, railway) and a mode: *Procedural*, *Surface*, *Brush*
  (only where painted), *Mask* (procedural thinned by the paint) or *Line* (along the edge of the surface). Density or Count, Spacing, Clump,
  Jitter, Scale, Random Turn / Tilt, Offset, Slope, Height range, Noise, Footprint, Priority, Seed, Budget. Assets: model names, `type:<target>`
  (the Library's *Key Zone* category, type = target) or `kind:<street kind>`; empty uses the built-in stand-in. A layer is a street layer
  `kz:<zone>:<layer>`, so Dress, Demolish, Deploy anything, Inspect and the camera LOD all work on it.
- **The Key Zones HUD.** In the Key Zone tool (K) the viewport shows a section HUD: a switch (Plan / Layout, Key Zones, Vegetation, Atmosphere), a tool bar (Select, Polygon, Freehand, Hole, Add Zone) and, once a zone is picked, a panel with one row per layer. Open a row to choose its Assets (thumbnails from the Metropolaris Library or the Solaris Asset Gallery; a gallery asset is added to the Library as a Key Zone asset and deployed), its Surface (sidewalk, road, curb, facade, rooftop, entrance, terrain, intersection, railway) and its Mode (Scatter, Stamp, Brush, Line); Settings holds spacing, density, scale, turn and seed.
- **The section switch and the Vegetation HUD.** A switch on top of the viewport (Plan / Layout, Key Zones, Vegetation, Atmosphere) is there in every tool; Plan / Layout keeps the tool rail, now without Emitter, Vegetation and Key Zone (they keep their keys D, G and K). In Vegetation the tool bar has Pick (click a green area; Shift adds, Ctrl takes it off, empty ground clears), Draw Area (drag a ring on the ground), Select All, None, Scatter Selected and Master Park. The panel shows the picked areas and their park group: a row per layer with On, Type (tree, shrub, flower, grass, rock, hedge), Assets (thumbnails from the Library's Park assets or the Solaris Asset Gallery; Use makes them Park assets of that type) and Settings (density, spacing, scale, turn, seed). Atmosphere shows the Emitter tool for now.
- **Overlap with the city.** *Add*: on top of the city. *Replace*: the city's items of the layers' targets inside the zone are taken out.
  *Exclude*: every city asset in it is taken out. A higher Priority zone also clears the lower ones.
- **Master.** *Master On* gives every zone one Density, Scale and Seed multiplier; a zone can keep its own value (Local) or lock it, as Park Areas do.
- **Save Zone.** Writes the dressed layers to the Cache Folder; *Saved* loads them without scattering. The zone says when the layers or the city
  changed since. *Regenerate* adds 1 to every layer's seed.
- **Templates and Rules.** *Promote Layer / Zone To Template* writes `<Folder>/<name>_v###.json` (settings only: never boundary, masks or edits);
  *Apply Template* (or *Preview Template*) gives another zone an independent copy. **Rules** apply a template to every Site camera (a zone made
  from the ground each camera sees over the playbar's frames, refreshed when the camera moves), one camera, or every zone of a type; a Locked zone stays.
- **Decals** read a folder of maps per set (albedo, opacity, roughness, normal; the same reader as the lawn) from the Decal Folder; the Detail menu
  picks the map size (City 1K, Mid 2K, Hero 4K). Not checked in a Karma render yet (GUI).

## Park groups, templates and sections (1.38)

- **Sections.** The parameter pane is three sections that open and close: **Plan & Layout**, **Vegetation & Parks** (Park Areas, Park Groups,
  Templates, Master Park, Lawn) and **Lookdev & Atmosphere**. A new city opens Plan & Layout.
- **Park Areas.** Lists the green areas of the last cook (Blueprint parks, park lots, park parcels) with size and group. Select in the list or in the
  viewport (Vegetation tool, key G: Shift+click or drag picks parks, Ctrl+Shift takes them off, empty ground clears). Nothing scatters until a park is
  in a group: **Scatter Selected** makes a new group of the selected parks (one *trees* layer to start with); *Remove From Group* takes them out.
- **Park Groups.** One named group per Scatter Selected, with scatter layers of its own; renaming keeps its parks, *Remove Group* deletes it and frees
  its parks, and editing one group only moves its own parks.
- **Templates.** *Promote To Template* saves a group's layers as `<Folder>/<name>.json` (default `$HIP/templates/vegetation`). *Apply Template* gives an
  independent copy group to the selected parks, or with none selected to every green area except the template's source parks.
- **Master Park.** *Scatter All Other Parks* (off by default) scatters every park in no group with its own layers.
- **Lawn from scans.** *Grass Surface* and *Moss Surface* take two surface folders (Quixel Bridge layout); the lawn mixes them in Karma (*Moss Amount*,
  *Moss Patch Size*, *Surface Size*, *Surface Resolution*). Empty: the baked grass. The scans are not shipped.

## Inspect, Deploy anything, Vegetation and the OSM Terminal (1.37)

- **Inspect tells everything.** Inspect (Interactive tab, key Q) shows, for the building under the cursor, its id, district, Asset Library category and
  type, family, height, footprint, style, the asset it got and why, its edits and its AOV ids; for a street asset or a plant its layer, category, type,
  model (and Library entry) and whether it was swapped. The card is in the Inspect field and on the HUD.
- **Deploy anything.** Drag an Asset Library asset onto any street asset or plant to swap that one item (a lamp, a tree, a bench, a shrub); drop the
  same asset again to give it back. Swaps are stored by position (`authored["swapped"]`), like Demolish. Deploy Match places Library street assets by
  kind and **Park** assets by their type: tree, shrub, flower, grass, rock or hedge.
- **Vegetation tab.** Named **Plantings**, each a stack of scatter layers: type, density per 100 m2, spacing, clearance from earlier layers, edge distance,
  clump noise, scale and turn ranges, seed. Presets City Park, Formal Garden, Meadow and Woodland; *Default Planting* dresses every park of the city. A
  higher density only adds plants and a layer never moves the plants before it. Library Park assets of the layer's type are used, else built-in proxies.
  Plants are street layers `veg:<name>` under `Dressing/Vegetation/Veg_<name>`, so Demolish, swaps, Inspect and the AOV ids reach them.
- **Vegetation tool** (Interactive tab, key G). Click or drag over parks to give them the chosen Planting (keys 1 to 9 pick it), or drag on empty ground
  to draw a new green area and plant it.
- **Realistic lawn.** Green areas get a textured grass material by default (*Grass Texture*, *Grass Tile*; look only), baked into `textures/grass/` by
  `tools/build_street_textures.py`.
- **OSM Terminal.** *Get Map From OpenStreetMap* opens a window: search a place, then select with Box, Polygon, Lasso, Brush, Paint +, Erase -, Districts
  (click the city's admin areas after *Load Districts*), Admin Areas or Real City (the city inside its real border). Shift adds, Ctrl erases. Selection
  Info shows area, perimeter, tiles and an estimated size; choose the layers (Roads, Buildings, Landuse, Water), Raw or Clean, an output folder and the
  format, and *Download Area* fetches only what lies inside the selection (streets are cut at its edge). Saved Areas and Recent places live in
  `$HIP/maps/areas.json`. The single-file and tiled maps, the Detail Area and Convert To Blueprint work as before.

## Shores, bridges, interchanges and Demolish (1.36)
- **See the street paint in the viewport.** Houdini's GL / Storm viewport does not draw the MaterialX road material, so the lane
  lines, stop lines and crossings also exist as thin proxy-purpose stripes on ground streets (`view_paint`; Karma draws the material,
  the viewport the stripes). Off with *view_paint* or *lay_roads*.
- **Boundary grows the ground.** On a converted city a boundary you draw by hand gets its own ground pads (`x_<zone>`), so the new land is
  not floating next to the plan; a cut takes its pads away.
- **Shores.** *Lakes & Parks* (Blueprint) and the Road tool's *Shore* type (viewport, Interactive tab) draw a coast by Points, Freehand or
  Bezier, optionally snapped to the grid. The sea lies on the chosen side with a 30 m sand beach (`sand` material, nothing is built on it);
  *Island* closes the ring and puts the sea all round the city. Remove one like a lake.
- **Bridges and multi-level interchanges.** The Road tool has the types Highway, Road, **Bridge** and **Interchange**. A bridge climbs at
  6 % to its Height (4 to 12 m, default 9), runs on its deck over what lies below and comes down; the deck stands on pillars. An
  interchange (Cloverleaf or Stack, one click, drag to turn it) is six roads: an upper highway on pillars, a lower highway on the
  ground and four ramps. Roads with several heights keep them in `ys`.
- **Roads by Bezier in the viewport.** The Road tool has the Modes Points, Freehand (drag a stroke) and Bezier (click an anchor, drag to
  pull its handle, Enter finishes), and *Grid Snap*, in the viewport as well as in the Blueprint.
- **Demolish takes anything.** In the viewport (Demolish, A) a click removes the building under the cursor or, when it stands in front, the
  street asset (a light, tree, car, person, furniture); the same click again brings it back. In the Blueprint the new last step
  **10 Demolish** removes a building, street asset, drawn road, lake, park, river, sea, shore or camera with one click; Shift-click brings back
  a demolished building or asset. Assets are removed by position (`authored["removed"]`), so they stay removed when the city re-rolls.
- **Rules retired.** The Rules tab is hidden (its parameters, Zone Rules and the rule presets still work in old scenes and from Python).

## Density and Variation (1.33)
- **Arch / Density tab.** Region and Build On Every Parcel are gone from the node (a scene that stores one builds as before). Density
  (0 to 3, type up to 10) is the share of lots that get a building: 1 is the city as in 1.32, 0 builds nothing, a lower value only
  removes buildings, above 1 builds every lot and divides Lot Frontage by it (never under 8 m) so a denser grid fits. Each district
  has its own Density on the Variation tab; the two multiply.
- **Variation tab.** The Group menu shows one group at a time. A district (skyscraper, commercial, residential, suburban, industrial,
  farm): Density, Height (Zone Default / Fixed / Random between Min and Max Height from the district's Seed) and Turn (each building
  turns up to this many degrees about its lot centre, then shrinks just enough to stay inside its lot and off the street; its front
  keeps facing the street side). A street layer (trees, furniture, vehicles, people, lights): Randomize, Uniform Scale or per-axis
  Scale Min / Max, Yaw, Pitch and Roll Min / Max and a Seed; Randomize off places the instances as before.
- **Lookdev master.** The toggle at the top of the Lookdev tab: Off authors no sun, sky or glowing signs and windows (colours stay), so
  your own lights rule. It never rebuilds the tiles.
- **Ads, Signs & Panels** (Dressing tab): the share of shop and facade signs kept, 0 to 1. A lower value only removes signs.
- **Asset Library.** An asset has one category (a district name, Street Dressing or Other) and one type. Each row has dropdown cells for
  both; choose one and it applies to every selected row. New category... / New type... add a label to this Library. The Move menu is gone.
- Demo: `demos/metropolaris_variation.hip`. 

## Rule presets

1.18. The *Rules* tab keeps the rules a city is generated by apart from its plan, seeds and dressing:
*Zoning* and the *Districts* amounts, *Region*, the *Lots* settings, *Min / Max Height*, *Skyline Radius*, *Road Width*,
*Sidewalk* and the *Zone Rules*.

- **Preset** + *Apply Preset*: a built-in preset. *Defaults* (the node's defaults), *Downtown* (a large core, taller
  commercial and residential blocks on parcels), *Garden Suburb* (a wide suburban ring of low homes with more trees),
  *Haussmann* (the Paris region, no towers). Parameters a preset leaves out go back to their defaults, so a preset
  always gives the same city. Undoable.
- **Rules File** + *Save Rules* / *Load Rules*: the same set as JSON (`$HIP/rules/city_rules.json` by default). Saving
  over a file of the same name raises its `version` by one; *Loaded* shows the preset or file applied last. A file
  with an unknown parameter, menu value or rule is refused before anything changes.
- **Zone Rules**: JSON over the built-in area types, used when *Zoning* is on, winning over the Region and painted
  styles. Per zone: `keep` (share of lots built, 0-1), `fp` (footprint share of the lot), `h` (`[low, high]` metres;
  with `"rel": true` shares of *Max Height*), `fam` (building types: block, setback, tower, house, factory, barn),
  `trees` (`[min, max]` on lots left empty). Example: `{"commercial": {"h": [60, 120], "fam": ["tower"]}}` turns every
  commercial building into a 60 - 120 m tower. An error names the zone and the rule.

The preset, file and *Loaded* parameters are read by no node; the rules themselves cook like any parameter (a Zone Rules
change regenerates the buildings, not the streets). Pure API: `rules_zones`, `rules_check`, `rules_apply`,
`rules_save`, `rules_load`, `RULE_PRESETS` in `src/metropolaris.py`; `build(stage, feats, dict(rules_zones=text))`.

## Street plans and street life

**Plan > Street Pattern** (with *Plan = Street Grid*): Grid, Diagonal Avenues, Central (radial core rings and
spokes feeding a grid), Circular (rings and spokes, more spokes in outer bands), Organic (irregular spacing, bent
streets, merged blocks). *City Shape* Rectangle, Circle or Polygon (*Sides* corners;
Central and Circular rings become polygons and spokes, rounded to a multiple of *Sides*, meet the corners) with a
perimeter road; *Rings*, *Spokes*, *Diagonals*;
*Street Warp* bends any pattern smoothly; *Block Merge* removes minor street pieces to join blocks (never leaves dead
ends). Every crossing is a real junction. Closed streets form **blocks**; each block gets one area type and its
ground pad is the block outline.

**Dressing** tab (1.12 merged the old Street Life tab into it; the old Facades, Signs and Dressing Seed parameters are hidden, keep their values and still apply; Window Occupancy
is on the Lookdev tab since 1.26), each layer on its own toggle and density, all placed from the street spans (junction to
junction, trimmed by the crossing streets with the corner angle taken into account) and the area type on each side:

| Layer | Placement rules |
|---|---|
| Sidewalks & Markings | curbed sidewalks; since 1.35 the street paint (lane lines, stop lines, crosswalks, arrows) is drawn by the road material from the ribbons' primvars, not as geometry; Paint Wear fades it |
| Street Lights | both curbs, staggered, arm over the road, lamp head glows at night; spacing doubles in farmland |
| Street Furniture | hydrants and bins at the curb, benches at the back of the sidewalk, rate by area type; kit props when light enough |
| Street Trees | curb pits, sidewalks 2.5 m+, kept 3 m from lights, rate by area type |
| Vehicles | traffic in lanes (drive on the right, 8 m gaps), parked cars on minor streets' curb lane |
| Pedestrians | on sidewalks, denser downtown, gathered near crossings |
| Rooftop Units | on placeholder roofs (block, setback, factory), avoiding the chimney; kit rooftop pieces when available |
| Urban Props | crates, bags, barriers in front of shops and factories |

*Detail Camera* (e.g. `/World/Cameras/Street`) limits each layer to its detail distance (people 350 m, furniture
400 m, props 300 m, vehicles 900 m, rooftop 1 km, trees 1.8 km, lights 2.5 km) x *Detail Distance*.
Street layers are cached: look, massing and camera changes reuse them.

## Parcels and facades

**Architecture > Lots = Parcels** (HDA default): every block, shrunk by its streets' half widths and sidewalks, is
cut into parcels by recursive bounding-box splits across the long axis near the middle (*Layout Seed* moves the cuts),
until a parcel is under 1.5 *Lot Frontages* long. A cut that would leave a parcel without at least
min(half a frontage, 12 m) of straight street frontage is tried along the other axis, else the parcel stays whole:
deep lots, fields and courtyards are what is left. Each parcel gets one building lot, built to the street line along
its longest straight frontage, up to *Lot Depth* deep and no wider than that frontage. Area types then shrink it
(suburban houses get front and side yards) or leave it empty (parks, farm fields, gardens, with trees over the whole
parcel). Streets that close no block (open GIS data) keep *Frontage Rows*. Property lines are drawn at
`Terrain/Parcels`: rendered in the Zone Plan look, a viewport guide otherwise. Parcel IDs (`<block>_p0110`) are
stable for a given street plan, frontage and seed.

**Facades** (a hidden parameter since 1.12, HDA default on) dresses placeholder buildings tier by tier, styled by area type (legacy
families without zoning: tower = skyscraper, setback = commercial, block = residential):

| Style | Floor | Windows | Fins | Ledges | Balconies | Shopfront |
|---|---|---|---|---|---|---|
| skyscraper | 4 m | 72% glass band per floor | metal, 3 m | - | - | 40% |
| commercial | 4 m | 55% | stone, 6 m | every floor | - | 90% |
| residential | 3.2 m | 42% | - | every 2nd floor | stacked columns on the street face, 50% | 35% |

Every style gets a cornice band under each tier's roof edge. Shopfronts sit on the street face of street-front lots:
storefront glass (lit at night), an awning in one of three colours, and an emissive fascia sign. *Window Occupancy*
is now the share of floors lit at night (`Dressing/Windows` lit, `Dressing/WindowsDark` not). With a *Detail Camera*,
fins, ledges, cornices, balconies, awnings and fascia signs stop at 1.2 km x *Detail Distance*; windows and storefront
glass stay everywhere, from a separate random stream, so moving the camera never changes which windows are lit.
Kit library buildings and custom models carry their own facades and get none.

**Architecture > Region** gives placeholder cities a regional identity (default Generic = unchanged). Wall colours
apply to placeholder buildings.

| Region | Walls | Lots | Massing | Facades and regional pieces |
|---|---|---|---|---|
| Manhattan (Pre-war Brick) | brick, brownstone, limestone | as set | skyscrapers and commercial get setbacks (wedding cakes) | stone pilasters, lower glass share, fire escapes, timber water tanks on roofs |
| Tokyo (Dense Mixed-use) | light greys, tile beige | 0.55 x frontage, 0.85 x depth | as set | 3 m floors, dense balconies, vertical blade signs, wall AC units, shopfronts everywhere |
| Paris (Haussmann) | cream limestone | 0.75 x frontage | residential 17-22 m, commercial 20-24 m: one cornice line | pilaster bays, ledge every floor, full-width balconies on the 2nd and 5th floors, zinc mansards with dormers, no rooftop units |
| Gulf (Glass and Stone) | white, sand | 1.3 x frontage, 1.2 x depth | skyscrapers 60-100% of Max Height | near-full glass towers, metal fins |

## Terrain and atmosphere

**Terrain** tab: *Relief* (metres, 0 = flat and unchanged), *Hill Size*, *Terrain Seed*. The ground is one draped
grid mesh per tile (8 m cells, `Terrain/ground`); area-type colours are face subsets of it. Streets are cut into
10 m pieces and draped across their width, sidewalks and every street item follow the slope, buildings stand on the
lowest corner of their lot (the uphill side sits in the slope), elevated roads keep their height above the ground and
their pillars reach it. Plan water polygons become level lakes at their lowest shore, carved into the ground.
*Water Level* floods the valleys: open water at that level, no building in it, streets cross as causeways 1.2 m above.
The ground sculpted in the Interactive Mode (*T Terrain Sculpt*, 1.19) is added to this relief, also with Relief 0;
*Level* is metres above y = 0, so a level below 0 fills only the basins dug under it.

Sky: the city node lights the scene with Dry Daylight and Karma's physical sky (`KarmaSkyDomeLight`, visible to the
camera, sun matched). 1.0 to 1.5 had a *Look* tab (night, amber, clay, Zone Plan, haze); 1.6 removed it. The
pure-API `build()` still takes `look`, `atmo_sky` and `atmo_fog`.

**Atmosphere** tab (1.28, branch `atmosphere-1.28`, not released yet): the city's air as sparse USD Volumes rendered
with the Karma Pyro shader, made by a copy of the NIMBUS layer chain. Changing anything on the tab never rebuilds the
city (`ATMO_ONLY`). *Atmosphere* (off on new nodes and on Update), *Intensity*, *Preset* (Clear, Morning Mist, Dense
Urban Haze, Industrial Smog, Skyscrapers Above the Clouds, Heavy Fog, Rainy Metropolis, Dystopian Megacity, Desert
Dust and Haze) with *Blend With* / *Blend*, *Quality* (Preview / Production), *Animate*, *Wind Direction*, *Wind
Speed*, *Turbulence*. Five layers, each in its own folder with its toggle, look controls, *Display* (Volume / Bounds /
Off) and a *Cache* line: **Ground Fog** (follows the terrain, pools in valleys), **Skyscraper Clouds** (thicker
around towers), **Industrial Smoke** (factory chimneys, tagged assets, manual emitters), **Rooftop Emissions** (roof
vents and units), **Urban Haze**; **Global Atmosphere** is the 1.6 fog box. *Shot Camera* (Performance Camera, a
Blueprint Site camera, None) and *Shot Range* drive the level of detail over the whole shot (Near / Mid / Far tiers at
1 / 3 / 9 x the voxel size; sources outside every frustum are skipped). **Caches**: *Save Layer* / *Save All* write
`<Cache Folder>/<node>/<shot>/<layer>/v###/` (`.vdb` per frame when animated) and load them (*Load From Disk*);
*Regenerate* goes live again and keeps the files; a stale cache still renders, with a node warning. **Emitters**:
the automatic kinds switch off by kind (Chimneys, Roof Vents, Tagged Assets); *Place Emitters* starts the Emitter
tool (**M** in the Interactive Mode): click a roof or the ground to add a smoke, steam or fog-pocket emitter, click
one to select it, drag to move, Delete to remove. **Karma**: every layer's volumes carry the LPE tag
`atmo_<layer>` (Global Atmosphere `atmo_global`), and the render settings get AOVs `atmosphere` (all of it) and one per
layer (`atmo_smoke`, ...), on Karma CPU and XPU; Animate writes `vel` and turns velocity blur on. A **shot publish**
(Blueprint 13 Publish) copies the shot's cached `.vdb` files into the version and asks to save stale or unsaved
layers first; city and district publishes leave the layers out. Demo: `demos/metropolaris_atmosphere.hip`
.

Headless 3 km central plan, parcels and facades: flat 2.5 s cold / 1.3 s look edit; 45 m relief with water 2.8 s / 2.0 s.

## Utilities and road details

**Dressing > Road Details**: stop lines across the approaching lanes before every junction, tactile paving where
crossings meet the curb, manholes in the lanes (about one per 60 m), storm drains along both curbs every 30 m.
**Dressing > Utilities**: traffic signals on the right-hand curb of streets 9 m+ (or main roads) at junctions, arm
over the lanes, red lamp lit at night; utility cabinets at the back of the sidewalk (rate by area type); wooden poles
with cross-arms and a transformer every ~40 m on one side of suburban, industrial and farm streets (everywhere except
towers and parks with Region = Tokyo), two wires sagging between them (`Dressing/Cables`, 3 cm curves); fenced
substations with transformers on 40% of spare industrial lots. Poles, signals and cabinets that a shallow junction
would put in another street's carriageway are dropped. Detail distances: road details 300 m, wires 800 m, signals
1.2 km, poles and cabinets 1.5 km.

## Weathering and micro-details

Not in the 1.6 HDA (the *Weathering* tab was removed). Scenes on 1.0 to 1.5 keep it; the pure-API `build()` still
takes `lay_weathering` and `lay_micro` (off by default).

**Weathering > Weathering**: on placeholder buildings, a grime band at the foot of the walls
(`Dressing/Weathering/Grime`) and dark streaks running down each face from the roof edge of every tier, in front of
the glass; on streets, asphalt repair patches inside the carriageway and oil drips down the middle of the lanes
(`Transport/Weathering`). **Amount** scales count and size. Each building gets its own age (0.4-1.6 x), and the area
type scales it: industry 1.6, offices and shops 1.0, towers 0.5. Each region has its own age too: Manhattan 1.3, Paris
1.2, Tokyo 0.8, Gulf 0.35.
**Weathering > Micro-Details**: downspouts at the front corners, wall vents, satellite dishes on the front roof edge
and posters at eye level (`Dressing/Details`); litter in the gutter and on the sidewalk (rate per area type), gutter
puddles, bollards by commercial crossings and a street name sign on each junction corner (`Dressing/Micro`).
Both layers use their own random streams, so turning them on moves nothing else. Detail distances: weathering 900 m,
micro-details 300 m. Grime is geometry in its own material, not a shader mask: it shows in the viewport, and the
look stays editable without re-cooking.

## Asset Library

Since 1.4 the city node's Parameters pane starts with an **ASSET LIBRARY** section, ported from Arraytron: a local
catalogue of building USDs in categories, with thumbnails, above the node's own tabs.
- **Categories** (1.27: fixed): Skyscraper, Commercial, Residential, Suburban, Industrial, Farm, Park, Street
  Dressing and Other, each with the node's district colour. Older categories (Props, Uncategorized, ...) stay listed
  for the assets that have them and count as Other, which is never placed. A search box matches names, tags and file
  names.
- **Table** (1.8, the default view): one row per asset with its thumbnail, **Name**, **Category**, **Type** (1.27: a
  menu of the types the category allows: Skyscraper tower; Commercial and Residential office, block; Suburban house;
  Industrial factory; Farm barn; Park tree; Street Dressing tree, car, person, bench, bin, hydrant, light, props),
  **Tags** (labels for search), **Placed As** (where Deploy puts it: *Commercial: office*, *Street: tree*, *Other: not
  placed*; an untyped building takes any type of its district) and **File**. Click a header to sort; double-click or
  type in a Name, Category or Tags cell to change it (tags comma separated). Select rows (Ctrl / Shift) and use the bar
  below: *Move selected to...* a category, or type tags and press *Add Tag* / *Remove Tag*. *Thumbnails* switches to
  the grid of pictures. Drag the bar between the library and the parameters to give the table more room.
- **Import**: *Asset Catalog...* (USD assets of the Solaris Asset Catalog, with their thumbnails), *USD Files...*,
  *Folder...* (every USD under it), or drag USD files onto the grid. Files land in the selected category; a file is
  never added twice.
- **Deploy** (1.27, also on the Assets tab): *Match* or *Refill*, then *Deploy* snapshots the Library into the node
  (`deploy_assets`) and places the assets in their districts, one undo step. The line beside it says how many are
  deployed, how many files this computer lacks and whether the Library changed since. *Blocking* on the Assets tab
  shows the procedural city again; the snapshot stays. *Add to Bank* is retired (1.27).
- **Colour legend** (1.27): one row per district in the city: its colour, tag, buildings and the Library assets ready
  for it (green; amber at 0: those buildings stay blocking). In the bottom-left corner of the Scene Viewer with any
  tool, and under the parameters; *Districts > Show Legend* turns both off.
- **Right-click** an asset: move to a category, rename, tags, show in the file browser, remove (the file is kept).
- **Thumbnails**: drawn once by a small software render (Metropolaris Building exports are coloured by their material
  prims) into `thumbs/` beside the library file; Asset Catalog items keep the catalogue's thumbnail.
- **Tags on import** (1.8): imported assets get the tags their file and folder names imply (`Trees/oak_01.usd` ->
  tree, `SM_SedanCar` -> car, `towers/officeTower` -> office skyscraper). Edit them with right-click > Tags.

The library is one file per user, `Documents/Metropolaris/library/library.json`, shared by every project; set
`METROPOLARIS_LIBRARY` to use another folder. `METROPOLARIS_NO_PARM_PANEL=1` keeps Houdini's plain parameter dialog.
The logic is `src/metropolaris_library.py` (no Qt, usable from scripts); the widgets are `src/library_panel.py`.

## Tagged assets

Since 1.8, **Assets > Place Tagged Assets** (on by default) places assets by their tags, from the
Asset Library (*From The Asset Library*: tags plus the category name) and/or a *Tagged Folder Or CSV* (tags from
the file and folder names, plus an optional `tags.json` `{"file.usd": ["tag"]}`; a CSV has columns `usd` and
`tags`). The first rule that matches an asset's tags decides:

| Tags (any of) | Placed as |
|---|---|
| skyscraper, tower, highrise | Skyscraper district, towers |
| office | Commercial district, setback buildings |
| commercial, shop, store, retail, mall, market | Commercial district |
| residential, apartment, flat, condo, tenement | Residential district |
| house, home, villa, cottage, bungalow, suburban | Suburban houses |
| factory, warehouse, industrial, workshop, hangar, depot | Industrial factories |
| barn, farm, silo, farmhouse, stable | Farm barns |
| tree, palm, bush, shrub, conifer, pine, oak, birch, plant | Street and park trees |
| car, truck, bus, van, taxi, vehicle, suv, sedan | Traffic and parked cars |
| person, people, pedestrian, human, character | Pedestrians |
| bench / bin, trashcan, dumpster / hydrant | Street furniture |
| streetlight, lamppost, streetlamp, lamp | Street lights |
| props, crate, barrier, bag, tyre, barrel, pallet, cone, box | Props in front of shops and factories |

Building Bank rows win: tagged buildings serve only the district and building type that no Bank row serves; then
the Model Library, then placeholders. Tagged street assets replace the placeholders (Model Library kit props keep
priority for hydrants, bins and props). Assets face +Z with the base at the origin, in metres; trees are scaled
around their own height. The Asset Library is per user, so another machine places its own library: turn *From The
Asset Library* off and use a shared *Tagged Folder Or CSV* for the same city everywhere. The node cooks again when
the panel saves the library. Pure API: `load_tagged(tagged_entries(library_json, path))` returns the bank entries
and `street_lib` for `build()`.

Demo: `demos/metropolaris_tags.hip`: a 1.6 km zoned city with no Bank rows, *From The
Asset Library* off and *Tagged Folder Or CSV* = `$HIP/assets/tagged/index.csv`. The CSV lists stylised street assets
made by the script in `assets/tagged/` (Trees/, Vehicles/, People/, Street/, Props/: empty tags, so the folder and
file names decide) and the repo's buildings with explicit tags (skyscraper, office, commercial, residential, house,
factory). Look through `/World/Cameras/Street`. The Street camera keeps a 30 m corridor down its curb free of trees.

## Building Bank

*Assets* tab (*Asset Library & Bank* before 1.20), *Building Bank* rows (added in 1.2; own tab until 1.3): the city's own asset bank, in rows like Arraytron's Prototype Bank. Its categories are the
district plan's area types and building types. Each row has:
- **Enable**.
- **USD File**: a building USD, a folder of them, or a pattern such as `$HIP/buildings/gen_0*.usd`.
- **District**: Skyscraper, Commercial, Residential, Suburban, Industrial, Farm or Any.
- **Building Type**: Tower, Setback, Block, House, Factory, Barn or Any.
- **Weight**.
- Optional **LOD 1 / LOD 2 / Proxy** files.

How a lot gets its building:
1. A lot takes the best-fitting model (height and footprint, as for the Model Library) among the enabled rows that
   serve its district and its building type.
2. Among close fits, the choice follows the row weights; weight 0 is never picked.
3. Without a fit, the lot falls back to the *Model Library*, then to the placeholder.

The district plan decides the building type:

| District | Building type |
|---|---|
| Skyscraper core | Tower |
| Commercial | Setback or Block |
| Residential | Block or Setback |
| Suburban | House |
| Industrial | Factory |
| Farm | Barn |

With zoning off, only *Any*-district rows serve, by placeholder family (Tower, Setback, Block). Bank models use the
LOD system like library models. Suburban, industrial and farm districts, which never take Model Library buildings, take
bank models.

Demo: `demos/metropolaris_bank.hip`. It exports houses and sheds with the Building
HDA into `buildings/houses` and `buildings/industry`, then gives each district its own rows. Of 546 buildings, 447 come
from the bank; farms keep placeholder barns. Pure API: `m.load_bank([dict(file=..., zone="suburban", type="house",
weight=1)])`, passed to `build()` as `P["bank"]`.

## Performance at scale

`hython tools/bench_city.py <metres> [prof]` builds a square city with the HDA defaults. Measured headless on this
machine while another process was using 8-10 cores, so absolutes vary about 2x between runs; ratios held steady:

| City | Buildings | Instances | Cold | Look edit | Massing edit | Peak memory |
|---|---|---|---|---|---|---|
| 5 km (100 tiles), lighter load | 12,056 | 600 k | 6.8 s | 0.6 s | 2.3 s | 1.1 GB |
| 5 km, heavier load | 12,056 | 600 k | 14.6 s | 1.3 s | 5.2 s | 1.1 GB |
| 10 km (400 tiles), heavier load | 48,513 | 2.4 M | 61 s | 5.3 s | 22 s | 2.5 GB |

Before this pass, 5 km was 10.3 s cold, 4.5 s look edit, 3.9 s massing edit; a 10 km look edit is now about 9% of a
cold cook and a massing edit about 35%.

What makes it scale: lots, parcels, street layers and their tile sorting are cached across cooks; a look-only edit
copies the last authored tiles back in one C++ `Sdf.CopySpec`; a massing, facade or dressing edit copies the static
tile parts (ground, roads, sidewalks, street life, utilities) and authors only buildings. Everything is
PointInstancers (2.4 M instances in 45 k prims at 10 km), so the USD stage stays small. Costs that remain: a cold
cook is Python placement plus USD authoring (both linear in buildings); the viewport draws every instance, so for
very large cities use *Detail Camera* (street layers and facade details by distance), *Loaded Tiles* (generate only
some tiles) or *Library Detail = Bounding Boxes*. Viewport fps has not been measured.

### Camera optimisation, level of detail, proxy displays

*Performance* tab, same model as Arraytron: nothing is deleted, and all of it runs after the tile caches, so changing
these parameters reuses the cached tiles. Off by default.

Since 1.12 these parameters are read by a second Python LOP inside the HDA (`optimize`, after `generate`), so editing
them, or scrubbing the frame with a camera or screen-size LOD on, recooks only that node (3.5 s on the 3,700-building
Manhattan demo) and not the city (9-14 s for a massing or street edit, 30 s cold; 1.11 took 12-16 s, 22-32 s and about 70 s).
The Performance read-out ends with
`Last cook by phase:` (plan, lots, zoning, tile index, setup, author tiles, caches, camera + LOD, viewport proxy).

- **Merge Instancers** (1.13, on in the HDA, off in the pure API): after the passes below, every PointInstancer of one
  kind under `<city>/Tiles` (all the *Massing* ones, all the *Trees* ...) becomes one instancer under `<city>/Merged`,
  identical models share a prototype, hidden instances are dropped and the tile instancers are deactivated. Karma and
  Hydra pay per instancer and per prototype slot, not per instance: Manhattan's 192 Massing instancers had 6,181
  prototype slots for 164 distinct models. Measured with husk on `Midtown_Aerial` (see
  [MANHATTAN_CASE_STUDY.md](MANHATTAN_CASE_STUDY.md)). Instances keep their positions, models and materials
  (the test suite compares them). Turn it off to keep one instancer per tile.
- **Camera Optimisation** (camera: *Camera Prim*, empty = the Render Settings camera): *Frustum Culling* with a
  *Frustum Margin*, *Behind Camera* (Keep All / Reduce / Hide), *Distance Culling*, *Density By Distance*. It covers
  every PointInstancer of the city (buildings, facades, street life, dressing). Hidden ids go to `invisibleIds`, and
  each instance's stable random value comes from its id, so a nearer camera only adds instances back.
- **Level Of Detail**: library buildings and kit props switch to LOD 1 / LOD 2 / Proxy prototypes by camera distance
  or screen size, through one change of `protoIndices` (native instancing, hero indices unchanged). Hand-made levels
  come from CSV columns `lod1_usd`, `lod2_usd`, `proxy_usd`, or from `<asset>_lod1` / `_lod2` / `_proxy` files in a
  library folder. Otherwise **Generate LODs** writes them once to *LOD Folder* (`$HIP/cache/lod`):
  - LOD 1 and LOD 2 (50% / 20%) use quadric edge collapse over all meshes of the model: small parts go first, edges
    on openings resist collapse, and no face flips.
  - The Proxy is *Stacked Boxes*: the outline per height band, in the model's main facade material. *Reduced* is
    the alternative.

  Materials and textures carry over. Optional primvar `metropolaris_lod`.
- **Display**: *Points Only*, *Boxes* or *Spheres* draw guides under `<city>/View` (boxes match each prototype's
  bound) and hide the instancers. The render shows no instances until *Display* is back on *Instances*.
- **Read-out** under the parameters: visible count, why instances were hidden, instances per level.

![Hero, LOD 1 (50%), LOD 2 (20%), stacked-box proxy](images/lod_levels.jpg)

Demo: `demos/metropolaris_lod.hip`. Library buildings switch level by distance from
the Street camera: LOD 1 at 300 m, LOD 2 at 450 m, Proxy at 580 m. Watch the change from the Skyline camera.

Limits:
- One camera at the current frame.
- Spheres per instance, not exact shapes.
- Generate LODs needs static meshes.
- Below about 15%, *Reduced* turns thin wall panels into teeth, which is why the proxy defaults to *Stacked Boxes*.

### The 19 layers

| # | Layer | Status |
|---|---|---|
| 1 | Terrain | done: seeded hills, draped streets and street life, lakes from plan water, water level with causeways; pending: rivers, terracing / retaining walls, cut-and-fill under roads |
| 2 | Districts | done: 7 area types, rings + noise, painted overrides, colour codes |
| 3 | Roads | done: 5 patterns, junction graph, widths by class; pending: elevated expressways in plans, junction surfaces |
| 4 | City Blocks & Parcels | done: blocks as graph faces, recursive parcel subdivision with street access, property lines; frontage rows for open streets |
| 5 | Buildings | done: zone families, kit library fit, heroes |
| 6 | Architectural Details | done on placeholders: per-floor windows, fins, ledges, cornices, balconies by area type; regional presets (Manhattan, Tokyo, Paris, Gulf); pending: kit facade modules |
| 7 | Rooftop Details | done (placeholders and kit) |
| 8 | Infrastructure & Utilities | done: traffic signals, cabinets, poles and sagging wires, substations; pending: pipes, bus stops, rail catenary |
| 9 | Road Details | done: sidewalks, crossings, dashes, stop lines, tactile paving, manholes, storm drains; pending: lane arrows, kerb ramp geometry |
| 10 | Street Furniture | done |
| 11 | Vegetation | done: park trees, garden trees, street trees; pending: species by area type, shrubs, grass |
| 12 | Commercial Details | done: storefront glass, awnings, fascia signs, blade signs; pending: kit signage pieces |
| 13 | Vehicles | done (proxies; no vehicle kit in the library) |
| 14 | Pedestrians | done (proxies) |
| 15 | Urban Props | done |
| 16 | Weathering | pure API only since 1.6: wall grime bands, roof-edge streaks, road patches, oil drips; age per building, area type and region; pending: shader-driven dirt on kit models |
| 17 | Micro-Details | done: downspouts, vents, dishes, posters, litter, puddles, bollards, street signs near the camera |
| 18 | Lighting | sun, sky, street lamps, windows, signs; pending: real lights near the detail camera |
| 19 | Atmosphere | done: Karma physical sky (visible); 1.28 (not released): Atmosphere tab with ground fog, skyscraper clouds, industrial smoke, rooftop emissions, urban haze and global atmosphere, presets, shot LOD, caches, emitters, AOVs |

## Building generator (SOP)

`otls/metropolaris_building_1.3.hda` (**Metropolaris Building**, SOP context) generates one detailed building from
native SOP nodes only: no Python SOP and no Python module. It is built from Grid, Reverse, PolyExtrude, Box, Tube,
Name, Merge, Switch, Copy to Points and Match Size nodes, plus one layout wrangle (`src/building_layout.vex`) that
puts a point per module.

- **Modules**: unit wall panels copied per bay and floor, scaled to the bay width and floor height:
  - punched window with recessed glass, reveal, sill, mullion and transom
  - balcony window with slab and railings
  - curtain-wall panel
  - shopfront with mullions, sign band and awning
  - entrance with canopy
  - blind wall
- **Boxes**: ledges, cornices, roof slab, parapet with coping, downspouts and a stair core.
- **Rooftop items**: AC units and a timber water tank on legs.
- **Styles**:
  - Residential: balconies stacked in columns, ledges every other floor.
  - Commercial: shops and ledges.
  - Office: glass curtain wall.
- **Massing**: up to 3 tiers with setbacks.
- **Seed**: varies which columns get balconies or no windows, the ground-floor walls and the roof unit positions.
- **Output**: one primitive `name` per material: `wall`, `trim`, `glass`, `frame`, `metal`, `shop`, `door`, `sign`,
  `awning`, `roof`, `wood`. A 20 × 16 m, 8-floor building is about 5k polygons; 30 floors with 3 tiers is about 65k
  triangles.
- **Conventions**: the same as the Model Library expects. Y-up, metres, base centred on the origin, street front +Z.

**Export USD** (an HScript button) renders an internal LOP network: SOP Import, a Material Library with one MaterialX
material per part (colour parameters on the asset), and Configure Layer (default prim `/Building`, Y-up, metres).
It writes one self-contained file to the **USD File** path.

To use the buildings in a city:
1. Export several variants into one folder.
2. Point Metropolaris' **Model Library** at that folder. A folder works as well as a CSV: each USD is measured once,
   the folder name becomes the kit, and Library Kits is ignored.
3. Each lot gets the variant that fits it best.

```
hython tools/build_building.py       # -> otls/metropolaris_building_1.33.hda
```

## Install and update

**Install from a release** (no git needed): download `Metropolaris-<ver>.zip` from the GitHub Releases page, unpack it
and double-click *Install Metropolaris.cmd*. It copies the release to `%LOCALAPPDATA%\Metropolaris\versions\<ver>` and
writes `Documents\houdini22.x\packages\metropolaris.json`, which puts that folder on Houdini's path: every HDA version
loads, the demo scenes are in its `demos/` folder, and a **Metropolaris** menu appears in the main menu bar. Running a
newer release updates it and keeps the previous version for a rollback; *Uninstall Metropolaris.cmd* removes it. No
administrator rights; scenes and Houdini settings are not touched. Options: `install.ps1 -Houdini 22.0 -CreatePrefs`.

**Update** (*Metropolaris > Check for Updates...*, or *Update > Update Metropolaris* on either node):
- Installed copy: reads `version.json` of the latest GitHub release, shows its notes and asks. It downloads the zip,
  checks its SHA-256 and runs its installer quietly. Restart Houdini to load the new version. `METROPOLARIS_UPDATE_SOURCE` points it at a folder or another https address instead.
- Git clone (HDAs loaded from `otls/` of the clone): fetches, lists the new commits and asks. It pulls fast-forward
  only (local commits or edits are never merged or overwritten), reloads the loaded HDAs and installs the HDA files the
  pull added. Needs `git` on PATH.
- Then it offers to move this scene's Metropolaris nodes to the newest installed version (parameter values, inputs
  and flags kept, one undo step). *Metropolaris > Move Scene Nodes to the Newest Version* does only that.

A 1.4 or older node's button still runs its own, older update (a git pull only): use the Metropolaris menu, or install
1.5 once by hand.

**Make a release** (maintainers): after the release commit, `python tools/make_release.py` writes
`release/Metropolaris-<ver>.zip` and `release/version.json` (the demo scenes, the HDAs,
buildings, fixtures, docs, src; only committed files). Publish with the `gh release create` line the script prints.

## Build from source

```
hython tools/build_metropolaris.py     # src/ -> otls/metropolaris_city_1.33.hda
hython tools/build_building.py         # -> otls/metropolaris_building_1.33.hda
python tools/make_release.py           # release/Metropolaris-<ver>.zip + version.json (committed files only)
python tools/make_network_package.py   # release/Metropolaris-<ver>-network.zip: newest HDAs + deploy_network.ps1 -Target <network folder>
python tools/osm_to_geojson.py <overpass.json> <out.geojson> S W N E   # OpenStreetMap snapshot -> plan schema
```

For Houdini 20.5 run both build scripts with 20.5's `hython` and `METROPOLARIS_OTLS_DIR=<repo>/h20.5/otls`.
Edit `src/` (generator `metropolaris.py`, building layout `building_layout.vex`, updater `hda_update.py`) and
rebuild; do not hand-edit the HDAs. The Manhattan scene has its own tools, see [MANHATTAN.md](MANHATTAN.md).

## Stage layout

```
/World (defaultPrim)
  /City/Tiles/T_000_000/{Terrain,Water,Transport/{Streets,Elevated,Pedestrian,Rail},Blocks,Structures,Dressing}
  /City/Looks       MaterialX standard_surface: concrete metal glass road ground water sign_a sign_b
  /City/Guides      SourceOverlay (guide purpose): imported centrelines
  /Lights /Cameras/{Street,Skyline} /Render/Settings
```

Tile contents bind materials only on the scope prims, so tile payloads stay free of outward references;
the root layer carries those bindings as overs.
