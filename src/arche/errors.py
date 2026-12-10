"""Typed error hierarchy for Arche."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from arche.adapters.base import RawRunOutput


class ArcheError(Exception):
    """Base exception for all Arche errors."""

    exit_code: int = 3


class ContractError(ArcheError):
    """Raised when a contract file cannot be loaded or fails schema validation."""

    exit_code: int = 2

    def __init__(
        self,
        message: str,
        *,
        details: list[dict[str, str]] | None = None,
    ) -> None:
        super().__init__(message)
        self.details: list[dict[str, str]] = list(details) if details is not None else []


class CliUsageError(ArcheError):
    """Raised on invalid CLI arguments or option combinations."""

    exit_code: int = 2


class AdapterError(ArcheError):
    """Raised when a host adapter fails before or during execution."""

    exit_code: int = 3

    def __init__(
        self,
        message: str,
        *,
        partial_output: RawRunOutput | None = None,
    ) -> None:
        super().__init__(message)
        self.partial_output: RawRunOutput | None = partial_output


class RunnerError(ArcheError):
    """Raised when the test runner encounters a workspace or lifecycle error."""

    exit_code: int = 3


class ReportError(ArcheError):
    """Raised when loading, validating, or writing a report fails."""

    exit_code: int = 3


__all__ = [
    "AdapterError",
    "ArcheError",
    "CliUsageError",
    "ContractError",
    "ReportError",
    "RunnerError",
]
