"""Reading finished files (spec M10), and the published data snapshot (spec §7). The API's
key can read the one bucket and nothing else (spec §10.3). Keys come from the `artifacts`
table or the settings, never from a request (spec S4).
"""

from typing import Protocol

import boto3
from botocore.config import Config

from api.settings import Settings
from sitekit.sources.snapshot import Snapshot, fetch


class Reader(Protocol):
    def get(self, key: str) -> bytes: ...


class S3Reader:
    def __init__(self, settings: Settings) -> None:
        self.bucket = settings.s3_bucket
        self.client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            region_name=settings.s3_region,
            aws_access_key_id=settings.s3_access_key.get_secret_value(),
            aws_secret_access_key=settings.s3_secret_key.get_secret_value(),
            config=Config(
                s3={"addressing_style": settings.s3_addressing_style},
                connect_timeout=3,
                read_timeout=30,
                retries={"max_attempts": 2},
            ),
        )

    def get(self, key: str) -> bytes:
        return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()


def open_snapshot(settings: Settings, store: Reader) -> Snapshot:
    """The data snapshot: as mounted locally, or fetched from the bucket when the settings
    name a published one (spec §7). Either way every file is checked before use."""
    if settings.snapshot_key is None or settings.snapshot_sha256 is None:
        return Snapshot.open(settings.snapshot_dir)
    prefix = settings.snapshot_key
    return fetch(
        settings.snapshot_dir,
        lambda name: store.get(f"{prefix}/{name}"),
        manifest_sha256=settings.snapshot_sha256,
    )
