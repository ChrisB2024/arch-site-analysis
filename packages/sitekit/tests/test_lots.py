"""M13 contract (spec §5.6, S10): tax lots a student can pick as their site, on the golden
snapshot around Washington Park, Newark."""

import dataclasses
from pathlib import Path

import pytest
import shapely
from shapely.geometry import Point, Polygon

from sitekit import layers
from sitekit.crs import Frame
from sitekit.extent import data_area
from sitekit.geometry import Limits, validate
from sitekit.lots import (
    MAX_QUERY_CHARS,
    Lot,
    LotError,
    LotIndex,
    _holds,
    _parse_address,
    _parse_query,
    _title,
    _tokens,
)
from sitekit.sources.snapshot import Snapshot

GOLDEN = Path(__file__).parent / "golden/washington-park"
FT = 0.3048


@pytest.fixture(scope="module")
def snapshot() -> Snapshot:
    return Snapshot.open(GOLDEN / "snapshot")


@pytest.fixture(scope="module")
def area(snapshot: Snapshot):
    return data_area(snapshot)


@pytest.fixture(scope="module")
def index(snapshot: Snapshot, area) -> LotIndex:
    return LotIndex.build(snapshot, area)


def first(index: LotIndex, query: str) -> Lot:
    found = index.search(query)
    assert found, f"nothing found for {query!r}"
    return found[0]


def addresses(index: LotIndex, query: str) -> list[str | None]:
    return [lot.address for lot in index.search(query)]


# --- what a lot is ---------------------------------------------------------------------------


def test_only_lots_inside_the_data_area_are_offered(index: LotIndex, area) -> None:
    assert len(index.lots) == 702  # of the snapshot's 910 parcels
    assert [lot.id for lot in index.lots] == sorted(lot.id for lot in index.lots)
    assert len({lot.id for lot in index.lots}) == len(index.lots)
    for lot in index.lots:
        assert isinstance(lot.outline, Polygon) and lot.outline.is_valid
        assert not lot.outline.interiors
        assert area.covers(lot.outline)
        assert lot.area_m2 > 0


def test_a_lot_shows_nothing_of_the_tax_record_but_where_it_is(index: LotIndex) -> None:
    """Spec S10. If this fails because a field was added, the spec has to change first."""
    assert {f.name for f in dataclasses.fields(Lot)} == {
        "id",
        "address",
        "also",
        "place",
        "block",
        "lot",
        "area_m2",
        "outline",
    }
    lot = first(index, "132 warren st")
    assert (lot.id, lot.address, lot.also, lot.place) == (
        "0714_376_5",
        "132 Warren St",
        None,
        "Newark City",
    )
    assert (lot.block, lot.lot, lot.area_m2) == ("376", "5", 258.6)


def test_a_parcel_with_no_tax_record_is_still_a_lot(index: LotIndex) -> None:
    bare = [lot for lot in index.lots if lot.address is None]
    assert len(bare) == 167
    assert all(lot.block and lot.lot and lot.place == "Newark City" for lot in bare)


def test_building_twice_gives_the_same_index(snapshot: Snapshot, area, index: LotIndex) -> None:
    again = LotIndex.build(snapshot, area)
    assert again.lots == index.lots
    assert LotIndex.for_snapshot(snapshot, area) is LotIndex.for_snapshot(snapshot, area)


def test_a_snapshot_with_no_lots_answers_with_nothing(snapshot: Snapshot) -> None:
    empty = LotIndex.build(snapshot, Polygon())
    assert empty.lots == []
    assert empty.in_view((-75, 40, -74, 41)) == []
    assert empty.search("132 warren st") == []
    with pytest.raises(LotError, match="unknown_lot"):
        empty.outline(["0714_376_5"], 150)


# --- words -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "tokens"),
    [
        ("Warren Street", ("WARREN", "ST")),
        ("WARREN ST", ("WARREN", "ST")),
        ("Dr. Martin Luther King Jr. Boulevard", ("DR", "MARTIN", "LUTHER", "KING", "JR", "BLVD")),
        ("M L KING BLVD", ("ML", "KING", "BLVD")),
        ("ML KING BLVD", ("ML", "KING", "BLVD")),
        ("Kenneth A. Gibson Boulevard", ("KENNETH", "A", "GIBSON", "BLVD")),
        ("O'Brien Place", ("OBRIEN", "PL")),
        ("8th Avenue", ("8TH", "AVE")),
        ("  ", ()),
    ],
)
def test_street_words_get_one_spelling(text: str, tokens: tuple[str, ...]) -> None:
    assert _tokens(text) == tokens


