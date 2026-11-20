"""Style presets: how a diagram's groups look on a sheet (spec §5.7 Presets, §16-12).

A preset styles every role in `diagrams.ROLES`, so a group with no style can't reach a
sheet. It changes colors and line weights, never shapes: M5 never sees it.

Until Chris designs the three presets (§16-12), there is one rough one, `plain`.
"""

import re
from dataclasses import dataclass
from types import MappingProxyType

from sitekit.diagrams import ROLES

_COLOR = re.compile(r"#[0-9a-f]{6}")
MAX_STROKE_PT = 10.0


def _color(value: str | None, what: str) -> None:
    if value is not None and not _COLOR.fullmatch(value):
        raise ValueError(f"{what}: {value!r} is not a #rrggbb color")


@dataclass(frozen=True)
class Style:
    fill: str | None  # "#rrggbb", or None for no fill
    stroke: str | None  # "#rrggbb", or None for no outline
    stroke_pt: float = 0.0  # line width in points
    dash: tuple[float, ...] | None = None  # on, off, … lengths in points; None = solid line

    def __post_init__(self) -> None:
        _color(self.fill, "fill")
        _color(self.stroke, "stroke")
        if self.stroke is None:
            if self.stroke_pt or self.dash:
                raise ValueError("a width or dash needs a stroke color")
        elif not 0 < self.stroke_pt <= MAX_STROKE_PT:
            raise ValueError(f"stroke width must be in (0, {MAX_STROKE_PT}] pt")
        if self.dash is not None and (
            not self.dash or len(self.dash) % 2 or any(d <= 0 for d in self.dash)
        ):
            raise ValueError("dash: pairs of positive on/off lengths")


@dataclass(frozen=True)
class Preset:
    id: str  # the run option's value (spec §5.3 `style`)
    name: str  # shown to the student
    styles: MappingProxyType  # role → Style, for every role
    text: str = "#000000"  # titles, credits, scale bar, north arrow, border
    paper: str = "#ffffff"

    def __post_init__(self) -> None:
        if missing := set(ROLES) - set(self.styles):
            raise ValueError(f"preset {self.id}: no style for {sorted(missing)}")
        if extra := set(self.styles) - set(ROLES):
            raise ValueError(f"preset {self.id}: unknown role(s) {sorted(extra)}")
        _color(self.text, "text")
        _color(self.paper, "paper")

    def style(self, role: str) -> Style:
        return self.styles[role]


def preset(id: str, name: str, **styles: Style) -> Preset:
    return Preset(id, name, MappingProxyType(styles))


PRESETS = {
    p.id: p
    for p in (
        preset(
            "plain",
            "Plain",
            void=Style(fill="#ffffff", stroke=None),
            solid=Style(fill="#000000", stroke=None),
            lot=Style(fill=None, stroke="#d0021b", stroke_pt=0.75, dash=(4.0, 2.0)),
            boundary=Style(fill=None, stroke="#000000", stroke_pt=1.0),  # heaviest line
        ),
    )
}
