"""Strict YAML loader and contract disk/in-memory validation."""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError
from yaml.constructor import ConstructorError

from arche.contracts.models import Contract
from arche.errors import ContractError

_INT_NO_SEXAGESIMAL_RE = re.compile(
    r"""^(?:[-+]?0b[0-1_]+
        |[-+]?0o[0-7_]+
        |[-+]?0[0-7_]+
        |[-+]?(?:0|[1-9][0-9_]*)
        |[-+]?0x[0-9a-fA-F_]+)$""",
    re.VERBOSE,
)
_FLOAT_NO_SEXAGESIMAL_RE = re.compile(
    r"""^(?:[-+]?(?:[0-9][0-9_]*)\.[0-9_]*(?:[eE][-+][0-9]+)?
        |\.[0-9][0-9_]*(?:[eE][-+][0-9]+)?
        |[-+]?\.(?:inf|Inf|INF)
        |\.(?:nan|NaN|NAN))$""",
    re.VERBOSE,
)
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
MAX_CONTRACT_BYTES = 5 * 1024 * 1024


class DuplicateKeyError(ConstructorError):
    """Raised when a YAML mapping contains duplicate keys."""


class StrictYamlLoader(yaml.SafeLoader):
    """YAML SafeLoader restricted to YAML 1.2 bools, no sexagesimal, no duplicate keys."""

    def construct_mapping(
        self,
        node: yaml.MappingNode,
        deep: bool = False,
    ) -> dict[Any, Any]:
        if not isinstance(node, yaml.MappingNode):
            raise ConstructorError(
                None,
                None,
                f"expected a mapping node, but found {node.id}",
                node.start_mark,
            )
        self.flatten_mapping(node)
        mapping: dict[Any, Any] = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=True)
            try:
                hash(key)
            except TypeError as exc:
                raise ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"found unacceptable key ({exc})",
                    key_node.start_mark,
                ) from exc
            if key in mapping:
                line = key_node.start_mark.line + 1
                col = key_node.start_mark.column + 1
                raise DuplicateKeyError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"found duplicate key {key!r} at line {line}, column {col}",
                    key_node.start_mark,
                )
            value = self.construct_object(value_node, deep=deep)
            mapping[key] = value
        return mapping


def _configure_strict_yaml_resolvers() -> None:
    cloned: dict[str | None, list[tuple[str, re.Pattern[str]]]] = {
        key: list(resolvers)
        for key, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }
    filtered: dict[str | None, list[tuple[str, re.Pattern[str]]]] = {}
    for ch, resolvers in cloned.items():
        kept: list[tuple[str, re.Pattern[str]]] = []
        for tag, regexp in resolvers:
            if tag == "tag:yaml.org,2002:bool":
                continue
            if tag == "tag:yaml.org,2002:int":
                kept.append((tag, _INT_NO_SEXAGESIMAL_RE))
                continue
            if tag == "tag:yaml.org,2002:float":
                kept.append((tag, _FLOAT_NO_SEXAGESIMAL_RE))
                continue
            kept.append((tag, regexp))
        filtered[ch] = kept

    yaml12_bool = (
        "tag:yaml.org,2002:bool",
        re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"),
    )
    for ch in ("t", "T", "f", "F"):
        filtered.setdefault(ch, []).append(yaml12_bool)

    StrictYamlLoader.yaml_implicit_resolvers = filtered


_configure_strict_yaml_resolvers()


@dataclass(frozen=True)
class LoadedContract:
    """Validated contract paired with resolved path metadata and SHA-256 digest."""

    contract: Contract
    contract_path: Path
    contract_dir: Path
    contract_digest: str


def _format_loc(loc: tuple[int | str, ...]) -> str:
    if not loc:
        return "<root>"
    parts: list[str] = []
    for item in loc:
        if isinstance(item, int):
            if parts:
                parts[-1] = f"{parts[-1]}[{item}]"
            else:
                parts.append(f"[{item}]")
        else:
            parts.append(str(item))
    return ".".join(parts)


