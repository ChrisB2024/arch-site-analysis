"""M2: sources and snapshots (spec §7, §9).

A snapshot is a frozen, clipped copy of every source a region needs, plus a manifest with a
sha256 per file. Runs read only snapshots and never touch the network (spec §2). Building a
snapshot is an operator task: `sitekit snapshot build`.

Snapshots clip and select fields; they never reproject or resample. Transformations
belong to the pipeline (M3), so a snapshot stays a faithful extract of its sources.
"""
