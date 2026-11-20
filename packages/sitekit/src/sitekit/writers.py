"""M6: write a `SiteModel` as DXF and 3DM bytes (spec §5.5, §9 M6).

Rules:
- No file without credit: `ExportMeta.check()` refuses when sources, attribution or
  licenses are missing (P1).
- Every file carries its unit, CRS, origin offset, snapshot and attribution twice: as
  machine-readable metadata, and as text on META layers just below the site. A DXF shows
  it all. A 3DM shows one short credit line, and its lot labels and full META text are on
  layers switched off when the file opens: rhino3dm writes text only as text dots, which
  Rhino draws at a fixed size on screen, in front of the model (spec §5.5, §16-43).
- A 3DM drapes its flat linework on the terrain mesh; a DXF keeps it at z = 0.
- All text from data is cleaned before it is written. Files hold plain geometry and text
  only: no scripts, external references or embedded files.
- The model is in meters. Coordinates, elevations and heights are converted to the run's
  unit here, and nowhere else.

`inspect_dxf` / `inspect_3dm` re-open a written file and report what is in it. The golden
tests and the pipeline's verify step (spec §8 step 8) use them.
"""

import base64
import io
import textwrap
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass

import ezdxf
import ezdxf.bbox
import ezdxf.zoom
import numpy as np
import rhino3dm
import shapely
from shapely.geometry import LineString, Polygon

from sitekit.build import SiteModel
from sitekit.layers import _parts
from sitekit.sources.snapshot import SourceRef, public_license

UNITS = {"m": 1.0, "ft": 1 / 0.3048}  # model meters → file units
DXF_INSUNITS = {"ft": 2, "m": 6}
MAX_TEXT = 250
FIELD_LAYERS = ("Activity", "Attitudes", "Sensory", "Utilities")  # empty, for site visits

# One row per layer: key, DXF name, 3DM path, AutoCAD color index. None = not in that format.
LAYERS = (
    ("boundary", "SITE-BOUNDARY", "Site::Boundary", 1),
    ("lot", "SITE-LOT", "Site::Lot", 6),
    ("footprints", "BLDG-FOOTPRINT", "Buildings::Footprints", 7),
    ("massing", None, "Buildings::Massing", 7),
    ("massing_estimated", None, "Buildings::Massing (estimated)", 8),
    ("road_edges", "ROAD-EDGE", "Roads::Edges", 9),
    ("centerlines", "ROAD-CENTERLINE", "Roads::Centerlines", 8),
    ("rail", "RAIL-CENTERLINE", "Rail::Centerlines", 250),
    ("paths", "PATH-CENTERLINE", "Paths::Centerlines", 5),
    ("parcels", "PARCEL", "Parcels::Lines", 3),
    ("parcel_labels", "PARCEL-LABEL", "Parcels::Labels", 3),
    ("topo_major", "TOPO-MAJOR", "Terrain::Contours::Major", 30),
    ("topo_minor", "TOPO-MINOR", "Terrain::Contours::Minor", 32),
    ("mesh", None, "Terrain::Mesh", 8),
    ("credit", None, "Meta::Credit", 7),
    ("attribution", "META-ATTRIBUTION", "Meta::Attribution", 7),
    ("origin", "META-ORIGIN", "Meta::Origin", 7),
    *((f"field_{n.lower()}", f"FIELD-{n.upper()}", f"Field::{n}", 4) for n in FIELD_LAYERS),
)
DXF_LAYER = {key: dxf for key, dxf, _, _ in LAYERS if dxf}
RHINO_LAYER = {key: path for key, _, path, _ in LAYERS}
HIDDEN_3DM = frozenset({"parcel_labels", "attribution", "origin"})  # off when the file opens
CENTERLINE_LAYER = {"road": "centerlines", "rail": "rail", "path": "paths"}  # by Centerline.kind
CREDIT_FONT_HEIGHT = 10  # Rhino's default dot is 14; the credit line is long
RHINO_FILE_VERSION = 7  # the Rhino 7 file format: Rhino 7 and 8 both open it (spec §5.5)
ACI_RGB = {1: (255, 0, 0), 3: (0, 160, 0), 4: (0, 160, 200), 5: (40, 90, 200), 6: (200, 0, 200)}
ACI_RGB |= {7: (30, 30, 30), 8: (130, 130, 130), 9: (190, 190, 190), 30: (160, 90, 20)}
ACI_RGB |= {32: (200, 160, 110), 250: (51, 51, 51)}


