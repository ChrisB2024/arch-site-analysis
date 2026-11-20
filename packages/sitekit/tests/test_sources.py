"""M2 tests: snapshot integrity, S10 privacy, S8 allowlist. No network: fetchers are faked."""

import shutil
from pathlib import Path

import duckdb
import pytest
from shapely.geometry import box

from sitekit.sources import http, nj_parcels, overture, snapshot
from sitekit.sources.registry import PARCEL_FIELDS, PARCEL_PERSONAL_FIELDS

GOLDEN = Path(__file__).parent / "golden" / "washington-park"


# --- snapshot integrity (spec §9: tampering is caught before use) -----------------------


def test_golden_snapshot_verifies() -> None:
    manifest = snapshot.verify(GOLDEN / "snapshot")
    assert set(manifest["layers"]) == {"buildings", "roads", "parcels", "dem", "coverage"}
    assert manifest["region"]["boundary_sha256"] == snapshot.sha256(GOLDEN / "boundary.geojson")


def test_tampered_file_is_refused(tmp_path: Path) -> None:
    copy = tmp_path / "snapshot"
    shutil.copytree(GOLDEN / "snapshot", copy)
    with (copy / "roads.parquet").open("r+b") as f:
        f.seek(100)
        byte = f.read(1)
        f.seek(100)
        f.write(bytes([byte[0] ^ 0xFF]))
    with pytest.raises(snapshot.SnapshotError, match="roads"):
        snapshot.verify(copy)


def test_missing_file_is_refused(tmp_path: Path) -> None:
    copy = tmp_path / "snapshot"
    shutil.copytree(GOLDEN / "snapshot", copy)
    (copy / "dem.tif").unlink()
    with pytest.raises(snapshot.SnapshotError, match="missing"):
        snapshot.verify(copy)


# --- fetching a published snapshot (hosted: spec §2, §7) ----------------------------------


class Published:
    """The golden snapshot as if in the bucket: `read` serves its files and counts reads."""

    def __init__(self, changes: dict[str, bytes] | None = None) -> None:
        self.files = {p.name: p.read_bytes() for p in (GOLDEN / "snapshot").iterdir()}
        self.files.update(changes or {})
        self.reads: list[str] = []

    def read(self, name: str) -> bytes:
        self.reads.append(name)
        return self.files[name]


PINNED = snapshot.sha256(GOLDEN / "snapshot" / snapshot.MANIFEST)


def test_fetch_copies_and_opens_the_pinned_snapshot(tmp_path: Path) -> None:
    store = Published()
    opened = snapshot.fetch(tmp_path / "s", store.read, manifest_sha256=PINNED)
    assert opened.label == "golden-washington-park@2026.11"
    assert sorted(store.reads) == sorted(store.files)


def test_fetch_refuses_a_manifest_that_isnt_the_pinned_one(tmp_path: Path) -> None:
    other = (GOLDEN / "snapshot" / snapshot.MANIFEST).read_bytes().replace(b"2026.11", b"2026.12")
    store = Published({snapshot.MANIFEST: other})
    with pytest.raises(snapshot.SnapshotError, match="pinned"):
        snapshot.fetch(tmp_path / "s", store.read, manifest_sha256=PINNED)
    assert not (tmp_path / "s").exists()  # nothing written before the check


def test_fetch_refuses_a_file_changed_in_storage(tmp_path: Path) -> None:
    roads = (GOLDEN / "snapshot" / "roads.parquet").read_bytes()
    store = Published({"roads.parquet": roads[:-1] + bytes([roads[-1] ^ 0xFF])})
    with pytest.raises(snapshot.SnapshotError, match="roads"):
        snapshot.fetch(tmp_path / "s", store.read, manifest_sha256=PINNED)


def test_fetch_reads_nothing_when_the_snapshot_is_already_there(tmp_path: Path) -> None:
    snapshot.fetch(tmp_path / "s", Published().read, manifest_sha256=PINNED)
    again = Published()
    snapshot.fetch(tmp_path / "s", again.read, manifest_sha256=PINNED.upper())
    assert again.reads == []


def test_build_refuses_a_non_empty_directory(tmp_path: Path) -> None:
    (tmp_path / "old.txt").write_text("x")
    with pytest.raises(snapshot.SnapshotError, match="immutable"):
        snapshot.build(GOLDEN / "boundary.geojson", tmp_path, name="t", version="0")


