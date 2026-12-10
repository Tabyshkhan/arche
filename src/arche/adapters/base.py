"""Base host adapter protocol, run context, raw output, and process cleanup."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from arche.contracts.models import Contract


@dataclass(frozen=True)
class AdapterRunContext:
    """Execution inputs passed from the runner to a HostAdapter."""

    workspace_root: Path
    contract: Contract
    contract_dir: Path
    raw_output_dir: Path
    timeout_seconds: int


@dataclass(frozen=True)
class RawRunOutput:
    """Raw artifacts and process metadata returned by a HostAdapter."""

    adapter_name: str
    exit_code: int | None
    duration_ms: float
    stream_json_path: Path | None
    otel_log_path: Path | None
    stderr_path: Path | None
    timed_out: bool = False
    host_cli_version: str | None = None
    error_message: str | None = None


class HostAdapter(Protocol):
    """Protocol implemented by all Arche host adapters."""

    name: str

    def run(self, context: AdapterRunContext) -> RawRunOutput: ...


def terminate_process_tree(proc: subprocess.Popen[Any]) -> None:
    """Terminate a subprocess and its entire process group/tree safely."""
    if proc.poll() is not None:
        return

    if sys.platform == "win32":
        try:
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                capture_output=True,
                check=False,
            )
        except OSError:
            pass
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            pass
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                pass
        return

    killpg = getattr(os, "killpg", None)
    sigkill = getattr(signal, "SIGKILL", signal.SIGTERM)

    if killpg is not None:
        try:
            killpg(proc.pid, signal.SIGTERM)
        except OSError:
            try:
                proc.terminate()
            except OSError:
                pass
    else:
        try:
            proc.terminate()
        except OSError:
            pass

    try:
        proc.wait(timeout=1.0)
        return
    except subprocess.TimeoutExpired:
        pass

    if killpg is not None:
        try:
            killpg(proc.pid, sigkill)
        except OSError:
            try:
                proc.kill()
            except OSError:
                pass
    else:
        try:
            proc.kill()
        except OSError:
            pass

    try:
        proc.wait(timeout=1.0)
    except subprocess.TimeoutExpired:
        pass


__all__ = [
    "AdapterRunContext",
    "HostAdapter",
    "RawRunOutput",
    "terminate_process_tree",
]
