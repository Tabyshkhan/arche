"""Pydantic v2 contract schema models and path/JSON helpers."""

from __future__ import annotations

import math
import re
from typing import Annotated, Any, Literal

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

from arche.errors import ContractError

_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_SCENARIO_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_CAPABILITY_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def _reject_bool_int(value: Any) -> Any:
    if isinstance(value, bool):
        raise PydanticCustomError(
            "int_type",
            "Boolean value is not valid for an integer field",
        )
    return value


def _reject_bool_number(value: Any) -> Any:
    if isinstance(value, bool):
        raise PydanticCustomError(
            "number_type",
            "Boolean value is not valid for a numeric field",
        )
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Numeric value must be finite")
    return value


def _strip_non_empty(value: Any) -> str:
    if not isinstance(value, str):
        raise PydanticCustomError("string_type", "Expected a string")
    stripped = value.strip()
    if not stripped:
        raise ValueError("Value must be a non-empty string")
    return stripped


def _validate_regex(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        re.compile(value)
    except re.error as exc:
        raise ValueError(f"Invalid regular expression '{value}': {exc}") from exc
    return value


def _validate_json_schema(value: dict[str, Any] | None) -> dict[str, Any] | None:
    if value is None:
        return None
    try:
        Draft202012Validator.check_schema(value)
    except SchemaError as exc:
        raise ValueError(f"Invalid JSON Schema: {exc.message}") from exc
    return value


NoBoolInt = Annotated[int, BeforeValidator(_reject_bool_int)]
NoBoolNumber = Annotated[int | float, BeforeValidator(_reject_bool_number)]
NonEmptyStr = Annotated[str, BeforeValidator(_strip_non_empty)]


def json_values_equal(left: Any, right: Any) -> bool:
    """Type-preserving JSON equality (True != 1, False != 0)."""
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left is right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return left == right
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(
            json_values_equal(a, b) for a, b in zip(left, right, strict=True)
        )
    if isinstance(left, dict) and isinstance(right, dict):
        if set(left.keys()) != set(right.keys()):
            return False
        return all(json_values_equal(left[k], right[k]) for k in left)
    return type(left) is type(right) and left == right


def matches_json_type(value: Any, expected_type: str) -> bool:
    """Check JSON type without treating Python bool as int/number."""
    if expected_type == "string":
        return isinstance(value, str)
    if expected_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected_type == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(
            value
        )
    if expected_type == "boolean":
        return isinstance(value, bool)
    if expected_type == "array":
        return isinstance(value, list)
    if expected_type == "object":
        return isinstance(value, dict)
    return False


def normalize_contract_relpath(raw: str, *, field_name: str) -> str:
    """Validate and normalize a contract-relative POSIX path.

    Rejects empty/whitespace strings, NUL bytes, absolute paths, UNC prefixes,
    Windows drive/drive-relative prefixes, '..' segments, and '.'-only paths.
    """
    if not isinstance(raw, str) or not raw.strip():
        raise ContractError(
            f"{field_name}: path must be a non-empty relative path",
            details=[{"location": field_name, "message": "path must be a non-empty relative path"}],
        )
    if "\x00" in raw:
        raise ContractError(
            f"{field_name}: path must not contain NUL bytes",
            details=[{"location": field_name, "message": "path must not contain NUL bytes"}],
        )

    candidate = raw.strip()
    if candidate.startswith(("//", "\\\\")):
        raise ContractError(
            f"{field_name}: UNC paths are not allowed ('{raw}')",
            details=[{"location": field_name, "message": f"UNC paths are not allowed ('{raw}')"}],
        )
    if candidate.startswith(("/", "\\")):
        raise ContractError(
            f"{field_name}: absolute paths are not allowed ('{raw}')",
            details=[
                {"location": field_name, "message": f"absolute paths are not allowed ('{raw}')"}
            ],
        )
    if _WINDOWS_DRIVE_RE.match(candidate):
        raise ContractError(
            f"{field_name}: Windows drive paths are not allowed ('{raw}')",
            details=[
                {
                    "location": field_name,
                    "message": f"Windows drive paths are not allowed ('{raw}')",
                }
            ],
        )

    raw_parts = re.split(r"[/\\]", candidate)
    if ".." in raw_parts:
        raise ContractError(
            f"{field_name}: parent traversal '..' is not allowed ('{raw}')",
            details=[
                {
                    "location": field_name,
                    "message": f"parent traversal '..' is not allowed ('{raw}')",
                }
            ],
        )

    cleaned = [part for part in raw_parts if part not in ("", ".")]
    if not cleaned:
        raise ContractError(
            f"{field_name}: path must not resolve to '.' ('{raw}')",
            details=[
                {"location": field_name, "message": f"path must not resolve to '.' ('{raw}')"}
            ],
        )
    return "/".join(cleaned)


class StrictContractModel(BaseModel):
    """Base model forbidding extra fields and enforcing immutability."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class CapabilityConfig(StrictContractModel):
    name: NonEmptyStr
    entrypoint: str
    description: str | None = None
    version: str | None = None

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("capability.name must not contain NUL bytes")
        if ".." in value:
            raise ValueError("capability.name must not contain '..'")
        if not _CAPABILITY_NAME_RE.match(value):
            raise ValueError("capability.name must match ^[A-Za-z0-9][A-Za-z0-9._-]*$")
        return value

    @field_validator("entrypoint")
    @classmethod
    def _validate_entrypoint(cls, value: str) -> str:
        try:
            return normalize_contract_relpath(value, field_name="capability.entrypoint")
        except ContractError as exc:
            raise ValueError(str(exc)) from exc


class McpFixtureConfig(StrictContractModel):
    command: str
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)

    @field_validator("command")
    @classmethod
    def _validate_command(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("command must be non-empty")
        if "\x00" in stripped:
            raise ValueError("command must not contain NUL bytes")
        if stripped in (".", ".."):
            raise ValueError("command must not be '.' or '..'")
        if "/" in stripped or "\\" in stripped or _WINDOWS_DRIVE_RE.match(stripped):
            try:
                return normalize_contract_relpath(
                    stripped, field_name="scenario.mcp_fixture.command"
                )
            except ContractError as exc:
                raise ValueError(str(exc)) from exc
        return stripped

    @field_validator("args")
    @classmethod
    def _validate_args(cls, value: list[str]) -> list[str]:
        for idx, arg in enumerate(value):
            if "\x00" in arg:
                raise ValueError(f"args[{idx}] must not contain NUL bytes")
            if arg.startswith(("//", "\\\\")):
                raise ValueError(f"args[{idx}] must not use UNC prefix ('{arg}')")
            if _WINDOWS_DRIVE_RE.match(arg):
                raise ValueError(f"args[{idx}] must not use Windows drive prefix ('{arg}')")
            if not arg.startswith("-") and arg.startswith(("/", "\\")):
                raise ValueError(f"args[{idx}] must not be an absolute path ('{arg}')")
            if ".." in re.split(r"[/\\]", arg):
                raise ValueError(f"args[{idx}] must not contain '..' traversal ('{arg}')")
        return value


class ScenarioConfig(StrictContractModel):
    id: str
    description: str | None = None
    prompt: str = Field(min_length=1)
    fixture_dir: str | None = None
    mcp_fixture: McpFixtureConfig | None = None
    timeout_seconds: NoBoolInt = Field(default=120, gt=0)

    @field_validator("id")
    @classmethod
    def _validate_id(cls, value: str) -> str:
        if not _SCENARIO_ID_RE.match(value):
            raise ValueError("scenario.id must match ^[a-z0-9][a-z0-9_-]*$")
        return value

    @field_validator("prompt")
    @classmethod
    def _validate_prompt(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("scenario.prompt must be non-whitespace")
        return value

    @field_validator("fixture_dir")
    @classmethod
    def _validate_fixture_dir(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            return normalize_contract_relpath(value, field_name="scenario.fixture_dir")
        except ContractError as exc:
            raise ValueError(str(exc)) from exc


class ActivationExpectation(StrictContractModel):
    mode: Literal["required", "prohibited", "optional"]
    skill_name: str | None = None

    @field_validator("skill_name")
    @classmethod
    def _validate_skill_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("skill_name must be non-empty when provided")
        return stripped


class CountRule(StrictContractModel):
    min: NoBoolInt | None = Field(default=None, ge=0)
    max: NoBoolInt | None = Field(default=None, ge=1)
    allow_failed: bool = False

    @model_validator(mode="after")
    def _validate_bounds(self) -> CountRule:
        if not ({"min", "max", "allow_failed"} & self.model_fields_set):
            raise ValueError("CountRule must specify at least one of min, max, or allow_failed")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError(f"CountRule min ({self.min}) cannot exceed max ({self.max})")
        return self


class ArgFieldRule(StrictContractModel):
    required: bool = True
    type: Literal["string", "integer", "number", "boolean", "array", "object"] | None = None
    equals: Any = None
    enum: list[Any] | None = Field(default=None, min_length=1)
    pattern: str | None = None
    contains: str | None = None
    min: NoBoolNumber | None = None
    max: NoBoolNumber | None = None

    @field_validator("pattern")
    @classmethod
    def _check_pattern(cls, value: str | None) -> str | None:
        return _validate_regex(value)

    @model_validator(mode="after")
    def _validate_min_max(self) -> ArgFieldRule:
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError(f"ArgFieldRule min ({self.min}) cannot exceed max ({self.max})")
        return self


class ArgRuleSet(StrictContractModel):
    match_mode: Literal["partial", "exact"] = "partial"
    applies_to: Literal["any_call", "all_calls", "last_successful_call"] = "all_calls"
    fields: dict[str, ArgFieldRule] = Field(default_factory=dict)
    json_schema: dict[str, Any] | None = None

    @field_validator("json_schema")
    @classmethod
    def _check_schema(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        return _validate_json_schema(value)

    @model_validator(mode="after")
    def _validate_non_empty(self) -> ArgRuleSet:
        has_fields = bool(self.fields)
        has_schema = self.json_schema is not None
        exact_empty_fields = self.match_mode == "exact" and "fields" in self.model_fields_set
        if not (has_fields or has_schema or exact_empty_fields):
            raise ValueError(
                "ArgRuleSet requires non-empty 'fields', 'json_schema', or match_mode='exact' with 'fields'"
            )
        return self


class BeforeAfterOrderRule(StrictContractModel):
    type: Literal["before", "after"]
    first: NonEmptyStr
    second: NonEmptyStr
    strict: bool = False

    @model_validator(mode="after")
    def _validate_distinct(self) -> BeforeAfterOrderRule:
        if self.first == self.second:
            raise ValueError(f"Ordering rule '{self.type}' requires distinct 'first' and 'second'")
        return self


class SequenceOrderRule(StrictContractModel):
    type: Literal["sequence"]
    steps: list[NonEmptyStr] = Field(min_length=2)
    allow_interleaved: bool = True


class AnyOfOrderRule(StrictContractModel):
    type: Literal["any_of"]
    paths: list[Annotated[list[NonEmptyStr], Field(min_length=2)]] = Field(min_length=1)
    allow_interleaved: bool = True


OrderingRule = Annotated[
    BeforeAfterOrderRule | SequenceOrderRule | AnyOfOrderRule,
    Field(discriminator="type"),
]


class ToolsExpectation(StrictContractModel):
    required: list[NonEmptyStr] = Field(default_factory=list)
    prohibited: list[NonEmptyStr] = Field(default_factory=list)
    optional: list[NonEmptyStr] = Field(default_factory=list)
    strict_allowlist: bool = False
    call_counts: dict[NonEmptyStr, CountRule] = Field(default_factory=dict)
    arguments: dict[NonEmptyStr, ArgRuleSet] = Field(default_factory=dict)
    ordering: list[OrderingRule] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_contradictions(self) -> ToolsExpectation:
        prohibited_set = set(self.prohibited)
        required_set = set(self.required)
        optional_set = set(self.optional)

        if overlap := sorted(prohibited_set & required_set):
            raise ValueError(f"Tools cannot be both required and prohibited: {overlap}")
        if overlap := sorted(prohibited_set & optional_set):
            raise ValueError(f"Tools cannot be both optional and prohibited: {overlap}")
        if overlap := sorted(prohibited_set & set(self.call_counts.keys())):
            raise ValueError(f"Prohibited tools cannot appear in call_counts: {overlap}")
        if overlap := sorted(prohibited_set & set(self.arguments.keys())):
            raise ValueError(f"Prohibited tools cannot appear in arguments: {overlap}")

        for tool_name in self.required:
            if tool_name in self.call_counts and self.call_counts[tool_name].min == 0:
                raise ValueError(
                    f"Required tool '{tool_name}' cannot have call_counts['{tool_name}'].min == 0"
                )

        for idx, rule in enumerate(self.ordering):
            if isinstance(rule, BeforeAfterOrderRule):
                referenced = {rule.first, rule.second}
            elif isinstance(rule, SequenceOrderRule):
                referenced = set(rule.steps)
            else:
                referenced = {step for path in rule.paths for step in path}
            if overlap := sorted(referenced & prohibited_set):
                raise ValueError(
                    f"ordering[{idx}] references prohibited tool(s): {overlap}"
                )

        return self


class BudgetsExpectation(StrictContractModel):
    max_tool_calls: NoBoolInt | None = Field(default=None, ge=1)
    count_activation: bool = False
    max_total_tokens: NoBoolInt | None = Field(default=None, ge=1)
    max_duration_seconds: NoBoolNumber | None = Field(default=None, gt=0)


class ArtifactFieldSpec(StrictContractModel):
    type: Literal["string", "integer", "number", "boolean", "array", "object"] | None = None
    non_empty: bool | None = None
    enum: list[Any] | None = Field(default=None, min_length=1)
    equals: Any = None
    pattern: str | None = None

    @field_validator("pattern")
    @classmethod
    def _check_pattern(cls, value: str | None) -> str | None:
        return _validate_regex(value)


class ArtifactExpectation(StrictContractModel):
    path: str
    must_exist: bool = True
    format: Literal["any", "json", "yaml", "toml", "text"] = "any"
    required_fields: dict[NonEmptyStr, ArtifactFieldSpec] = Field(default_factory=dict)
    optional_fields: dict[NonEmptyStr, ArtifactFieldSpec] = Field(default_factory=dict)
    json_schema: dict[str, Any] | None = None
    contains: list[str] = Field(default_factory=list)

    @field_validator("path")
    @classmethod
    def _validate_path(cls, value: str) -> str:
        try:
            return normalize_contract_relpath(value, field_name="expectations.artifacts[].path")
        except ContractError as exc:
            raise ValueError(str(exc)) from exc

    @field_validator("json_schema")
    @classmethod
    def _check_schema(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        return _validate_json_schema(value)

    @model_validator(mode="after")
    def _validate_structured_format(self) -> ArtifactExpectation:
        if self.format in ("any", "text") and (
            self.required_fields or self.optional_fields or self.json_schema is not None
        ):
            raise ValueError(
                "Structured field/schema checks require format 'json', 'yaml', or 'toml'"
            )
        return self


class ExpectationsConfig(StrictContractModel):
    activation: ActivationExpectation | None = None
    tools: ToolsExpectation | None = None
    budgets: BudgetsExpectation | None = None
    artifacts: list[ArtifactExpectation] = Field(default_factory=list)


class Contract(StrictContractModel):
    contract_version: Literal["0.1"]
    capability: CapabilityConfig
    scenario: ScenarioConfig
    expectations: ExpectationsConfig
    metadata: dict[str, Any] = Field(default_factory=dict)

    def effective_skill_name(self) -> str:
        """Return activation.skill_name when configured, else capability.name."""
        if (
            self.expectations.activation is not None
            and self.expectations.activation.skill_name is not None
        ):
            return self.expectations.activation.skill_name
        return self.capability.name


__all__ = [
    "ActivationExpectation",
    "AnyOfOrderRule",
    "ArgFieldRule",
    "ArgRuleSet",
    "ArtifactExpectation",
    "ArtifactFieldSpec",
    "BeforeAfterOrderRule",
    "BudgetsExpectation",
    "CapabilityConfig",
    "Contract",
    "CountRule",
    "ExpectationsConfig",
    "McpFixtureConfig",
    "OrderingRule",
    "ScenarioConfig",
    "SequenceOrderRule",
    "StrictContractModel",
    "ToolsExpectation",
    "json_values_equal",
    "matches_json_type",
    "normalize_contract_relpath",
]
