"""M7 contract tests (spec §8, §4.1, §5.1): what `pipeline.run` and `sitekit run` promise."""

import dataclasses
import io
import json
import shutil
from pathlib import Path

import ezdxf
import pytest
from shapely.geometry import box

from sitekit import build, layers, pipeline, writers
from sitekit.cli import main
from sitekit.geometry import ErrorCode, ValidationError, validate
from sitekit.pipeline import ExportBundle, Options, PipelineError
from sitekit.sources.snapshot import Snapshot
from sitekit.writers import ExportMeta

GOLDEN = Path(__file__).parent / "golden" / "washington-park"
BOUNDARY = json.loads((GOLDEN / "boundary.geojson").read_text())["features"][0]["geometry"]
FT = 1 / 0.3048


def snapshot() -> Snapshot:
    return Snapshot.open(GOLDEN / "snapshot")


def without(tmp_path: Path, layer: str) -> Snapshot:
    """The golden snapshot minus one layer."""
    copy = tmp_path / "snapshot"
    shutil.copytree(GOLDEN / "snapshot", copy)
    manifest = json.loads((copy / "manifest.json").read_text())
    del manifest["layers"][layer]
    (copy / "manifest.json").write_text(json.dumps(manifest))
    return Snapshot.open(copy)


def polygon(shape) -> dict:
    return {"type": "Polygon", "coordinates": [[list(c) for c in shape.exterior.coords]]}


@pytest.fixture(scope="module")
def bundle() -> ExportBundle:
    return pipeline.run(BOUNDARY, None, Options(), snapshot(), run_id="test")


# --- options ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs", [{"formats": ()}, {"formats": ("dxf", "dxf")}, {"formats": ("pdf",)}, {"unit": "yd"}]
)
def test_bad_options_are_rejected(kwargs: dict) -> None:
    with pytest.raises(ValueError, match=r"format|unit"):
        Options(**kwargs)


# --- the happy path -----------------------------------------------------------------------


def test_golden_site_succeeds_with_both_files(bundle: ExportBundle) -> None:
    assert bundle.status == "succeeded" and bundle.missing == ()
    assert list(bundle.files) == ["dxf", "3dm"]
    assert writers.inspect_dxf(bundle.files["dxf"])["counts"]["SITE-BOUNDARY"] == 1
    assert writers.inspect_3dm(bundle.files["3dm"])["counts"]["Terrain::Mesh"] == 1


def test_bundle_reports_sources_meta_and_stats(bundle: ExportBundle) -> None:
    assert [s.id for s in bundle.sources_used] == [
        "overture-buildings",
        "overture-transportation",
        "nj-modiv-parcels",
        "usgs-3dep-1m",
    ]
    assert bundle.meta.unit == "ft" and bundle.meta.run_id == "test"
    assert bundle.meta.snapshot == "golden-washington-park@2026.11"
    assert sum(bundle.stats["height_sources"].values()) == 247


def test_only_the_requested_formats_and_unit() -> None:
    result = pipeline.run(
        BOUNDARY, None, Options(formats=("dxf",), unit="m"), snapshot(), run_id="t"
    )
    assert list(result.files) == ["dxf"]
    assert writers.inspect_dxf(result.files["dxf"])["unit"] == "m"


def test_site_lot_is_exported() -> None:
    lot = polygon(box(-74.1740, 40.7436, -74.1735, 40.7440))
    result = pipeline.run(BOUNDARY, lot, Options(formats=("dxf",)), snapshot(), run_id="t")
    assert writers.inspect_dxf(result.files["dxf"])["counts"]["SITE-LOT"] == 1


def test_same_inputs_same_output(bundle: ExportBundle) -> None:
    again = pipeline.run(BOUNDARY, None, Options(), snapshot(), run_id="test")
    assert again.stats == bundle.stats and again.meta == bundle.meta
    for fmt, inspect in pipeline.INSPECTORS.items():
        assert inspect(again.files[fmt]) == inspect(bundle.files[fmt])


# --- progress -----------------------------------------------------------------------------


def test_progress_follows_the_spec_and_ends_at_100() -> None:
    seen: list[int] = []
    pipeline.run(BOUNDARY, None, Options(), snapshot(), run_id="t", progress=seen.append)
    assert seen == [5, 30, 45, 70, 95, 100]


def test_a_failed_run_never_reports_100(tmp_path: Path) -> None:
    seen: list[int] = []
    with pytest.raises(PipelineError):
        pipeline.run(
            BOUNDARY, None, Options(), without(tmp_path, "dem"), run_id="t", progress=seen.append
        )
    assert 100 not in seen and seen == sorted(seen)


# --- whose fault: the input's, or ours ----------------------------------------------------


def test_invalid_polygon_is_a_validation_error_not_a_pipeline_error() -> None:
    a, b, c, d = [list(p) for p in box(-74.175, 40.742, -74.172, 40.745).exterior.coords][:4]
    bowtie = {"type": "Polygon", "coordinates": [[a, c, b, d, a]]}
    with pytest.raises(ValidationError) as info:
        pipeline.run(bowtie, None, Options(), snapshot(), run_id="t")
    assert info.value.code is ErrorCode.SELF_INTERSECTION


def test_site_outside_the_snapshot_is_data_unavailable() -> None:
    jersey_city = polygon(box(-74.045, 40.715, -74.040, 40.719))
    with pytest.raises(PipelineError) as info:
        pipeline.run(jersey_city, None, Options(), snapshot(), run_id="t")
    assert info.value.code == "data_unavailable"


# --- required vs optional layers (spec §4.1) ----------------------------------------------


