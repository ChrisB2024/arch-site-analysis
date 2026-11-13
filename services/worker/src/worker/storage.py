"""Where finished files go (spec M10), and where the hosted data snapshot comes from (spec
§7). Keys are built from ids and settings only, never from anything a student typed (spec
S4): `runs/{run_id}/{artifact_id}.{kind}`, and `snapshots/{name}-{version}/{file}`.
"""

import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Protocol

import boto3
from botocore.config import Config

from sitekit.sources.snapshot import Snapshot, SnapshotError, fetch


class Store(Protocol):
    def put(self, key: str, data: bytes) -> None: ...

    def delete(self, key: str) -> None: ...  # an expired run's files (spec §4.1)


class S3Store:
    """The worker's own key: it can write to the one bucket and nothing else (§10.3)."""

    def __init__(self) -> None:
        self.bucket = os.environ["S3_BUCKET"]
        self.client = boto3.client(
            "s3",
            endpoint_url=os.environ["S3_ENDPOINT_URL"],
            region_name=os.environ.get("S3_REGION", "us-east-1"),
            aws_access_key_id=os.environ["S3_ACCESS_KEY"],
            aws_secret_access_key=os.environ["S3_SECRET_KEY"],
            config=Config(
                # "virtual" for Railway Buckets; "auto" works for SeaweedFS locally.
                s3={"addressing_style": os.environ.get("S3_ADDRESSING_STYLE", "auto")},
                connect_timeout=5,
                read_timeout=30,
                retries={"max_attempts": 3},
            ),
        )

    def put(self, key: str, data: bytes) -> None:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data)

    def get(self, key: str) -> bytes:
        """Hosted, the published data snapshot is read from here at start-up (spec §7)."""
        return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def delete(self, key: str) -> None:
        """Deleting a key that is already gone succeeds, so an interrupted expiry can
        simply run again."""
        self.client.delete_object(Bucket=self.bucket, Key=key)


class MemoryStore:
    """For tests: keeps the files in a dict."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    def put(self, key: str, data: bytes) -> None:
        self.files[key] = data

    def get(self, key: str) -> bytes:
        return self.files[key]

    def delete(self, key: str) -> None:
        self.files.pop(key, None)


def open_snapshot(get: Callable[[str], bytes], env: Mapping[str, str] = os.environ) -> Snapshot:
    """The data snapshot: as mounted at SNAPSHOT_DIR (the local stack), or fetched there
    from the bucket when SNAPSHOT_KEY and SNAPSHOT_SHA256 name a published one (hosted,
    spec §7). Either way every file is checked before use."""
    root = Path(env["SNAPSHOT_DIR"])
    key, pinned = env.get("SNAPSHOT_KEY"), env.get("SNAPSHOT_SHA256")
    if bool(key) != bool(pinned):
        raise SnapshotError("set SNAPSHOT_KEY and SNAPSHOT_SHA256 together")
    if not key or not pinned:
        return Snapshot.open(root)
    return fetch(root, lambda name: get(f"{key}/{name}"), manifest_sha256=pinned)
