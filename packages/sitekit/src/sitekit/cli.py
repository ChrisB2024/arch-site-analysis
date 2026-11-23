"""Command-line entry point (spec §5.1).

Exit codes: 0 succeeded, 3 partial, 2 invalid input, 1 failed.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

from sitekit import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sitekit", description=__doc__)
    parser.add_argument("--version", action="version", version=f"sitekit {__version__}")
    commands = parser.add_subparsers(dest="command")

    snapshot = commands.add_parser("snapshot", help="build or verify a data snapshot (M2)")
    snapshot_cmds = snapshot.add_subparsers(dest="snapshot_command", required=True)

    build = snapshot_cmds.add_parser("build", help="extract every source for a region")
    build.add_argument("--region", type=Path, required=True, help="GeoJSON polygon")
    build.add_argument("--out", type=Path, required=True, help="new, empty snapshot directory")
    build.add_argument("--name", required=True)
    build.add_argument("--version", required=True, dest="snapshot_version")
    build.add_argument("--margin", type=float, default=100, help="meters beyond the region")
    build.add_argument(
        "--lidar", type=Path, help="folder of the region's USGS point cloud tiles (.laz)"
    )

    verify = snapshot_cmds.add_parser("verify", help="check every file against the manifest")
    verify.add_argument("snapshot", type=Path)

    run = commands.add_parser("run", help="export a site from a snapshot (M7)")
    run.add_argument("--boundary", type=Path, required=True, help="GeoJSON polygon")
    run.add_argument("--site", type=Path, help="GeoJSON polygon of the lot, inside the boundary")
    run.add_argument(
        "--formats", default="dxf,3dm", help="comma-separated: dxf, 3dm, and svg, png, pdf"
    )
    run.add_argument("--unit", default="ft", choices=("ft", "m"))
    run.add_argument(
        "--layers",
        default="site_base",
        help="comma-separated: site_base, and the diagrams (solid_void) for sheets",
    )
    run.add_argument("--style", default="plain", help="the sheets' preset")
    run.add_argument("--snapshot", type=Path, required=True, help="snapshot directory")
    run.add_argument("--out", type=Path, required=True, help="output directory")
    return parser


def _geometry(path: Path) -> object:
    """The geometry object of a GeoJSON file, unchecked: validating it is the pipeline's job."""
    data = json.loads(path.read_text())
    if isinstance(data, dict) and data.get("type") == "FeatureCollection":
        features = data.get("features")
        data = features[0] if isinstance(features, list) and features else None
    if isinstance(data, dict) and data.get("type") == "Feature":
        data = data.get("geometry")
    return data


def _run(args: argparse.Namespace) -> int:
    from sitekit import pipeline
    from sitekit.geometry import ValidationError
    from sitekit.sources.snapshot import Snapshot, SnapshotError

    try:
        options = pipeline.Options(
            formats=tuple(args.formats.split(",")),
            unit=args.unit,
            layers=tuple(args.layers.split(",")),
            style=args.style,
        )
        boundary = _geometry(args.boundary)
        site = _geometry(args.site) if args.site else None
    except (OSError, ValueError) as error:  # unreadable file, bad JSON, bad option
        print(f"sitekit: {error}", file=sys.stderr)
        return 2
    try:
        snapshot = Snapshot.open(args.snapshot)
        bundle = pipeline.run(
            boundary,
            site,
            options,
            snapshot,
            run_id="cli",
            progress=lambda percent: print(f"{percent:3d}%", file=sys.stderr),
        )
    except ValidationError as error:
        print(f"sitekit: invalid input: {error}", file=sys.stderr)
        return 2
    except (SnapshotError, pipeline.PipelineError) as error:
        print(f"sitekit: failed: {error}", file=sys.stderr)
        return 1

    args.out.mkdir(parents=True, exist_ok=True)
    # The site base as site.<format>; each sheet as <diagram>.<format> (spec §5.1).
    named = [(f"site.{fmt}", data) for fmt, data in bundle.files.items()]
    named += [(f"{diagram}.{fmt}", data) for (diagram, fmt), data in bundle.sheets.items()]
    files = []
    for name, data in named:
        (args.out / name).write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        files.append({"name": name, "bytes": len(data), "sha256": digest})
    meta = bundle.meta
    manifest = {
        "status": bundle.status,
        "snapshot": meta.snapshot,
        "crs": meta.crs,
        "origin": {
            "easting_m": meta.origin[0],
            "northing_m": meta.origin[1],
            "lon": round(meta.origin_lonlat[0], 7),
            "lat": round(meta.origin_lonlat[1], 7),
        },
        "unit": meta.unit,
        "sources": [
            {"id": s.id, "version": s.version, "license": s.license, "attribution": s.attribution}
            for s in bundle.sources_used
        ],
        "missing": list(bundle.missing),
        "height_stats": bundle.stats.get("height_sources", {}),
        "files": files,
    }
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    print(json.dumps({"status": bundle.status, "out": str(args.out), "files": files}, indent=1))
    return 3 if bundle.status == "partial" else 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "run":
        return _run(args)
    if args.command != "snapshot":
        return 0

    # Imported here so `sitekit --version` stays fast and needs no geo libraries.
    from sitekit.sources import snapshot

    try:
        if args.snapshot_command == "build":
            manifest = snapshot.build(
                args.region,
                args.out,
                name=args.name,
                version=args.snapshot_version,
                margin_m=args.margin,
                lidar_dir=args.lidar,
            )
        else:
            manifest = snapshot.verify(args.snapshot)
    except snapshot.SnapshotError as error:
        print(f"sitekit: {error}", file=sys.stderr)
        return 1
    summary = {
        k: {"rows": v.get("rows"), "bytes": v["bytes"]} for k, v in manifest["layers"].items()
    }
    print(
        json.dumps(
            {"snapshot": f"{manifest['name']}@{manifest['version']}", "layers": summary}, indent=1
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
