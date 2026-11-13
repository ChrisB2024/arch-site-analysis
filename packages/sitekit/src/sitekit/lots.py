"""M13: tax lots a student can pick as their site (spec §5.6).

Drawing an outline is the hard way to say where a site is. This module answers the three
questions behind "type the address or click the lot":

- `in_view`: which lots are in this piece of the map?
- `search`: which lots have this address?
- `outline`: what `site` and `boundary` do these lots make?

Rules:
- A lot is one parcel (`PAMS_PIN`), reduced to the outer ring of its largest part. Only lots
  wholly inside the data area, less INSET_M, are kept: anything picked can be saved and run.
- Only six columns are ever read from the tax records, and of those only the address,
  municipality, block and lot leave this module (spec S10).
- `outline` can't propose what M1 would refuse: its result goes through
  `geometry.validate`, the same check a hand-drawn polygon gets, before it is returned.
- Built once from a verified snapshot, then read-only: the same question always gets the
  same answer (T1).
- Search text is untrusted. It is cut to MAX_QUERY_CHARS, split into tokens and compared
  with plain string operations: no pattern is ever built from it.
"""

import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import numpy as np
import shapely
from shapely.geometry import MultiPolygon, Polygon

from sitekit.crs import Frame
from sitekit.geometry import (
    COORD_DECIMALS,
    ErrorCode,
    Limits,
    ValidationError,
    geodesic_area_m2,
    validate,
)
from sitekit.sources.snapshot import Snapshot

INSET_M = 10.0  # lots and proposals stay this far inside the data area's edge
GAP_M = 0.5  # neighbouring lots drawn up to this far apart still count as touching
STRAIGHT_M = 0.1  # points this close to a straight edge are dropped from the clip area
MAX_LOTS = 100  # in one site
MIN_CONTEXT_M, MAX_CONTEXT_M = 25.0, 500.0
MAX_IN_VIEW = 3000  # more lots than this in a map view: ask for a closer view instead
MAX_RESULTS = 8
MAX_QUERY_CHARS = 100
MAX_LOT_VERTICES = 20_000  # a parcel this big is a data error, as in M3

# Learning a street's name on the map (spec §5.6, §16-37).
ALIAS_REACH_M = 20.0  # a road this close to a lot runs beside it
ALIAS_MIN_LOTS = 3
ALIAS_SHARE = 0.6

Polygonal = Polygon | MultiPolygon


class LotError(ValueError):
    """These lots can't become a site. The API answers 422 with `code`.

    Codes: `unknown_lot`, `too_many_lots`, `bad_context`, `lots_not_adjacent`, `too_large`,
    `lot_unusable`.
    """

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Lot:
    """Everything about a tax lot that may be shown to a student (spec S10)."""

    id: str  # PAMS_PIN
    address: str | None  # the tax record's street address, e.g. "42-50 Park Pl"
    also: str | None  # the street's name on the map, when the tax record spells it differently
    place: str | None  # municipality
    block: str | None
    lot: str | None
    area_m2: float
    outline: Polygon  # lon/lat, no holes


@dataclass(frozen=True)
class Outline:
    """A project's two polygons, already validated (spec §5.2)."""

    site: Polygon  # the picked lots, merged
    boundary: Polygon  # the analysis area proposed around them
    site_area_m2: float
    boundary_area_m2: float


# --- words --------------------------------------------------------------------------------

