"""The run state machine (spec §4.1). `transition` is Chris's (spec §15).

One pure function decides every move a run can make. The API, the worker and the reaper
all call it, and none of them writes a status by any other route. Being pure, it never
touches the database: it answers "given this run and this event, what is the run now?"
The caller then persists the answer with `UPDATE ... WHERE status = :expected` (and
`AND attempt = :mine` for the worker), so a stale caller changes nothing.

    from        event     to                      effect
    queued      CLAIM     running                 attempt + 1
    running     COMPLETE  succeeded or partial    partial exactly when `missing` is non-empty
    running     FAIL      failed                  error_code set
    running     LOSE      queued                  when attempt < max_attempts
    running     LOSE      failed                  when attempt = max_attempts; "worker_lost"
    succeeded   EXPIRE    expired
    partial     EXPIRE    expired                 `missing` kept: it is still what was delivered

Everything not in this table is illegal and raises IllegalTransition. Creating a run
(`queued`) and retrying a failed run (a new row) are inserts, not transitions, so they
are not events here.

`tests/test_runstate.py` is the contract.
"""

from dataclasses import dataclass, replace
from enum import StrEnum

WORKER_LOST = "worker_lost"


class Status(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    FAILED = "failed"
    EXPIRED = "expired"


class Event(StrEnum):
    CLAIM = "claim"  # a worker takes the run
    COMPLETE = "complete"  # the pipeline returned a bundle and its files are stored
    FAIL = "fail"  # required layer missing, hard timeout, or unhandled error
    LOSE = "lose"  # the reaper found a stale heartbeat
    EXPIRE = "expire"  # 30 days after finishing; files already deleted


FINAL = frozenset({Status.SUCCEEDED, Status.PARTIAL, Status.FAILED, Status.EXPIRED})
# Counted against the monthly quota (spec §4.1). A failed run is free.
CHARGED = frozenset(
    {Status.QUEUED, Status.RUNNING, Status.SUCCEEDED, Status.PARTIAL, Status.EXPIRED}
)


class IllegalTransition(Exception):
    """This event can't happen to a run in this state. Always a bug or a stale caller."""

    def __init__(self, status: Status, event: Event, detail: str = "") -> None:
        super().__init__(f"{status.value} + {event.value}" + (f": {detail}" if detail else ""))
        self.status = status
        self.event = event


@dataclass(frozen=True)
class RunState:
    """The part of a run row the state machine reads and writes."""

    status: Status
    attempt: int = 0
    max_attempts: int = 3
    missing: tuple[str, ...] = ()  # optional layers the snapshot couldn't provide
    error_code: str | None = None


_MOVES: dict[tuple[Status, Event], tuple[Status, ...]] = {
    (Status.QUEUED, Event.CLAIM): (Status.RUNNING,),
    (Status.RUNNING, Event.COMPLETE): (Status.SUCCEEDED, Status.PARTIAL),
    (Status.RUNNING, Event.FAIL): (Status.FAILED,),
    (Status.RUNNING, Event.LOSE): (Status.QUEUED, Status.FAILED),
    (Status.SUCCEEDED, Event.EXPIRE): (Status.EXPIRED,),
    (Status.PARTIAL, Event.EXPIRE): (Status.EXPIRED,),
}


def transition(
    run: RunState,
    event: Event,
    *,
    missing: tuple[str, ...] = (),
    error_code: str | None = None,
) -> RunState:
    """Return the run after `event`, or raise IllegalTransition. Never mutates `run`.

        `missing` is only meaningful with COMPLETE, and `error_code` only with FAIL.

    The moves are data (`_MOVES`), so the table can be checked against spec §4.1 by eye.
        Arguments that don't belong to the event are refused: a caller passing them has
        misunderstood something.

        Why it is shaped this way:
        - COMPLETE derives the status from `missing`, so "succeeded with something missing"
          can't even be asked for.
        - A run lost on its last attempt fails. Left `running` it would hold the student's
          credit forever, and the reaper would find it again on every sweep.
        - LOSE keeps `attempt`. Resetting it would let a run that kills its worker loop
          forever, and would let a stale worker's `AND attempt = :mine` match a later claim.
    """
    allowed = _MOVES.get((run.status, event))
    if allowed is None:
        raise IllegalTransition(run.status, event)

    if missing and event is not Event.COMPLETE:
        raise IllegalTransition(run.status, event, "missing only belongs to COMPLETE")
    if error_code is not None and event is not Event.FAIL:
        raise IllegalTransition(run.status, event, "error_code only belongs to FAIL")

    match event:
        case Event.CLAIM:
            if run.attempt >= run.max_attempts:
                raise IllegalTransition(run.status, event, "no attempts left")
            new = replace(run, status=Status.RUNNING, attempt=run.attempt + 1)
        case Event.COMPLETE:
            status = Status.PARTIAL if missing else Status.SUCCEEDED
            new = replace(run, status=status, missing=tuple(missing))
        case Event.FAIL:
            if not error_code:
                raise IllegalTransition(run.status, event, "error_code required")
            new = replace(run, status=Status.FAILED, error_code=error_code)
        case Event.LOSE:
            if run.attempt < run.max_attempts:
                new = replace(run, status=Status.QUEUED)
            else:
                new = replace(run, status=Status.FAILED, error_code=WORKER_LOST)
        case Event.EXPIRE:
            new = replace(run, status=Status.EXPIRED)

    return new
