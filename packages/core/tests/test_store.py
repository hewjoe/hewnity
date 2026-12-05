"""The two stores: what they keep, and how the file one copes with damage."""

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from hewnity_contracts import JointMoveArgs, JointMoveRequest, OperationEvent, OperationState
from hewnity_core import (
    FILE_FORMAT,
    Decision,
    EventSource,
    JsonlStore,
    MemoryStore,
    OperationRecord,
    OperationStore,
    Reported,
    Step,
    StoreFormatError,
)

NOW = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)


def a_request() -> JointMoveRequest:
    return JointMoveRequest(
        robot_id="test-robot",
        principal="operator:joe",
        issued_at=NOW,
        args=JointMoveArgs(targets={"head.rothead": 0.1}),
    )


def requested() -> Decision:
    return Decision(step=Step.REQUESTED, at=NOW, principal="operator:joe", surface="cli")


def accepted(operation_id: UUID) -> Reported:
    event = OperationEvent(operation_id=operation_id, state=OperationState.ACCEPTED, at=NOW)
    return Reported(source=EventSource.PROVIDER, event=event)


@pytest.fixture(params=["memory", "jsonl"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[OperationStore]:
    if request.param == "memory":
        yield MemoryStore()
        return
    with JsonlStore(tmp_path / "operations.jsonl") as kept:
        yield kept


def test_a_store_keeps_what_it_is_given_in_order(store: OperationStore) -> None:
    first, second = a_request(), a_request()

    store.begin(first)
    store.begin(second)
    store.append(first.operation_id, requested())
    store.append(first.operation_id, accepted(first.operation_id))

    record = store.get(first.operation_id)
    assert record is not None
    assert record.request == first
    assert record.entries == (requested(), accepted(first.operation_id))
    assert record.state is OperationState.ACCEPTED
    assert [r.operation_id for r in store.records()] == [first.operation_id, second.operation_id]
    assert store.get(uuid4()) is None


def test_a_store_refuses_a_second_record_for_one_operation(store: OperationStore) -> None:
    request = a_request()
    store.begin(request)

    with pytest.raises(ValueError, match="already has a record"):
        store.begin(request)
    with pytest.raises(KeyError):
        store.append(uuid4(), requested())

    assert len(store.records()) == 1


def test_a_jsonl_store_reads_back_what_was_written_and_goes_on_from_there(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "operations.jsonl"
    first, second = a_request(), a_request()
    with JsonlStore(path) as written:
        written.begin(first)
        written.append(first.operation_id, requested())
        written.append(first.operation_id, accepted(first.operation_id))
        before = written.records()

    with JsonlStore(path) as reopened:
        after = reopened.records()
        reopened.begin(second)
        reopened.append(second.operation_id, requested())
    with JsonlStore(path) as again:
        both = again.records()

        assert again.skipped_lines == 0
    assert after == before
    assert both[0] == before[0]
    assert [r.operation_id for r in both] == [first.operation_id, second.operation_id]
    assert OperationRecord.model_validate(both[1].model_dump()) == both[1]
    assert path.read_text(encoding="utf-8").splitlines()[0] == (
        f'{{"kind":"header","format":"{FILE_FORMAT}"}}'
    )


def test_a_line_cut_short_by_a_stop_is_skipped_and_the_file_stays_usable(tmp_path: Path) -> None:
    path = tmp_path / "operations.jsonl"
    whole, torn, later = a_request(), a_request(), a_request()
    with JsonlStore(path) as store:
        store.begin(whole)
        store.append(whole.operation_id, accepted(whole.operation_id))
    with path.open("ab") as file:
        file.write(b'{"kind":"begin","request":{"operation_id":"' + str(torn.operation_id).encode())

    with JsonlStore(path) as reopened:
        reopened.begin(later)
        skipped = reopened.skipped_lines
    with JsonlStore(path) as again:
        records = again.records()

        assert again.skipped_lines == 1
    assert skipped == 1
    assert [r.operation_id for r in records] == [whole.operation_id, later.operation_id]
    assert records[0].state is OperationState.ACCEPTED


def test_a_damaged_line_does_not_hide_the_rest(tmp_path: Path) -> None:
    path = tmp_path / "operations.jsonl"
    damaged, intact = a_request(), a_request()
    with JsonlStore(path) as store:
        store.begin(damaged)
        store.begin(intact)
        store.append(damaged.operation_id, accepted(damaged.operation_id))
        store.append(intact.operation_id, accepted(intact.operation_id))
    lines = path.read_bytes().split(b"\n")
    lines[1] = b"\x00 not json"  # the line that began the first operation
    path.write_bytes(b"\n".join(lines))

    with JsonlStore(path) as reopened:
        records = reopened.records()

        assert reopened.skipped_lines == 2, "the damaged line, and the entry it orphaned"
    assert [r.operation_id for r in records] == [intact.operation_id]
    assert records[0].state is OperationState.ACCEPTED


@pytest.mark.parametrize(
    "content",
    [
        b"hello\n",
        b'{"kind":"header","format":"hewnity.operations/v999"}\n',
        b'{"kind":"begin"}\n',
        b"\n",
    ],
)
def test_a_file_that_is_not_an_operation_store_is_refused_and_left_alone(
    tmp_path: Path, content: bytes
) -> None:
    path = tmp_path / "operations.jsonl"
    path.write_bytes(content)

    with pytest.raises(StoreFormatError):
        JsonlStore(path)

    assert path.read_bytes() == content
