"""Overture buildings and road segments for a bbox → GeoParquet.

Overture publishes hundreds of large parquet files per type. Each file's STAC item carries
its bbox, so we read the small item JSONs first and hand DuckDB only the files that
intersect the region. DuckDB then reads just the row groups whose bbox stats overlap.
"""

import urllib.parse
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import duckdb

from sitekit.sources import http
from sitekit.sources.registry import OVERTURE_RELEASE, OVERTURE_STAC

Bbox = tuple[float, float, float, float]  # (xmin, ymin, xmax, ymax), WGS84

# Columns kept per type. `sources` is reduced to its dataset names, used for attribution.
COLUMNS = {
    ("buildings", "building"): """
        id, names.primary AS name, subtype, class, height, num_floors, min_height,
        min_floor, num_floors_underground, is_underground, roof_shape, roof_height,
        list_distinct(list_transform(sources, lambda s: s.dataset)) AS source_datasets, geometry
    """,
    ("transportation", "segment"): """
        id, names.primary AS name, subtype, class, subclass, road_surface, road_flags,
        width_rules, level_rules,
        list_distinct(list_transform(sources, lambda s: s.dataset)) AS source_datasets, geometry
    """,
}


def _intersects(a: Sequence[float], b: Bbox) -> bool:
    return a[0] <= b[2] and a[2] >= b[0] and a[1] <= b[3] and a[3] >= b[1]


def files_for_bbox(theme: str, type_: str, bbox: Bbox) -> list[str]:
    """S3 URLs of the release's parquet files whose STAC bbox intersects `bbox`."""
    collection_url = f"{OVERTURE_STAC}/{OVERTURE_RELEASE}/{theme}/{type_}/collection.json"
    collection = http.get_json(collection_url)
    item_urls = [
        urllib.parse.urljoin(collection_url, link["href"])
        for link in collection["links"]
        if link.get("rel") == "item"
    ]
    with ThreadPoolExecutor(max_workers=16) as pool:
        items = list(pool.map(http.get_json, item_urls))
    hits = []
    for item in items:
        if _intersects(item["bbox"], bbox):
            https_url = http.check_url(item["assets"]["aws"]["href"])
            path = urllib.parse.urlsplit(
                https_url
            ).path  # /release/<release>/theme=…/part-….parquet
            hits.append(f"s3://overturemaps-us-west-2{path}")
    return sorted(hits)


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    for ext in ("spatial", "httpfs"):
        con.install_extension(ext)
        con.load_extension(ext)
    con.execute("SET s3_region = 'us-west-2'")  # public bucket: anonymous access
    con.execute("SET enable_progress_bar = false")
    return con


def extract(theme: str, type_: str, bbox: Bbox, out: Path) -> dict:
    """Write features intersecting `bbox` to `out` (GeoParquet), sorted by id.

    Returns the row count and the upstream datasets credited in those rows.
    """
    files = files_for_bbox(theme, type_, bbox)
    if not files:
        raise http.FetchError(f"no Overture {theme}/{type_} files intersect {bbox}")
    xmin, ymin, xmax, ymax = (float(v) for v in bbox)  # our own numbers, never user input
    file_list = ", ".join(f"'{f}'" for f in files)
    con = connect()
    con.execute(
        f"""
        COPY (
            SELECT {COLUMNS[(theme, type_)]}
            FROM read_parquet([{file_list}])
            WHERE bbox.xmin <= {xmax} AND bbox.xmax >= {xmin}
              AND bbox.ymin <= {ymax} AND bbox.ymax >= {ymin}
            ORDER BY id
        ) TO '{out}' (FORMAT parquet, COMPRESSION zstd)
        """  # noqa: S608  values are floats we computed and URLs from the allowlisted STAC
    )
    rows, datasets = con.execute(
        f"SELECT count(*), list_sort(list_distinct(flatten(list(source_datasets)))) "  # noqa: S608
        f"FROM read_parquet('{out}')"
    ).fetchone()
    return {"rows": rows, "files_read": len(files), "source_datasets": datasets or []}