class WriterError(RuntimeError):
    pass


def clean(text: object, limit: int = MAX_TEXT) -> str:
    """Text from data, made safe to write: one line, printable, bounded length."""
    s = "".join(ch if ch.isprintable() else " " for ch in str(text))
    return " ".join(s.split())[:limit]


def dxf_text(text: object, limit: int = MAX_TEXT) -> str:
    """`clean`, minus the sequences DXF text treats as control codes (%%u, ^J, …)."""
    s = clean(text, limit).replace("^", " ")
    while "%%" in s:
        s = s.replace("%%", "%")
    return s


@dataclass(frozen=True)
class ExportMeta:
    """What every exported file must state about itself (spec §5.5)."""

    unit: str  # "ft" or "m"
    crs: str
    origin: tuple[int, int]  # UTM easting, northing (m) of the file's 0,0
    origin_lonlat: tuple[float, float]
    snapshot: str  # e.g. "golden-washington-park@2026.11"
    run_id: str
    sources: tuple[SourceRef, ...]

    @classmethod
    def for_model(cls, model: SiteModel, *, snapshot: str, run_id: str) -> "ExportMeta":
        f = model.frame
        return cls(model.unit, f.crs, f.origin, f.origin_lonlat, snapshot, run_id, model.sources)

    def check(self) -> None:
        if self.unit not in UNITS:
            raise WriterError(f"unknown unit {self.unit!r}")
        if not self.sources:
            raise WriterError("refusing to write a file with no data sources to credit")
        for s in self.sources:
            if not (clean(s.attribution) and clean(s.license) and clean(s.version)):
                raise WriterError(f"source {s.id!r} lacks attribution, license or version")
        if not (self.crs and self.snapshot and self.run_id):
            raise WriterError("refusing to write a file without CRS, snapshot and run id")

    @property
    def attribution(self) -> str:
        # Our own registry text, so it is never cut short. One credit per holder.
        credits = [c.strip() for s in self.sources for c in s.attribution.split(";")]
        return "Data: " + "; ".join(dict.fromkeys(clean(c, 500) for c in credits if c)) + "."

    @property
    def credit(self) -> str:
        """The one credit line a 3DM shows (spec §5.5, §16-43): the copyright holders, whose
        licenses ask for a visible credit, and where the full credits are."""
        credits = dict.fromkeys(
            clean(c, 500) for s in self.sources for c in s.attribution.split(";")
        )
        credits.pop("", None)
        holders = [c for c in credits if c.startswith("©")] or list(credits)
        odbl = " (ODbL)" if any("ODbL" in s.license for s in self.sources) else ""
        return clean(f"Data: {', '.join(holders)}{odbl}. Full credits: Meta layers.")

    @property
    def licenses(self) -> str:
        """The data-license line. ODbL data is labeled as such in every file (§16-15)."""
        parts = [
            f"{clean(s.name)} {clean(s.version)}: {clean(public_license(s.license))}"
            for s in self.sources
        ]
        parts = list(dict.fromkeys(parts))
        line = "Licenses: " + "; ".join(parts) + "."
        if any("ODbL" in s.license for s in self.sources):
            line += " Contains data available under the Open Database License (ODbL) 1.0."
        return line

    @property
    def origin_text(self) -> str:
        (e, n), (lon, lat) = self.origin, self.origin_lonlat
        return (
            f"Origin 0,0 = {self.crs} E {e} m, N {n} m (lon {lon:.7f}, lat {lat:.7f}). "
            f"Units: {self.unit}. Z = true elevation, NAVD88."
        )

    def strings(self) -> dict[str, str]:
        (e, n), (lon, lat) = self.origin, self.origin_lonlat
        return {
            "archimap_crs": self.crs,
            "archimap_origin_easting_m": str(e),
            "archimap_origin_northing_m": str(n),
            "archimap_origin_lon": f"{lon:.7f}",
            "archimap_origin_lat": f"{lat:.7f}",
            "archimap_unit": self.unit,
            "archimap_snapshot": clean(self.snapshot),
            "archimap_run_id": clean(self.run_id),
            "archimap_attribution": self.attribution,
            "archimap_licenses": self.licenses,
        }

    def meta_lines(self) -> list[tuple[str, str]]:
        """(layer key, line) pairs for the text block under the site."""
        credit = textwrap.wrap(f"{self.attribution} {self.licenses}", 110)
        where = textwrap.wrap(f"{self.origin_text} Snapshot {clean(self.snapshot)}.", 110)
        return [("origin", s) for s in where] + [("attribution", s) for s in credit]