@pytest.mark.parametrize(
    ("prop_loc", "parsed"),
    [
        ("447 MAYOR GIBSON", (447, 447, ("MAYOR", "GIBSON"))),
        ("42-50 PARK PL", (42, 50, ("PARK", "PL"))),
        ("1135-55 RAYMOND BLVD", (1135, 1155, ("RAYMOND", "BLVD"))),
        ("24--26 8TH AVE", (24, 26, ("8TH", "AVE"))),
        ("12- JAMES ST", (12, 12, ("JAMES", "ST"))),
        ("27A NEW ST", (27, 27, ("NEW", "ST"))),
        ("13 1/2 HALSEY ST", (13, 13, ("HALSEY", "ST"))),
        ("9 BOYDEN ST REAR", (9, 9, ("BOYDEN", "ST"))),
        ("50-42 PARK PL", (50, 50, ("PARK", "PL"))),  # a backwards range is one number
        ("REAR OF CHURCH", (None, None, ("REAR", "OF", "CHURCH"))),
    ],
)
def test_tax_addresses_are_read_as_numbers_and_a_street(prop_loc: str, parsed: tuple) -> None:
    assert _parse_address(prop_loc) == parsed


@pytest.mark.parametrize(
    ("typed", "parsed"),
    [
        ("132 Warren Street", (132, ("WARREN", "ST"))),
        ("132 Warren St, Newark, NJ 07102", (132, ("WARREN", "ST", "NEWARK"))),
        ("132 warren st newark new jersey 07102-1234 usa", (132, ("WARREN", "ST", "NEWARK"))),
        ("42-50 park pl", (42, ("PARK", "PL"))),
        ("27a new st", (27, ("NEW", "ST"))),
        ("13 1/2 halsey", (13, ("HALSEY",))),
        ("8th ave", (None, ("8TH", "AVE"))),  # a street that starts with a number
        ("24 8th ave", (24, ("8TH", "AVE"))),
        ("mlk blvd", (None, ("ML", "KING", "BLVD"))),
        ("447", (447, ())),
        ("", (None, ())),
        ("new jersey", (None, ())),
    ],
)
def test_what_a_student_types_is_read_the_same_way(typed: str, parsed: tuple) -> None:
    assert _parse_query(typed) == parsed


def test_a_range_covers_one_side_of_the_street() -> None:
    assert _holds(42, 50, 44) and _holds(42, 50, 42) and _holds(42, 50, 50)
    assert not _holds(42, 50, 45)  # odd numbers are across the street
    assert not _holds(42, 50, 52)
    assert _holds(41, 50, 45)  # a range of both parities covers everything in it


def test_tax_addresses_are_shown_in_ordinary_case() -> None:
    assert _title("24--26 8TH AVE") == "24-26 8th Ave"
    assert _title("2 MCCARTER HWY") == "2 McCarter Hwy"
    assert _title("100 ML KING BLVD") == "100 ML King Blvd"
    assert _title("27A NEW ST") == "27A New St"


# --- search ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "typed",
    [
        "132 warren st",
        "132 Warren Street",
        "132 WARREN",
        "132 warr",
        "132 Warren St, Newark, NJ 07102",
        "132 warren street newark new jersey",
    ],
)
def test_an_address_is_found_however_it_is_typed(index: LotIndex, typed: str) -> None:
    assert first(index, typed).id == "0714_376_5"


def test_a_number_inside_a_range_finds_the_lot(index: LotIndex) -> None:
    assert first(index, "136 warren st").address == "134-138 Warren St"
    assert first(index, "134 warren st").address == "134-138 Warren St"
    # 135 is across the street from 134-138: no lot holds it, so these are near misses,
    # and all of them are on Warren St.
    found = index.search("135 warren st")
    assert found and all("Warren St" in (lot.address or "") for lot in found)
    assert not any(_holds(*_parse_address(lot.address.upper())[:2], 135) for lot in found)


def test_a_wrong_number_finds_the_nearest_on_that_street(index: LotIndex) -> None:
    assert addresses(index, "133 warren")[:3] == [
        "132 Warren St",
        "134-138 Warren St",
        "130 Warren St",
    ]


def test_a_street_alone_lists_its_lots_in_house_number_order(index: LotIndex) -> None:
    assert addresses(index, "james")[:4] == [
        "1-17 James St",
        "19 James St",
        "21 James St",
        "23 James St",
    ]
    assert len(index.search("james")) == 8  # never more than the limit
    assert len(index.search("james", limit=3)) == 3


def test_a_number_alone_finds_only_lots_with_that_number(index: LotIndex) -> None:
    assert addresses(index, "447") == ["447 Mayor Gibson"]


