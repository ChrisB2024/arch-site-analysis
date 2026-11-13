"""Hosted, the worker fetches its data snapshot from the bucket at start-up (spec §7)."""

from pathlib import Path

import pytest

from sitekit.sources.snapshot import MANIFEST, SnapshotError, sha256
from worker.storage import MemoryStore, open_snapshot

GOLDEN = Path(__file__).parents[3] / "packages/sitekit/tests/golden/washington-park/snapshot"
KEY = "snapshots/golden-washington-park-2026.11"
PINNED = sha256(GOLDEN / MANIFEST)


def bucket() -> MemoryStore:
    store = MemoryStore()
    for path in GOLDEN.iterdir():
        store.put(f"{KEY}/{path.name}", path.read_bytes())
    return store


def test_a_mounted_snapshot_is_opened_where_it_is() -> None:
    opened = open_snapshot(MemoryStore().get, {"SNAPSHOT_DIR": str(GOLDEN)})
    assert opened.root == GOLDEN


def test_a_published_snapshot_is_fetched_from_the_bucket(tmp_path: Path) -> None:
    env = {"SNAPSHOT_DIR": str(tmp_path), "SNAPSHOT_KEY": KEY, "SNAPSHOT_SHA256": PINNED}
    opened = open_snapshot(bucket().get, env)
    assert opened.label == "golden-washington-park@2026.11"
    assert (tmp_path / "dem.tif").read_bytes() == (GOLDEN / "dem.tif").read_bytes()


def test_a_snapshot_other_than_the_pinned_one_stops_the_worker(tmp_path: Path) -> None:
    env = {"SNAPSHOT_DIR": str(tmp_path), "SNAPSHOT_KEY": KEY, "SNAPSHOT_SHA256": "0" * 64}
    with pytest.raises(SnapshotError, match="pinned"):
        open_snapshot(bucket().get, env)


@pytest.mark.parametrize("half", [{"SNAPSHOT_KEY": KEY}, {"SNAPSHOT_SHA256": PINNED}])
def test_key_and_hash_come_together(tmp_path: Path, half: dict[str, str]) -> None:
    with pytest.raises(SnapshotError, match="together"):
        open_snapshot(bucket().get, {"SNAPSHOT_DIR": str(tmp_path), **half})
