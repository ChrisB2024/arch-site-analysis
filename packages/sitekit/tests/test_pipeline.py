"""M7 contract tests (spec §8, §4.1, §5.1): what `pipeline.run` and `sitekit run` promise."""

import dataclasses
import io
import json
import shutil
from pathlib import Path

import ezdxf
import pytest
from shapely.geometry import box

from sitekit import build, diagrams, layers, pipeline, sheets, writers
from sitekit.cli import main
from sitekit.geometry import ErrorCode, ValidationError, validate
from sitekit.pipeline import ExportBundle, Options, PipelineError
from sitekit.presets import PRESETS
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


DIAGRAM = ("site_base", "solid_void")


@pytest.mark.parametrize(
    ("kwargs", "names"),
    [
        ({"layers": ()}, "layers"),  # site_base is always included
        ({"layers": ("solid_void",), "formats": ("svg",)}, "layers"),
        ({"layers": ("site_base", "site_base")}, "layers"),
        ({"layers": ("site_base", "zoning_uses")}, "layers"),  # not built yet
        ({"layers": ("site_base", "proposed_massing")}, "layers"),
        ({"formats": ("dxf", "svg")}, "format"),  # a sheet, but no diagram to draw
        ({"layers": DIAGRAM, "formats": ("dxf",)}, "diagram"),  # a diagram, but no sheet
        ({"layers": DIAGRAM, "formats": ("svg",), "style": "fancy"}, "style"),
    ],
)
def test_options_refuse_what_the_spec_refuses(kwargs: dict, names: str) -> None:
    with pytest.raises(ValueError, match=names):
        Options(**kwargs)


def test_options_accept_a_diagram_with_a_sheet() -> None:
    both = Options(layers=("solid_void", "site_base"), formats=("pdf", "dxf"))
    assert both.diagrams == ("solid_void",)
    sheet_only = Options(layers=DIAGRAM, formats=("svg",), style="plain")
    assert sheet_only.diagrams == ("solid_void",)
    assert Options().diagrams == ()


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
    assert seen == [5, 30, 45, 70, 85, 95, 100]  # step 6 reports 85 with or without diagrams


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


# --- diagrams and sheets (spec §8 step 6, §5.7) ------------------------------------------

EVERYTHING = Options(layers=DIAGRAM, formats=("dxf", "svg", "pdf", "png"))


@pytest.fixture(scope="module")
def with_sheets() -> ExportBundle:
    return pipeline.run(BOUNDARY, None, EVERYTHING, snapshot(), run_id="test")


def test_the_site_base_and_the_sheets_come_back_apart(with_sheets: ExportBundle) -> None:
    assert list(with_sheets.files) == ["dxf"]  # only the CAD formats asked for
    assert list(with_sheets.sheets) == [
        ("solid_void", "svg"),
        ("solid_void", "pdf"),
        ("solid_void", "png"),
    ]  # formats in the order asked


def test_a_sheet_is_the_diagram_in_the_preset(with_sheets: ExportBundle) -> None:
    model, meta = golden_model()
    expected = sheets.write_svg(diagrams.solid_void(model), PRESETS["plain"], meta)
    assert with_sheets.sheets[("solid_void", "svg")] == expected


def test_a_run_can_ask_for_sheets_only() -> None:
    result = pipeline.run(
        BOUNDARY, None, Options(layers=DIAGRAM, formats=("svg",)), snapshot(), run_id="test"
    )
    assert result.files == {} and list(result.sheets) == [("solid_void", "svg")]


def test_no_diagram_asked_no_sheets(bundle: ExportBundle) -> None:
    assert bundle.sheets == {}


def test_sheets_are_the_same_whatever_order_things_were_ticked_in(
    with_sheets: ExportBundle,
) -> None:
    ticked = Options(layers=("solid_void", "site_base"), formats=("dxf", "svg", "pdf", "png"))
    again = pipeline.run(BOUNDARY, None, ticked, snapshot(), run_id="test")
    assert again.sheets == with_sheets.sheets


def test_progress_with_diagrams() -> None:
    seen: list[int] = []
    pipeline.run(BOUNDARY, None, EVERYTHING, snapshot(), run_id="t", progress=seen.append)
    assert seen == [5, 30, 45, 70, 85, 95, 100]


def test_a_sheet_that_cant_be_written_fails_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args) -> bytes:
        raise writers.WriterError("the area doesn't fit an ARCH E sheet")

    monkeypatch.setitem(sheets.WRITERS, "pdf", refuse)
    with pytest.raises(PipelineError) as info:
        pipeline.run(BOUNDARY, None, EVERYTHING, snapshot(), run_id="t")
    assert (info.value.code, info.value.layer) == ("write_failed", "pdf")


def test_a_sheet_that_fails_verification_fails_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sheets.WRITERS, "svg", lambda *_args: b"<svg/>")
    seen: list[int] = []
    with pytest.raises(PipelineError) as info:
        pipeline.run(BOUNDARY, None, EVERYTHING, snapshot(), run_id="t", progress=seen.append)
    assert (info.value.code, info.value.layer) == ("verify_failed", "svg")
    assert 100 not in seen


