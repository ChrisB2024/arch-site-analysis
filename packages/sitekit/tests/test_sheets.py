"""M6 sheet tests (spec §5.7 Sheets and Presets): scale, page, groups, credits, T1, B6."""

import json
import math
import re
from dataclasses import replace
from pathlib import Path
from types import MappingProxyType

import numpy as np
import pytest
from shapely.geometry import Polygon, box

from sitekit import build, diagrams, layers, sheets
from sitekit.build import Mass, SiteModel
from sitekit.crs import Frame
from sitekit.geometry import validate
from sitekit.presets import PRESETS, Preset, Style
from sitekit.sources.snapshot import Snapshot, SourceRef
from sitekit.writers import ExportMeta, WriterError

GOLDEN = Path(__file__).parent / "golden" / "washington-park"
PLAIN = PRESETS["plain"]
SOURCE = SourceRef(
    "overture-buildings",
    "Overture Maps buildings",
    "2026-10-21.0",
    "ODbL-1.0",
    "© OpenStreetMap contributors; © Overture Maps Foundation",
    "https://overturemaps.org",
)


def model(*footprints, boundary: Polygon, site: Polygon | None = None, unit="ft") -> SiteModel:
    masses = tuple(
        Mass(f"b{i}", f, 0.0, 10.0, "measured", None, None) for i, f in enumerate(footprints)
    )
    return SiteModel(
        frame=Frame("EPSG:32618", (569800, 4510651)),
        unit=unit,
        boundary=boundary,
        site=site,
        buildings=masses,
        road_surface=None,
        centerlines=(),
        parcels=(),
        contours=(),
        mesh=None,
        ground=None,
        sources=(SOURCE,),
        missing=(),
    )


def meta_for(m: SiteModel, **changes) -> ExportMeta:
    return replace(ExportMeta.for_model(m, snapshot="test@1", run_id="run-1"), **changes)


def sheet(m: SiteModel, fmt: str = "svg", meta: ExportMeta | None = None) -> bytes:
    return sheets.WRITERS[fmt](diagrams.solid_void(m), PLAIN, meta or meta_for(m))


SQUARE = box(-100, -100, 100, 100)
SMALL = model(box(-20, -20, 0, 0), box(10, 10, 30, 40), boundary=SQUARE, site=box(5, 5, 35, 45))


@pytest.fixture(scope="module")
def golden() -> SiteModel:
    snap = Snapshot.open(GOLDEN / "snapshot")
    feature = json.loads((GOLDEN / "boundary.geojson").read_text())["features"][0]
    site = validate(feature["geometry"], coverage=snap.coverage())
    return build.build(layers.read(snap, site), unit="ft")


# --- presets -------------------------------------------------------------------------------


def test_plain_styles_every_role() -> None:
    assert set(PLAIN.styles) == set(diagrams.ROLES)


def test_a_preset_missing_a_role_cant_be_made() -> None:
    styles = {r: Style(fill="#000000", stroke=None) for r in diagrams.ROLES if r != "lot"}
    with pytest.raises(ValueError, match="no style for"):
        Preset("x", "X", MappingProxyType(styles))


@pytest.mark.parametrize(
    "kwargs",
    [
        {"fill": "black", "stroke": None},  # not #rrggbb
        {"fill": "#00000g", "stroke": None},
        {"fill": None, "stroke": '#000000" onload="x'},  # can't smuggle markup
        {"fill": None, "stroke": None, "stroke_pt": 1.0},  # a width needs a stroke
        {"fill": None, "stroke": "#000000", "stroke_pt": 0.0},
        {"fill": None, "stroke": "#000000", "stroke_pt": 1.0, "dash": (4.0,)},  # pairs only
        {"fill": None, "stroke": "#000000", "stroke_pt": 1.0, "dash": (4.0, -1.0)},
    ],
)
def test_a_bad_style_cant_be_made(kwargs: dict) -> None:
    with pytest.raises(ValueError):
        Style(**kwargs)


# --- scale and page (spec §5.7 Sheets, §16-50) ---------------------------------------------


def test_a_small_site_prints_at_the_largest_scale_on_the_smallest_page() -> None:
    lay = sheets.layout(SQUARE, meta_for(SMALL))
    assert (lay.page, lay.scale.label) == ("ARCH A", '1" = 100\'-0"')
    assert lay.size_in == (9, 12)


def test_metric_runs_use_metric_scales() -> None:
    m = model(boundary=SQUARE, unit="m")
    assert sheets.layout(SQUARE, meta_for(m)).scale.label == "1:1000"