def test_a_street_the_tax_records_renamed_is_found_by_its_map_name(index: LotIndex) -> None:
    """Newark's tax records call Broad Street MAYOR GIBSON. A student types what the map says."""
    by_map_name = first(index, "447 broad st")
    assert (by_map_name.address, by_map_name.also) == ("447 Mayor Gibson", "Broad Street")
    assert first(index, "447 mayor gibson").id == by_map_name.id
    king = first(index, "189 martin luther king blvd")
    assert (king.address, king.also) == (
        "189-191 ML King Blvd",
        "Dr. Martin Luther King Jr. Boulevard",
    )
    assert first(index, "189 mlk").id == king.id
    assert first(index, "189 ml king").id == king.id


def test_map_names_are_learned_only_where_the_tax_name_is_not_on_the_map(
    index: LotIndex,
) -> None:
    learned = {" ".join(s.tokens): s.also for s in index._streets if s.also}
    assert learned == {
        "MAYOR GIBSON": "Broad Street",
        "ML KING BLVD": "Dr. Martin Luther King Jr. Boulevard",
    }
    # Academy St's lots also back onto Raymond Boulevard, but Academy Street is on the map.
    assert first(index, "academy st").also is None


@pytest.mark.parametrize("typed", ["", "   ", "zzzz", "132 zzzz", "newark", "nj 07102", "??!!"])
def test_nonsense_finds_nothing(index: LotIndex, typed: str) -> None:
    assert index.search(typed) == []


def test_a_very_long_query_is_cut_not_refused(index: LotIndex) -> None:
    assert index.search("132 warren st " + "x" * 10_000) == index.search(
        ("132 warren st " + "x" * 10_000)[:MAX_QUERY_CHARS]
    )


# --- the map view ----------------------------------------------------------------------------


def test_the_lots_in_a_map_view(index: LotIndex) -> None:
    lot = first(index, "132 warren st")
    west, south, east, north = lot.outline.bounds
    view = (west - 0.0005, south - 0.0005, east + 0.0005, north + 0.0005)
    seen = index.in_view(view)
    assert seen is not None and lot in seen
    assert 5 < len(seen) < 100
    assert [s.id for s in seen] == sorted(s.id for s in seen)
    box = shapely.box(*view)
    assert all(shapely.box(*s.outline.bounds).intersects(box) for s in seen)
    assert index.in_view((-73.0, 40.0, -72.9, 40.1)) == []


def test_too_many_lots_for_one_view_asks_for_a_closer_look(index: LotIndex, area) -> None:
    assert index.in_view(area.bounds, limit=10) is None
    everything = index.in_view(area.bounds)
    assert everything is not None and len(everything) == len(index.lots)


# --- site and analysis area ------------------------------------------------------------------


def test_one_lot_becomes_the_site_exactly_with_a_rectangle_around_it(index: LotIndex, area) -> None:
    # A lot in the middle of the data, so nothing is cut off.
    lot = min(index.lots, key=lambda lot: lot.outline.centroid.distance(area.centroid))
    out = index.outline([lot.id], 500 * FT)
    # The surveyed outline, to the 7 decimals (about 1 cm) every stored polygon is rounded to.
    assert shapely.hausdorff_distance(out.site, lot.outline) < 1e-7
    assert len(out.site.exterior.coords) == len(lot.outline.exterior.coords)
    assert out.site_area_m2 == pytest.approx(lot.area_m2, abs=0.2)
    assert len(out.boundary.exterior.coords) == 5  # four corners
    assert out.boundary.contains(out.site)
    # In the export's own grid the area is a true rectangle: the lot's extent plus 500 ft
    # on every side.
    frame = Frame.at(*out.site.centroid.coords[0])
    sx0, sy0, sx1, sy1 = frame.from_lonlat(out.site).bounds
    bx0, by0, bx1, by1 = frame.from_lonlat(out.boundary).bounds
    for gap in (sx0 - bx0, sy0 - by0, bx1 - sx1, by1 - sy1):
        assert gap == pytest.approx(152.4, abs=0.02)
    # ...a rectangle to within the 1 cm its corners are rounded to.
    assert frame.from_lonlat(out.boundary).area == pytest.approx(
        (bx1 - bx0) * (by1 - by0), rel=1e-4
    )


def test_the_proposal_is_what_validation_would_accept_unchanged(index: LotIndex, area) -> None:
    out = index.outline([first(index, "132 warren st").id], 250 * FT)
    again = validate(
        {"type": "Polygon", "coordinates": _lists(out.boundary)},
        site={"type": "Polygon", "coordinates": _lists(out.site)},
        coverage=area,
    )
    assert again.boundary.equals(out.boundary) and again.site.equals(out.site)
    assert again.area_m2 == pytest.approx(out.boundary_area_m2, abs=0.1)


