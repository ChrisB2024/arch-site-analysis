"""Golden-file tests (spec §12): the golden site's exports, frozen.

`sitekit run` on the golden boundary and snapshot must keep producing what
`golden/washington-park/expected.json` records: layers, entity and vertex counts, bounding
boxes, sample coordinates, units, origin and attribution. Files aren't compared byte for
byte, because CAD files carry timestamps and random ids.

When an output change is intended, regenerate the record and review its diff like code:

    make golden-update
"""

import io
import json
import math
import os
from collections import defaultdict
from pathlib import Path

import ezdxf
import pytest
import rhino3dm

from sitekit import pipeline
from sitekit.sources.snapshot import Snapshot

GOLDEN = Path(__file__).parent / "golden" / "washington-park"
EXPECTED = GOLDEN / "expected.json"
UPDATE = os.environ.get("GOLDEN_UPDATE") == "1"
TOLERANCE = 0.003  # file units (ft): just under 1 mm
SAMPLES = 3  # sample coordinates kept per layer


class Layer:
    """Running totals for one layer: enough to notice any moved, added or lost vertex."""

    def __init__(self) -> None:
        self.entities = 0
        self.points: list[tuple[float, ...]] = []

    def add(self, points: list[tuple[float, ...]]) -> None:
        self.entities += 1
        self.points += points

    def summary(self) -> dict:
        dims = range(len(self.points[0])) if self.points else ()
        return {
            "entities": self.entities,
            "vertices": len(self.points),
            "min": [round(min(p[i] for p in self.points), 3) for i in dims],
            "max": [round(max(p[i] for p in self.points), 3) for i in dims],
            "mean": [
                round(math.fsum(p[i] for p in self.points) / len(self.points), 3) for i in dims
            ],
            "samples": [[round(v, 3) for v in p] for p in self.points[:SAMPLES]],
        }


def dxf_record(data: bytes) -> dict:
    doc = ezdxf.read(io.StringIO(data.decode("utf-8")))
    layers: dict[str, Layer] = defaultdict(Layer)
    for e in doc.modelspace():
        if e.dxftype() == "LWPOLYLINE":
            z = e.dxf.elevation
            layers[e.dxf.layer].add([(x, y, z) for x, y, *_ in e.get_points()])
        elif e.dxftype() == "TEXT":
            layers[e.dxf.layer].add([tuple(e.dxf.insert)[:2]])
        elif e.dxftype() == "LINE":
            layers[e.dxf.layer].add([tuple(e.dxf.start)[:2], tuple(e.dxf.end)[:2]])
    return {
        "insunits": doc.header["$INSUNITS"],
        "metadata": dict(doc.header.custom_vars.properties),
        "layers": {name: layers[name].summary() for name in sorted(layers)},
    }


def rhino_record(data: bytes) -> dict:
    file = rhino3dm.File3dm.FromByteArray(data)
    paths = [layer.FullPath for layer in file.Layers]
    layers: dict[str, Layer] = defaultdict(Layer)
    solids = {"count": 0, "solid": 0, "volume_box_max_z": 0.0}
    mesh = {}
    for obj in file.Objects:
        g, layer = obj.Geometry, layers[paths[obj.Attributes.LayerIndex]]
        if isinstance(g, rhino3dm.PolylineCurve):
            pts = [g.Point(i) for i in range(g.PointCount)]
            layer.add([(p.X, p.Y, p.Z) for p in pts])
        elif isinstance(g, rhino3dm.Extrusion):
            box = g.GetBoundingBox()
            outline = g.Profile3d(0, 0).GetBoundingBox()
            layer.add(
                [
                    (outline.Min.X, outline.Min.Y, box.Min.Z),
                    (outline.Max.X, outline.Max.Y, box.Max.Z),
                ]
            )
            solids["count"] += 1
            solids["solid"] += bool(g.IsSolid)
            solids["volume_box_max_z"] = round(max(solids["volume_box_max_z"], box.Max.Z), 3)
        elif isinstance(g, rhino3dm.Mesh):
            box = g.GetBoundingBox()
            layer.add([(box.Min.X, box.Min.Y, box.Min.Z), (box.Max.X, box.Max.Y, box.Max.Z)])
            mesh = {"vertices": len(g.Vertices), "faces": g.Faces.Count}
        elif isinstance(g, rhino3dm.TextDot):
            layer.add([(g.Point.X, g.Point.Y, g.Point.Z)])
        elif isinstance(g, rhino3dm.Point):
            layer.add([(g.Location.X, g.Location.Y, g.Location.Z)])
    anchor = file.Settings.EarthAnchorPoint
    return {
        "unit": str(file.Settings.ModelUnitSystem).rsplit(".", 1)[-1],
        "metadata": dict(file.Strings),
        "anchor": [
            round(anchor.EarthBasepointLongitude, 7),
            round(anchor.EarthBasepointLatitude, 7),
        ],
        "all_layers": sorted(paths),
        "layers": {name: layers[name].summary() for name in sorted(layers)},
        "solids": solids,
        "mesh": mesh,
    }


