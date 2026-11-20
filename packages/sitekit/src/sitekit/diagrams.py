"""M5: diagrams. What gets drawn, never how (spec §5.7, §9 M5).

In: a `SiteModel` (M4) and the names of the diagrams asked for. Out: a `DiagramSet`.

A diagram is a list of groups, drawn back to front. A group is one symbol type: the solids,
the void, the site boundary. The sheet writers (M6) turn each group into one named SVG
group and style it with a preset. This module never sees the preset, so a preset can change
a color or a line weight and never a shape.

The types below enforce what must hold for every diagram, so the rules can't be forgotten:
- a group's id is a layer name, and its role is one a preset knows how to style
- no shape is empty or lies outside the boundary (T3)
- no two groups in a diagram share an id

The rules for each diagram are Chris's to write (spec §15). `tests/test_diagrams.py` is
the contract.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import shapely
from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry

from sitekit.build import SiteModel
from sitekit.layers import GRID_M

ROLES = ("void", "solid", "lot", "boundary")  # what a preset styles; every preset has all
_GROUP_ID = re.compile(r"[A-Z0-9]+(-[A-Z0-9]+)*")


@dataclass(frozen=True)
class Group:
    """One symbol type: one SVG group, one style."""

    id: str  # the SVG group's name, e.g. "FIG-SOLID" (spec §5.5)
    role: str  # one of ROLES
    shapes: tuple[BaseGeometry, ...]  # local m, on the 1 mm grid; may be empty
    estimated: bool = False  # P2: the shapes come from an estimate

    def __post_init__(self) -> None:
        if not _GROUP_ID.fullmatch(self.id):
            raise ValueError(f"group id {self.id!r}: capitals, digits and hyphens only")
        if self.role not in ROLES:
            raise ValueError(f"group {self.id}: unknown role {self.role!r}")
        if not isinstance(self.shapes, tuple):
            raise ValueError(f"group {self.id}: shapes must be a tuple")


@dataclass(frozen=True)
class Diagram:
    id: str  # the run option that asks for it, e.g. "solid_void" (spec §5.3)
    title: str  # printed on the sheet
    boundary: Polygon  # the analysis area: the sheet's frame
    groups: tuple[Group, ...]  # back to front: the first group is drawn first

    def __post_init__(self) -> None:
        ids = [g.id for g in self.groups]
        if len(set(ids)) != len(ids):
            raise ValueError(f"diagram {self.id}: two groups share an id")
        allowed = self.boundary.buffer(GRID_M)  # T3, with room for the last rounding
        for group in self.groups:
            for shape in group.shapes:
                if shape.is_empty:
                    raise ValueError(f"diagram {self.id}: empty shape in {group.id}")
                if not allowed.covers(shape):
                    raise ValueError(f"diagram {self.id}: {group.id} leaves the boundary")


@dataclass(frozen=True)
class DiagramSet:
    diagrams: tuple[Diagram, ...]

    def __post_init__(self) -> None:
        ids = [d.id for d in self.diagrams]
        if len(set(ids)) != len(ids):
            raise ValueError("two diagrams share an id")


# --- solid-void (spec §5.7)  ----------------------------------------------------------------

SOLID_VOID_GROUPS = ("FIG-VOID", "FIG-SOLID", "SITE-LOT", "SITE-BOUNDARY")  # back to front
SOLID_VOID_TITLE = "Solid–void"  # noqa: RUF001  (an en dash, as the spec writes it)


def _pieces(geom: BaseGeometry) -> tuple[Polygon, ...]:
    """A geometry's Polygons, each normalized, sorted by bounding box (rules 4 and 6)."""
    polygons = [
        shapely.normalize(part)
        for part in shapely.get_parts(geom)
        if isinstance(part, Polygon) and not part.is_empty
    ]
    return tuple(sorted(polygons, key=lambda p: (p.bounds, p.wkb)))