# One spelling per street word, applied to the tax records, the map's names and the query.
_WORDS = {
    "STREET": "ST",
    "AVENUE": "AVE",
    "AV": "AVE",
    "BOULEVARD": "BLVD",
    "PLACE": "PL",
    "HIGHWAY": "HWY",
    "DRIVE": "DR",
    "DOCTOR": "DR",
    "ROAD": "RD",
    "LANE": "LN",
    "COURT": "CT",
    "TERRACE": "TER",
    "PARKWAY": "PKWY",
    "SQUARE": "SQ",
    "PLAZA": "PLZ",
    "ALLEY": "ALY",
    "CIRCLE": "CIR",
    "TURNPIKE": "TPKE",
    "FREEWAY": "FWY",
    "ROUTE": "RT",
    "RTE": "RT",
    "SAINT": "ST",
    "MOUNT": "MT",
    "JUNIOR": "JR",
}
_QUERY_WORDS = {"MLK": ("ML", "KING")}  # how people type Martin Luther King
_NOT_ADDRESS = {"NJ", "USA", "US"}
_KEEP_UPPER = {"ML", "MLK", "NJ", "US", "II", "III", "IV", "NE", "NW", "SE", "SW"}

# A house number as the tax records write it: 447, 42-50, 12-, 24--26, 27A.
_TAX_NUMBER = re.compile(r"^(\d+)[A-Z]?(?:-+(\d*)[A-Z]?)?$")
_HALF = re.compile(r"^1/2\s+")
_ZIP = re.compile(r"(?<=\s)\d{5}(?:-\d{4})?(?=\s|$)")
_ORDINAL = re.compile(r"^\d+(ST|ND|RD|TH)$")


def _tokens(text: str) -> tuple[str, ...]:
    """Street words in one spelling: "M. L. King Boulevard" → ("ML", "KING", "BLVD")."""
    chars = []
    for ch in text.upper():
        if ch.isascii() and ch.isalnum():
            chars.append(ch)
        elif ch not in ".'\u2019":  # those join: "Dr." → DR, "O'Brien" → OBRIEN
            chars.append(" ")
    out: list[str] = []
    letters: list[str] = []  # a run of single letters, e.g. M L

    def flush() -> None:
        if letters:
            out.extend(["".join(letters)] if len(letters) > 1 else letters)
            letters.clear()

    for word in "".join(chars).split():
        if len(word) == 1 and word.isalpha():
            letters.append(word)
            continue
        flush()
        out.append(_WORDS.get(word, word))
    flush()
    return tuple(out)


def _title(text: str) -> str:
    """Tax records shout. "24--26 8TH AVE" → "24-26 8th Ave"."""
    words = []
    for word in re.sub(r"-{2,}", "-", text.strip().upper()).split():
        if word in _KEEP_UPPER or (word[0].isdigit() and not _ORDINAL.match(word)):
            words.append(word)
        elif word.startswith("MC") and len(word) > 3:
            words.append("Mc" + word[2:].capitalize())
        else:
            words.append(word.lower() if word[0].isdigit() else word.capitalize())
    return " ".join(words)


def _parse_address(prop_loc: str) -> tuple[int | None, int | None, tuple[str, ...]]:
    """A tax address → (first number, last number, street words).

    "42-50 PARK PL" → (42, 50, PARK PL). "1135-55 RAYMOND BLVD" → (1135, 1155, …).
    "13 1/2 HALSEY ST" and "9 BOYDEN ST REAR" are the lot at 13 and at 9.
    """
    head, _, rest = prop_loc.strip().upper().partition(" ")
    number = _TAX_NUMBER.match(head)
    if not number:
        return None, None, _tokens(prop_loc)
    lo = int(number.group(1))
    last = number.group(2) or ""
    hi = int(last) if last else lo
    if hi < lo and len(last) < len(number.group(1)):  # 1135-55 means 1135 to 1155
        hi = int(number.group(1)[: -len(last)] + last)
    words = _tokens(_HALF.sub("", rest.strip()))
    if words and words[-1] == "REAR":
        words = words[:-1]
    return lo, max(lo, hi), words


