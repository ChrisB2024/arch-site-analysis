"""Hosted, the API fetches its data snapshot from the bucket at start-up (spec §7).
No database needed."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from api.settings import Settings
from api.storage import open_snapshot
from sitekit.sources.snapshot import MANIFEST, sha256

GOLDEN = Path(__file__).parents[3] / "packages/sitekit/tests/golden/washington-park/snapshot"
KEY = "snapshots/golden-washington-park-2026.11"
PINNED = sha256(GOLDEN / MANIFEST)


class Bucket:
    def __init__(self) -> None:
        self.files = {f"{KEY}/{p.name}": p.read_bytes() for p in GOLDEN.iterdir()}
        self.reads: list[str] = []

    def get(self, key: str) -> bytes:
        self.reads.append(key)
        return self.files[key]


def settings(**changes) -> Settings:
    return Settings(
        **{
            "database_url": "postgresql+asyncpg://unused:unused@unused/unused",
            "s3_endpoint_url": "http://unused",
            "s3_bucket": "unused",
            "s3_access_key": "unused",
            "s3_secret_key": "unused",
            "snapshot_dir": GOLDEN,
            "auth_secret": "t" * 32,
        }
        | changes
    )


def test_a_mounted_snapshot_is_opened_where_it_is() -> None:
    bucket = Bucket()
    assert open_snapshot(settings(), bucket).root == GOLDEN
    assert bucket.reads == []


def test_a_published_snapshot_is_fetched_from_the_bucket(tmp_path: Path) -> None:
    bucket = Bucket()
    pinned = settings(snapshot_dir=tmp_path, snapshot_key=KEY, snapshot_sha256=PINNED)
    assert open_snapshot(pinned, bucket).label == "golden-washington-park@2026.11"
    assert sorted(bucket.reads) == sorted(bucket.files)


@pytest.mark.parametrize("half", [{"snapshot_key": KEY}, {"snapshot_sha256": PINNED}])
def test_key_and_hash_come_together(half: dict[str, str]) -> None:
    with pytest.raises(ValidationError, match="together"):
        settings(**half)


@pytest.mark.parametrize("key", ["runs/x", "snapshots/../runs", "snapshots/a/b", "snapshots/"])
def test_the_key_can_only_name_a_snapshot(key: str) -> None:
    with pytest.raises(ValidationError):
        settings(snapshot_key=key, snapshot_sha256=PINNED)
