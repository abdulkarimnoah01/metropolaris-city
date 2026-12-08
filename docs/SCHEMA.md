# Intermediate dataset schema

A GeoJSON `FeatureCollection`. Both the drawn plan and GIS imports are converted to this before generation.

## Top-level `metropolaris` member (optional)

| Key | Meaning |
|---|---|
| `crs` | `EPSG:4326` (default, lon/lat degrees) or `local_m` (`[east, north]` metres). Anything else is an error: reproject first. |
| `origin` | `[lon, lat]` mapped to the stage origin. Default: first coordinate in the file. |
| `dataset`, `date`, `attribution`, `license`, `coverage`, `vertical_datum` | Provenance. Recorded, not interpreted. |

Stage mapping: metres, Y up, east = +X, north = -Z. A third coordinate is elevation in metres.
Projection is local equirectangular about `origin` (`project` / `unproject` in `src/metropolaris.py`).

## Features

`properties.kind` selects the role. Without it: Point = `anchor`, LineString = `road`
(`walkway` for `highway` footway/pedestrian/steps/path, `rail` for `railway`), Polygon = `footprint`
(`water` for `natural=water`, `water=*` or `waterway=*`). A LineString with `waterway` = river, canal or
stream (not `tunnel`) is water too (1.32): a strip `width` m across (the OSM `width` tag, else river 40, canal 18,
stream 5), cut into pieces where it bends back; roads over it get bridge decks. Other `waterway` lines are ignored.

| kind | Geometry | Properties used |
|---|---|---|
| `road` | LineString | `width` (m), else `lanes` x 3.25, else `class` or `highway` (motorway 14, primary 12, secondary 9, tertiary 8, residential 7, unclassified 6, service 4), else the HDA default. `level`: elevation = level x Level Height when no Z is given. OSM `layer` is kept as metadata only; `tools/osm_to_geojson.py` derives `level` from it for bridges. |
| `walkway` | LineString | as road; raised ends get ramps to the ground |
| `rail` | LineString | as road |
| `footprint` | Polygon | `height` (m), else `building:levels` x 3.2, else skyline. Holes are ignored. |
| `water`, `nobuild` | Polygon | no lots are generated inside |
| `boundary` | Polygon | lots only inside |
| `zone` | Polygon | `zone`: skyscraper, commercial, residential, suburban, industrial, park or farm. Painted areas override automatic zoning for every zone cell whose centre is inside; an unknown name is an error. |
| `anchor` | Point | `height` (peak, m), `radius` (falloff, m) |
| `landmark` | Point | `model` (USD file, required), `yaw` (degrees about +Y), `scale` (one number or `[x, y, z]`), `name` (prim name). Placed whole on the ground at the point under `<city>/Landmarks` (1.10); clear its site with a `nobuild` polygon. |

Common: `id` (or feature `id`), `name`, `name:en`. Streets that should join must share a vertex;
a crossing without a shared vertex stays grade separated.

## What lands on the prims

`customData.metropolaris` on every feature prim: `id`, `sourceId`, `name` (original script), `alias`,
`level`, `kind`, `ownerTile`, plus `width` / `widthSource` or `height` / `heightSource`
(`source`, `inferred:lanes`, `inferred:class`, `inferred:default`, `inferred:levels`, `inferred:skyline`),
and `oneway`, `lanes`, `bridge`, `layer` when the source has them.

Generated buildings are PointInstancer instances; their stable IDs are `<road id>_<L|R><row>_<index>`
in `metropolaris:instanceIds`, and `ids` holds the CRC32 of each.

## SOP curves

Same roles via the prim string attribute `kind` (default: open curve = road, closed = boundary, single point = anchor).
Optional prim attributes: `name`, `width`, `level`, `height`, `radius`. `P.y` is elevation.

The same plan can come in on the HDA's input from a SOP Create or SOP Import LOP (Plan = SOP Curves; Plan Curves may
stay empty, or both are read). `BasisCurves` give one feature per curve (closed when `wrap` is periodic, width from
`widths`); `Mesh` faces and `Points` are read only when they carry a `kind` primvar. Primvars replace the prim
attributes. The plan prims are deactivated in the output. Ids come from `name`, otherwise from the prim name (USD)
or the prim number (SOP), so name your curves when both routes must give the same city.
