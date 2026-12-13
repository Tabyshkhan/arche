"""Command-line interface for Arche."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path

from arche import __version__
from arche.adapters.gemini_cli import ALLOWED_APPROVAL_MODES
from arche.contracts.loader import load_contract
from arche.errors import ArcheError, CliUsageError, ContractError, ReportError
from arche.redaction import redact_secrets
from arche.reports.json_report import parse_report_json, render_json
from arche.reports.junit import render_junit
from arche.reports.terminal import render_terminal
from arche.runner import run_contract

_VALID_RUN_FORMATS: frozenset[str] = frozenset({"terminal", "json", "junit"})
_ANSI_ESCAPE_RE = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"
)
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def _strip_control_chars(text: str) -> str:
    return _CONTROL_CHAR_RE.sub("", _ANSI_ESCAPE_RE.sub("", text))


def _redact_text(text: str) -> str:
    clean = _strip_control_chars(text)
    redacted, _ = redact_secrets(clean)
    return redacted


def _redact_details(details: list[dict[str, str]]) -> list[dict[str, str]]:
    return [
        {key: _redact_text(value) for key, value in item.items()}
        for item in details
    ]


def _parse_run_formats(raw: str) -> list[str]:
    if not raw or not raw.strip():
        raise CliUsageError("--format must specify at least one of: terminal, json, junit.")
    parts = [part.strip().lower() for part in raw.split(",")]
    if any(not part for part in parts):
        raise CliUsageError(
            f"Invalid --format value '{raw}': empty format entry. "
            "Allowed values: terminal, json, junit."
        )
    invalid = [part for part in parts if part not in _VALID_RUN_FORMATS]
    if invalid:
        raise CliUsageError(
            f"Unsupported format(s): {', '.join(invalid)}. "
            "Allowed values: terminal, json, junit."
        )
    deduped: list[str] = []
    for part in parts:
        if part not in deduped:
            deduped.append(part)
    return deduped


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="arche",
        description="Local-first, contract-driven verification engine for AI-agent capabilities.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # arche validate <contract_path> [--json]
    validate_parser = subparsers.add_parser(
        "validate",
        help="Validate an Arche contract YAML file and referenced local paths.",
    )
    validate_parser.add_argument(
        "contract_path",
        help="Path to contract YAML file.",
    )
    validate_parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit validation result as JSON.",
    )

    # arche run <contract_path> [...]
    run_parser = subparsers.add_parser(
        "run",
        help="Run a capability verification contract in a disposable workspace.",
    )
    run_parser.add_argument(
        "contract_path",
        help="Path to contract YAML file.",
    )
    run_parser.add_argument(
        "--adapter",
        choices=("fixture", "gemini"),
        default="fixture",
        help="Host adapter to execute (default: fixture).",
    )
    run_parser.add_argument(
        "--approval-mode",
        choices=ALLOWED_APPROVAL_MODES,
        default=None,
        help="Gemini CLI approval mode (valid only with --adapter gemini; 'yolo' is disallowed).",
    )
    run_parser.add_argument(
        "--output-dir",
        default=None,
        help="Directory for run artifacts (default: .arche-runs/<run_id>).",
    )
    run_parser.add_argument(
        "--format",
        default="terminal",
        help="Comma-separated output formats from {terminal,json,junit} (default: terminal).",
    )
    run_parser.add_argument(
        "--timeout",
        type=int,
        default=None,
        help="Override scenario timeout_seconds with a positive integer.",
    )
    run_parser.add_argument(
        "--keep-workspace",
        action="store_true",
        help="Retain the disposable workspace directory after execution.",
    )

    # arche report <input_path> [--format {terminal,json,junit}] [--out <file_path>]
    report_parser = subparsers.add_parser(
        "report",
        help="Re-render an existing report.json into terminal, JSON, or JUnit XML.",
    )
    report_parser.add_argument(
        "input_path",
        help="Path to an existing evaluation report.json file.",
    )
    report_parser.add_argument(
        "--format",
        choices=("terminal", "json", "junit"),
        default="terminal",
        help="Target output format (default: terminal).",
    )
    report_parser.add_argument(
        "--out",
        default=None,
        help="Write rendered output to this file path instead of stdout.",
    )

    return parser


def _handle_validate(args: argparse.Namespace) -> int:
    try:
        loaded = load_contract(args.contract_path)
    except ContractError as exc:
        redacted_error = _redact_text(str(exc))
        if args.as_json:
            payload = {
                "valid": False,
                "contract_path": _redact_text(str(args.contract_path)),
                "error": redacted_error,
                "details": _redact_details(exc.details),
            }
            print(json.dumps(payload, indent=2))
        print(f"Error: {redacted_error}", file=sys.stderr)
        return exc.exit_code

    if args.as_json:
        payload = {
            "valid": True,
            "contract_path": _redact_text(str(loaded.contract_path)),
            "contract_digest": loaded.contract_digest,
            "contract_version": loaded.contract.contract_version,
            "capability_name": _redact_text(loaded.contract.capability.name),
            "scenario_id": _redact_text(loaded.contract.scenario.id),
        }
        print(json.dumps(payload, indent=2))
    else:
        print(
            _redact_text(
                f"Valid contract: {loaded.contract.capability.name} / "
                f"{loaded.contract.scenario.id} (sha256:{loaded.contract_digest[:12]})"
            )
        )
    return 0


def _handle_run(args: argparse.Namespace) -> int:
    formats = _parse_run_formats(args.format)
    if args.timeout is not None and args.timeout <= 0:
        raise CliUsageError("--timeout must be a positive integer.")
    if args.adapter == "fixture" and args.approval_mode is not None:
        raise CliUsageError("--approval-mode is only valid with '--adapter gemini'.")
    if args.output_dir is not None and ("\x00" in args.output_dir or not args.output_dir.strip()):
        raise CliUsageError("--output-dir must be a non-empty path without NUL bytes.")

    write_junit = "junit" in formats
    outcome = run_contract(
        args.contract_path,
        adapter=args.adapter,
        approval_mode=args.approval_mode,
        output_dir=args.output_dir,
        timeout_override=args.timeout,
        keep_workspace=bool(args.keep_workspace),
        write_junit=write_junit,
    )

    if "terminal" in formats:
        print(render_terminal(outcome.report))
    elif formats == ["json"]:
        print(render_json(outcome.report))
    elif formats == ["junit"]:
        print(render_junit(outcome.report))
    else:
        report_file = outcome.output_dir / "report.json"
        junit_file = outcome.output_dir / "junit.xml"
        print(
            _redact_text(
                f"Status: {outcome.report.overall_status} | "
                f"report: {report_file} | junit: {junit_file}"
            )
        )

    return outcome.exit_code


def _handle_report(args: argparse.Namespace) -> int:
    if args.out is not None and ("\x00" in args.out or not args.out.strip()):
        raise CliUsageError("--out must be a non-empty path without NUL bytes.")

    raw_input = str(args.input_path)
    if "\x00" in raw_input or not raw_input.strip():
        raise ReportError("Report input path must be a non-empty path without NUL bytes.")

    in_path = Path(raw_input)
    try:
        if not in_path.is_file():
            raise ReportError(f"Report file not found or not a regular file: '{in_path}'")
        raw_bytes = in_path.read_bytes()
    except (OSError, ValueError) as exc:
        raise ReportError(f"Failed to read report file '{in_path}': {exc}") from exc

    report = parse_report_json(raw_bytes)
    if args.format == "terminal":
        rendered = render_terminal(report)
    elif args.format == "json":
        rendered = render_json(report)
    else:
        rendered = render_junit(report)

    if args.out is not None:
        out_path = Path(args.out)
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(rendered, encoding="utf-8")
        except (OSError, ValueError) as exc:
            raise ReportError(f"Failed to write rendered report to '{out_path}': {exc}") from exc
    else:
        print(rendered)

    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the `arche` CLI."""
    parser = _build_parser()
    try:
        args = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit as exc:
        if exc.code is None:
            return 0
        if isinstance(exc.code, int):
            return exc.code
        return 2

    try:
        if args.command == "validate":
            return _handle_validate(args)
        if args.command == "run":
            return _handle_run(args)
        if args.command == "report":
            return _handle_report(args)
        raise CliUsageError(f"Unknown command: {args.command}")
    except ArcheError as exc:
        print(f"Error: {_redact_text(str(exc))}", file=sys.stderr)
        return exc.exit_code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