def test_a_wide_site_prints_landscape() -> None:
    wide = box(-150, -40, 150, 40)
    w, h = sheets.layout(wide, meta_for(model(boundary=wide))).size_in
    assert w > h


def test_a_big_site_steps_down_the_scale_ladder() -> None:
    big = box(-750, -750, 750, 750)  # 4921 ft across: 49" at 1" = 100', too big for ARCH E
    lay = sheets.layout(big, meta_for(model(boundary=big)))
    assert (lay.page, lay.scale.label) == ("ARCH E", '1" = 200\'-0"')


def test_an_area_too_long_for_any_sheet_fails() -> None:
    strip = box(-10_000, -10, 10_000, 10)  # 20 km: 82" long even at 1" = 800'
    with pytest.raises(WriterError, match="doesn't fit"):
        sheets.layout(strip, meta_for(model(boundary=strip)))


def test_the_drawing_area_holds_the_boundary_with_room_to_spare() -> None:
    lay = sheets.layout(SQUARE, meta_for(SMALL))
    x0, y0, x1, y1 = lay.drawing_in
    side = 200 * lay.scale.inches_per_m
    assert x1 - x0 >= side + 2 * sheets.CLEAR_IN
    assert y1 - y0 >= side + 2 * sheets.CLEAR_IN
    assert x0 >= sheets.MARGIN_IN and x1 <= lay.size_in[0] - sheets.MARGIN_IN


def _solid_widths_pt(svg: bytes) -> list[float]:
    group = re.search(rb'<g id="FIG-SOLID">(.*?)</g>', svg, re.S).group(1)
    widths = []
    for d in re.findall(rb'd="([^"]+)"', group):
        xy = np.array([float(v) for v in re.findall(rb"-?\d+\.?\d*", d)]).reshape(-1, 2)
        widths.append(xy[:, 0].max() - xy[:, 0].min())
    return widths


@pytest.mark.parametrize(("unit", "pt_per_m"), [("m", 72 / 25.4), ("ft", 72 / 100 * 3.28084)])
def test_the_drawing_is_to_scale(unit: str, pt_per_m: float) -> None:
    # 1:1000: 10 m is 10 mm. 1" = 100': 10 m is 32.8 ft, 0.328".
    m = model(box(0, 0, 10, 10), boundary=SQUARE, unit=unit)
    assert _solid_widths_pt(sheet(m)) == [pytest.approx(10 * pt_per_m, abs=1e-3)]


# --- what's on the sheet -------------------------------------------------------------------


def test_svg_groups_are_the_diagrams_in_order_then_the_sheet() -> None:
    groups = sheets.inspect_svg(sheet(SMALL))["groups"]
    drawn = [g for g in groups if g in ("FIG-VOID", "FIG-SOLID", "SITE-LOT", "SITE-BOUNDARY")]
    assert drawn == ["FIG-VOID", "FIG-SOLID", "SITE-LOT", "SITE-BOUNDARY"]
    for part in ("SHEET-BORDER", "SHEET-TITLE", "SHEET-SCALE", "SHEET-NORTH", "SHEET-CREDITS"):
        assert part in groups


def test_an_empty_group_is_still_a_group() -> None:
    groups = sheets.inspect_svg(sheet(model(boundary=SQUARE)))["groups"]
    assert "FIG-SOLID" in groups  # no buildings: nothing to draw, but the layer is there


def _first_path(svg: str, group_id: str) -> str:
    return re.search(rf'<g id="{group_id}">\s*(<path [^>]*>)', svg).group(1)


def test_the_preset_styles_each_group() -> None:
    svg = sheet(SMALL).decode()
    # Black fill is SVG's default, so matplotlib leaves it out: no style means black.
    solid = _first_path(svg, "FIG-SOLID")
    assert "style=" not in solid or "fill: #000000" in solid
    assert "fill: #ffffff" in _first_path(svg, "FIG-VOID")
    lot = _first_path(svg, "SITE-LOT")
    assert "stroke: #d0021b" in lot and "fill: none" in lot
    assert "stroke-dasharray: 4,2" in lot  # the preset's dash, in points, not scaled
    boundary = _first_path(svg, "SITE-BOUNDARY")  # 1 pt is SVG's default width, also left out
    assert "stroke: #000000" in boundary and "stroke-width" not in boundary


def test_the_footer_names_the_diagram_scale_and_run() -> None:
    texts = " ".join(sheets.inspect_svg(sheet(SMALL))["texts"])
    for words in ("Solid–void", 'Scale 1" = 100\'-0"', "test@1", "run-1", "ARCH A"):  # noqa: RUF001
        assert words in texts


