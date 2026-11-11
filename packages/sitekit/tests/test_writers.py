"""M6 tests (spec §5.5, §9 M6, §12 Writers and Golden): what every exported file contains."""

import dataclasses
import io
import json
from pathlib import Path

import ezdxf
import pytest
import rhino3dm
from shapely.geometry import Polygon, box

from sitekit import build, layers, writers
from sitekit.build import Mass
from sitekit.geometry import validate
from sitekit.sources.snapshot import Snapshot
from sitekit.writers import ExportMeta, WriterError, clean, dxf_text

GOLDEN = Path(__file__).parent / "golden" / "washington-park"
FT = 1 / 0.3048


def golden_model(unit: str) -> tuple[build.SiteModel, ExportMeta]:
    snap = Snapshot.open(GOLDEN / "snapshot")
    feature = json.loads((GOLDEN / "boundary.geojson").read_text())["features"][0]
    site = validate(feature["geometry"], coverage=snap.coverage())
    model = build.build(layers.read(snap, site), unit=unit)
    return model, ExportMeta.for_model(model, snapshot=snap.label, run_id="test-run")


@pytest.fixture(scope="module")
def golden() -> dict:
    model, meta = golden_model("ft")
    dxf, rhino = writers.write_dxf(model, meta), writers.write_3dm(model, meta)
    return {
        "model": model,
        "meta": meta,
        "dxf_bytes": dxf,
        "dxf": writers.inspect_dxf(dxf),
        "3dm_bytes": rhino,
        "3dm": writers.inspect_3dm(rhino),
    }


# --- no file without credit ---------------------------------------------------------------


@pytest.mark.parametrize("write", [writers.write_dxf, writers.write_3dm])
def test_refuses_to_write_without_sources(golden: dict, write) -> None:
    with pytest.raises(WriterError, match="no data sources"):
        write(golden["model"], dataclasses.replace(golden["meta"], sources=()))


@pytest.mark.parametrize("field", ["attribution", "license", "version"])
def test_refuses_a_source_without_credit_details(golden: dict, field: str) -> None:
    broken = dataclasses.replace(golden["meta"].sources[0], **{field: " "})
    meta = dataclasses.replace(golden["meta"], sources=(broken,))
    with pytest.raises(WriterError, match="lacks"):
        writers.write_dxf(golden["model"], meta)


@pytest.mark.parametrize("change", [{"unit": "yd"}, {"snapshot": ""}, {"run_id": ""}, {"crs": ""}])
def test_refuses_incomplete_metadata(golden: dict, change: dict) -> None:
    with pytest.raises(WriterError):
        writers.write_3dm(golden["model"], dataclasses.replace(golden["meta"], **change))


# --- metadata and attribution, in both formats ---------------------------------------------


@pytest.mark.parametrize("fmt", ["dxf", "3dm"])
def test_file_states_unit_origin_snapshot_and_credit(golden: dict, fmt: str) -> None:
    info, meta = golden[fmt], golden["meta"]
    assert info["unit"] == "ft"
    assert info["meta"] == meta.strings()
    assert info["meta"]["archimap_crs"] == "EPSG:32618"
    assert info["meta"]["archimap_origin_easting_m"] == "569800"
    assert info["meta"]["archimap_snapshot"] == "golden-washington-park@2026.11"
    for credit in ("OpenStreetMap contributors", "Overture Maps Foundation", "NJ Office of GIS"):
        assert credit in info["meta"]["archimap_attribution"]
    assert "Open Database License" in info["meta"]["archimap_licenses"]


@pytest.mark.parametrize("fmt", ["dxf", "3dm"])
def test_credit_and_origin_are_visible_in_the_drawing(golden: dict, fmt: str) -> None:
    visible = " ".join(golden[fmt]["texts"])
    assert "© OpenStreetMap contributors" in visible
    assert "Open Database License" in visible
    assert "Origin 0,0 = EPSG:32618 E 569800 m, N 4510651 m" in visible


def test_3dm_is_anchored_to_the_earth(golden: dict) -> None:
    assert golden["3dm"]["anchor_lonlat"] == pytest.approx(golden["meta"].origin_lonlat)


# --- layers and content --------------------------------------------------------------------


def test_dxf_layers(golden: dict) -> None:
    assert golden["dxf"]["layers"] == sorted(writers.DXF_LAYER.values())
    counts = golden["dxf"]["counts"]
    assert counts["SITE-BOUNDARY"] == 1
    assert counts["BLDG-FOOTPRINT"] >= 247 and counts["PARCEL"] >= 552
    assert counts["TOPO-MAJOR"] > 0 and counts["TOPO-MINOR"] > 0 and counts["ROAD-EDGE"] > 0
    assert not any(layer.startswith("FIELD-") for layer in counts)  # field layers ship empty


def test_3dm_layers(golden: dict) -> None:
    info = golden["3dm"]
    assert set(writers.RHINO_LAYER.values()) <= set(info["layers"])
    counts = info["counts"]
    assert counts["Terrain::Mesh"] == 1 and counts["Site::Boundary"] == 1
    assert counts["Buildings::Massing"] + counts["Buildings::Massing (estimated)"] >= 247
    assert not any(layer.startswith("Field::") for layer in counts)


