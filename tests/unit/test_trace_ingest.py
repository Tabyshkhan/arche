"""Unit tests for arche.trace.ingest (stream-json & multi-line OTel parsers)."""

from __future__ import annotations

from pathlib import Path

from arche.trace.ingest import parse_otel_file, parse_stream_json

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def test_parse_stream_json_missing_and_empty(tmp_path: Path) -> None:
    res_none = parse_stream_json(None)
    assert res_none.file_capture == "missing"
    assert res_none.parsing == "failed"
    assert res_none.records == []

    res_missing = parse_stream_json(tmp_path / "does_not_exist.jsonl")
    assert res_missing.file_capture == "missing"
    assert res_missing.parsing == "failed"

    empty_file = tmp_path / "empty.jsonl"
    empty_file.write_bytes(b"")
    res_empty = parse_stream_json(empty_file, timed_out=False)
    assert res_empty.file_capture == "missing"
    assert res_empty.parsing == "failed"

    res_empty_timeout = parse_stream_json(empty_file, timed_out=True)
    assert res_empty_timeout.file_capture == "truncated"
    assert res_empty_timeout.parsing == "failed"


def test_parse_stream_json_complete_malformed_and_truncated() -> None:
    complete = parse_stream_json(FIXTURES / "stream_json" / "complete_positive.jsonl")
    assert complete.file_capture == "captured"
    assert complete.parsing == "complete"
    assert complete.has_terminal_result is True
    assert complete.warnings == []
    assert len(complete.records) == 14
    assert complete.records[0].raw_type == "init"
    assert complete.records[-1].raw_type == "result"

    malformed = parse_stream_json(FIXTURES / "stream_json" / "malformed_line.jsonl")
    assert malformed.file_capture == "captured"
    assert malformed.parsing == "partial"
    assert malformed.has_terminal_result is True
    assert len(malformed.records) == 4
    assert len(malformed.warnings) == 2

    truncated = parse_stream_json(FIXTURES / "stream_json" / "truncated_no_result.jsonl")
    assert truncated.file_capture == "truncated"
    assert truncated.parsing == "complete"
    assert truncated.has_terminal_result is False
    assert len(truncated.records) == 2


def test_parse_stream_json_all_invalid_and_bad_utf8(tmp_path: Path) -> None:
    bad_json = tmp_path / "all_bad.jsonl"
    bad_json.write_text("not json\n123\n", encoding="utf-8")
    res_bad = parse_stream_json(bad_json)
    assert res_bad.parsing == "failed"
    assert res_bad.file_capture == "truncated"
    assert len(res_bad.records) == 0
    assert len(res_bad.warnings) == 2

    mixed_utf8 = tmp_path / "bad_utf8.jsonl"
    mixed_utf8.write_bytes(
        b'{"type": "init", "session_id": "s1"}\n'
        b'\xff\xfe{"broken": "utf8"}\n'
        b'{"type": "result", "status": "success"}\n'
    )
    res_utf8 = parse_stream_json(mixed_utf8)
    assert res_utf8.parsing == "partial"
    assert res_utf8.file_capture == "captured"
    assert len(res_utf8.records) == 2
    assert any("UTF-8" in w for w in res_utf8.warnings)


def test_parse_otel_file_missing_and_empty(tmp_path: Path) -> None:
    res_none = parse_otel_file(None)
    assert res_none.file_capture == "missing"
    assert res_none.parsing == "failed"
    assert res_none.records == []

    empty_file = tmp_path / "empty.log"
    empty_file.write_bytes(b"")
    assert parse_otel_file(empty_file, timed_out=False).file_capture == "missing"
    assert parse_otel_file(empty_file, timed_out=True).file_capture == "truncated"


def test_parse_otel_file_complete_corrupt_recovery_and_nested_brace_guard() -> None:
    complete = parse_otel_file(FIXTURES / "otel" / "complete_multiline.log")
    assert complete.file_capture == "captured"
    assert complete.parsing == "complete"
    assert complete.warnings == []
    assert len(complete.records) == 9
    assert complete.records[0].offset_or_line == 0
    assert complete.records[1].offset_or_line > 0

    recovered = parse_otel_file(FIXTURES / "otel" / "corrupt_midstream_recovery.log")
    assert recovered.file_capture == "captured"
    assert recovered.parsing == "partial"
    assert len(recovered.records) == 2
    assert recovered.records[0].data["name"] == "gemini_cli.config"
    assert recovered.records[1].data["name"] == "gemini_cli.api_response"
    assert len(recovered.warnings) == 1

    # Critical guard: must NOT jump to nested indented `{` inside truncated object
    trunc_nested = parse_otel_file(FIXTURES / "otel" / "truncated_nested_brace.log")
    assert trunc_nested.file_capture == "truncated"
    assert trunc_nested.parsing == "partial"
    assert len(trunc_nested.records) == 1
    assert trunc_nested.records[0].data["name"] == "gemini_cli.config"
    assert len(trunc_nested.warnings) == 1


def test_parse_otel_file_invalid_utf8_and_zero_valid(tmp_path: Path) -> None:
    bad_otel = tmp_path / "bad_otel.log"
    bad_otel.write_bytes(b"\xff\xfe not json at all")
    res = parse_otel_file(bad_otel)
    assert res.parsing == "failed"
    assert res.file_capture == "truncated"
    assert res.records == []
    assert any("UTF-8" in w for w in res.warnings)


def test_parse_directory_instead_of_file_degrades_gracefully(tmp_path: Path) -> None:
    d = tmp_path / "subdir"
    d.mkdir()
    sj = parse_stream_json(d)
    assert sj.file_capture == "missing"
    assert sj.parsing == "failed"
    otel = parse_otel_file(d)
    assert otel.file_capture == "missing"
    assert otel.parsing == "failed"