def squash(*texts: str) -> str:
    return "".join("".join(texts).split())


@pytest.mark.parametrize("fmt", ["svg", "pdf"])
def test_full_credits_are_printed(fmt: str) -> None:
    meta = meta_for(SMALL)
    texts = squash(*sheets.INSPECTORS[fmt](sheet(SMALL, fmt))["texts"])
    for part in (meta.attribution, meta.licenses, meta.origin_text):
        assert squash(part) in texts


@pytest.mark.parametrize("fmt", ["svg", "pdf", "png"])
def test_metadata_round_trips(fmt: str) -> None:
    info = sheets.INSPECTORS[fmt](sheet(SMALL, fmt))
    assert info["meta"] == meta_for(SMALL).strings()
    assert info["unit"] == "ft"
    assert info["sheet"] == {
        "archimap_sheet_diagram": "solid_void",
        "archimap_sheet_page": "ARCH A",
        "archimap_sheet_scale": '1" = 100\'-0"',
    }


def test_svg_and_pdf_pages_are_the_sheet_size() -> None:
    assert sheets.inspect_svg(sheet(SMALL))["size_in"] == pytest.approx((9, 12))
    pdf = sheets.inspect_pdf(sheet(SMALL, "pdf"))
    assert (pdf["pages"], pdf["size_in"]) == (1, pytest.approx((9, 12)))


def test_png_resolution() -> None:
    assert sheets.inspect_png(sheet(SMALL, "png"))["size_px"] == (9 * 200, 12 * 200)
    assert sheets.png_dpi((36, 48)) == 6000 / 48  # ARCH E: capped at 6000 px


def test_true_north_in_newark_is_half_a_degree_west_of_grid_north() -> None:
    meta = meta_for(SMALL)
    assert 0.3 < math.degrees(sheets._true_north(meta)) < 0.8


# --- P1, B6, T1 ----------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", ["svg", "pdf", "png"])
def test_no_sheet_without_sources(fmt: str) -> None:
    with pytest.raises(WriterError, match="no data sources"):
        sheet(SMALL, fmt, meta_for(SMALL, sources=()))


HOSTILE = replace(SOURCE, attribution='<script>alert(1)</script> $x^2$ & "q" <img src=x>')


def test_hostile_text_stays_text() -> None:
    meta = meta_for(SMALL, sources=(HOSTILE,))
    svg = sheet(SMALL, meta=meta)
    info = sheets.inspect_svg(svg)  # parses: the text was escaped
    assert info["unsafe"] == []
    assert b"<script" not in svg and b"<img" not in svg
    assert squash("<script>alert(1)</script> $x^2$") in squash(*info["texts"])
    pdf = sheets.inspect_pdf(sheet(SMALL, "pdf", meta))
    assert squash("$x^2$") in squash(*pdf["texts"])  # printed as typed, not as math


def test_golden_svg_has_nothing_unsafe(golden: SiteModel) -> None:
    meta = ExportMeta.for_model(golden, snapshot="golden", run_id="r")
    svg = sheets.write_svg(diagrams.solid_void(golden), PLAIN, meta)
    assert sheets.inspect_svg(svg)["unsafe"] == []


@pytest.mark.parametrize("fmt", ["svg", "pdf", "png"])
def test_same_inputs_same_bytes(fmt: str) -> None:
    assert sheet(SMALL, fmt) == sheet(SMALL, fmt)


def test_building_order_doesnt_change_the_sheet() -> None:
    footprints = [box(-20, -20, 0, 0), box(10, 10, 30, 40), box(0, 0, 10, 15)]
    forward = model(*footprints, boundary=SQUARE)
    backward = model(*reversed(footprints), boundary=SQUARE)
    assert sheet(forward) == sheet(backward)


# --- the golden site -----------------------------------------------------------------------


@pytest.mark.parametrize("fmt", ["svg", "pdf", "png"])
def test_golden_sheet(golden: SiteModel, fmt: str) -> None:
    meta = ExportMeta.for_model(golden, snapshot="golden", run_id="r")
    info = sheets.INSPECTORS[fmt](sheets.WRITERS[fmt](diagrams.solid_void(golden), PLAIN, meta))
    assert info["meta"] == meta.strings()
    # 800 x 980 m: 26 x 32" at 1" = 100', too wide for ARCH D portrait, so ARCH E.
    assert info["sheet"]["archimap_sheet_page"] == "ARCH E"
    assert info["sheet"]["archimap_sheet_scale"] == '1" = 100\'-0"'