def test_estimated_heights_are_on_their_own_layer(golden: dict) -> None:
    stats = golden["model"].stats
    assert golden["3dm"]["counts"]["Buildings::Massing (estimated)"] >= stats["heights_estimated"]
    assert set(golden["3dm"]["height_sources"]) == set(stats["height_sources"])


def test_massing_is_solid_and_sits_on_the_terrain(golden: dict) -> None:
    file = rhino3dm.File3dm.FromByteArray(golden["3dm_bytes"])
    solids = [o.Geometry for o in file.Objects if isinstance(o.Geometry, rhino3dm.Extrusion)]
    assert solids and all(s.IsSolid and s.IsValid for s in solids)
    lowest = min(s.GetBoundingBox().Min.Z for s in solids)
    assert lowest == pytest.approx(min(m.base_z for m in golden["model"].buildings) * FT)


def test_units_scale_everything(golden: dict) -> None:
    model, meta = golden_model("m")
    metric = writers.inspect_dxf(writers.write_dxf(model, meta))
    assert metric["unit"] == "m"
    assert golden["dxf"]["bbox"] == pytest.approx([v * FT for v in metric["bbox"]], rel=1e-6)


def test_contours_are_at_true_elevation_in_file_units(golden: dict) -> None:
    levels = golden["dxf"]["elevations"]
    assert levels == pytest.approx([c.elevation_m * FT for c in golden["model"].contours])
    assert all(round(v, 3) % 2 == 0 for v in levels)  # 2 ft interval, in feet


@pytest.mark.parametrize("fmt", ["dxf", "3dm"])
def test_geometry_is_near_the_origin_and_inside_the_boundary(golden: dict, fmt: str) -> None:
    bounds = [v * FT for v in golden["model"].boundary.bounds]
    box_ = golden[fmt]["bbox"]
    got = (
        box_[0],
        box_[1],
        box_[-3] if fmt == "3dm" else box_[2],
        box_[-2] if fmt == "3dm" else box_[3],
    )
    assert got[0] >= bounds[0] - 0.01 and got[1] >= bounds[1] - 0.01
    assert got[2] <= bounds[2] + 0.01 and got[3] <= bounds[3] + 0.01
    assert max(abs(v) for v in got) < 3000  # feet: nothing is out at UTM coordinates


def test_dxf_passes_an_audit_and_has_nothing_but_plain_entities(golden: dict) -> None:
    doc = ezdxf.read(io.StringIO(golden["dxf_bytes"].decode("utf-8")))
    assert not doc.audit().errors
    assert {e.dxftype() for e in doc.modelspace()} == {"LWPOLYLINE", "TEXT", "LINE"}
    assert len(doc.blocks) == 2  # only model space and paper space: no blocks, no xrefs


# --- hostile text from data ----------------------------------------------------------------


def test_text_is_cleaned() -> None:
    assert clean("a\x00b\nc\td  e") == "a b c d e"
    assert len(clean("x" * 5000)) == writers.MAX_TEXT
    assert dxf_text("%%u^Jowned%%%%%") == "%u Jowned%"
    assert "<script>" in clean("<script>")  # plain text in CAD: kept as text, never run


def test_hostile_names_end_up_as_inert_text(golden: dict) -> None:
    evil = "%%u^J\x00\n<script>alert(1)</script> ../../etc/passwd"
    model = golden["model"]
    b = model.buildings[0]
    masses = (Mass(b.id, b.footprint, b.base_z, b.height_m, b.height_source, evil, None),)
    parcel = dataclasses.replace(model.parcels[0], block=evil, lot=None)
    model = dataclasses.replace(model, buildings=masses, parcels=(parcel,))
    dxf = writers.inspect_dxf(writers.write_dxf(model, golden["meta"]))
    label = next(t for t in dxf["texts"] if "script" in t)
    assert "%%" not in label and "^" not in label and "\n" not in label and "\x00" not in label
    file = rhino3dm.File3dm.FromByteArray(writers.write_3dm(model, golden["meta"]))
    names = [o.Attributes.Name for o in file.Objects if "script" in o.Attributes.Name]
    assert names and all(n.isprintable() for n in names)


def test_a_courtyard_stays_a_courtyard(golden: dict) -> None:
    ring = box(0, 0, 20, 20).difference(box(5, 5, 15, 15))
    assert isinstance(ring, Polygon)
    b = golden["model"].buildings[0]
    model = dataclasses.replace(
        golden["model"], buildings=(Mass("yard", ring, 10.0, 9.0, "measured", None, None),)
    )
    file = rhino3dm.File3dm.FromByteArray(writers.write_3dm(model, golden["meta"]))
    (solid,) = [o.Geometry for o in file.Objects if isinstance(o.Geometry, rhino3dm.Extrusion)]
    assert solid.ProfileCount == 2 and solid.IsValid
    assert b is not None
