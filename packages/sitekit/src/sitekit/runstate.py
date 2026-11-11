"""The run state machine (spec §4.1). Chris implements `transition` (spec §15).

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

from dataclasses import dataclass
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


def transition(
    run: RunState,
    event: Event,
    *,
    missing: tuple[str, ...] = (),
    error_code: str | None = None,
) -> RunState:
    """Return the run after `event`, or raise IllegalTransition. Never mutates `run`.

    `missing` is only meaningful with COMPLETE, and `error_code` only with FAIL.

    TODO(Chris):
    1. Write the allowed-moves table as data (a dict keyed by (Status, Event)), not as
       nested ifs. A reviewer should be able to check it against spec §4.1 by eye.
    2. Look the move up. Not in the table → raise IllegalTransition(run.status, event).
    3. Apply the move's effect and return a new RunState (`dataclasses.replace`):
       - CLAIM: attempt + 1. Refuse when attempt is already max_attempts.
       - COMPLETE: succeeded or partial, decided by `missing` and nothing else.
       - FAIL: needs a non-empty error_code; refuse without one.
       - LOSE: queued or failed, decided by attempt vs max_attempts.
       - EXPIRE: status only.
    4. Refuse arguments that don't belong to the event (`missing` without COMPLETE,
       `error_code` without FAIL): a caller passing them has misunderstood something.

    Questions to answer before coding:
    - Why does COMPLETE take `missing` and choose the status itself, when the caller
      could just pass "succeeded" or "partial"?
    - Why is a lost run at its last attempt `failed` and not left `running` for a human?
    - LOSE moves a run back to `queued` without lowering `attempt`. What would break if
      it reset attempt to 0?
    """
    raise NotImplementedError("Chris implements this (spec §15)")
