"""M6, sheets: one diagram as a printable SVG, PDF and PNG (spec §5.7 Sheets).

The three formats come from one drawing, so they show the same thing. A sheet is printed
as it is, at a stated scale: the largest scale on the ladder at which the area fits an
ARCH E sheet, then the smallest ARCH sheet that fits it at that scale.

Rules:
- No sheet without credit: `ExportMeta.check()` runs first (P1), and the footer carries
  the full attribution, licenses and origin text.
- T1: no clock, a fixed font that ships with matplotlib, fixed SVG ids. Same inputs, same
  bytes.
- B6: data text is plain text (escaped, never parsed as math), and a sheet holds no
  scripts, external references or embedded images.

`inspect_svg` / `inspect_pdf` / `inspect_png` re-open a sheet and report what is in it,
for the tests and the pipeline's verify step (spec §8 step 8).
"""

import io
import json
import math
import textwrap
import warnings
import xml.etree.ElementTree as ET
from dataclasses import dataclass

import matplotlib
import numpy as np
import pypdf
import shapely
from matplotlib.collections import PatchCollection
from matplotlib.figure import Figure
from matplotlib.patches import PathPatch, Rectangle
from matplotlib.patches import Polygon as PolygonPatch
from matplotlib.path import Path
from PIL import Image
from shapely.geometry import Polygon

from sitekit.crs import WGS84, transformer
from sitekit.diagrams import Diagram
from sitekit.presets import Preset
from sitekit.writers import ExportMeta, WriterError, clean

FT_PER_M = 1 / 0.3048
MARGIN_IN = 0.5
CLEAR_IN = 0.25  # at least this much paper between the boundary's box and the border
ARCH = (  # name, short side, long side (in), smallest first
    ("ARCH A", 9, 12),
    ("ARCH B", 12, 18),
    ("ARCH C", 18, 24),
    ("ARCH D", 24, 36),
    ("ARCH E", 36, 48),
)
SCALES = {"ft": (100, 200, 400, 800), "m": (1000, 2000, 5000, 10000)}  # largest first
PNG_DPI = 200
PNG_MAX_PX = 6000
FONT = "DejaVu Sans"  # ships with matplotlib: no system font reaches the output (T1)
TITLE_PT, BODY_PT, CREDIT_PT = 14.0, 7.0, 5.5
LINE = 1.3  # line height, as a multiple of the font size
CHAR_EM = 0.6  # a generous average glyph width for DejaVu Sans, for wrapping
HEAD_IN = 0.95  # the footer's top row: title on the left, scale bar and north arrow right
GAP_IN = 0.15  # between the drawing's border and the footer
BORDER_PT = 0.5
SHEET_KEYS = ("archimap_sheet_diagram", "archimap_sheet_page", "archimap_sheet_scale")

RC = {
    "svg.fonttype": "none",  # SVG text stays text, so the student can edit it
    "svg.hashsalt": "archimap",  # fixed ids (T1)
    "pdf.fonttype": 42,  # embed the font
    "font.family": FONT,
    "text.parse_math": False,  # "$" in data is a dollar sign, not math (B6)
    "path.simplify": False,  # draw the geometry we were given
    "lines.scale_dashes": False,  # a preset's dash lengths are points (spec §5.7)
}


# --- layout --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Scale:
    unit: str  # "ft" or "m"
    n: int  # ft: feet per inch. m: the 1:n ratio.

    @property
    def inches_per_m(self) -> float:
        return FT_PER_M / self.n if self.unit == "ft" else 1000 / self.n / 25.4

    @property
    def label(self) -> str:
        if self.unit == "ft":
            return f'1" = {self.n}\'-0"'
        return f"1:{self.n:,}".replace(",", " ") if self.n >= 10_000 else f"1:{self.n}"


@dataclass(frozen=True)
class Layout:
    page: str  # "ARCH B"
    size_in: tuple[float, float]  # width, height
    scale: Scale
    drawing_in: tuple[float, float, float, float]  # the bordered area: x0, y0, x1, y1
    center_m: tuple[float, float]  # the model point at the drawing area's center
    credit_lines: tuple[str, ...]


def credit_lines(meta: ExportMeta, width_in: float) -> tuple[str, ...]:
    chars = int(width_in * 72 / (CREDIT_PT * CHAR_EM))
    text = f"{meta.attribution} {meta.licenses} {meta.origin_text}"
    return tuple(textwrap.wrap(text, chars))


