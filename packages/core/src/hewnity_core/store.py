"""Where operation records are kept: in memory, or in an append-only JSON Lines file.

A store only keeps what it is given. It never decides what an unfinished operation
means; the supervisor does that when it starts (see `Supervisor`).
"""

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Literal, Protocol, Self
from uuid import UUID

from hewnity_contracts import Contract, OperationRequest
from pydantic import Field, TypeAdapter, ValidationError

from .record import Decision, Entry, OperationRecord, Reported, Request

_log = logging.getLogger(__name__)

FILE_FORMAT = "hewnity.operations/v0"


class StoreFormatError(Exception):
    """The file is not an operation store this version can append to."""


class OperationStore(Protocol):
    """Keeps operation records. Entries are only ever added."""

    def begin(self, request: OperationRequest) -> None:
        """Open the record for a new operation. An ID that has a record is an error."""
        ...

    def append(self, operation_id: UUID, entry: Decision | Reported) -> None:
        """Add one entry to an operation's record."""
        ...

    def get(self, operation_id: UUID) -> OperationRecord | None: ...

    def records(self) -> tuple[OperationRecord, ...]:
        """Every record, in the order the operations began."""
        ...


@dataclass
class _Slot:
    request: OperationRequest
    entries: list[Decision | Reported] = field(default_factory=list[Decision | Reported])
    built: OperationRecord | None = None


class MemoryStore:
    """Keeps records for the life of the process."""

    def __init__(self) -> None:
        self._slots: dict[UUID, _Slot] = {}

    def begin(self, request: OperationRequest) -> None:
        if request.operation_id in self._slots:
            raise ValueError(f"operation {request.operation_id} already has a record")
        self._slots[request.operation_id] = _Slot(request=request)

    def append(self, operation_id: UUID, entry: Decision | Reported) -> None:
        slot = self._slots.get(operation_id)
        if slot is None:
            raise KeyError(f"no record for operation {operation_id}")
        slot.entries.append(entry)
        slot.built = None

    def get(self, operation_id: UUID) -> OperationRecord | None:
        slot = self._slots.get(operation_id)
        return None if slot is None else _build(slot)

    def records(self) -> tuple[OperationRecord, ...]:
        return tuple(_build(slot) for slot in self._slots.values())


def _build(slot: _Slot) -> OperationRecord:
    if slot.built is None:
        # Every part was validated when it was made, so the record is not validated again.
        slot.built = OperationRecord.model_construct(
            request=slot.request, entries=tuple(slot.entries)
        )
    return slot.built


class _Header(Contract):
    kind: Literal["header"] = "header"
    format: str


class _Begin(Contract):
    kind: Literal["begin"] = "begin"
    request: Request


class _Append(Contract):
    kind: Literal["entry"] = "entry"
    operation_id: UUID
    entry: Entry


_Line = _Header | _Begin | _Append
_LINES: TypeAdapter[_Line] = TypeAdapter(Annotated[_Line, Field(discriminator="kind")])


class JsonlStore:
    """Keeps records in an append-only JSON Lines file, and reads them back on opening.

    The first line names the format. Every later line begins one operation or adds one
    entry to one. Nothing is rewritten: a line that cannot be read is skipped, counted
    in `skipped_lines`, and logged, so one damaged line does not hide the rest.

    Each line is flushed as it is written, which survives the process stopping. It is
    not synced to disk, so a power cut can lose the last lines; the operations they
    belonged to then read back as unfinished. One process writes a file at a time.
    """

    def __init__(self, path: Path | str) -> None:
        self._path = Path(path)
        self._memory = MemoryStore()
        self.skipped_lines = 0
        self._path.parent.mkdir(parents=True, exist_ok=True)
        existing = self._path.read_bytes() if self._path.exists() else b""
        if existing:
            self._load(existing)
        self._file = self._path.open("ab")
        if not existing:
            self._write(_Header(format=FILE_FORMAT))
        elif not existing.endswith(b"\n"):
            # The last write was cut short. End that line so the next one stands alone.
            self._file.write(b"\n")
            self._file.flush()

    def begin(self, request: OperationRequest) -> None:
        self._memory.begin(request)
        self._write(_Begin(request=request))

    def append(self, operation_id: UUID, entry: Decision | Reported) -> None:
        self._memory.append(operation_id, entry)
        self._write(_Append(operation_id=operation_id, entry=entry))

    def get(self, operation_id: UUID) -> OperationRecord | None:
        return self._memory.get(operation_id)

    def records(self) -> tuple[OperationRecord, ...]:
        return self._memory.records()

    def close(self) -> None:
        self._file.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _write(self, line: _Line) -> None:
        self._file.write(_LINES.dump_json(line) + b"\n")
        self._file.flush()

    def _load(self, data: bytes) -> None:
        lines = data.split(b"\n")
        try:
            header = _LINES.validate_json(lines[0])
        except ValidationError:
            header = None
        if not isinstance(header, _Header) or header.format != FILE_FORMAT:
            raise StoreFormatError(f"{self._path} does not begin with a {FILE_FORMAT} header")
        for number, raw in enumerate(lines[1:], start=2):
            if raw.strip() and not self._restore(raw):
                self.skipped_lines += 1
                _log.warning("skipped unreadable line %d of the operation store", number)

    def _restore(self, raw: bytes) -> bool:
        try:
            line = _LINES.validate_json(raw)
        except ValidationError:
            return False
        try:
            if isinstance(line, _Begin):
                self._memory.begin(line.request)
            elif isinstance(line, _Append):
                self._memory.append(line.operation_id, line.entry)
            else:
                return False
        except (KeyError, ValueError):
            return False
        return True