def _lists(poly: Polygon) -> list:
    return [[list(point) for point in poly.exterior.coords]]


def test_the_same_lots_always_give_the_same_polygons(index: LotIndex) -> None:
    a, b = first(index, "132 warren st"), first(index, "130 warren st")
    one = index.outline([a.id, b.id], 250 * FT)
    other = index.outline([b.id, a.id, a.id], 250 * FT)  # order and repeats don't matter
    assert one == other


def test_neighbouring_lots_merge_into_one_site(index: LotIndex) -> None:
    a, b = first(index, "132 warren st"), first(index, "134 warren st")
    out = index.outline([a.id, b.id], 250 * FT)
    assert out.site_area_m2 == pytest.approx(a.area_m2 + b.area_m2, rel=0.01)
    assert not out.site.interiors
    for lot in (a, b):
        assert out.site.buffer(1e-6).contains(lot.outline)
    assert out.boundary.contains(out.site)


def test_lots_that_do_not_touch_are_refused(index: LotIndex) -> None:
    here, there = first(index, "132 warren st"), first(index, "447 broad st")
    with pytest.raises(LotError) as refused:
        index.outline([here.id, there.id], 250 * FT)
    assert refused.value.code == "lots_not_adjacent"


def test_a_lot_at_the_edge_gets_an_area_cut_to_the_data(index: LotIndex, area) -> None:
    west, south, _, _ = area.bounds
    corner = min(index.lots, key=lambda lot: lot.outline.centroid.distance(Point(west, south)))
    out = index.outline([corner.id], 1000 * FT)
    assert area.contains(out.boundary) and out.boundary.contains(out.site)
    # Uncut, 1,000 ft on every side would be at least 610 m by 610 m.
    assert out.boundary_area_m2 < 610 * 610
    assert len(out.boundary.exterior.coords) - 1 <= 6  # still a few straight edges


def test_every_lot_gets_a_proposal_at_every_size(index: LotIndex, area) -> None:
    for feet in (250, 500, 1000):
        for lot in index.lots[::7]:
            out = index.outline([lot.id], feet * FT)
            assert area.contains(out.boundary) and out.boundary.covers(out.site)
            assert len(out.boundary.exterior.coords) - 1 <= 6


def test_what_is_proposed_can_be_read_by_the_pipeline(
    snapshot: Snapshot, index: LotIndex, area
) -> None:
    """The point of the data area and the inset: a picked site never fails for lack of data."""
    west, south, east, north = area.bounds
    spots = [(west, south), (east, north), (west, north), ((west + east) / 2, (south + north) / 2)]
    for spot in spots:
        lot = min(index.lots, key=lambda lot: lot.outline.centroid.distance(Point(spot)))
        out = index.outline([lot.id], 1000 * FT)
        site = validate(
            {"type": "Polygon", "coordinates": _lists(out.boundary)},
            site={"type": "Polygon", "coordinates": _lists(out.site)},
            coverage=area,
        )
        read = layers.read(snapshot, site)  # raises LayerError("out_of_snapshot") otherwise
        assert read.site is not None and not {"buildings", "dem"} & set(read.missing)


def test_an_area_over_the_plan_is_too_large(index: LotIndex) -> None:
    lot = first(index, "132 warren st")
    with pytest.raises(LotError) as refused:
        index.outline([lot.id], 500 * FT, Limits(max_area_m2=50_000))
    assert refused.value.code == "too_large"
    assert index.outline([lot.id], 250 * FT, Limits(max_area_m2=50_000))


@pytest.mark.parametrize(
    ("lot_ids", "context_m", "code"),
    [
        ([], 150, "unknown_lot"),
        (["no-such-lot"], 150, "unknown_lot"),
        (["0714_376_5", "no-such-lot"], 150, "unknown_lot"),
        (["0714_376_5"], 10, "bad_context"),
        (["0714_376_5"], 501, "bad_context"),
        (["0714_376_5"], float("nan"), "bad_context"),
        (["0714_376_5"], float("inf"), "bad_context"),
    ],
)
def test_bad_requests_are_refused_with_a_code(
    index: LotIndex, lot_ids: list[str], context_m: float, code: str
) -> None:
    with pytest.raises(LotError) as refused:
        index.outline(lot_ids, context_m)
    assert refused.value.code == code


def test_more_lots_than_one_site_may_have_is_refused(index: LotIndex) -> None:
    with pytest.raises(LotError) as refused:
        index.outline([lot.id for lot in index.lots[:101]], 150)
    assert refused.value.code == "too_many_lots"
