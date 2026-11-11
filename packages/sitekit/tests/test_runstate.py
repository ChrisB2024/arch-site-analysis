"""Run state machine contract (spec §4.1, §4.2, §12): every (state, event) pair is decided."""

import dataclasses
import itertools

import pytest

from sitekit.runstate import (
    CHARGED,
    FINAL,
    WORKER_LOST,
    Event,
    IllegalTransition,
    RunState,
    Status,
    transition,
)

# The whole of spec §4.1, as (from, event) → the set of states it may lead to.
LEGAL = {
    (Status.QUEUED, Event.CLAIM): {Status.RUNNING},
    (Status.RUNNING, Event.COMPLETE): {Status.SUCCEEDED, Status.PARTIAL},
    (Status.RUNNING, Event.FAIL): {Status.FAILED},
    (Status.RUNNING, Event.LOSE): {Status.QUEUED, Status.FAILED},
    (Status.SUCCEEDED, Event.EXPIRE): {Status.EXPIRED},
    (Status.PARTIAL, Event.EXPIRE): {Status.EXPIRED},
}
ALL_PAIRS = list(itertools.product(Status, Event))


def a_run(status: Status, **changes) -> RunState:
    """A run row that could really exist in `status` (it satisfies the DB checks)."""
    base = {
        Status.QUEUED: RunState(Status.QUEUED, attempt=0),
        Status.RUNNING: RunState(Status.RUNNING, attempt=1),
        Status.SUCCEEDED: RunState(Status.SUCCEEDED, attempt=1),
        Status.PARTIAL: RunState(Status.PARTIAL, attempt=1, missing=("parcels",)),
        Status.FAILED: RunState(Status.FAILED, attempt=1, error_code="data_unavailable"),
        Status.EXPIRED: RunState(Status.EXPIRED, attempt=1),
    }[status]
    return dataclasses.replace(base, **changes)


def fire(run: RunState, event: Event) -> RunState:
    """Fire `event` with the one argument it needs."""
    if event is Event.FAIL:
        return transition(run, event, error_code="write_failed")
    return transition(run, event)


# --- the table --------------------------------------------------------------------------------


@pytest.mark.parametrize(("status", "event"), ALL_PAIRS)
@pytest.mark.chris_todo
def test_every_pair_is_legal_or_raises(status: Status, event: Event) -> None:
    run = a_run(status)
    if (status, event) in LEGAL:
        assert fire(run, event).status in LEGAL[status, event]
    else:
        with pytest.raises(IllegalTransition) as info:
            fire(run, event)
        assert (info.value.status, info.value.event) == (status, event)


@pytest.mark.parametrize("status", sorted(FINAL))
@pytest.mark.chris_todo
def test_the_only_exit_from_a_final_state_is_expiry(status: Status) -> None:
    for event in Event:
        try:
            after = fire(a_run(status), event)
        except IllegalTransition:
            continue
        assert status in {Status.SUCCEEDED, Status.PARTIAL}
        assert (event, after.status) == (Event.EXPIRE, Status.EXPIRED)


@pytest.mark.chris_todo
def test_the_input_is_never_changed() -> None:
    run = a_run(Status.QUEUED)
    before = dataclasses.replace(run)
    transition(run, Event.CLAIM)
    assert run == before


# --- claim ------------------------------------------------------------------------------------


@pytest.mark.chris_todo
def test_claim_bumps_the_attempt() -> None:
    assert transition(a_run(Status.QUEUED, attempt=0), Event.CLAIM) == RunState(
        Status.RUNNING, attempt=1
    )
    assert transition(a_run(Status.QUEUED, attempt=2), Event.CLAIM).attempt == 3


@pytest.mark.chris_todo
def test_claim_past_the_last_attempt_is_refused() -> None:
    with pytest.raises(IllegalTransition):
        transition(a_run(Status.QUEUED, attempt=3), Event.CLAIM)


# --- complete ---------------------------------------------------------------------------------


@pytest.mark.chris_todo
def test_complete_with_nothing_missing_succeeds() -> None:
    after = transition(a_run(Status.RUNNING), Event.COMPLETE)
    assert (after.status, after.missing, after.error_code) == (Status.SUCCEEDED, (), None)


