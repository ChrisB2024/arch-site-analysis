"""The data area (spec §5.2): drawable exactly where a run can read its data."""

import math
from pathlib import Path

import pytest
import shapely
from shapely.geometry import Polygon

from sitekit import layers
from sitekit.extent import READ_MARGIN_M, data_area
from sitekit.geometry import validate
from sitekit.sources.snapshot import Snapshot

GOLDEN = Path(__file__).parent / "golden/washington-park"


@pytest.fixture(scope="module")
def snapshot() -> Snapshot:
    return Snapshot.open(GOLDEN / "snapshot")


@pytest.fixture(scope="module")
def area(snapshot: Snapshot):
    return data_area(snapshot)


def square(x: float, y: float, d: float) -> dict:
    ring = [[x - d, y - d], [x + d, y - d], [x + d, y + d], [x - d, y + d], [x - d, y - d]]
    return {"type": "Polygon", "coordinates": [ring]}


def test_the_data_area_sits_inside_the_extent_and_the_coverage(snapshot, area) -> None:
    assert not area.is_empty
    assert shapely.box(*snapshot.bbox).contains(area)
    assert snapshot.coverage().covers(area)


def test_the_margin_is_kept_on_every_side(snapshot, area) -> None:
    x0, y0, x1, y1 = snapshot.bbox
    ax0, ay0, ax1, ay1 = area.bounds
    lat = (y0 + y1) / 2
    m_per_deg_lat = 111_000
    m_per_deg_lon = 111_000 * math.cos(math.radians(lat))
    assert (ay0 - y0) * m_per_deg_lat >= READ_MARGIN_M
    assert (y1 - ay1) * m_per_deg_lat >= READ_MARGIN_M
    assert (ax0 - x0) * m_per_deg_lon >= READ_MARGIN_M
    assert (x1 - ax1) * m_per_deg_lon >= READ_MARGIN_M


@pytest.mark.parametrize("corner", ["sw", "ne"])
def test_a_site_drawn_right_at_the_edge_can_still_be_read(snapshot, area, corner) -> None:
    """A boundary in a corner of the data area, ~5 m from its edges, passes the reader's
    own check. (The edges are straight in UTM, so they wobble by millimeters in lon/lat.)"""
    ax0, ay0, ax1, ay1 = area.bounds
    d, gap = 0.0008, 0.00006
    x, y = (ax0 + d + gap, ay0 + d + gap) if corner == "sw" else (ax1 - d - gap, ay1 - d - gap)
    site = validate(square(x, y, d), coverage=area)
    layers.read(snapshot, site)  # raises LayerError("out_of_snapshot") if the area is wrong


def test_just_outside_the_data_area_is_refused(area) -> None:
    ax0, ay0, _, _ = area.bounds
    d = 0.0008
    outside = square(ax0 + d - 0.0002, ay0 + d, d)  # pokes ~17 m past the west edge
    with pytest.raises(Exception) as caught:
        validate(outside, coverage=area)
    assert getattr(caught.value, "code", None).value == "out_of_coverage"


def test_an_empty_intersection_is_an_empty_polygon(snapshot, monkeypatch) -> None:
    far = Polygon([(10, 10), (11, 10), (11, 11), (10, 11)])
    monkeypatch.setattr(Snapshot, "coverage", lambda self: far)
    assert data_area(snapshot).is_empty