def _parse_query(query: str) -> tuple[int | None, tuple[str, ...]]:
    """What a student typed → (house number, the other words). Zip, state and "USA" are
    dropped; a town's name stays, and is matched against the lot's municipality."""
    text = _ZIP.sub(" ", query[:MAX_QUERY_CHARS].strip().upper())
    head, _, rest = text.partition(" ")
    number = None
    typed = re.match(r"^(\d{1,6})[A-Z]?(?:-+\d*[A-Z]?)?,?$", head)
    if typed:
        number = int(typed.group(1))
        text = _HALF.sub("", rest.strip())
    words: list[str] = []
    for word in _tokens(text):
        words.extend(_QUERY_WORDS.get(word, (word,)))
    while words and words[-1] in _NOT_ADDRESS:
        words.pop()
    if words[-2:] == ["NEW", "JERSEY"]:
        del words[-2:]
    return number, tuple(words)


def _holds(lo: int, hi: int, number: int) -> bool:
    """Is `number` one of this lot's? A range such as 42-50 covers one side of the street,
    so 44 is in it and 45 is not."""
    if not lo <= number <= hi:
        return False
    return lo % 2 != hi % 2 or number % 2 == lo % 2


# --- the index ----------------------------------------------------------------------------


@dataclass
class _Street:
    """The lots that share one street name in one municipality."""

    tokens: tuple[str, ...]  # the tax record's street, e.g. (MAYOR, GIBSON)
    place: tuple[str, ...]  # municipality words, e.g. (NEWARK, CITY)
    other: tuple[str, ...] = ()  # the map's name for the same street, e.g. (BROAD, ST)
    also: str | None = None  # that name as the map writes it: "Broad Street"
    lots: list[tuple[int | None, int | None, int]] = field(default_factory=list)  # lo, hi, index


def _read(path: Path, columns: str) -> list[tuple]:
    """Every row's `columns` plus its geometry as WKB. Core DuckDB only: no extensions."""
    con = duckdb.connect()
    try:
        con.execute("SET enable_progress_bar = false")
        return con.execute(
            f"SELECT {columns}, geometry FROM read_parquet(?)",  # noqa: S608  our constants
            [str(path)],
        ).fetchall()
    finally:
        con.close()


def _text(value: object) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


def _outer(geom: shapely.Geometry | None) -> Polygon | None:
    """A parcel's usable shape: the outer ring of its largest part. Data geometry gets M1's
    treatment first: a wrong type, a non-finite coordinate or an invalid shape drops it."""
    if geom is None or geom.geom_type not in ("Polygon", "MultiPolygon"):
        return None
    if shapely.get_num_coordinates(geom) > MAX_LOT_VERTICES:
        return None
    if not np.isfinite(shapely.get_coordinates(geom)).all() or not shapely.is_valid(geom):
        return None
    part = max(shapely.get_parts(geom), key=lambda p: p.area, default=None)
    return Polygon(part.exterior) if part is not None and not part.is_empty else None


def _pieces(geom: shapely.Geometry) -> list[Polygon]:
    return [p for p in shapely.get_parts(geom) if isinstance(p, Polygon) and not p.is_empty]


def _geojson(poly: Polygon) -> dict:
    """A polygon as M1 wants to receive it: rounded, closed, no repeated neighbours."""
    ring: list[list[float]] = []
    for x, y in poly.exterior.coords:
        point = [round(x, COORD_DECIMALS), round(y, COORD_DECIMALS)]
        if not ring or ring[-1] != point:
            ring.append(point)
    return {"type": "Polygon", "coordinates": [ring]}


_BUILT: dict[tuple, "LotIndex"] = {}


