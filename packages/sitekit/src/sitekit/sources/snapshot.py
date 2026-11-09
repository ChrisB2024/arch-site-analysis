"""Build and verify snapshots (spec §7, §9 M2).

A snapshot directory holds one file per layer plus `manifest.json`, which records:
- every file's sha256
- the region it was cut for
- each source's version, license and attribution

Snapshots are immutable: a rebuild goes to a new, empty directory. `verify` runs before a
snapshot is used and refuses any file whose hash doesn't match (spec §9: tampering is
caught at worker start).
"""

import datetime
import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path

from shapely.geometry import Polygon, shape

from sitekit.crs import NEWARK_UTM, WGS84, reproject, transformer
from sitekit.sources import counties, nj_parcels, overture, usgs_3dep
from sitekit.sources.overture import Bbox
from sitekit.sources.registry import SOURCES

FORMAT = 1
MANIFEST = "manifest.json"

# How Overture's upstream dataset names are credited (spec P1). Unknown names are credited as-is.
UPSTREAM_CREDITS = {"OpenStreetMap": "© OpenStreetMap contributors"}


class SnapshotError(RuntimeError):
    pass


def load_region(path: Path) -> Polygon:
    data = json.loads(path.read_text())
    if data.get("type") == "FeatureCollection":
        data = data["features"][0]
    return shape(data.get("geometry", data))


def region_bbox(region: Polygon, margin_m: float) -> Bbox:
    """Region bounds grown by `margin_m` meters, in lon/lat."""
    grown = reproject(region, transformer(WGS84, NEWARK_UTM)).buffer(margin_m, join_style="mitre")
    xmin, ymin, xmax, ymax = reproject(grown, transformer(NEWARK_UTM, WGS84)).bounds
    return (round(xmin, 6), round(ymin, 6), round(xmax, 6), round(ymax, 6))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _source(source_id: str, *, version: str | None = None, upstream: list[str] = ()) -> dict:
    spec = asdict(SOURCES[source_id])
    if version:
        spec["version"] = version
    credits = [UPSTREAM_CREDITS.get(name, name) for name in upstream]
    spec["attribution"] = "; ".join([spec["attribution"], *credits])
    return spec


def build(
    region_path: Path, out_dir: Path, *, name: str, version: str, margin_m: float = 100
) -> dict:
    if out_dir.exists() and any(out_dir.iterdir()):
        raise SnapshotError(f"{out_dir} is not empty: snapshots are immutable, use a new directory")
    out_dir.mkdir(parents=True, exist_ok=True)
    bbox = region_bbox(load_region(region_path), margin_m)

    info = {
        "buildings": overture.extract("buildings", "building", bbox, out_dir / "buildings.parquet"),
        "roads": overture.extract("transportation", "segment", bbox, out_dir / "roads.parquet"),
        "parcels": nj_parcels.extract(bbox, out_dir / "parcels.parquet"),
        "dem": usgs_3dep.extract(bbox, out_dir / "dem.tif"),
        "coverage": counties.extract(out_dir / "coverage.geojson"),
    }
    sources = {
        "overture-buildings": _source(
            "overture-buildings", upstream=info["buildings"]["source_datasets"]
        ),
        "overture-transportation": _source(
            "overture-transportation", upstream=info["roads"]["source_datasets"]
        ),
        "nj-modiv-parcels": _source("nj-modiv-parcels", version=nj_parcels.layer_version()),
        "usgs-3dep-1m": _source("usgs-3dep-1m"),
        "tiger-counties": _source("tiger-counties", version=info["coverage"].pop("version")),
    }
    layer_sources = {
        "buildings": "overture-buildings",
        "roads": "overture-transportation",
        "parcels": "nj-modiv-parcels",
        "dem": "usgs-3dep-1m",
        "coverage": "tiger-counties",
    }
    files = {
        "buildings": "buildings.parquet",
        "roads": "roads.parquet",
        "parcels": "parcels.parquet",
        "dem": "dem.tif",
        "coverage": "coverage.geojson",
    }
    manifest = {
        "format": FORMAT,
        "name": name,
        "version": version,
        "built": datetime.date.today().isoformat(),
        "region": {
            "bbox_wgs84": list(bbox),
            "margin_m": margin_m,
            "boundary_sha256": sha256(region_path),
        },
        "layers": {
            layer: {
                "file": file,
                "sha256": sha256(out_dir / file),
                "bytes": (out_dir / file).stat().st_size,
                "source": layer_sources[layer],
                **info[layer],
            }
            for layer, file in files.items()
        },
        "sources": sources,
    }
    (out_dir / MANIFEST).write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    return manifest


def verify(snapshot_dir: Path) -> dict:
    """Return the manifest if every file is present and unmodified; raise SnapshotError if not."""
    path = snapshot_dir / MANIFEST
    if not path.is_file():
        raise SnapshotError(f"no {MANIFEST} in {snapshot_dir}")
    manifest = json.loads(path.read_text())
    if manifest.get("format") != FORMAT:
        raise SnapshotError(f"unsupported snapshot format {manifest.get('format')}")
    for layer, entry in manifest["layers"].items():
        file = snapshot_dir / entry["file"]
        if not file.is_file():
            raise SnapshotError(f"{layer}: {entry['file']} is missing")
        if sha256(file) != entry["sha256"]:
            raise SnapshotError(f"{layer}: {entry['file']} does not match its manifest hash")
    return manifest


@dataclass(frozen=True)
class SourceRef:
    """What a file must credit for one source (spec P1, §5.5)."""

    id: str
    name: str
    version: str
    license: str
    attribution: str
    url: str


@dataclass(frozen=True)
class Snapshot:
    """A verified snapshot. The only way the pipeline reads snapshot files (spec §9 M2)."""

    root: Path
    manifest: dict

    @classmethod
    def open(cls, root: Path) -> "Snapshot":
        """Verify every file's hash, then return a handle. Raises SnapshotError."""
        return cls(root, verify(root))

    @property
    def label(self) -> str:
        return f"{self.manifest['name']}@{self.manifest['version']}"

    @property
    def bbox(self) -> Bbox:
        """The lon/lat bbox the snapshot was cut for; no data exists beyond it."""
        xmin, ymin, xmax, ymax = self.manifest["region"]["bbox_wgs84"]
        return (xmin, ymin, xmax, ymax)

    def file(self, layer: str) -> Path | None:
        entry = self.manifest["layers"].get(layer)
        return self.root / entry["file"] if entry else None

    def source(self, layer: str) -> SourceRef | None:
        entry = self.manifest["layers"].get(layer)
        if not entry:
            return None
        s = self.manifest["sources"][entry["source"]]
        return SourceRef(
            id=s["id"],
            name=s["name"],
            version=s["version"],
            license=s["license"],
            attribution=s["attribution"],
            url=s["url"],
        )

    def coverage(self) -> Polygon:
        """The region runs may be drawn in (M1's `coverage`): Essex + Hudson for v1."""
        path = self.file("coverage")
        if path is None:
            raise SnapshotError(f"{self.label} has no coverage layer")
        return load_region(path)