# --- verifying sheets (spec §5.7 "Verify") -------------------------------------------------


@pytest.fixture(scope="module")
def golden_sheets() -> tuple[diagrams.Diagram, ExportMeta, dict[str, bytes]]:
    model, meta = golden_model()
    diagram = diagrams.solid_void(model)
    written = {fmt: sheets.WRITERS[fmt](diagram, PRESETS["plain"], meta) for fmt in sheets.WRITERS}
    return diagram, meta, written


def refused(fmt: str, data: bytes, diagram, meta) -> str:
    with pytest.raises(PipelineError) as info:
        pipeline.verify_sheet(fmt, data, diagram, meta)
    assert (info.value.code, info.value.layer) == ("verify_failed", fmt)
    return str(info.value)


@pytest.mark.parametrize("fmt", ["svg", "pdf", "png"])
def test_a_good_sheet_passes(golden_sheets, fmt: str) -> None:
    diagram, meta, written = golden_sheets
    pipeline.verify_sheet(fmt, written[fmt], diagram, meta)


@pytest.mark.parametrize("fmt", ["svg", "pdf", "png"])
def test_an_unreadable_sheet_is_refused(golden_sheets, fmt: str) -> None:
    diagram, meta, _ = golden_sheets
    assert "re-opened" in refused(fmt, b"not a sheet", diagram, meta)


@pytest.mark.parametrize("fmt", ["svg", "pdf", "png"])
def test_a_sheet_in_the_wrong_unit_is_refused(golden_sheets, fmt: str) -> None:
    diagram, meta, written = golden_sheets
    metric = dataclasses.replace(meta, unit="m")
    assert "unit" in refused(fmt, written[fmt], diagram, metric)


@pytest.mark.parametrize("fmt", ["svg", "pdf", "png"])
def test_a_sheet_from_another_run_is_refused(golden_sheets, fmt: str) -> None:
    diagram, meta, written = golden_sheets
    other = dataclasses.replace(meta, run_id="another-run")
    assert "metadata" in refused(fmt, written[fmt], diagram, other)


@pytest.mark.parametrize("fmt", ["svg", "pdf", "png"])
def test_a_sheet_of_another_diagram_is_refused(golden_sheets, fmt: str) -> None:
    diagram, meta, written = golden_sheets
    other = dataclasses.replace(diagram, id="zoning_uses")
    assert "diagram" in refused(fmt, written[fmt], other, meta)


@pytest.mark.parametrize("fmt", ["svg", "pdf"])
def test_a_sheet_without_printed_credits_is_refused(
    golden_sheets, fmt: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    diagram, meta, _ = golden_sheets
    monkeypatch.setattr(sheets, "credit_lines", lambda *_args: ())  # metadata still right
    data = sheets.WRITERS[fmt](diagram, PRESETS["plain"], meta)
    monkeypatch.undo()
    assert "attribution" in refused(fmt, data, diagram, meta)


def test_an_svg_with_a_script_is_refused(golden_sheets) -> None:
    diagram, meta, written = golden_sheets
    data = written["svg"].replace(b"</svg>", b"<script>alert(1)</script></svg>")
    assert "unsafe" in refused("svg", data, diagram, meta)


def test_a_png_of_the_wrong_page_is_refused(golden_sheets, monkeypatch) -> None:
    diagram, meta, _ = golden_sheets
    monkeypatch.setattr(sheets, "png_dpi", lambda _size: 50)  # metadata still right
    data = sheets.write_png(diagram, PRESETS["plain"], meta)
    monkeypatch.undo()
    assert "size" in refused("png", data, diagram, meta)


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


def test_cli_writes_each_sheet_by_diagram_and_format(tmp_path: Path) -> None:
    assert cli(tmp_path, "--layers", "site_base,solid_void", "--formats", "dxf,pdf,svg") == 0
    out = tmp_path / "out"
    assert {p.name for p in out.iterdir()} == {
        "site.dxf",
        "solid_void.pdf",
        "solid_void.svg",
        "manifest.json",
    }
    listed = json.loads((out / "manifest.json").read_text())["files"]
    assert [f["name"] for f in listed] == ["site.dxf", "solid_void.pdf", "solid_void.svg"]
    assert (out / "solid_void.pdf").read_bytes().startswith(b"%PDF")


@pytest.mark.parametrize(
    "extra",
    [
        ("--layers", "site_base,solid_void"),  # a diagram, but no sheet format
        ("--layers", "solid_void", "--formats", "pdf"),  # no site base
        ("--layers", "site_base,solid_void", "--formats", "pdf", "--style", "ink"),
    ],
)
def test_cli_exit_code_2_for_bad_diagram_options(tmp_path: Path, extra: tuple) -> None:
    assert cli(tmp_path, *extra) == 2
    assert not (tmp_path / "out").exists()
