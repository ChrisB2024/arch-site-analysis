"""Command-line entry point. Phase 1 adds `snapshot build` and `run` (spec §5.1)."""

import argparse

from sitekit import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sitekit", description=__doc__)
    parser.add_argument("--version", action="version", version=f"sitekit {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    build_parser().parse_args(argv)
    return 0