def record() -> dict:
    boundary = json.loads((GOLDEN / "boundary.geojson").read_text())["features"][0]["geometry"]
    bundle = pipeline.run(
        boundary, None, pipeline.Options(), Snapshot.open(GOLDEN / "snapshot"), run_id="golden"
    )
    return {
        "status": bundle.status,
        "missing": list(bundle.missing),
        "stats": bundle.stats,
        "dxf": dxf_record(bundle.files["dxf"]),
        "3dm": rhino_record(bundle.files["3dm"]),
    }


def differences(want: object, got: object, path: str = "") -> list[str]:
    """Every place `got` differs from `want`. Floats may differ by TOLERANCE."""
    if isinstance(want, dict) and isinstance(got, dict):
        out = [f"{path}/{k}: unexpected" for k in got.keys() - want.keys()]
        out += [f"{path}/{k}: gone" for k in want.keys() - got.keys()]
        for k in want.keys() & got.keys():
            out += differences(want[k], got[k], f"{path}/{k}")
        return sorted(out)
    if isinstance(want, list) and isinstance(got, list):
        if len(want) != len(got):
            return [f"{path}: {len(want)} items expected, got {len(got)}"]
        return [
            d
            for i, (w, g) in enumerate(zip(want, got, strict=True))
            for d in differences(w, g, f"{path}[{i}]")
        ]
    if isinstance(want, float) or isinstance(got, float):
        ok = (
            isinstance(want, int | float)
            and isinstance(got, int | float)
            and abs(want - got) <= TOLERANCE
        )
        return [] if ok else [f"{path}: expected {want}, got {got}"]
    return [] if want == got else [f"{path}: expected {want!r}, got {got!r}"]


def test_golden_site_exports_match_the_record() -> None:
    got = json.loads(json.dumps(record()))  # the same types a reloaded record has
    if UPDATE:
        EXPECTED.write_text(json.dumps(got, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
        pytest.skip(f"wrote {EXPECTED.name}: review its diff before committing")
    diff = differences(json.loads(EXPECTED.read_text()), got)
    assert not diff, "golden output changed (intended? run `make golden-update`):\n" + "\n".join(
        diff[:40]
    )


def test_the_comparison_notices_small_changes() -> None:
    want = {"a": {"n": 3, "xy": [1.0, 2.0]}, "s": "ft"}
    assert differences(want, {"a": {"n": 3, "xy": [1.002, 2.0]}, "s": "ft"}) == []
    assert differences(want, {"a": {"n": 3, "xy": [1.004, 2.0]}, "s": "ft"}) != []  # > 1 mm
    assert differences(want, {"a": {"n": 4, "xy": [1.0, 2.0]}, "s": "ft"}) != []  # a count
    assert differences(want, {"a": {"n": 3, "xy": [1.0, 2.0]}, "s": "m"}) != []
    assert differences(want, {"a": {"n": 3, "xy": [1.0]}, "s": "ft"}) != []
    assert differences(want, {"a": {"n": 3, "xy": [1.0, 2.0]}, "s": "ft", "new": 1}) != []
    assert differences(want, {"s": "ft"}) != []
