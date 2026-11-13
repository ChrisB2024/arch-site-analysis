"""Where finished files go (spec M10). Keys are built from ids only, never from anything a
student typed (spec S4): `runs/{run_id}/{artifact_id}.{kind}`.
"""

import os
from typing import Protocol

import boto3
from botocore.config import Config


class Store(Protocol):
    def put(self, key: str, data: bytes) -> None: ...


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


class MemoryStore:
    """For tests: keeps the files in a dict."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    def put(self, key: str, data: bytes) -> None:
        self.files[key] = data
