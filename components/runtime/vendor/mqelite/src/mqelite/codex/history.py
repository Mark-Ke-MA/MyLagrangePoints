"""Strict read-only client for Router canonical main epoch history."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timezone
import json
from pathlib import Path
import re
import socket
import stat
from typing import Any, Protocol

from mqelite.domain.time_window import MemoryDayWindow
from mqelite.errors import MainHistoryError, ValidationError

REQUEST_SCHEMA = "codex.router.main-epoch-history.request"
RESPONSE_SCHEMA = "codex.router.main-epoch-history.response"
ERROR_SCHEMA = "codex.router.main-epoch-history.error"
PROTOCOL_VERSION = 1
MAX_RESPONSE_BYTES = 1024 * 1024
_NS_PATTERN = re.compile(r"(?:0|[1-9][0-9]*)\Z")
_DIGEST_PATTERN = re.compile(r"[0-9a-f]{64}\Z")
_TRANSITIONS = {"initialization", "rotation", "rollback"}
_ERROR_RETRYABILITY = {
    "invalid_request": False,
    "unsupported_version": False,
    "history_incomplete": False,
    "history_corrupt": False,
    "not_ready": True,
    "busy": True,
    "response_too_large": False,
    "internal_unavailable": True,
}


def datetime_to_unix_ns(value: datetime) -> int:
    """Convert an aware datetime without float rounding."""

    if value.tzinfo is None or value.utcoffset() is None:
        raise ValidationError("history time must include a UTC offset")
    utc = value.astimezone(timezone.utc)
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    delta = utc - epoch
    return ((delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds) * 1_000


class MainHistoryTransport(Protocol):
    def exchange(self, request: dict[str, object], *, timeout: float = 5.0) -> dict[str, Any]: ...


class UnixMainHistoryTransport:
    """One-request/one-response JSON-line exchange over a private Unix socket."""

    def __init__(self, endpoint: Path, *, max_response_bytes: int = MAX_RESPONSE_BYTES) -> None:
        if not endpoint.is_absolute():
            raise ValidationError("main history endpoint must be absolute")
        if max_response_bytes < 1:
            raise ValidationError("main history response bound must be positive")
        self.endpoint = endpoint
        self.max_response_bytes = max_response_bytes

    def exchange(self, request: dict[str, object], *, timeout: float = 5.0) -> dict[str, Any]:
        try:
            metadata = self.endpoint.lstat()
            if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISSOCK(metadata.st_mode):
                raise MainHistoryError("upstream_unavailable", retryable=True)
            payload = (json.dumps(request, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(timeout)
                connection.connect(str(self.endpoint))
                connection.sendall(payload)
                connection.shutdown(socket.SHUT_WR)
                received = bytearray()
                while True:
                    chunk = connection.recv(min(65_536, self.max_response_bytes + 1 - len(received)))
                    if not chunk:
                        break
                    received.extend(chunk)
                    if len(received) > self.max_response_bytes:
                        raise MainHistoryError("response_too_large", retryable=False)
        except MainHistoryError:
            raise
        except (FileNotFoundError, ConnectionError, TimeoutError, socket.timeout, OSError) as exc:
            raise MainHistoryError("upstream_unavailable", retryable=True) from exc
        if b"\n" not in received:
            raise MainHistoryError("history_corrupt", retryable=False)
        line, trailing = bytes(received).split(b"\n", 1)
        if trailing.strip() or not line:
            raise MainHistoryError("history_corrupt", retryable=False)
        try:
            value = json.loads(line)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MainHistoryError("history_corrupt", retryable=False) from exc
        if not isinstance(value, dict):
            raise MainHistoryError("history_corrupt", retryable=False)
        return value


@dataclass(frozen=True, slots=True)
class CanonicalMainSegment:
    persona_id: str
    generation: int
    thread_id: str
    start_unix_ns: int
    end_unix_ns: int
    transition_kind: str
    previous_epoch_digest: str | None
    epoch_digest: str
    origin: str

    def __post_init__(self) -> None:
        if not isinstance(self.persona_id, str) or not self.persona_id or not isinstance(self.thread_id, str) or not self.thread_id:
            raise ValidationError("canonical main segment identity is invalid")
        if not isinstance(self.generation, int) or isinstance(self.generation, bool) or self.generation < 1:
            raise ValidationError("canonical main segment generation is invalid")
        if self.start_unix_ns < 0 or self.start_unix_ns >= self.end_unix_ns:
            raise ValidationError("canonical main segment interval is invalid")
        if not isinstance(self.epoch_digest, str) or _DIGEST_PATTERN.fullmatch(self.epoch_digest) is None:
            raise ValidationError("canonical main segment digest is invalid")
        if self.origin == "migration_baseline":
            if self.transition_kind != "migration_baseline" or self.previous_epoch_digest is not None:
                raise ValidationError("canonical main baseline segment is invalid")
        elif self.origin == "exact":
            if self.transition_kind not in _TRANSITIONS:
                raise ValidationError("canonical main transition is invalid")
            if self.generation == 1:
                if self.transition_kind != "initialization" or self.previous_epoch_digest is not None:
                    raise ValidationError("canonical main initialization segment is invalid")
            elif (
                self.transition_kind == "initialization"
                or not isinstance(self.previous_epoch_digest, str)
                or _DIGEST_PATTERN.fullmatch(self.previous_epoch_digest) is None
            ):
                raise ValidationError("canonical main exact segment predecessor is invalid")
        else:
            raise ValidationError("canonical main segment origin is invalid")


@dataclass(frozen=True, slots=True)
class HistoryCoverage:
    origin: str
    available_from_unix_ns: int
    prior_history_complete: bool


@dataclass(frozen=True, slots=True)
class HistorySlice:
    segments: tuple[CanonicalMainSegment, ...]
    coverage: HistoryCoverage


@dataclass(frozen=True, slots=True)
class _ExactEpoch:
    generation: int
    thread_id: str
    start: int
    end: int | None
    transition_kind: str
    previous_digest: str | None
    digest: str


@dataclass(frozen=True, slots=True)
class _Baseline:
    generation: int
    thread_id: str
    start: int
    end: int | None
    digest: str


def _required(value: dict[str, Any], fields: set[str], context: str) -> None:
    if not fields.issubset(value):
        raise MainHistoryError("history_corrupt", retryable=False)


def _positive_generation(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise MainHistoryError("history_corrupt", retryable=False)
    return value


def _timestamp(value: object, *, nullable: bool = False) -> int | None:
    if value is None and nullable:
        return None
    if not isinstance(value, str) or _NS_PATTERN.fullmatch(value) is None:
        raise MainHistoryError("history_corrupt", retryable=False)
    try:
        return int(value)
    except ValueError as exc:
        raise MainHistoryError("history_corrupt", retryable=False) from exc


def _digest(value: object, *, nullable: bool = False) -> str | None:
    if value is None and nullable:
        return None
    if not isinstance(value, str) or _DIGEST_PATTERN.fullmatch(value) is None:
        raise MainHistoryError("history_corrupt", retryable=False)
    return value


def _identity(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise MainHistoryError("history_corrupt", retryable=False)
    return value


def _parse_exact(value: object, request_from: int, request_to: int) -> _ExactEpoch:
    if not isinstance(value, dict):
        raise MainHistoryError("history_corrupt", retryable=False)
    _required(
        value,
        {
            "generation",
            "thread_id",
            "effective_from_unix_ns",
            "effective_to_unix_ns",
            "transition_kind",
            "disposition",
            "previous_epoch_digest",
            "epoch_digest",
        },
        "epoch",
    )
    generation = _positive_generation(value["generation"])
    start = _timestamp(value["effective_from_unix_ns"])
    end = _timestamp(value["effective_to_unix_ns"], nullable=True)
    assert start is not None
    if end is not None and end <= start:
        raise MainHistoryError("history_corrupt", retryable=False)
    if start >= request_to or (end is not None and end <= request_from):
        raise MainHistoryError("history_corrupt", retryable=False)
    transition = value["transition_kind"]
    if not isinstance(transition, str) or transition not in _TRANSITIONS or value["disposition"] != "committed":
        raise MainHistoryError("history_corrupt", retryable=False)
    previous = _digest(value["previous_epoch_digest"], nullable=True)
    digest = _digest(value["epoch_digest"])
    assert digest is not None
    if generation == 1:
        if transition != "initialization" or previous is not None:
            raise MainHistoryError("history_corrupt", retryable=False)
    elif previous is None or transition == "initialization":
        raise MainHistoryError("history_corrupt", retryable=False)
    return _ExactEpoch(generation, _identity(value["thread_id"]), start, end, transition, previous, digest)


def _parse_baseline(value: object) -> _Baseline:
    if not isinstance(value, dict):
        raise MainHistoryError("history_corrupt", retryable=False)
    _required(
        value,
        {
            "generation",
            "thread_id",
            "observed_active_from_unix_ns",
            "observed_active_to_unix_ns",
            "prior_history_complete",
            "baseline_digest",
        },
        "baseline",
    )
    start = _timestamp(value["observed_active_from_unix_ns"])
    end = _timestamp(value["observed_active_to_unix_ns"], nullable=True)
    assert start is not None
    if end is not None and end <= start or value["prior_history_complete"] is not False:
        raise MainHistoryError("history_corrupt", retryable=False)
    digest = _digest(value["baseline_digest"])
    assert digest is not None
    return _Baseline(
        _positive_generation(value["generation"]),
        _identity(value["thread_id"]),
        start,
        end,
        digest,
    )


class MainHistoryClient:
    def __init__(self, transport: MainHistoryTransport, *, expected_persona: str) -> None:
        if not isinstance(expected_persona, str) or not expected_persona:
            raise ValidationError("expected history persona must be non-empty")
        self.transport = transport
        self.expected_persona = expected_persona

    def fetch_memory_day(
        self,
        memory_date: date,
        *,
        timezone_name: str = "Europe/London",
        boundary: time = time(3, 0),
    ) -> tuple[CanonicalMainSegment, ...]:
        window = MemoryDayWindow.for_date(memory_date, timezone=timezone_name, boundary=boundary)
        return self.fetch_segments(datetime_to_unix_ns(window.start), datetime_to_unix_ns(window.end))

    def fetch_segments(self, from_unix_ns: int, to_unix_ns: int) -> tuple[CanonicalMainSegment, ...]:
        return self.fetch_segments_with_coverage(from_unix_ns, to_unix_ns).segments

    def fetch_segments_with_coverage(self, from_unix_ns: int, to_unix_ns: int) -> HistorySlice:
        if (
            not isinstance(from_unix_ns, int)
            or isinstance(from_unix_ns, bool)
            or not isinstance(to_unix_ns, int)
            or isinstance(to_unix_ns, bool)
            or from_unix_ns < 0
            or from_unix_ns >= to_unix_ns
        ):
            raise ValidationError("main history request range is invalid")
        request = {
            "schema": REQUEST_SCHEMA,
            "version": PROTOCOL_VERSION,
            "from_unix_ns": str(from_unix_ns),
            "to_unix_ns": str(to_unix_ns),
        }
        response = self.transport.exchange(request, timeout=5.0)
        if response.get("status") == "error":
            self._raise_server_error(response)
        return self._parse_success(response, from_unix_ns, to_unix_ns)

    @staticmethod
    def _raise_server_error(response: dict[str, Any]) -> None:
        _required(response, {"schema", "version", "status", "code", "retryable"}, "error")
        code = response["code"]
        retryable = response["retryable"]
        if (
            response["schema"] != ERROR_SCHEMA
            or not isinstance(response["version"], int)
            or isinstance(response["version"], bool)
            or response["version"] != PROTOCOL_VERSION
            or response["status"] != "error"
            or not isinstance(code, str)
            or code not in _ERROR_RETRYABILITY
            or retryable is not _ERROR_RETRYABILITY[code]
        ):
            raise MainHistoryError("history_corrupt", retryable=False)
        raise MainHistoryError(code, retryable=retryable)

    def _parse_success(
        self, response: dict[str, Any], request_from: int, request_to: int
    ) -> HistorySlice:
        _required(
            response,
            {
                "schema",
                "version",
                "status",
                "persona",
                "time_unit",
                "request",
                "coverage",
                "baseline",
                "history_head",
                "epochs",
            },
            "response",
        )
        if (
            response["schema"] != RESPONSE_SCHEMA
            or not isinstance(response["version"], int)
            or isinstance(response["version"], bool)
            or response["version"] != PROTOCOL_VERSION
            or response["status"] != "ok"
            or response["persona"] != self.expected_persona
            or response["time_unit"] != "unix_ns_utc"
        ):
            raise MainHistoryError("history_corrupt", retryable=False)
        echoed = response["request"]
        coverage = response["coverage"]
        head = response["history_head"]
        epochs_value = response["epochs"]
        if not all(isinstance(item, dict) for item in (echoed, coverage, head)) or not isinstance(epochs_value, list):
            raise MainHistoryError("history_corrupt", retryable=False)
        _required(echoed, {"from_unix_ns", "to_unix_ns"}, "echoed request")
        if _timestamp(echoed["from_unix_ns"]) != request_from or _timestamp(echoed["to_unix_ns"]) != request_to:
            raise MainHistoryError("history_corrupt", retryable=False)
        _required(
            coverage,
            {"complete", "origin", "available_from_unix_ns", "prior_history_complete"},
            "coverage",
        )
        available = _timestamp(coverage["available_from_unix_ns"])
        assert available is not None
        if coverage["complete"] is not True or available > request_from:
            raise MainHistoryError("history_corrupt", retryable=False)
        origin = coverage["origin"]
        if not isinstance(origin, str) or origin not in {"exact_initialization", "migration_baseline"}:
            raise MainHistoryError("history_corrupt", retryable=False)
        _required(head, {"generation", "epoch_digest"}, "history head")
        head_generation = _positive_generation(head["generation"])
        head_digest = _digest(head["epoch_digest"])
        assert head_digest is not None
        exact = [_parse_exact(item, request_from, request_to) for item in epochs_value]
        baseline_value = response["baseline"]
        baseline: _Baseline | None = None
        if origin == "exact_initialization":
            if baseline_value is not None or coverage["prior_history_complete"] is not True:
                raise MainHistoryError("history_corrupt", retryable=False)
        else:
            if coverage["prior_history_complete"] is not False:
                raise MainHistoryError("history_corrupt", retryable=False)
            baseline = _parse_baseline(baseline_value)
            if available != baseline.start:
                raise MainHistoryError("history_corrupt", retryable=False)
            if baseline.generation > head_generation:
                raise MainHistoryError("history_corrupt", retryable=False)
            if baseline.generation == head_generation and baseline.digest != head_digest:
                raise MainHistoryError("history_corrupt", retryable=False)

        for prior, current in zip(exact, exact[1:]):
            if (
                current.generation != prior.generation + 1
                or current.start <= prior.start
                or prior.end != current.start
                or current.previous_digest != prior.digest
            ):
                raise MainHistoryError("history_corrupt", retryable=False)
        if exact:
            if exact[-1].generation > head_generation:
                raise MainHistoryError("history_corrupt", retryable=False)
            if exact[-1].generation == head_generation and exact[-1].digest != head_digest:
                raise MainHistoryError("history_corrupt", retryable=False)
            for epoch in exact[:-1]:
                if epoch.end is None:
                    raise MainHistoryError("history_corrupt", retryable=False)
            if exact[-1].end is None and exact[-1].generation != head_generation:
                raise MainHistoryError("history_corrupt", retryable=False)

        segments: list[CanonicalMainSegment] = []
        if baseline is not None:
            baseline_end = baseline.end if baseline.end is not None else request_to
            if baseline.start < request_to and baseline_end > request_from:
                segments.append(
                    CanonicalMainSegment(
                        self.expected_persona,
                        baseline.generation,
                        baseline.thread_id,
                        max(request_from, baseline.start),
                        min(request_to, baseline_end),
                        "migration_baseline",
                        None,
                        baseline.digest,
                        "migration_baseline",
                    )
                )
        for epoch in exact:
            epoch_end = epoch.end if epoch.end is not None else request_to
            segments.append(
                CanonicalMainSegment(
                    self.expected_persona,
                    epoch.generation,
                    epoch.thread_id,
                    max(request_from, epoch.start),
                    min(request_to, epoch_end),
                    epoch.transition_kind,
                    epoch.previous_digest,
                    epoch.digest,
                    "exact",
                )
            )
        segments.sort(key=lambda item: item.start_unix_ns)
        if not segments or segments[0].start_unix_ns != request_from or segments[-1].end_unix_ns != request_to:
            raise MainHistoryError("history_corrupt", retryable=False)
        for prior, current in zip(segments, segments[1:]):
            if (
                prior.end_unix_ns != current.start_unix_ns
                or current.generation != prior.generation + 1
                or current.previous_epoch_digest != prior.epoch_digest
            ):
                raise MainHistoryError("history_corrupt", retryable=False)
        if not exact and baseline is None:
            raise MainHistoryError("history_corrupt", retryable=False)
        return HistorySlice(
            tuple(segments),
            HistoryCoverage(origin, available, coverage["prior_history_complete"]),
        )