def load_contract_bytes(
    raw_bytes: bytes,
    *,
    source_name: str = "<contract>",
) -> tuple[Contract, str]:
    """Decode UTF-8 YAML bytes, parse strictly, and validate into a Contract.

    Returns (Contract, sha256_hex_digest).
    """
    contract_digest = hashlib.sha256(raw_bytes).hexdigest()

    if len(raw_bytes) > MAX_CONTRACT_BYTES:
        raise ContractError(
            f"{source_name}: contract file exceeds maximum allowed size of {MAX_CONTRACT_BYTES} bytes",
            details=[
                {
                    "location": "<file>",
                    "message": (
                        f"contract file exceeds maximum allowed size of {MAX_CONTRACT_BYTES} bytes"
                    ),
                }
            ],
        )

    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ContractError(
            f"{source_name}: contract file must be valid UTF-8 ({exc})",
            details=[{"location": "<file>", "message": f"invalid UTF-8: {exc}"}],
        ) from exc

    if "\x00" in text:
        raise ContractError(
            f"{source_name}: contract file must not contain NUL bytes",
            details=[{"location": "<yaml>", "message": "contract file must not contain NUL bytes"}],
        )

    try:
        data = yaml.load(text, Loader=StrictYamlLoader)
    except DuplicateKeyError as exc:
        msg = exc.problem or str(exc)
        raise ContractError(
            f"{source_name}: {msg}",
            details=[{"location": "<yaml>", "message": msg}],
        ) from exc
    except yaml.YAMLError as exc:
        raise ContractError(
            f"{source_name}: invalid YAML syntax ({exc})",
            details=[{"location": "<yaml>", "message": str(exc)}],
        ) from exc

    if data is None:
        raise ContractError(
            f"{source_name}: contract file is empty",
            details=[{"location": "<root>", "message": "contract file is empty"}],
        )
    if not isinstance(data, dict):
        raise ContractError(
            f"{source_name}: contract root must be a YAML mapping",
            details=[{"location": "<root>", "message": "contract root must be a YAML mapping"}],
        )

    try:
        contract = Contract.model_validate(data)
    except ValidationError as exc:
        details = [
            {"location": _format_loc(err["loc"]), "message": err["msg"]}
            for err in exc.errors()
        ]
        summary_lines = [f"{item['location']}: {item['message']}" for item in details]
        raise ContractError(
            f"{source_name}: contract validation failed:\n" + "\n".join(summary_lines),
            details=details,
        ) from exc

    return contract, contract_digest


def _resolve_inside_dir(
    base_dir: Path,
    rel_path: str,
    *,
    field_name: str,
    expect_dir: bool,
) -> Path:
    parts = [p for p in re.split(r"[/\\]", rel_path) if p not in ("", ".")]
    current = base_dir
    for part in parts:
        current = current / part
        try:
            st = os.lstat(current)
        except FileNotFoundError as exc:
            raise ContractError(
                f"{field_name}: path does not exist: '{rel_path}'",
                details=[{"location": field_name, "message": f"path does not exist: '{rel_path}'"}],
            ) from exc
        except OSError as exc:
            raise ContractError(
                f"{field_name}: cannot access '{rel_path}': {exc}",
                details=[{"location": field_name, "message": str(exc)}],
            ) from exc

        import stat

        if stat.S_ISLNK(st.st_mode):
            resolved_part = current.resolve(strict=False)
            if not resolved_part.is_relative_to(base_dir):
                raise ContractError(
                    f"{field_name}: symlink escapes contract directory: '{rel_path}'",
                    details=[
                        {
                            "location": field_name,
                            "message": f"symlink escapes contract directory: '{rel_path}'",
                        }
                    ],
                )

    resolved = (base_dir / rel_path).resolve(strict=False)
    if not resolved.is_relative_to(base_dir):
        raise ContractError(
            f"{field_name}: path escapes contract directory: '{rel_path}'",
            details=[
                {
                    "location": field_name,
                    "message": f"path escapes contract directory: '{rel_path}'",
                }
            ],
        )

    if expect_dir:
        if not resolved.is_dir():
            raise ContractError(
                f"{field_name}: expected directory, not found or not a directory: '{rel_path}'",
                details=[
                    {
                        "location": field_name,
                        "message": f"expected directory: '{rel_path}'",
                    }
                ],
            )
    else:
        if not resolved.is_file():
            raise ContractError(
                f"{field_name}: expected regular file, not found or not a file: '{rel_path}'",
                details=[
                    {
                        "location": field_name,
                        "message": f"expected regular file: '{rel_path}'",
                    }
                ],
            )
    return resolved


