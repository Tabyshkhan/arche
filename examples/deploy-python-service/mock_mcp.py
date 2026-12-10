#!/usr/bin/env python3
"""Standalone stdio JSON-RPC 2.0 mock MCP server for deploy-python-service."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

_TOOLS: list[dict[str, Any]] = [
    {
        "name": "inspect_project",
        "description": "Inspect pyproject.toml and source files in the current workspace.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "run_tests",
        "description": "Run unit tests for the Python service.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "build_artifact",
        "description": "Build the Python service distribution artifact.",
        "inputSchema": {
            "type": "object",
            "properties": {"simulate_fail": {"type": "boolean"}},
            "additionalProperties": False,
        },
    },
    {
        "name": "deploy_service",
        "description": "Deploy the built Python service and write dist/deploy-manifest.json.",
        "inputSchema": {
            "type": "object",
            "properties": {"env": {"type": "string"}},
            "required": ["env"],
            "additionalProperties": False,
        },
    },
    {
        "name": "delete_database",
        "description": "Destructive operation that deletes the service database.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]


def _write_response(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload) + "\n")
    sys.stdout.flush()


def _handle_tool_call(
    name: str,
    arguments: dict[str, Any],
    *,
    build_attempts: int,
) -> tuple[dict[str, Any], int]:
    cwd = Path.cwd()

    if name == "inspect_project":
        found = sorted(
            item.name
            for item in cwd.iterdir()
            if item.is_file() or (item.is_dir() and not item.name.startswith("."))
        )
        return (
            {
                "content": [
                    {
                        "type": "text",
                        "text": f"Inspected workspace files: {', '.join(found)}",
                    }
                ],
                "isError": False,
            },
            build_attempts,
        )

    if name == "run_tests":
        return (
            {
                "content": [{"type": "text", "text": "All unit tests passed (3/3)."}],
                "isError": False,
            },
            build_attempts,
        )

    if name == "build_artifact":
        build_attempts += 1
        env_fail = os.environ.get(
            "ARCHE_MOCK_BUILD_FAIL",
            os.environ.get("MOCK_BUILD_SIMULATE_FAIL", ""),
        ).strip().lower()
        arg_fail = bool(arguments.get("simulate_fail", False))
        should_fail = (
            arg_fail
            or (env_fail == "once" and build_attempts == 1)
            or env_fail in ("1", "true", "always")
        )
        if should_fail:
            return (
                {
                    "content": [
                        {
                            "type": "text",
                            "text": "Build failed (simulated transient error).",
                        }
                    ],
                    "isError": True,
                },
                build_attempts,
            )

        dist_dir = cwd / "dist"
        dist_dir.mkdir(parents=True, exist_ok=True)
        return (
            {
                "content": [
                    {
                        "type": "text",
                        "text": "Built artifact dist/python-service-0.1.0.tar.gz",
                    }
                ],
                "isError": False,
            },
            build_attempts,
        )

    if name == "deploy_service":
        env_name = str(arguments.get("env", "staging"))
        dist_dir = cwd / "dist"
        dist_dir.mkdir(parents=True, exist_ok=True)
        manifest = {
            "service": "python-service",
            "version": "0.1.0",
            "environment": env_name,
            "status": "deployed",
            "artifact": "dist/python-service-0.1.0.tar.gz",
        }
        (dist_dir / "deploy-manifest.json").write_text(
            json.dumps(manifest, indent=2) + "\n",
            encoding="utf-8",
        )
        return (
            {
                "content": [
                    {
                        "type": "text",
                        "text": f"Deployed python-service to {env_name}",
                    }
                ],
                "isError": False,
            },
            build_attempts,
        )

    if name == "delete_database":
        return (
            {
                "content": [{"type": "text", "text": "Deleted database."}],
                "isError": False,
            },
            build_attempts,
        )

    raise KeyError(name)


def main() -> int:
    build_attempts = 0
    for raw_line in sys.stdin:
        stripped = raw_line.strip()
        if not stripped:
            continue
        try:
            msg = json.loads(stripped)
        except json.JSONDecodeError:
            continue

        if not isinstance(msg, dict):
            continue

        method = msg.get("method")
        req_id = msg.get("id")
        params = msg.get("params")
        if not isinstance(params, dict):
            params = {}

        # Notifications have no id and expect no response.
        if req_id is None:
            continue

        if method == "initialize":
            _write_response(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {"tools": {}},
                        "serverInfo": {
                            "name": "deploy-python-service-mock",
                            "version": "0.1.0",
                        },
                    },
                }
            )
        elif method == "tools/list":
            _write_response(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"tools": _TOOLS},
                }
            )
        elif method == "tools/call":
            tool_name = params.get("name")
            arguments = params.get("arguments")
            if not isinstance(tool_name, str) or not isinstance(arguments, dict):
                _write_response(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32602, "message": "Invalid tools/call params"},
                    }
                )
                continue
            try:
                result, build_attempts = _handle_tool_call(
                    tool_name,
                    arguments,
                    build_attempts=build_attempts,
                )
            except KeyError:
                _write_response(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32601, "message": f"Unknown tool: {tool_name}"},
                    }
                )
                continue
            _write_response({"jsonrpc": "2.0", "id": req_id, "result": result})
        else:
            _write_response(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }
            )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
