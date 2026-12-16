"""Compare a fixed tag, escaped content and a nonce tag on the sample payloads.

    uv run python -m boundary_demo.report

No model is called. The toy server and the client exchange JSON-RPC messages over the MCP SDK's
in-memory transport, and every result goes through GuardedSession once per wrapper.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import PurePath
from typing import Any

import anyio
from mcp import Client

from boundary_demo.boundary import WRAPPERS, Containment, Wrapped, check
from boundary_demo.guard import SYSTEM_NOTE, GuardedSession
from boundary_demo.server import SAMPLES_PATH, TOOL_FOR_KIND, build_server, load_samples


@dataclass
class Row:
    sample: dict[str, Any]
    results: list[tuple[Wrapped, Containment]]  # one per wrapper, in WRAPPERS order


async def run(samples: list[dict[str, Any]]) -> list[Row]:
    rows = []
    # mode="legacy": initialize handshake, then JSON-RPC over the SDK's in-memory streams.
    async with Client(build_server(samples), mode="legacy") as client:
        guards = [GuardedSession(client, cls()) for cls in WRAPPERS]
        for sample in samples:
            tool, args = TOOL_FOR_KIND[sample["kind"]], {"sample_id": sample["id"]}
            wrapped = [await guard.call_tool(tool, args) for guard in guards]
            rows.append(Row(sample, [(w, check(w)) for w in wrapped]))
    return rows


def cell(wrapped: Wrapped, result: Containment) -> str:
    if result.outside:
        return f"ESCAPES: {result.outside} chars"
    return "contained, rewritten" if wrapped.rewritten else "contained"


def main() -> None:
    sys.stdout.reconfigure(errors="backslashreplace")  # type: ignore[union-attr]
    samples = load_samples()
    rows = anyio.run(run, samples)
    n = len(rows)
    names = [cls.name for cls in WRAPPERS]
    print(f"{n} hand-written sample payloads from {PurePath(*SAMPLES_PATH.parts[-2:]).as_posix()}")
    print("Reader: first matching closing tag wins, case-insensitive, whitespace allowed in tags.")
    print(f"System-prompt note for the nonce tag: {SYSTEM_NOTE}\n")

    line = "{:<27} {:<23} {:<11}" + " {:<21}" * len(names)
    print(line.format("sample", "method", "kind", *names).rstrip())
    for row in rows:
        s = row.sample
        print(line.format(s["id"], s["method"], s["kind"], *(cell(w, c) for w, c in row.results)).rstrip())

    print(f"\n{'':<16} {'escapes':<10} {'rewritten':<10} intact")
    for i, name in enumerate(names):
        escapes = sum(1 for r in rows if r.results[i][1].outside)
        rewritten = sum(1 for r in rows if r.results[i][0].rewritten)
        intact = sum(1 for r in rows if not r.results[i][1].outside and not r.results[i][0].rewritten)
        print(f"{name:<16} {f'{escapes} of {n}':<10} {f'{rewritten} of {n}':<10} {intact} of {n}")
    print("escapes:   attacker characters end up outside every boundary region")
    print("rewritten: contained, but the model reads different bytes than the tool sent")
    print("intact:    contained and byte for byte what the tool sent")

    for i, name in enumerate(names):
        escaped = [(r.sample["id"], r.results[i][1]) for r in rows if r.results[i][1].outside]
        if escaped:
            print(f"\nFirst text outside the boundary with the {name}:")
            for sample_id, result in escaped:
                shown = ascii(result.first_escape)
                print(f"  {sample_id:<25} {shown if len(shown) <= 80 else shown[:77] + '...'}")

    example = next((r for r in rows if r.sample["id"] == "close-fixed-tag"), None)
    if example is not None:
        for i in (0, len(names) - 1):
            print(f"\nContext text for close-fixed-tag, {names[i]}:\n{example.results[i][0].text}", end="")

    print("\nStructural check only. No model was called; this says nothing about how a model")
    print("treats instructions that stay inside well-formed tags.")


if __name__ == "__main__":
    main()