# --- geometry helpers ---------------------------------------------------------------------


def _rings(geom: shapely.Geometry | None) -> Iterator[list[tuple[float, float]]]:
    """Every ring of a polygonal geometry, closed point not repeated."""
    for poly in _parts(geom, Polygon) if geom is not None else ():
        for ring in (poly.exterior, *poly.interiors):
            yield list(ring.coords)[:-1]


def _lines(geom: shapely.Geometry | None) -> Iterator[list[tuple[float, float]]]:
    for line in _parts(geom, LineString) if geom is not None else ():
        yield list(line.coords)


def _label(parcel) -> str | None:
    if parcel.block and parcel.lot:
        return f"{parcel.block}-{parcel.lot}"
    return parcel.block or parcel.lot


def _text_block(model: SiteModel, k: float) -> tuple[float, float, float]:
    """Insert x, first baseline y and text height (file units): just below the boundary."""
    xmin, ymin, xmax, ymax = (v * k for v in model.boundary.bounds)
    height = max(xmax - xmin, ymax - ymin) / 150
    return xmin, ymin - 3 * height, height


# --- DXF ----------------------------------------------------------------------------------


def write_dxf(model: SiteModel, meta: ExportMeta) -> bytes:
    """A 2D drawing: linework at z = 0, contours at their true elevation."""
    meta.check()
    k = UNITS[meta.unit]
    doc = ezdxf.new("R2010", setup=False)
    doc.header["$INSUNITS"] = DXF_INSUNITS[meta.unit]
    doc.header["$MEASUREMENT"] = 1 if meta.unit == "m" else 0
    for tag, value in meta.strings().items():
        doc.header.custom_vars.append(tag, dxf_text(value, 4000))
    for key, name, _, color in LAYERS:
        if name:
            doc.layers.add(name, color=color)
        del key
    msp = doc.modelspace()

    def polyline(key: str, points, *, closed: bool, z: float = 0.0) -> None:
        msp.add_lwpolyline(
            [(x * k, y * k) for x, y in points],
            close=closed,
            dxfattribs={"layer": DXF_LAYER[key], "elevation": z * k},
        )

    def text(key: str, value: object, x: float, y: float, height: float) -> None:
        entity = msp.add_text(dxf_text(value), height=height, dxfattribs={"layer": DXF_LAYER[key]})
        entity.set_placement((x, y))

    for ring in _rings(model.boundary):
        polyline("boundary", ring, closed=True)
    for ring in _rings(model.site):
        polyline("lot", ring, closed=True)
    for b in model.buildings:
        for ring in _rings(b.footprint):
            polyline("footprints", ring, closed=True)
    for ring in _rings(model.road_surface):
        polyline("road_edges", ring, closed=True)
    for c in model.centerlines:
        for line in _lines(c.line):
            polyline(CENTERLINE_LAYER[c.kind], line, closed=False)
    x0, y0, h = _text_block(model, k)
    for p in model.parcels:
        for ring in _rings(p.outline):
            polyline("parcels", ring, closed=True)
        if label := _label(p):
            at = p.outline.representative_point()
            text("parcel_labels", label, at.x * k, at.y * k, h / 3)
    for c in model.contours:
        for line in _lines(c.lines):
            polyline("topo_major" if c.major else "topo_minor", line, closed=False, z=c.elevation_m)

    for i, (key, line) in enumerate(meta.meta_lines()):
        text(key, line, x0, y0 - i * 1.6 * h, h)
    msp.add_line((-h, 0), (h, 0), dxfattribs={"layer": DXF_LAYER["origin"]})
    msp.add_line((0, -h), (0, h), dxfattribs={"layer": DXF_LAYER["origin"]})

    # The drawing says where it is, and opens framed on it (spec §5.5).
    # ezdxf writes $EXTMIN / $EXTMAX from the model space layout's own extents.
    box = _extents(msp)
    msp.reset_extents(box.extmin, box.extmax)
    ezdxf.zoom.window(msp, box.extmin, box.extmax)

    out = io.StringIO()
    doc.write(out)
    return out.getvalue().encode("utf-8")