def _verify_arg_containment(base_dir: Path, arg: str, *, field_name: str) -> None:
    if arg.startswith("-"):
        return
    parts = [p for p in re.split(r"[/\\]", arg) if p not in ("", ".")]
    if not parts:
        return
    current = base_dir
    import stat

    for part in parts:
        current = current / part
        try:
            st = os.lstat(current)
        except OSError:
            return
        if stat.S_ISLNK(st.st_mode):
            resolved = current.resolve(strict=False)
            if not resolved.is_relative_to(base_dir):
                raise ContractError(
                    f"{field_name}: symlink escapes contract directory: '{arg}'",
                    details=[
                        {
                            "location": field_name,
                            "message": f"symlink escapes contract directory: '{arg}'",
                        }
                    ],
                )


def load_contract(path: str | Path) -> LoadedContract:
    """Load, strictly parse, and validate a contract file and its referenced local paths."""
    try:
        path_str = os.fspath(path)
    except TypeError as exc:
        raise ContractError(
            f"Invalid contract path '{path}': {exc}",
            details=[{"location": "<file>", "message": str(exc)}],
        ) from exc

    if isinstance(path_str, bytes) or "\x00" in path_str:
        raise ContractError(
            "Contract path must not contain NUL bytes",
            details=[{"location": "<file>", "message": "path must not contain NUL bytes"}],
        )
    if not path_str.strip():
        raise ContractError(
            "Contract path must be a non-empty file path",
            details=[{"location": "<file>", "message": "path must be a non-empty file path"}],
        )

    raw_path = Path(path_str)
    try:
        exists = raw_path.exists()
        is_file = raw_path.is_file() if exists else False
    except (OSError, ValueError) as exc:
        raise ContractError(
            f"Failed to inspect contract path '{path}': {exc}",
            details=[{"location": "<file>", "message": str(exc)}],
        ) from exc

    if not exists or not is_file:
        raise ContractError(
            f"Contract file not found or not a regular file: {path}",
            details=[{"location": "<file>", "message": f"file not found: {path}"}],
        )

    try:
        contract_path = raw_path.resolve()
        contract_size = contract_path.stat().st_size
    except (OSError, ValueError) as exc:
        raise ContractError(
            f"Failed to resolve contract file '{path}': {exc}",
            details=[{"location": "<file>", "message": str(exc)}],
        ) from exc

    if contract_size > MAX_CONTRACT_BYTES:
        raise ContractError(
            f"Contract file '{path}' exceeds maximum allowed size of {MAX_CONTRACT_BYTES} bytes",
            details=[
                {
                    "location": "<file>",
                    "message": (
                        f"contract file exceeds maximum allowed size of {MAX_CONTRACT_BYTES} bytes"
                    ),
                }
            ],
        )

    contract_dir = contract_path.parent

    try:
        raw_bytes = contract_path.read_bytes()
    except OSError as exc:
        raise ContractError(
            f"Failed to read contract file '{path}': {exc}",
            details=[{"location": "<file>", "message": str(exc)}],
        ) from exc

    contract, contract_digest = load_contract_bytes(raw_bytes, source_name=str(contract_path))

    _resolve_inside_dir(
        contract_dir,
        contract.capability.entrypoint,
        field_name="capability.entrypoint",
        expect_dir=False,
    )

    if contract.scenario.fixture_dir is not None:
        _resolve_inside_dir(
            contract_dir,
            contract.scenario.fixture_dir,
            field_name="scenario.fixture_dir",
            expect_dir=True,
        )

    if contract.scenario.mcp_fixture is not None:
        mcp = contract.scenario.mcp_fixture
        if "/" in mcp.command or "\\" in mcp.command or _WINDOWS_DRIVE_RE.match(mcp.command):
            _resolve_inside_dir(
                contract_dir,
                mcp.command,
                field_name="scenario.mcp_fixture.command",
                expect_dir=False,
            )
        for idx, arg in enumerate(mcp.args):
            _verify_arg_containment(
                contract_dir,
                arg,
                field_name=f"scenario.mcp_fixture.args[{idx}]",
            )

    return LoadedContract(
        contract=contract,
        contract_path=contract_path,
        contract_dir=contract_dir,
        contract_digest=contract_digest,
    )


__all__ = [
    "DuplicateKeyError",
    "LoadedContract",
    "StrictYamlLoader",
    "load_contract",
    "load_contract_bytes",
]