@pytest.mark.chris_todo
def test_complete_with_something_missing_is_partial() -> None:
    after = transition(a_run(Status.RUNNING), Event.COMPLETE, missing=("parcels", "roads"))
    assert (after.status, after.missing) == (Status.PARTIAL, ("parcels", "roads"))


# --- fail -------------------------------------------------------------------------------------


@pytest.mark.chris_todo
def test_fail_records_the_code() -> None:
    after = transition(a_run(Status.RUNNING, attempt=2), Event.FAIL, error_code="verify_failed")
    assert after == RunState(Status.FAILED, attempt=2, error_code="verify_failed")


@pytest.mark.parametrize("code", [None, ""])
@pytest.mark.chris_todo
def test_fail_without_a_code_is_refused(code: str | None) -> None:
    with pytest.raises(IllegalTransition):
        transition(a_run(Status.RUNNING), Event.FAIL, error_code=code)


# --- lose -------------------------------------------------------------------------------------


@pytest.mark.parametrize("attempt", [1, 2])
@pytest.mark.chris_todo
def test_a_lost_run_with_attempts_left_is_queued_again(attempt: int) -> None:
    after = transition(a_run(Status.RUNNING, attempt=attempt), Event.LOSE)
    assert after == RunState(Status.QUEUED, attempt=attempt)  # the attempt count is kept


@pytest.mark.chris_todo
def test_a_run_lost_on_its_last_attempt_fails() -> None:
    after = transition(a_run(Status.RUNNING, attempt=3), Event.LOSE)
    assert after == RunState(Status.FAILED, attempt=3, error_code=WORKER_LOST)


@pytest.mark.chris_todo
def test_max_attempts_comes_from_the_run_not_a_constant() -> None:
    run = a_run(Status.RUNNING, attempt=1, max_attempts=1)
    assert transition(run, Event.LOSE).status is Status.FAILED


@pytest.mark.chris_todo
def test_three_losses_end_in_failure() -> None:
    run = a_run(Status.QUEUED)
    for _ in range(3):
        run = transition(run, Event.CLAIM)
        run = transition(run, Event.LOSE)
    assert (run.status, run.attempt, run.error_code) == (Status.FAILED, 3, WORKER_LOST)


# --- expire -----------------------------------------------------------------------------------


@pytest.mark.chris_todo
def test_expiry_keeps_what_was_delivered() -> None:
    after = transition(a_run(Status.PARTIAL), Event.EXPIRE)
    assert after == RunState(Status.EXPIRED, attempt=1, missing=("parcels",))


# --- arguments that don't belong ----------------------------------------------------------------


@pytest.mark.parametrize(("status", "event"), [(s, e) for s, e in LEGAL if e is not Event.COMPLETE])
@pytest.mark.chris_todo
def test_missing_is_only_accepted_with_complete(status: Status, event: Event) -> None:
    extra = {"error_code": "write_failed"} if event is Event.FAIL else {}
    with pytest.raises(IllegalTransition):
        transition(a_run(status), event, missing=("parcels",), **extra)


@pytest.mark.parametrize(("status", "event"), [(s, e) for s, e in LEGAL if e is not Event.FAIL])
@pytest.mark.chris_todo
def test_error_code_is_only_accepted_with_fail(status: Status, event: Event) -> None:
    with pytest.raises(IllegalTransition):
        transition(a_run(status), event, error_code="write_failed")


# --- what every result must satisfy (the DB checks, spec §6.1) ---------------------------------


@pytest.mark.parametrize(("status", "event"), sorted(LEGAL))
@pytest.mark.parametrize("attempt", [1, 2, 3])
@pytest.mark.chris_todo
def test_every_result_passes_the_database_checks(
    status: Status, event: Event, attempt: int
) -> None:
    run = a_run(status, attempt=attempt - 1 if status is Status.QUEUED else attempt)
    for missing in ((), ("parcels",)):
        if event is Event.COMPLETE:
            after = transition(run, event, missing=missing)
        else:
            after = fire(run, event)
        if after.status is not Status.EXPIRED:  # an expired run keeps its `missing`
            assert (after.status is Status.PARTIAL) == bool(after.missing)
        assert (after.status is Status.FAILED) == (after.error_code is not None)
        assert 0 <= after.attempt <= after.max_attempts


def test_a_failed_run_is_free_and_everything_else_is_charged() -> None:
    assert set(Status) - CHARGED == {Status.FAILED}