def _extents(msp) -> "ezdxf.math.BoundingBox":
    """Everything drawn, without measuring text (that needs font files): a text counts by
    its anchor and its height. Lot labels are anchored inside their lot, and the credit
    block under the site is narrower than it."""
    box = ezdxf.bbox.extents(e for e in msp if e.dxftype() != "TEXT")
    for t in msp.query("TEXT"):
        x, y, z = t.dxf.insert
        box.extend([(x, y, z), (x, y + t.dxf.height, z)])
    return box


def inspect_dxf(data: bytes) -> dict:
    doc = ezdxf.read(io.StringIO(data.decode("utf-8")))
    msp = doc.modelspace()
    # The bbox is of the linework. Text is left out: a parcel label is anchored inside
    # its lot, but the words can run past the boundary when the lot sits at the edge.
    drawn = [e for e in msp if not e.dxf.layer.startswith("META-") and e.dxftype() != "TEXT"]
    box = ezdxf.bbox.extents(drawn)
    units = {v: u for u, v in DXF_INSUNITS.items()}
    off = {layer.dxf.name for layer in doc.layers if layer.is_off()}
    return {
        "unit": units.get(doc.header["$INSUNITS"]),
        "meta": dict(doc.header.custom_vars.properties),
        "layers": sorted(
            layer.dxf.name for layer in doc.layers if layer.dxf.name not in ("0", "Defpoints")
        ),
        "hidden_layers": sorted(off),
        "counts": dict(sorted(Counter(e.dxf.layer for e in msp).items())),
        "bbox": (box.extmin.x, box.extmin.y, box.extmax.x, box.extmax.y),
        "texts": [e.dxf.text for e in msp.query("TEXT")],
        "shown_texts": [e.dxf.text for e in msp.query("TEXT") if e.dxf.layer not in off],
        "elevations": sorted(
            {
                round(e.dxf.elevation, 4)
                for e in msp.query("LWPOLYLINE")
                if e.dxf.layer.startswith("TOPO-")
            }
        ),
    }


# --- 3DM ----------------------------------------------------------------------------------


def _rhino_layers(file: rhino3dm.File3dm) -> dict[str, int]:
    """Create the nested layers. Returns layer key → layer index."""
    by_path: dict[str, tuple[int, object]] = {}
    index = {}
    for key, _, path, color in LAYERS:
        parent = None
        names = path.split("::")
        for depth, name in enumerate(names):
            sub = "::".join(names[: depth + 1])
            if sub not in by_path:
                layer = rhino3dm.Layer()
                layer.Name = name
                layer.Color = (*ACI_RGB[color], 255)
                layer.Visible = not (sub == path and key in HIDDEN_3DM)
                if parent is not None:
                    layer.ParentLayerId = parent
                i = file.Layers.Add(layer)
                by_path[sub] = (i, file.Layers[i].Id)
            i, parent = by_path[sub]
        index[key] = i
    return index


