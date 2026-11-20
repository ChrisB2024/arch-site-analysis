"""M7: the pipeline. Polygon in, verified files out (spec §8, §9 M7).

One pure function, `run`, used identically by the CLI and the worker. It owns no geometry
of its own: it calls M1, M3, M4 and M6 in order and decides what their results mean.

    step  what                                   module                 progress
    1     validate boundary and site             geometry.validate         5
    2-4   read the site's layers                 layers.read              45  (30 after reading)
    5     build the model                        build.build              70
    7     write each requested format            writers.WRITERS          95
    8     verify each file by re-opening it      verify_export           100
    (step 6, diagrams, arrives in Phase 3)

`tests/test_pipeline.py` is the contract.

What the orchestration must guarantee:
- T1: same inputs, same output. No clock, no randomness; call order is fixed.
- Required vs optional layers (spec §4.1). A missing required layer fails the run. A
  missing optional layer still produces files, and the bundle reports `partial`.
- Errors keep their meaning. Bad input is the student's to fix (ValidationError, passed on
  untouched). Everything else is ours (PipelineError with a code the UI can explain).
- No unverified file leaves this function: a file that fails `verify_export` fails the run.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from sitekit import build, layers, writers
from sitekit.build import SiteModel
from sitekit.geometry import validate
from sitekit.sources.snapshot import Snapshot, SourceRef
from sitekit.writers import ExportMeta

FORMATS = ("dxf", "3dm")
UNITS = ("ft", "m")
REQUIRED_LAYERS = ("buildings", "dem")  # spec §4.1; the boundary is required by validation
WRITERS = {"dxf": writers.write_dxf, "3dm": writers.write_3dm}
INSPECTORS = {"dxf": writers.inspect_dxf, "3dm": writers.inspect_3dm}
VERIFY_TOLERANCE_M = 0.01  # how far outside the boundary a re-opened file's geometry may sit

Progress = Callable[[int], None]  # called with a percentage, 0-100, never decreasing


class PipelineError(RuntimeError):
    """A run that failed for a reason that isn't the student's input.

    Codes:
    - `data_unavailable`: the snapshot can't serve this site, or lacks a required layer
      (`layer` names it)
    - `write_failed`: a writer refused or broke (`layer` is the format)
    - `verify_failed`: a written file didn't pass `verify_export` (`layer` is the format)
    """

    def __init__(self, code: str, layer: str | None = None, detail: str = "") -> None:
        super().__init__(": ".join(p for p in (code, layer, detail) if p))
        self.code = code
        self.layer = layer


@dataclass(frozen=True)
class Options:
    formats: tuple[str, ...] = FORMATS
    unit: str = "ft"  # spec §16-2

    def __post_init__(self) -> None:
        if not self.formats or len(set(self.formats)) != len(self.formats):
            raise ValueError("formats: at least one, no repeats")
        if unknown := set(self.formats) - set(FORMATS):
            raise ValueError(f"unknown format(s): {sorted(unknown)}")
        if self.unit not in UNITS:
            raise ValueError(f"unknown unit: {self.unit!r}")


@dataclass(frozen=True)
class ExportBundle:
    files: dict[str, bytes]  # format → file content, in the order requested
    meta: ExportMeta
    sources_used: tuple[SourceRef, ...]
    missing: tuple[str, ...]  # optional layers the snapshot couldn't provide
    stats: dict = field(default_factory=dict)

    @property
    def status(self) -> str:
        """`partial` exactly when something is missing (spec §4.2)."""
        return "partial" if self.missing else "succeeded"


def verify_export(fmt: str, data: bytes, model: SiteModel, meta: ExportMeta) -> None:
    """Step 8: re-open a written file and check it says what it must. Raise if it doesn't.

    Checks, each raising PipelineError("verify_failed", fmt, <what was wrong>):
    1. The file can be re-opened at all.
    2. The unit in the file is `meta.unit`.
    3. The file's metadata equals `meta.strings()`: CRS, origin, snapshot, credits.
    4. The credits are in the drawing, not just in metadata, and some credit is visible when
       the file opens: the DXF's full credit, or the 3DM's credit line.
    5. Geometry is inside the boundary, within VERIFY_TOLERANCE_M.

    Why check a file we just wrote ourselves: the writers hand geometry to two libraries
    we don't control, and the file is the only thing the student ever receives. Reading it
    back tests the delivered bytes, not our intentions. It is also what makes "an export
    that credits no source" impossible rather than unlikely (spec §4.2).
    """

    def failed(what: str) -> PipelineError:
        return PipelineError("verify_failed", fmt, what)

    try:
        info = INSPECTORS[fmt](data)
    except Exception as error:  # any parser error means the same thing: unreadable
        raise failed("the file can't be re-opened") from error

    if info["unit"] != meta.unit:
        raise failed(f"unit is {info['unit']!r}, expected {meta.unit!r}")
    if info["meta"] != meta.strings():
        raise failed("metadata doesn't match the run")

    # The full credit is in the drawing, and a credit is on a layer that is switched on:
    # a DXF shows the full credit, a 3DM its one credit line (spec §5.5). Text is wrapped
    # over several lines, so compare with whitespace removed.
    def squash(*texts: str) -> str:
        return "".join("".join(texts).split())

    if squash(meta.attribution) not in squash(*info["texts"]):
        raise failed("attribution is missing from the drawing")
    must_show = meta.credit if fmt == "3dm" else meta.attribution
    if squash(must_show) not in squash(*info["shown_texts"]):
        raise failed("no credit is visible when the file opens")

    # DXF bbox is (xmin, ymin, xmax, ymax); 3DM adds z: (xmin, ymin, zmin, xmax, ymax, zmax).
    box = info["bbox"]
    xmin, ymin, xmax, ymax = (box[0], box[1], box[3], box[4]) if len(box) == 6 else box
    k = writers.UNITS[meta.unit]  # file units per meter
    bx0, by0, bx1, by1 = model.boundary.bounds
    t = VERIFY_TOLERANCE_M
    inside = (
        xmin / k >= bx0 - t and ymin / k >= by0 - t and xmax / k <= bx1 + t and ymax / k <= by1 + t
    )
    if not inside:
        raise failed("geometry lies outside the boundary")


def run(
    boundary: object,
    site: object | None,
    options: Options,
    snapshot: Snapshot,
    *,
    run_id: str,
    progress: Progress = lambda _percent: None,
) -> ExportBundle:
    """Run the pipeline for one site. Returns an ExportBundle or raises.

    `boundary` and `site` are untrusted GeoJSON geometry objects, exactly as received.

    Raises:
    - `geometry.ValidationError`, untouched, when the input polygons are rejected. It is
      the student's to fix and carries the code the UI explains, so it must not be
      wrapped: the API answers it with 422 and no run, while a PipelineError is a failed
      run.
    - `PipelineError` for everything else (see its codes).

    All or nothing: if any requested format fails to write or verify, no bundle is
    returned. A run with half its files would be a new state the spec doesn't have.
    """
    # 1. Validate. Nothing below ever sees unvalidated input.
    valid = validate(boundary, site=site, coverage=snapshot.coverage())
    progress(5)

    # 2-4. Read the site's layers.
    try:
        site_layers = layers.read(snapshot, valid)
    except layers.LayerError as error:
        raise PipelineError("data_unavailable", None, error.code) from error
    progress(30)

    # Required layers (spec §4.1). With several missing, the first in REQUIRED_LAYERS
    # order is reported, so the same inputs always give the same error (T1).
    for layer in REQUIRED_LAYERS:
        if layer in site_layers.missing:
            raise PipelineError("data_unavailable", layer)
    progress(45)

    # 5. Build.
    model = build.build(site_layers, unit=options.unit)
    progress(70)

    # 7. Write every requested format, in the order requested.
    meta = ExportMeta.for_model(model, snapshot=snapshot.label, run_id=run_id)
    files: dict[str, bytes] = {}
    for fmt in options.formats:
        try:
            files[fmt] = WRITERS[fmt](model, meta)
        except writers.WriterError as error:
            raise PipelineError("write_failed", fmt, str(error)) from error
    progress(95)

    # 8. Verify. 100 means: every file exists, re-opens, and passed its checks.
    for fmt, data in files.items():
        verify_export(fmt, data, model, meta)
    progress(100)

    # Whatever is still missing is optional, so the run is partial, not failed.
    return ExportBundle(
        files=files,
        meta=meta,
        sources_used=model.sources,
        missing=model.missing,
        stats=model.stats,
    )
