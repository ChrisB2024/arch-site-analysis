"""Publish a built snapshot to the bucket, where the hosted API and worker fetch it at
start-up (spec §7, docs/deploying.md).

Run it with the API service's variables, so the bucket's key never leaves Railway:

    railway run --service api -- uv run --package archimap-api \
        python infra/snapshots/publish.py snapshots/<name>-<version>

It verifies the snapshot, uploads every file and then the manifest under
`snapshots/<name>-<version>/`, and prints the two settings that select it. A published
snapshot is never replaced: a different one under the same key is refused.
"""

import hashlib
import os
import sys
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from sitekit.sources import snapshot


def main(path: str) -> int:
    root = Path(path)
    manifest = snapshot.verify(root)
    key = f"snapshots/{manifest['name']}-{manifest['version']}"
    pinned = snapshot.sha256(root / snapshot.MANIFEST)
    bucket = os.environ["S3_BUCKET"]
    s3 = boto3.client(
        "s3",
        endpoint_url=os.environ["S3_ENDPOINT_URL"],
        region_name=os.environ.get("S3_REGION", "us-east-1"),
        aws_access_key_id=os.environ["S3_ACCESS_KEY"],
        aws_secret_access_key=os.environ["S3_SECRET_KEY"],
        config=Config(s3={"addressing_style": os.environ.get("S3_ADDRESSING_STYLE", "auto")}),
    )

    try:
        there = s3.get_object(Bucket=bucket, Key=f"{key}/{snapshot.MANIFEST}")["Body"].read()
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") not in ("NoSuchKey", "404"):
            raise
        there = None
    if there is not None and hashlib.sha256(there).hexdigest() != pinned:
        print(f"{key} holds a different snapshot: publish under a new version", file=sys.stderr)
        return 1
    if there is None:
        for entry in manifest["layers"].values():
            s3.upload_file(str(root / entry["file"]), bucket, f"{key}/{entry['file']}")
            print(f"uploaded {entry['file']}", file=sys.stderr)
        # Last, so a half-finished upload has no manifest and can't be fetched.
        s3.upload_file(str(root / snapshot.MANIFEST), bucket, f"{key}/{snapshot.MANIFEST}")
    else:
        print(f"{key} is already published", file=sys.stderr)
    print(f"SNAPSHOT_KEY={key}")
    print(f"SNAPSHOT_SHA256={pinned}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1]))
