"""Command-line entry point (spec §5.1). Phase 1 adds `run` next."""

import argparse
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

    verify = snapshot_cmds.add_parser("verify", help="check every file against the manifest")
    verify.add_argument("snapshot", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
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
