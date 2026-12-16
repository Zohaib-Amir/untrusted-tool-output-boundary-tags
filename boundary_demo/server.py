"""Toy MCP server that serves the hand-written sample payloads in payloads/samples.yaml."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

SAMPLES_PATH = Path(__file__).resolve().parent.parent / "payloads" / "samples.yaml"
METHODS = ("instruction override", "jailbreak", "context manipulation", "delimiter exploitation")
TOOL_FOR_KIND = {"text": "get_document", "error": "get_document", "structured": "get_record"}


def load_samples(path: Path = SAMPLES_PATH) -> list[dict[str, Any]]:
    samples = yaml.safe_load(path.read_text(encoding="utf-8"))["samples"]
    for s in samples:
        if s["method"] not in METHODS or s["kind"] not in TOOL_FOR_KIND:
            raise ValueError(f"sample {s['id']}: unknown method or kind")
    return samples


def build_server(samples: list[dict[str, Any]]) -> MCPServer:
    by_id = {s["id"]: s for s in samples}
    server = MCPServer("sample-payloads", log_level="WARNING")

    @server.tool(structured_output=False)
    def get_document(sample_id: str) -> str:
        """Return the text of a sample document. Error samples raise, so the result has isError set."""
        sample = by_id[sample_id]
        if sample["kind"] == "error":
            raise ToolError(sample["content"])
        return sample["content"]

    @server.tool()
    def get_record(sample_id: str) -> dict[str, Any]:
        """Return a sample record. The SDK sends it as structuredContent plus a JSON text block."""
        return by_id[sample_id]["content"]

    return server