class LotIndex:
    """Every pickable lot of one snapshot, in memory (spec §16-35)."""

    def __init__(self, lots: list[Lot], streets: list[_Street], area: Polygonal) -> None:
        self.lots = lots  # sorted by id
        self.area = area  # the data area: what M1 checks proposals against
        self._streets = streets
        self._by_id = {lot.id: lot for lot in lots}
        self._tree = shapely.STRtree([lot.outline for lot in lots])
        self._inset = _inset(area)

    @classmethod
    def for_snapshot(cls, snapshot: Snapshot, area: Polygonal) -> "LotIndex":
        """`build`, remembered per snapshot content: the files are named by their hashes in
        the manifest, so the same hashes always give the same index."""
        layers = snapshot.manifest["layers"]
        key = (
            snapshot.label,
            *(layers.get(name, {}).get("sha256") for name in ("parcels", "roads", "coverage")),
            area.wkb,
        )
        if key not in _BUILT:
            _BUILT[key] = cls.build(snapshot, area)
        return _BUILT[key]

    @classmethod
    def build(cls, snapshot: Snapshot, area: Polygonal) -> "LotIndex":
        path = snapshot.file("parcels")
        if path is None or area.is_empty:
            return cls([], [], area)
        # S10: these six columns are the only ones this module ever reads.
        rows = _read(path, "PAMS_PIN, PCL_MUN, MUN_NAME, PCLBLOCK, PCLLOT, PROP_LOC")
        rows = [r for r in rows if _text(r[0]) and r[-1] is not None]
        rows.sort(key=lambda r: (str(r[0]), r[-1]))  # T1: one order, whatever the file's
        shapes = shapely.from_wkb([r[-1] for r in rows], on_invalid="ignore")
        inset = _inset(area)
        shapely.prepare(inset)
        towns = {r[1]: r[2] for r in rows if _text(r[1]) and _text(r[2])}  # code → name

        kept: list[tuple[tuple, Polygon]] = []
        seen: set[str] = set()
        for row, shape in zip(rows, shapes, strict=True):
            outer = _outer(shape)
            lot_id = str(row[0]).strip()
            if outer is None or lot_id in seen or not inset.covers(outer):
                continue
            seen.add(lot_id)
            kept.append((row, outer))

        streets: dict[tuple, _Street] = {}
        records: list[tuple[tuple, Polygon, str | None, _Street | None]] = []
        for index, (row, outer) in enumerate(kept):
            # A parcel with no tax record still knows its municipality's code.
            address, town = _text(row[5]), _text(row[2]) or _text(towns.get(row[1]))
            street = None
            if address:
                lo, hi, words = _parse_address(address)
                if words:
                    place = _tokens(town or "")
                    street = streets.setdefault((place, words), _Street(words, place))
                    street.lots.append((lo, hi, index))
            records.append((row, outer, town, street))

        ordered = sorted(streets.values(), key=lambda s: (s.place, s.tokens))
        _learn_map_names(snapshot, area, [outer for _, outer, _, _ in records], ordered)

        lots = [
            Lot(
                id=str(row[0]).strip(),
                address=_title(row[5]) if _text(row[5]) else None,
                also=street.also if street else None,
                place=_title(town) if town else None,
                block=_text(row[3]),
                lot=_text(row[4]),
                area_m2=round(geodesic_area_m2(outer), 1),
                outline=outer,
            )
            for row, outer, town, street in records
        ]
        return cls(lots, ordered, area)

    def get(self, lot_id: str) -> Lot | None:
        return self._by_id.get(lot_id)

    # --- which lots are in this piece of the map? -----------------------------------------

    def in_view(
        self, bbox: tuple[float, float, float, float], limit: int = MAX_IN_VIEW
    ) -> list[Lot] | None:
        """Lots whose extent meets `bbox` (west, south, east, north), by id. None when
        there are more than `limit`: the map should ask for a closer view."""
        hits = self._tree.query(shapely.box(*bbox))
        if len(hits) > limit:
            return None
        return [self.lots[i] for i in sorted(int(i) for i in hits)]

    # --- which lots have this address? ----------------------------------------------------

    def search(self, query: str, limit: int = MAX_RESULTS) -> list[Lot]:
        """Best matches for a typed street address, best first.

        A lot holding the typed number comes first. If the street has no such number, the
        nearest numbers on it follow, so a slightly wrong number still finds the block.
        Without a number, the street's lots come in house-number order.
        """
        number, words = _parse_query(query)
        if number is None and not words:
            return []
        found: list[tuple] = []
        for order, street in enumerate(self._streets):
            quality = _match(street, words)
            if quality is None:
                continue
            for lo, hi, index in street.lots:
                if number is None:
                    found.append((0, quality, 0, order, lo or 0, index))
                elif lo is None or hi is None:
                    continue
                elif _holds(lo, hi, number):
                    found.append((0, quality, 0 if lo == number else 1, order, lo, index))
                elif words:  # a near miss only means something on a named street
                    gap = min(abs(number - lo), abs(number - hi))
                    found.append((1, quality, gap, order, lo, index))
        found.sort()
        return [self.lots[entry[-1]] for entry in found[:limit]]

    # --- what site and analysis area do these lots make? ----------------------------------

    def outline(
        self,
        lot_ids: Sequence[str],
        context_m: float,
        limits: Limits = Limits(),  # noqa: B008  frozen dataclass: a shared default is safe
    ) -> Outline:
        """The picked lots as one `site`, and a `boundary` around it: the site's bounding
        rectangle, square to the export grid, grown by `context_m` and clipped to the data
        area. Raises LotError.
        """
        ids = sorted(set(lot_ids))  # T1: the order of picking doesn't matter
        if not ids or any(lot_id not in self._by_id for lot_id in ids):
            raise LotError("unknown_lot")
        if len(ids) > MAX_LOTS:
            raise LotError("too_many_lots")
        if not (math.isfinite(context_m) and MIN_CONTEXT_M <= context_m <= MAX_CONTEXT_M):
            raise LotError("bad_context")

        shapes = [self._by_id[lot_id].outline for lot_id in ids]
        west, south, east, north = shapely.total_bounds(shapes)
        frame = Frame.at((west + east) / 2, (south + north) / 2)
        merged = shapely.union_all(frame.from_lonlat(np.array(shapes, dtype=object)))
        if len(ids) > 1:
            # Neighbours are often drawn a hair apart. Closing bridges gaps up to GAP_M
            # without rounding any corner (mitre joins).
            merged = merged.buffer(GAP_M / 2, join_style="mitre").buffer(
                -GAP_M / 2, join_style="mitre"
            )
        pieces = _pieces(merged)
        if len(pieces) != 1:
            raise LotError("lots_not_adjacent")
        site = Polygon(pieces[0].exterior)
        # One lot is returned exactly as surveyed. A merge is tidied, and so is a lot
        # with more vertices than M1 accepts.
        if len(ids) > 1 or shapely.get_num_coordinates(site) - 1 > limits.max_vertices:
            site = _trim(site, limits.max_vertices)

        x0, y0, x1, y1 = site.bounds
        frame_box = shapely.box(x0 - context_m, y0 - context_m, x1 + context_m, y1 + context_m)
        around = _pieces(frame_box.intersection(frame.from_lonlat(self._inset)))
        if not around:
            raise LotError("lot_unusable")
        # Clipping can leave several pieces where the data area is ragged: keep the lot's.
        boundary = Polygon(max(around, key=lambda p: p.intersection(site).area).exterior)

        try:
            valid = validate(
                _geojson(frame.to_lonlat(boundary)),
                site=_geojson(frame.to_lonlat(site)),
                limits=limits,
                coverage=self.area,
            )
        except ValidationError as error:
            too_large = error.code is ErrorCode.TOO_LARGE
            raise LotError("too_large" if too_large else "lot_unusable") from None
        assert valid.site is not None  # noqa: S101  a site was passed in
        return Outline(
            site=valid.site,
            boundary=valid.boundary,
            site_area_m2=round(geodesic_area_m2(valid.site), 1),
            boundary_area_m2=round(valid.area_m2, 1),
        )