def footer_in(lines: tuple[str, ...]) -> float:
    return HEAD_IN + len(lines) * CREDIT_PT * LINE / 72


def layout(boundary: Polygon, meta: ExportMeta) -> Layout:
    """The scale, page and drawing area for a sheet of this boundary (spec §5.7 Sheets)."""
    x0, y0, x1, y1 = boundary.bounds
    landscape_first = (x1 - x0) > (y1 - y0)
    for n in SCALES[meta.unit]:
        scale = Scale(meta.unit, n)
        k = scale.inches_per_m
        need = ((x1 - x0) * k + 2 * CLEAR_IN, (y1 - y0) * k + 2 * CLEAR_IN)
        for page, short, long in ARCH:
            sizes = [(long, short), (short, long)]  # landscape, portrait
            if not landscape_first:
                sizes.reverse()
            for w, h in sizes:
                lines = credit_lines(meta, w - 2 * MARGIN_IN)
                box = (
                    MARGIN_IN,
                    MARGIN_IN + footer_in(lines) + GAP_IN,
                    w - MARGIN_IN,
                    h - MARGIN_IN,
                )
                if need[0] <= box[2] - box[0] and need[1] <= box[3] - box[1]:
                    center = ((x0 + x1) / 2, (y0 + y1) / 2)
                    return Layout(page, (w, h), scale, box, center, lines)
    raise WriterError(f"the area doesn't fit an ARCH E sheet at {Scale(meta.unit, n).label}")


# --- drawing -------------------------------------------------------------------------------


def _patch(polygon: Polygon) -> PathPatch:
    """A polygon with its holes, wound so matplotlib's nonzero fill leaves the holes open."""
    p = shapely.orient_polygons(polygon)  # exterior counter-clockwise, holes clockwise
    vertices, codes = [], []
    for ring in (p.exterior, *p.interiors):
        xy = np.asarray(ring.coords)
        vertices.extend(xy)
        codes.extend([Path.MOVETO] + [Path.LINETO] * (len(xy) - 2) + [Path.CLOSEPOLY])
    return PathPatch(Path(np.asarray(vertices), codes))


def _true_north(meta: ExportMeta) -> float:
    """The angle of true north from the sheet's up (grid north), in radians, counter-
    clockwise. Measured, not looked up: a step north from the origin, in the frame."""
    lon, lat = meta.origin_lonlat
    t = transformer(WGS84, meta.crs)
    e0, n0 = t.transform(lon, lat)
    e1, n1 = t.transform(lon, lat + 0.001)
    return math.atan2(-(e1 - e0), n1 - n0)


def _nice(value: float) -> float:
    """The largest 1, 2 or 5 times 10^k not above `value`."""
    k = 10 ** math.floor(math.log10(value))
    return max(m * k for m in (1, 2, 5) if m * k <= value)


def _strings(diagram: Diagram, meta: ExportMeta, lay: Layout) -> dict[str, str]:
    sheet = dict(zip(SHEET_KEYS, (diagram.id, lay.page, lay.scale.label), strict=True))
    return meta.strings() | sheet


