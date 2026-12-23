"""Review a single sanitized post-update observation. No file or network access. -A"""
from collections.abc import MappingView, Set
from dataclasses import dataclass
from typing import Iterable, Mapping, Optional, Tuple


@dataclass(frozen=True)
class ExpectedIndex:
    """Independent expectations for one item of a verified release."""
    generation: str
    size: int
    records: int


@dataclass(frozen=True)
class IndexRead:
    """Projected counters from the inventory reviewer. None means unavailable."""
    attempt: str
    archive_present: bool
    index_present: bool
    generation: Optional[str]
    size: Optional[int]
    bytes_read: Optional[int]
    declared: Optional[int]
    decoded: Optional[int]
    invalid_records: Optional[int]


@dataclass(frozen=True)
class Review:
    issues: Mapping[Optional[str], Tuple[str, ...]]
    complete: bool  # Only the observation stream, not the update or game.
    codes: Tuple[int, ...]
    picker: str


def _identified(label):
    return (isinstance(label, str) and bool(label.strip())
            and label.strip().casefold() not in ("unknown", "unverified"))


def _problems(expected, seen, attempt):
    if seen is not None and not isinstance(seen, IndexRead):
        yield "invalid observation"
        return
    if seen is not None and seen.attempt != attempt:
        yield "different attempt"
    if seen is None or seen.archive_present is not True:
        yield "archive missing"
    if seen is None or seen.index_present is not True:
        yield "index missing"
        return
    if seen.bytes_read is None:
        yield "unreadable"
        return
    if type(seen.size) is not int or seen.size != expected.size:
        yield "size mismatch"
    if type(seen.bytes_read) is not int or not 0 <= seen.bytes_read <= expected.size:
        yield "invalid read length"
    elif seen.bytes_read < expected.size and seen.size == expected.size:
        yield "short read"
    if seen.generation != expected.generation:
        yield "generation mismatch"
    if any(type(n) is not int or n != expected.records for n in (seen.declared, seen.decoded)):
        yield "record mismatch"
    if type(seen.invalid_records) is not int or seen.invalid_records != 0:
        yield "invalid records"


def _inventory(expected, reads, attempt):
    if not isinstance(expected, Mapping) or not expected:
        return {None: ("unknown inventory",)}
    if not isinstance(reads, Mapping):
        return {None: ("missing observations",)}
    issues = {key: ("unexpected item",) for key in reads if key not in expected}
    for key, spec in expected.items():
        if (not _identified(key) or not isinstance(spec, ExpectedIndex) or
                not _identified(spec.generation) or
                type(spec.size) is not int or spec.size <= 0 or
                type(spec.records) is not int or spec.records < 0):
            issues[key] = ("invalid expectation",)
            continue
        problems = tuple(_problems(spec, reads.get(key), attempt))
        if problems:
            issues[key] = problems
    return issues


def review(expected: Optional[Mapping[str, ExpectedIndex]], reads: Optional[Mapping[str, IndexRead]],
           attempt: str, events: Optional[Iterable[Tuple[str, str]]]) -> Review:
    """Keep observed codes even if the stream cannot prove a post-update result.

    Supply None for expected unless the release and its full inventory are verified.
    The event labels are reviewed facts, not strings to search for in a raw log.
    """
    if not _identified(attempt):
        raise ValueError("An attempt identifier is required")
    issues = _inventory(expected, reads, attempt)
    # Mapping keys/views can look exactly like event pairs. Sets lose ordering
    # and repetition. Raw string/byte buffers are not event sequences.
    if type(events) not in (list, tuple):
        if (isinstance(events, (Mapping, MappingView, Set, str, bytes, bytearray, memoryview))
                or not isinstance(events, Iterable)):
            return Review(issues, False, (), "unverified")
    codes = []
    valid = True
    started = ended = updated = conflict = False
    outcomes = set()
    for row in events:
        if not isinstance(row, (tuple, list)) or len(row) != 2 or row[0] != attempt:
            valid = False
            continue
        event = row[1]
        if event in ("1028", "10050"):
            codes.append(int(event))
        if ended or (not started and event != "begin"):
            valid = False
        if event == "begin":
            if started:
                valid = False
            started = True
        elif event == "end":
            ended = True
        elif event == "updated":
            if updated:
                conflict = True
            updated = True
        elif event == "1028":
            conflict = True
        elif event in ("empty", "retained", "10050"):
            if not updated:
                conflict = True
            outcomes.add(event)
        elif event != "warning":
            valid = False

    complete = valid and started and ended
    # An empty list and an error can describe one screen. A retained selection
    # alongside either needs a separate attempt to disambiguate the retry.
    picker = "unverified"
    if complete and updated and not issues and not conflict:
        if len(outcomes) == 1:
            picker = next(iter(outcomes))
        elif outcomes == {"empty", "10050"}:
            picker = "10050"
    return Review(issues, complete, tuple(codes), picker)