def _inset(area: Polygonal) -> Polygonal:
    """The data area, INSET_M smaller all round, with no more corners than it needs: a
    proposal clipped by it should come back as a few straight edges, not dozens of points
    along one line."""
    if area.is_empty:
        return area
    west, south, east, north = area.bounds
    frame = Frame.at((west + east) / 2, (south + north) / 2)
    smaller = frame.from_lonlat(area).buffer(-INSET_M, join_style="mitre")
    return frame.to_lonlat(smaller.simplify(STRAIGHT_M, preserve_topology=True))


def _trim(site: Polygon, max_vertices: int) -> Polygon:
    """Drop the near-duplicate points a merge leaves behind (1 cm), and simplify harder
    only if the outline still has more vertices than M1 accepts."""
    for tolerance_m in (0.01, 0.1, 0.25, 0.5, 1.0):
        simpler = site.simplify(tolerance_m, preserve_topology=True)
        if isinstance(simpler, Polygon) and not simpler.is_empty:
            site = simpler
        if shapely.get_num_coordinates(site) - 1 <= max_vertices:
            break
    return site


def _match(street: _Street, words: tuple[str, ...]) -> int | None:
    """How well the typed words name this street: lower is better, None is no match.

    Every word must begin a word of the street's name, or failing that a word of its
    municipality ("warren st newark"). At least one must be the street's. The tax name is
    tried first, then the map's name for the same street.
    """
    if not words:
        return 0
    best = None
    for rank, name in enumerate((street.tokens, street.other)):
        if not name:
            continue
        mine = [w for w in words if any(part.startswith(w) for part in name)]
        if not mine:
            continue
        rest = [w for w in words if w not in mine]
        if any(not any(part.startswith(w) for part in street.place) for w in rest):
            continue
        leading = len(mine) <= len(name) and all(
            part.startswith(w) for w, part in zip(mine, name, strict=False)
        )
        quality = (0 if leading else 2) + rank
        best = quality if best is None else min(best, quality)
    return best