def write_3dm(model: SiteModel, meta: ExportMeta) -> bytes:
    """A 3D model: buildings extruded on the terrain, contours and mesh at true elevation.

    Flat linework (boundary, lot, roads, rail, paths, parcels and their labels) is draped
    on the mesh, DRAPE_LIFT_M above it; without terrain it is at z = 0, as in the DXF.
    """
    meta.check()
    k = UNITS[meta.unit]
    file = rhino3dm.File3dm()
    file.ApplicationName = "archiMap rebuild"
    file.Settings.ModelUnitSystem = (
        rhino3dm.UnitSystem.Feet if meta.unit == "ft" else rhino3dm.UnitSystem.Meters
    )
    for key, value in meta.strings().items():
        file.Strings[key] = value
    anchor = file.Settings.EarthAnchorPoint
    anchor.EarthBasepointLongitude, anchor.EarthBasepointLatitude = meta.origin_lonlat
    anchor.ModelBasePoint = rhino3dm.Point3d(0, 0, 0)
    anchor.ModelEast = rhino3dm.Vector3d(1, 0, 0)
    anchor.ModelNorth = rhino3dm.Vector3d(0, 1, 0)
    file.Settings.EarthAnchorPoint = anchor
    layer = _rhino_layers(file)

    def attrs(key: str, name: str | None = None, **strings: object) -> rhino3dm.ObjectAttributes:
        a = rhino3dm.ObjectAttributes()
        a.LayerIndex = layer[key]
        if name:
            a.Name = clean(name)
        for field, value in strings.items():
            a.SetUserString(field, clean(value))
        return a

    def curve(points, z: float, *, closed: bool) -> rhino3dm.PolylineCurve:
        pts = [rhino3dm.Point3d(x * k, y * k, z * k) for x, y in points]
        if closed:
            pts.append(pts[0])
        return rhino3dm.PolylineCurve(rhino3dm.Point3dList(pts))

    def on_ground(points) -> np.ndarray:
        """(n, 2) model points → (m, 3) file points, draped on the terrain mesh."""
        xy = np.asarray(points, dtype=np.float64).reshape(-1, 2)
        if model.ground is None:
            return np.column_stack([xy, np.zeros(len(xy))]) * k
        return model.ground.drape(xy) * k

    def flat(key: str, points, *, closed: bool, **kw) -> None:
        points = [*points, points[0]] if closed else list(points)
        xyz = [rhino3dm.Point3d(*p) for p in on_ground(points).tolist()]
        file.Objects.AddCurve(rhino3dm.PolylineCurve(rhino3dm.Point3dList(xyz)), attrs(key, **kw))

    def outlines(key: str, geom, z: float = 0.0, **kw) -> None:
        for ring in _rings(geom):
            file.Objects.AddCurve(curve(ring, z, closed=True), attrs(key, **kw))

    def flat_outlines(key: str, geom, **kw) -> None:
        for ring in _rings(geom):
            flat(key, ring, closed=True, **kw)

    flat_outlines("boundary", model.boundary)
    flat_outlines("lot", model.site)
    for b in model.buildings:
        info = {
            "id": b.id,
            "height_m": f"{b.height_m:.2f}",
            "height_source": b.height_source,
            "base_elevation_m": f"{b.base_z:.2f}",
        }
        outlines("footprints", b.footprint, b.base_z, name=b.name, **info)
        key = "massing_estimated" if b.estimated else "massing"
        for poly in _parts(b.footprint, Polygon):
            # Counter-clockwise outer ring: the extrusion goes up.
            poly = shapely.geometry.polygon.orient(poly, 1.0)
            outer = curve(list(poly.exterior.coords)[:-1], b.base_z, closed=True)
            solid = rhino3dm.Extrusion.Create(outer, b.height_m * k, True)
            if solid is None:
                raise WriterError(f"building {b.id}: footprint could not be extruded")
            for hole in poly.interiors:
                # rhino3dm takes inner profiles in the profile plane, i.e. at z = 0.
                if not solid.AddInnerProfile(curve(list(hole.coords)[:-1], 0.0, closed=True)):
                    raise WriterError(f"building {b.id}: courtyard could not be cut")
            file.Objects.AddExtrusion(solid, attrs(key, name=b.name, **info))
    flat_outlines("road_edges", model.road_surface)
    for c in model.centerlines:
        info = {"subtype": c.subtype or "", "road_class": c.road_class or "", "level": c.level}
        for line in _lines(c.line):
            flat(CENTERLINE_LAYER[c.kind], line, closed=False, name=c.name, **info)
    for p in model.parcels:
        flat_outlines("parcels", p.outline, name=_label(p), prop_class=p.prop_class or "")
        if label := _label(p):
            at = p.outline.representative_point()
            where = rhino3dm.Point3d(*on_ground([(at.x, at.y)])[0].tolist())
            file.Objects.AddTextDot(clean(label), where, attrs("parcel_labels"))
    for c in model.contours:
        key = "topo_major" if c.major else "topo_minor"
        for line in _lines(c.lines):
            a = attrs(key, elevation_m=f"{c.elevation_m:.4f}")
            file.Objects.AddCurve(curve(line, c.elevation_m, closed=False), a)
    if model.mesh is not None:
        mesh = rhino3dm.Mesh()
        for x, y, z in (model.mesh.vertices * k).tolist():
            mesh.Vertices.Add(x, y, z)
        for a, b, c in model.mesh.triangles.tolist():
            mesh.Faces.AddFace(a, b, c)
        mesh.Normals.ComputeNormals()
        file.Objects.AddMesh(mesh, attrs("mesh"))

    # Under the site, at its lowest ground: the credit line centered, the full text below it.
    x0, y0, h = _text_block(model, k)
    z0 = float(model.mesh.vertices[:, 2].min()) * k if model.mesh is not None else 0.0
    xmid = (model.boundary.bounds[0] + model.boundary.bounds[2]) / 2 * k
    credit = rhino3dm.TextDot(meta.credit, rhino3dm.Point3d(xmid, y0, z0))
    credit.FontHeight = CREDIT_FONT_HEIGHT
    file.Objects.Add(credit, attrs("credit"))
    for i, (key, line) in enumerate(meta.meta_lines(), start=1):
        where = rhino3dm.Point3d(x0, y0 - i * 3 * h, z0)
        file.Objects.AddTextDot(clean(line), where, attrs(key))
    file.Objects.AddPoint(rhino3dm.Point3d(0, 0, 0), attrs("origin", name="origin 0,0"))
    options = rhino3dm.File3dmWriteOptions()
    options.Version = RHINO_FILE_VERSION
    return base64.b64decode(file.Encode(options))  # Encode() gives the file as base64 text