@pytest.mark.parametrize("layer", ["buildings", "dem"])
def test_a_missing_required_layer_fails_the_run(tmp_path: Path, layer: str) -> None:
    with pytest.raises(PipelineError) as info:
        pipeline.run(BOUNDARY, None, Options(), without(tmp_path, layer), run_id="t")
    assert (info.value.code, info.value.layer) == ("data_unavailable", layer)


@pytest.mark.parametrize("layer", ["parcels", "roads"])
def test_a_missing_optional_layer_gives_a_partial_run(tmp_path: Path, layer: str) -> None:
    result = pipeline.run(BOUNDARY, None, Options(), without(tmp_path, layer), run_id="t")
    assert result.status == "partial" and result.missing == (layer,)
    assert list(result.files) == ["dxf", "3dm"]  # still delivered, still verified


# --- step 8: verify -----------------------------------------------------------------------


def golden_model(unit: str = "ft") -> tuple[build.SiteModel, ExportMeta]:
    snap = snapshot()
    model = build.build(layers.read(snap, validate(BOUNDARY, coverage=snap.coverage())), unit=unit)
    return model, ExportMeta.for_model(model, snapshot=snap.label, run_id="test")


@pytest.mark.parametrize("fmt", ["dxf", "3dm"])
def test_a_good_file_passes_verification(fmt: str) -> None:
    model, meta = golden_model()
    pipeline.verify_export(fmt, pipeline.WRITERS[fmt](model, meta), model, meta)


@pytest.mark.parametrize("fmt", ["dxf", "3dm"])
def test_verification_catches_wrong_unit_wrong_credits_and_stray_geometry(fmt: str) -> None:
    model, meta = golden_model()
    data = pipeline.WRITERS[fmt](model, meta)
    metric_model, metric_meta = golden_model("m")
    other_run = dataclasses.replace(meta, snapshot="some-other-snapshot@1")
    smaller = dataclasses.replace(model, boundary=model.boundary.buffer(-30))
    cases = {
        "unit": (pipeline.WRITERS[fmt](metric_model, metric_meta), model, meta),
        "metadata": (data, model, other_run),
        "geometry": (data, smaller, meta),
        "unreadable": (b"not a cad file", model, meta),
    }
    for name, (file, expected_model, expected_meta) in cases.items():
        with pytest.raises(PipelineError) as info:
            pipeline.verify_export(fmt, file, expected_model, expected_meta)
        assert (info.value.code, info.value.layer) == ("verify_failed", fmt), name


@pytest.mark.parametrize("fmt", ["dxf", "3dm"])
def test_verification_needs_a_credit_shown_when_the_file_opens(
    fmt: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    model, meta = golden_model()
    if fmt == "3dm":  # the credit line's layer switched off too
        monkeypatch.setattr(writers, "HIDDEN_3DM", writers.HIDDEN_3DM | {"credit"})
        data = writers.write_3dm(model, meta)
    else:  # the credits' layer switched off
        doc = ezdxf.read(io.StringIO(writers.write_dxf(model, meta).decode("utf-8")))
        doc.layers.get("META-ATTRIBUTION").off()
        out = io.StringIO()
        doc.write(out)
        data = out.getvalue().encode("utf-8")
    with pytest.raises(PipelineError) as info:
        pipeline.verify_export(fmt, data, model, meta)
    assert (info.value.code, info.value.layer) == ("verify_failed", fmt)
    assert "no credit is visible" in str(info.value)


# --- sitekit run (spec §5.1) --------------------------------------------------------------


def cli(tmp_path: Path, *extra: str, boundary: Path | None = None, snap: Path | None = None) -> int:
    return main(
        [
            "run",
            "--boundary",
            str(boundary or GOLDEN / "boundary.geojson"),
            "--snapshot",
            str(snap or GOLDEN / "snapshot"),
            "--out",
            str(tmp_path / "out"),
            *extra,
        ]
    )


def test_cli_writes_files_and_manifest(tmp_path: Path) -> None:
    assert cli(tmp_path) == 0
    out = tmp_path / "out"
    assert {p.name for p in out.iterdir()} == {"site.dxf", "site.3dm", "manifest.json"}
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["status"] == "succeeded" and manifest["missing"] == []
    assert manifest["snapshot"] == "golden-washington-park@2026.11"
    assert manifest["crs"] == "EPSG:32618" and manifest["unit"] == "ft"
    assert manifest["origin"]["easting_m"] == 569800
    assert len(manifest["sources"]) == 4 and all(s["attribution"] for s in manifest["sources"])
    assert sum(manifest["height_stats"].values()) == 247


def test_cli_exit_code_3_for_partial(tmp_path: Path) -> None:
    assert cli(tmp_path, snap=without(tmp_path, "parcels").root) == 3
    assert json.loads((tmp_path / "out" / "manifest.json").read_text())["missing"] == ["parcels"]


def test_cli_exit_code_2_for_an_invalid_polygon(tmp_path: Path, capsys) -> None:
    bad = tmp_path / "bad.geojson"
    bad.write_text(json.dumps({"type": "Point", "coordinates": [-74.17, 40.74]}))
    assert cli(tmp_path, boundary=bad) == 2
    assert "not_polygon" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()  # nothing is written for a rejected input


def test_cli_exit_code_1_when_the_run_fails(tmp_path: Path, capsys) -> None:
    assert cli(tmp_path, snap=without(tmp_path, "dem").root) == 1
    assert "data_unavailable" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_cli_exit_code_2_for_bad_options_or_files(tmp_path: Path) -> None:
    assert cli(tmp_path, "--formats", "pdf") == 2
    assert cli(tmp_path, boundary=tmp_path / "missing.geojson") == 2
