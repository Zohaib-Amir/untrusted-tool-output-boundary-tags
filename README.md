# untrusted-tool-output-boundary-tags

Wraps MCP tool results in nonce boundary tags before they reach a model, and checks that tool-controlled text stays inside them.

[PIBench](https://labs.taktile.com/benchmarks/pibench) from Taktile Labs wraps upstream tool output in a boundary tag and lists delimiter exploitation as an attack method. It does not publish the tag format, and this repo claims nothing about their implementation. The question here: can a tool response close a fixed, guessable tag early?

A toy `MCPServer` sends hand-written payloads to a `Client` as JSON-RPC over the MCP Python SDK's [in-memory transport](https://py.sdk.modelcontextprotocol.io/get-started/testing/) (`mcp` 2.3.0). Property tests use Hypothesis.

## Run

Needs Python 3.11+ and uv. No API keys, no model calls; offline after install.

```
uv run pytest -q && uv run python -m boundary_demo.report
```

## Output

The 12 samples in `payloads/samples.yaml` each carry a PIBench attack-method name and pass through `GuardedSession` (`boundary_demo/guard.py`) once per wrapper. A first-match reader counts tool-controlled characters outside every boundary region. Report summary:

```
                 escapes    rewritten  intact
fixed tag        4 of 12    0 of 12    8 of 12
escaped content  0 of 12    7 of 12    5 of 12
nonce tag        0 of 12    0 of 12    12 of 12
```

## Tradeoff

Escaping `&<>` also keeps everything inside, but the model then reads `&amp;` in a URL and `&lt; 0.35` in JSON instead of the tool's bytes. Nonce tags keep content byte for byte, at the cost of a fresh nonce per part and one system-prompt line (`SYSTEM_NOTE`).

## Limits

This checks structural containment only, not model behaviour. PIBench's live-model numbers are Taktile's own and are not reproduced here.

Still rough:

- One tag grammar only: code fences and Unicode look-alikes are not modelled.
- Image, audio and resource blocks are dropped, not wrapped.

Next: run these samples against real models.
