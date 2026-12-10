"""Raw telemetry ingestion for stream-json JSONL and multi-line OTel files."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from arche.trace.models import ParsingStatus, SourceCaptureStatus


@dataclass(frozen=True)
class StreamJsonRecord:
    """Single parsed JSON object from a stream-json JSONL file."""

    line_number: int
    raw_type: str
    data: dict[str, Any]


@dataclass(frozen=True)
class StreamJsonParseResult:
    """Outcome of parsing a stream-json file."""

    file_capture: SourceCaptureStatus
    parsing: ParsingStatus
    records: list[StreamJsonRecord] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    has_terminal_result: bool = False


@dataclass(frozen=True)
class OtelRecord:
    """Single parsed JSON object from a multi-line OTel telemetry file."""

    offset_or_line: int
    data: dict[str, Any]


@dataclass(frozen=True)
class OtelParseResult:
    """Outcome of parsing a multi-line OTel telemetry file."""

    file_capture: SourceCaptureStatus
    parsing: ParsingStatus
    records: list[OtelRecord] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def parse_stream_json(path: Path | None, *, timed_out: bool = False) -> StreamJsonParseResult:
    """Parse a stream-json JSONL file strictly as UTF-8, degrading gracefully on errors."""
    if path is None:
        return StreamJsonParseResult(
            file_capture="missing",
            parsing="failed",
            records=[],
            warnings=[],
            has_terminal_result=False,
        )

    try:
        if not path.exists() or not path.is_file():
            return StreamJsonParseResult(
                file_capture="missing",
                parsing="failed",
                records=[],
                warnings=[],
                has_terminal_result=False,
            )
        raw_bytes = path.read_bytes()
    except OSError as exc:
        return StreamJsonParseResult(
            file_capture="missing",
            parsing="failed",
            records=[],
            warnings=[f"Cannot read stream-json file '{path}': {exc}"],
            has_terminal_result=False,
        )

    if len(raw_bytes) == 0:
        return StreamJsonParseResult(
            file_capture="truncated" if timed_out else "missing",
            parsing="failed",
            records=[],
            warnings=["stream-json file is 0 bytes after timeout"] if timed_out else [],
            has_terminal_result=False,
        )

    warnings: list[str] = []
    had_errors = False
    records: list[StreamJsonRecord] = []
    has_terminal_result = False

    lines: list[tuple[int, str]] = []
    try:
        decoded_text = raw_bytes.decode("utf-8")
        for line_no, line_str in enumerate(decoded_text.splitlines(), start=1):
            lines.append((line_no, line_str))
    except UnicodeDecodeError as exc:
        had_errors = True
        warnings.append(
            f"stream-json invalid UTF-8 at byte offset {exc.start}: {exc.reason}"
        )
        for line_no, line_bytes in enumerate(raw_bytes.split(b"\n"), start=1):
            stripped_bytes = line_bytes.rstrip(b"\r")
            if not stripped_bytes.strip():
                continue
            try:
                lines.append((line_no, stripped_bytes.decode("utf-8")))
            except UnicodeDecodeError as line_exc:
                warnings.append(
                    f"stream-json line {line_no}: invalid UTF-8 at byte {line_exc.start}: "
                    f"{line_exc.reason}"
                )

    for line_no, raw_line in lines:
        stripped = raw_line.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError as exc:
            had_errors = True
            warnings.append(
                f"stream-json line {line_no}: invalid JSON ({exc.msg} at column {exc.colno})"
            )
            continue

        if not isinstance(obj, dict):
            had_errors = True
            warnings.append(
                f"stream-json line {line_no}: expected JSON object, got {type(obj).__name__}"
            )
            continue

        raw_type_val = obj.get("type")
        raw_type = str(raw_type_val) if isinstance(raw_type_val, str) and raw_type_val else "unknown"
        if raw_type == "result":
            has_terminal_result = True
        records.append(StreamJsonRecord(line_number=line_no, raw_type=raw_type, data=obj))

    if len(records) == 0:
        parsing: ParsingStatus = "failed"
    elif had_errors:
        parsing = "partial"
    else:
        parsing = "complete"

    file_capture: SourceCaptureStatus = "captured" if has_terminal_result else "truncated"

    return StreamJsonParseResult(
        file_capture=file_capture,
        parsing=parsing,
        records=records,
        warnings=warnings,
        has_terminal_result=has_terminal_result,
    )


def parse_otel_file(path: Path | None, *, timed_out: bool = False) -> OtelParseResult:
    """Parse concatenated multi-line OTel JSON objects using json.JSONDecoder.raw_decode."""
    if path is None:
        return OtelParseResult(
            file_capture="missing",
            parsing="failed",
            records=[],
            warnings=[],
        )

    try:
        if not path.exists() or not path.is_file():
            return OtelParseResult(
                file_capture="missing",
                parsing="failed",
                records=[],
                warnings=[],
            )
        raw_bytes = path.read_bytes()
    except OSError as exc:
        return OtelParseResult(
            file_capture="missing",
            parsing="failed",
            records=[],
            warnings=[f"Cannot read OTel telemetry file '{path}': {exc}"],
        )

    if len(raw_bytes) == 0:
        return OtelParseResult(
            file_capture="truncated" if timed_out else "missing",
            parsing="failed",
            records=[],
            warnings=["OTel telemetry file is 0 bytes after timeout"] if timed_out else [],
        )

    warnings: list[str] = []
    had_errors = False
    truncated_at_eof = False

    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        had_errors = True
        warnings.append(
            f"OTel telemetry invalid UTF-8 at byte offset {exc.start}: {exc.reason}"
        )
        text = raw_bytes.decode("utf-8", errors="replace")

    decoder = json.JSONDecoder()
    records: list[OtelRecord] = []
    idx = 0
    n = len(text)

    while idx < n:
        while idx < n and text[idx].isspace():
            idx += 1
        if idx >= n:
            break

        try:
            obj, end_idx = decoder.raw_decode(text, idx)
        except json.JSONDecodeError as exc:
            had_errors = True
            warnings.append(
                f"OTel offset {idx}: invalid JSON ({exc.msg} at char {exc.pos})"
            )
            next_start = text.find("\n{", idx)
            if next_start == -1:
                truncated_at_eof = True
                break
            idx = next_start + 1
            continue

        if isinstance(obj, dict):
            records.append(OtelRecord(offset_or_line=idx, data=obj))
        else:
            had_errors = True
            warnings.append(
                f"OTel offset {idx}: expected JSON object, got {type(obj).__name__}"
            )
        idx = end_idx

    if len(records) == 0:
        parsing: ParsingStatus = "failed"
    elif had_errors:
        parsing = "partial"
    else:
        parsing = "complete"

    file_capture: SourceCaptureStatus = (
        "truncated" if (timed_out or truncated_at_eof) else "captured"
    )

    return OtelParseResult(
        file_capture=file_capture,
        parsing=parsing,
        records=records,
        warnings=warnings,
    )


__all__ = [
    "OtelParseResult",
    "OtelRecord",
    "StreamJsonParseResult",
    "StreamJsonRecord",
    "parse_otel_file",
    "parse_stream_json",
]