def _figure(diagram: Diagram, preset: Preset, meta: ExportMeta) -> tuple[Figure, Layout]:
    meta.check()
    lay = layout(diagram.boundary, meta)
    w, h = lay.size_in
    fig = Figure(figsize=(w, h), facecolor=preset.paper)
    inch = fig.dpi_scale_trans  # positions below are in inches from the bottom-left corner
    ink = preset.text

    # The drawing: an axes exactly the bordered area, at the sheet's scale.
    bx0, by0, bx1, by1 = lay.drawing_in
    k = lay.scale.inches_per_m
    cx, cy = lay.center_m
    ax = fig.add_axes((bx0 / w, by0 / h, (bx1 - bx0) / w, (by1 - by0) / h))
    ax.set_axis_off()
    ax.set_xlim(cx - (bx1 - bx0) / 2 / k, cx + (bx1 - bx0) / 2 / k)
    ax.set_ylim(cy - (by1 - by0) / 2 / k, cy + (by1 - by0) / 2 / k)
    for z, group in enumerate(diagram.groups, start=1):
        if any(s.geom_type != "Polygon" for s in group.shapes):
            raise WriterError(f"{group.id}: sheets draw polygons only (so far)")
        style = preset.style(group.role)
        patches = PatchCollection(
            [_patch(s) for s in group.shapes],
            facecolor=style.fill or "none",
            edgecolor=style.stroke or "none",
            linewidth=style.stroke_pt,
            linestyle=(0, style.dash) if style.dash else "solid",
            joinstyle="miter",
            zorder=z,
        )
        patches.set_gid(group.id)
        patches.set_clip_on(False)  # shapes are inside the boundary; no clip paths in the SVG
        ax.add_collection(patches)

    border = Rectangle((bx0, by0), bx1 - bx0, by1 - by0, transform=inch, fill=False)
    border.set(edgecolor=ink, linewidth=BORDER_PT, gid="SHEET-BORDER")
    fig.add_artist(border)

    # The footer's top row, left: title, then where the data came from.
    top = by0 - GAP_IN
    x = MARGIN_IN
    fig.text(
        x,
        top,
        diagram.title,
        transform=inch,
        fontsize=TITLE_PT,
        va="top",
        color=ink,
        fontweight="bold",
        gid="SHEET-TITLE",
    )
    info = f"Snapshot {clean(meta.snapshot)} · Run {clean(meta.run_id)} · {lay.page} · archiMap"
    fig.text(
        x,
        top - TITLE_PT * LINE / 72,
        info,
        transform=inch,
        fontsize=BODY_PT,
        va="top",
        color=ink,
        gid="SHEET-INFO",
    )

    # Right: the scale bar, its words, and the north arrow.
    unit_m = 0.3048 if lay.scale.unit == "ft" else 1.0
    length = _nice(2.0 / k / unit_m)  # about 2" of ground, in the run's unit
    bar_in = length * unit_m * k
    north_x = w - MARGIN_IN - 0.3
    bar_x1 = north_x - 0.5
    bar_x0 = bar_x1 - bar_in
    bar_y = top - 0.45
    for i in range(4):
        block = Rectangle((bar_x0 + i * bar_in / 4, bar_y), bar_in / 4, 0.06, transform=inch)
        block.set(facecolor=ink if i % 2 == 0 else preset.paper, edgecolor=ink, linewidth=0.4)
        fig.add_artist(block)
    unit = lay.scale.unit
    for value, at in ((0, bar_x0), (length / 2, bar_x0 + bar_in / 2), (length, bar_x1)):
        label = f"{value:g}" + (f" {unit}" if value == length else "")
        fig.text(
            at,
            bar_y + 0.1,
            label,
            transform=inch,
            fontsize=BODY_PT - 1,
            ha="center",
            va="bottom",
            color=ink,
            gid=None,
        )
    fig.text(
        bar_x0,
        bar_y - 0.08,
        f"Scale {lay.scale.label}",
        transform=inch,
        fontsize=BODY_PT,
        va="top",
        color=ink,
        gid="SHEET-SCALE",
    )

    angle = _true_north(meta)
    tip = np.array([0.0, 0.32])
    arrow = np.array([[-0.09, -0.1], tip, [0.09, -0.1], [0.0, -0.02]])
    rot = np.array([[math.cos(angle), -math.sin(angle)], [math.sin(angle), math.cos(angle)]])
    centre = np.array([north_x, bar_y + 0.05])
    north = PolygonPatch(arrow @ rot.T + centre, closed=True, transform=inch)
    north.set(facecolor=ink, edgecolor="none", gid="SHEET-NORTH")
    fig.add_artist(north)
    label_at = rot @ (tip + np.array([0.0, 0.12])) + centre
    fig.text(
        *label_at,
        "N",
        transform=inch,
        fontsize=BODY_PT + 1,
        ha="center",
        va="center",
        color=ink,
        fontweight="bold",
    )

    # Bottom: the full credits (P1), wrapped to the page.
    credits = "\n".join(lay.credit_lines)
    fig.text(
        MARGIN_IN,
        MARGIN_IN,
        credits,
        transform=inch,
        fontsize=CREDIT_PT,
        va="bottom",
        linespacing=LINE,
        color=ink,
        gid="SHEET-CREDITS",
    )
    return fig, lay


def _save(fig: Figure, fmt: str, **kwargs) -> bytes:
    out = io.BytesIO()
    fig.savefig(out, format=fmt, **kwargs)
    return out.getvalue()