@pytest.mark.parametrize(
    ("recorded", "shown"),
    [
        ("NJOGIS terms (see spec §16)", "NJOGIS terms"),
        ("ODbL-1.0", "ODbL-1.0"),
        ("public domain (See spec §7, verify)", "public domain"),
        ("CC BY 4.0 (attribution required)", "CC BY 4.0 (attribution required)"),
    ],
)
def test_students_see_a_license_without_our_notes(recorded: str, shown: str) -> None:
    assert snapshot.public_license(recorded) == shown


def test_every_source_carries_license_and_attribution() -> None:
    manifest = snapshot.verify(GOLDEN / "snapshot")
    for layer in manifest["layers"].values():
        source = manifest["sources"][layer["source"]]
        assert source["license"] and source["attribution"] and source["version"]


def test_overture_attribution_credits_the_upstream_datasets_used() -> None:
    sources = snapshot.verify(GOLDEN / "snapshot")["sources"]
    assert "© OpenStreetMap contributors" in sources["overture-buildings"]["attribution"]
    assert "TomTom" in sources["overture-transportation"]["attribution"]


# --- region -----------------------------------------------------------------------------


def test_region_bbox_adds_the_margin_in_meters() -> None:
    region = box(-74.175, 40.742, -74.172, 40.745)
    tight, wide = snapshot.region_bbox(region, 0), snapshot.region_bbox(region, 100)
    # 100 m ≈ 0.0009° of latitude; longitude degrees are shorter at 40.7° N, so ≈ 0.0012°
    assert wide[1] == pytest.approx(tight[1] - 0.0009, abs=1e-4)
    assert wide[0] == pytest.approx(tight[0] - 0.0012, abs=1e-4)


def test_bbox_intersection() -> None:
    site = (-74.18, 40.73, -74.16, 40.75)
    assert overture._intersects([-75, 40, -74.17, 41], site)
    assert not overture._intersects([-73, 40, -72, 41], site)


# --- spec S10: no personal data from tax records ------------------------------------------


def test_allowlist_and_personal_fields_are_disjoint() -> None:
    assert not set(PARCEL_FIELDS) & PARCEL_PERSONAL_FIELDS


def test_personal_fields_are_dropped_even_if_the_server_returns_them(monkeypatch) -> None:
    requested: list[dict] = []

    def fake_get_json(url: str, params: dict | None = None) -> dict:
        requested.append(params or {})
        return {
            "features": [
                {
                    "type": "Feature",
                    "properties": {
                        "PAMS_PIN": "0714_1_1",
                        "OWNER_NAME": "JANE DOE",
                        "ST_ADDRESS": "1 PRIVATE LN",
                        "LAND_VAL": 100,
                    },
                    "geometry": {"type": "Point", "coordinates": [-74.17, 40.74]},
                }
            ]
        }

    monkeypatch.setattr(http, "get_json", fake_get_json)
    features = nj_parcels.fetch((-74.18, 40.73, -74.16, 40.75))
    assert not set(features[0]["properties"]) & PARCEL_PERSONAL_FIELDS
    assert features[0]["properties"]["PAMS_PIN"] == "0714_1_1"
    asked_for = set(requested[0]["outFields"].split(","))
    assert asked_for == set(PARCEL_FIELDS)


def test_golden_parcels_contain_no_personal_fields() -> None:
    path = GOLDEN / "snapshot" / "parcels.parquet"
    columns = set(duckdb.connect().read_parquet(str(path)).columns)  # no extensions needed
    assert columns, "parcels.parquet has no columns"
    assert not columns & PARCEL_PERSONAL_FIELDS


# --- spec S8: fetch only from allowlisted hosts -------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://stac.overturemaps.org/x.json",  # not https
        "https://evil.example.com/x.json",
        "https://stac.overturemaps.org.evil.example.com/x.json",
        "file:///etc/passwd",
    ],
)
def test_non_allowlisted_urls_are_refused(url: str) -> None:
    with pytest.raises(http.FetchError):
        http.check_url(url)


def test_allowlisted_https_url_passes() -> None:
    url = "https://stac.overturemaps.org/2026-10-21.0/catalog.json"
    assert http.check_url(url) == url