def solid_void(model: SiteModel) -> Diagram:
    """The figure-ground: what is built, and what is left open.

    Returns a Diagram with id "solid_void", title SOLID_VOID_TITLE, the model's boundary,
    and these groups in this order (SOLID_VOID_GROUPS):

        id             role      shapes
        FIG-VOID       void      the boundary minus the solids
        FIG-SOLID      solid     the buildings, merged where they touch or overlap
        SITE-LOT       lot       the site lot; the group is left out when model.site is None
        SITE-BOUNDARY  boundary  the boundary

    The rules (spec §5.7). Each has a test:
    1. Solids and void tile the boundary: together they cover it, and they never overlap.
       Think of the boundary as rolled-out dough and the buildings as cookie cutters. The
       solids are the cookies, the void is the dough left on the table. Nothing is lost
       and nothing is counted twice.
    2. Buildings that share an edge or overlap become ONE solid. Buildings that meet only
       at a corner, or have any gap between them, stay separate. Nothing is repaired.
    3. A hole in a footprint (a courtyard) is void, not solid.
    4. Every shape is a single Polygon. A footprint in two pieces is two solids. The void
       can be in pieces too.
    5. Every coordinate is on the 1 mm grid (T3). Where two footprints cross, the crossing
       point is new, and it lands off the grid unless the operation is told the grid.
    6. T1: the same buildings in a different order give the same diagram. So each shape
       is normalized (one fixed starting corner and direction), and the solids and the
       void pieces are each sorted by bounding box: (minx, miny, maxx, maxy).
    7. No buildings: FIG-SOLID has no shapes and FIG-VOID is the whole boundary. The
       groups are still there. Same the other way round when a building fills the area.

    Tools you will want, all in shapely (read their docs before using them):
    - `shapely.union_all(geometries, grid_size=...)`   merge
    - `shapely.difference(a, b, grid_size=...)`        cut one out of the other
    - `shapely.get_parts(geometry)`                    a multi-geometry's pieces
    - `shapely.normalize(geometry)`, `geometry.bounds`
    `GRID_M` (imported above) is the 1 mm grid.

    Traps:
    - `union_all` of an empty list gives an empty geometry, not an error.
    - With a grid size, a merge can leave behind pieces that aren't polygons (a line
      where two edges collapsed). Keep only the Polygons.
    - `Diagram` refuses an empty shape, so drop empty pieces before building the groups.
    """
    boundary = model.boundary
    footprints = [b.footprint for b in model.buildings]

    # No clipping here: M4 already clipped every building to the boundary (spec §8 step
    # 4), and `Diagram` refuses a shape that leaves it. Clipping again would hide a bug
    # upstream, and on real data it leaves stray lines along the boundary's edge.
    merged = shapely.union_all(footprints, grid_size=GRID_M)
    void = shapely.difference(boundary, merged, grid_size=GRID_M)

    groups = [
        Group("FIG-VOID", "void", _pieces(void)),
        Group("FIG-SOLID", "solid", _pieces(merged)),
    ]
    if model.site is not None:
        groups.append(Group("SITE-LOT", "lot", _pieces(model.site)))
    groups.append(Group("SITE-BOUNDARY", "boundary", _pieces(boundary)))

    return Diagram("solid_void", SOLID_VOID_TITLE, boundary, tuple(groups))


# --- the module's entry point --------------------------------------------------------------

DIAGRAMS: dict[str, Callable[[SiteModel], Diagram]] = {"solid_void": solid_void}


def build(model: SiteModel, names: Sequence[str]) -> DiagramSet:
    """The diagrams asked for, always in DIAGRAMS order (T1: the order the student ticked
    the boxes in doesn't change the output). An unknown or repeated name is a caller's bug.
    """
    if unknown := set(names) - set(DIAGRAMS):
        raise ValueError(f"unknown diagram(s): {sorted(unknown)}")
    if len(set(names)) != len(names):
        raise ValueError("a diagram is named twice")
    return DiagramSet(tuple(DIAGRAMS[name](model) for name in DIAGRAMS if name in names))