def write_svg(diagram: Diagram, preset: Preset, meta: ExportMeta) -> bytes:
    with matplotlib.rc_context(RC):
        fig, lay = _figure(diagram, preset, meta)
        description = json.dumps(_strings(diagram, meta, lay), sort_keys=True)
        md = {"Title": diagram.title, "Description": description, "Date": None}
        return _save(fig, "svg", metadata=md | {"Creator": "archiMap"})


def write_pdf(diagram: Diagram, preset: Preset, meta: ExportMeta) -> bytes:
    with matplotlib.rc_context(RC), warnings.catch_warnings():
        # Our own document info keys are written; matplotlib only warns that it doesn't
        # know them.
        warnings.filterwarnings("ignore", "Unknown infodict keyword")
        fig, lay = _figure(diagram, preset, meta)
        md = {"Title": diagram.title, "Creator": "archiMap", "CreationDate": None}
        return _save(fig, "pdf", metadata=md | _strings(diagram, meta, lay))


def png_dpi(size_in: tuple[float, float]) -> float:
    return min(PNG_DPI, PNG_MAX_PX / max(size_in))


def write_png(diagram: Diagram, preset: Preset, meta: ExportMeta) -> bytes:
    with matplotlib.rc_context(RC):
        fig, lay = _figure(diagram, preset, meta)
        md = {"Title": diagram.title, "Software": "archiMap"} | _strings(diagram, meta, lay)
        return _save(fig, "png", metadata=md, dpi=png_dpi(lay.size_in))


WRITERS = {"svg": write_svg, "pdf": write_pdf, "png": write_png}


# --- re-opening (spec §8 step 8) -----------------------------------------------------------


def _split(strings: dict[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    ours = {k: v for k, v in strings.items() if k.startswith("archimap_")}
    sheet = {k: ours.pop(k) for k in SHEET_KEYS if k in ours}
    return ours, sheet


_SVG = "{http://www.w3.org/2000/svg}"
_DC = "{http://purl.org/dc/elements/1.1/}"


def inspect_svg(data: bytes) -> dict:
    # Only ever our own output, just written: not untrusted input.
    root = ET.fromstring(data)  # noqa: S314
    description = root.find(f".//{_DC}description")
    meta, sheet = _split(json.loads(description.text if description is not None else "{}"))
    texts = ["".join(t.itertext()) for t in root.iter(f"{_SVG}text")]
    groups = [g.get("id") for g in root.iter(f"{_SVG}g") if g.get("id")]
    size = tuple(float(root.get(a).removesuffix("pt")) / 72 for a in ("width", "height"))
    tags = {el.tag.removeprefix(_SVG) for el in root.iter()}
    hrefs = [v for el in root.iter() for a, v in el.attrib.items() if a.endswith("href")]
    return {
        "unit": meta.get("archimap_unit"),
        "meta": meta,
        "sheet": sheet,
        "texts": texts,
        "shown_texts": texts,
        "groups": groups,
        "size_in": size,
        "unsafe": sorted(tags & {"script", "image", "foreignObject"})
        + sorted(h for h in hrefs if not h.startswith("#")),
    }


def inspect_pdf(data: bytes) -> dict:
    reader = pypdf.PdfReader(io.BytesIO(data))
    info = {k.removeprefix("/"): str(v) for k, v in (reader.metadata or {}).items()}
    meta, sheet = _split(info)
    texts = [line for page in reader.pages for line in page.extract_text().splitlines()]
    box = reader.pages[0].mediabox
    return {
        "unit": meta.get("archimap_unit"),
        "meta": meta,
        "sheet": sheet,
        "texts": texts,
        "shown_texts": texts,
        "pages": len(reader.pages),
        "size_in": (float(box.width) / 72, float(box.height) / 72),
    }


def inspect_png(data: bytes) -> dict:
    with Image.open(io.BytesIO(data)) as image:
        image.load()
        meta, sheet = _split(dict(image.text))
        return {
            "unit": meta.get("archimap_unit"),
            "meta": meta,
            "sheet": sheet,
            "size_px": image.size,
            "texts": [],
            "shown_texts": [],
        }


INSPECTORS = {"svg": inspect_svg, "pdf": inspect_pdf, "png": inspect_png}