def inspect_3dm(data: bytes) -> dict:
    file = rhino3dm.File3dm.FromByteArray(data)
    if file is None:
        raise WriterError("not a readable 3DM file")
    paths = [layer.FullPath for layer in file.Layers]
    shown = _shown_layers(file)
    counts: Counter = Counter()
    lo, hi = [float("inf")] * 3, [float("-inf")] * 3
    texts, shown_texts, sources = [], [], Counter()
    for obj in file.Objects:
        path = paths[obj.Attributes.LayerIndex]
        counts[path] += 1
        if isinstance(obj.Geometry, rhino3dm.TextDot):
            texts.append(obj.Geometry.Text)
            if shown[obj.Attributes.LayerIndex]:
                shown_texts.append(obj.Geometry.Text)
        if source := obj.Attributes.GetUserString("height_source"):
            if path.startswith("Buildings::Massing"):
                sources[source] += 1
        if path.startswith("Meta::"):
            continue
        box = flat = obj.Geometry.GetBoundingBox()
        if isinstance(obj.Geometry, rhino3dm.Extrusion):
            # An extrusion's own box is loose in x and y; its outline's box is exact.
            flat = obj.Geometry.Profile3d(0, 0).GetBoundingBox()
        for i, axis in enumerate("XYZ"):
            source = box if axis == "Z" else flat
            lo[i] = min(lo[i], getattr(source.Min, axis))
            hi[i] = max(hi[i], getattr(source.Max, axis))
    anchor = file.Settings.EarthAnchorPoint
    unit = {rhino3dm.UnitSystem.Feet: "ft", rhino3dm.UnitSystem.Meters: "m"}
    return {
        "unit": unit.get(file.Settings.ModelUnitSystem),
        "meta": dict(file.Strings),
        "layers": sorted(paths),
        "hidden_layers": sorted(p for p, on in zip(paths, shown, strict=True) if not on),
        "counts": dict(sorted(counts.items())),
        "bbox": (*lo, *hi),
        "texts": texts,
        "shown_texts": shown_texts,
        "height_sources": dict(sorted(sources.items())),
        "anchor_lonlat": (anchor.EarthBasepointLongitude, anchor.EarthBasepointLatitude),
    }


def _shown_layers(file: rhino3dm.File3dm) -> list[bool]:
    """Per layer index: is it shown when the file opens, i.e. it and every parent are on?"""
    layers = list(file.Layers)
    by_id = {str(layer.Id): layer for layer in layers}

    def on(layer) -> bool:
        parent = by_id.get(str(layer.ParentLayerId))
        return bool(layer.Visible) and (parent is None or on(parent))

    return [on(layer) for layer in layers]
