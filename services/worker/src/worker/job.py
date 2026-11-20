"""One claimed run, start to finish (spec §4.1, §8, M9): pipeline → upload → commit.

The order is the guarantee (spec §4.2): files are uploaded *before* the run is marked
finished, and the artifact rows commit together with the status. So a `succeeded` run
always has its files, and a crash at any point leaves a `running` row the reaper will
hand to another worker.

While the pipeline runs in a thread, this task heartbeats. If a heartbeat says the run is
no longer ours, nothing is committed.
"""

import asyncio
import contextlib
import hashlib
import logging
import uuid
from datetime import date

import asyncpg

from sitekit import pipeline
from sitekit.geometry import ValidationError
from sitekit.sources.snapshot import Snapshot
from worker import runs
from worker.runs import Claimed, Stored
from worker.storage import Store

HEARTBEAT_S = 10  # a run is lost after 30 s without one (spec §4.1)
HARD_TIMEOUT_S = 300  # spec T5

log = logging.getLogger("worker.job")


class Stuck(Exception):
    """The pipeline thread outlived the hard timeout. A thread can't be killed, so the
    worker process must exit and be restarted."""


async def mirror_sources(conn: asyncpg.Connection, snapshot: Snapshot) -> None:
    """Record every source version in the snapshot, so runs can credit them. Rows that
    already exist are left exactly as they are."""
    built = date.fromisoformat(snapshot.manifest["built"])
    for source in snapshot.manifest["sources"].values():
        await conn.execute(
            "INSERT INTO sources (id, version, name, license, attribution, url, retrieved_at) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7) ON CONFLICT DO NOTHING",
            source["id"],
            source["version"],
            source["name"],
            source["license"],
            source["attribution"],
            source["url"],
            built,
        )


def artifact_id(run_id: uuid.UUID, layer: str, kind: str) -> uuid.UUID:
    """The same run, layer and kind always give the same id, so a second attempt overwrites
    the first attempt's file instead of leaving an orphan (spec T5: idempotent). The site
    base keeps the ids it had before there were sheets."""
    return uuid.uuid5(run_id, kind if layer == pipeline.SITE_BASE else f"{layer}/{kind}")


def options(stored: dict) -> pipeline.Options:
    """A run's stored options (spec §5.3, canonical) as the pipeline's. Runs queued before
    Phase 3 have no style; a run without a diagram doesn't need one."""
    return pipeline.Options(
        formats=tuple(stored["formats"]),
        unit=stored["unit"],
        layers=tuple(stored.get("layers", [pipeline.SITE_BASE])),
        style=stored.get("style", "plain"),
    )


def _build(claimed: Claimed, snapshot: Snapshot, store: Store, progress: dict) -> tuple:
    """Everything slow, in a thread: run the pipeline, then upload what it made."""

    def on_progress(percent: int) -> None:
        progress["percent"] = min(percent, 95)  # 100 is only true once committed

    bundle = pipeline.run(
        claimed.boundary,
        claimed.site,
        options(claimed.options),
        snapshot,
        run_id=str(claimed.run_id),
        progress=on_progress,
    )
    made = [((pipeline.SITE_BASE, kind), data) for kind, data in bundle.files.items()]
    made += list(bundle.sheets.items())  # keyed (diagram id, format)
    stored = []
    for (layer, kind), data in made:
        file = Stored(
            id=artifact_id(claimed.run_id, layer, kind),
            layer=layer,
            kind=kind,
            bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
        )
        store.put(f"runs/{claimed.run_id}/{file.id}.{kind}", data)
        stored.append(file)
    return bundle, stored


async def work(
    conn: asyncpg.Connection, claimed: Claimed, snapshot: Snapshot, store: Store
) -> None:
    """Carry one claimed run to `succeeded`, `partial` or `failed`."""
    progress = {"percent": 0}
    ours = True

    async def beat() -> None:
        nonlocal ours
        while ours:
            await asyncio.sleep(HEARTBEAT_S)
            ours = await runs.heartbeat(conn, claimed.run_id, claimed.attempt, progress["percent"])

    building = asyncio.create_task(asyncio.to_thread(_build, claimed, snapshot, store, progress))
    beating = asyncio.create_task(beat())
    error_code = None
    try:
        # shield: on timeout the thread keeps running, and cancelling its task would
        # only hide that.
        bundle, stored = await asyncio.wait_for(asyncio.shield(building), HARD_TIMEOUT_S)
    except TimeoutError:
        error_code = "timeout"
    except ValidationError as error:
        # The API validated this polygon already; reaching here means the snapshot's
        # coverage changed under the project.
        error_code = f"invalid_{error.code.value}"
    except pipeline.PipelineError as error:
        error_code = error.code
    except Exception:
        # Upload failures land here too. The detail goes to the log, never to the student.
        log.exception("run %s failed unexpectedly", claimed.run_id)
        error_code = "internal_error"
    finally:
        beating.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await beating

    if not ours:
        log.warning("run %s was given to another worker; committing nothing", claimed.run_id)
    elif error_code is not None:
        await runs.fail(conn, claimed.run_id, claimed.attempt, error_code)
        log.info("run %s failed: %s", claimed.run_id, error_code)
    else:
        sources = sorted({(s.id, s.version) for s in bundle.sources_used})
        await runs.complete(
            conn,
            claimed.run_id,
            claimed.attempt,
            artifacts=stored,
            sources=sources,
            missing=tuple(bundle.missing),
        )
        log.info("run %s finished", claimed.run_id)

    if error_code == "timeout":
        raise Stuck(str(claimed.run_id))