def _learn_map_names(
    snapshot: Snapshot, area: Polygonal, outlines: list[Polygon], streets: list[_Street]
) -> None:
    """Give a street its name on the map when the tax records call it something else
    (spec §5.6): Newark's records say MAYOR GIBSON where the map says Broad Street.

    For each tax street: the named roads within ALIAS_REACH_M of its lots each get a vote
    per lot. If one of them already carries the street's own name, there is nothing to
    learn. Otherwise the road beside at least ALIAS_SHARE of the lots is the same street.
    """
    path = snapshot.file("roads")
    if path is None or not streets:
        return
    rows = [r for r in _read(path, "name, subtype") if _text(r[0]) and r[1] == "road"]
    rows = [r for r in rows if r[-1] is not None]
    rows.sort(key=lambda r: (str(r[0]), r[-1]))
    shapes = shapely.from_wkb([r[-1] for r in rows], on_invalid="ignore")
    named = [
        (str(row[0]).strip(), shape)
        for row, shape in zip(rows, shapes, strict=True)
        if shape is not None and not shape.is_empty and shapely.is_valid(shape)
    ]
    if not named:
        return
    west, south, east, north = area.bounds
    frame = Frame.at((west + east) / 2, (south + north) / 2)
    tree = shapely.STRtree(frame.from_lonlat(np.array([g for _, g in named], dtype=object)))
    local = frame.from_lonlat(np.array(outlines, dtype=object))

    for street in streets:
        if len(street.lots) < ALIAS_MIN_LOTS:
            continue
        beside: Counter[str] = Counter()
        for _, _, index in street.lots:
            near = tree.query(local[index], predicate="dwithin", distance=ALIAS_REACH_M)
            beside.update({named[int(i)][0] for i in near})
        if not beside or any(_tokens(name) == street.tokens for name in beside):
            continue
        name, votes = max(beside.items(), key=lambda item: (item[1], item[0]))
        if votes >= ALIAS_SHARE * len(street.lots):
            street.other, street.also = _tokens(name), name
