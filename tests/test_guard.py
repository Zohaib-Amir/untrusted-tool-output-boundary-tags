"""GuardedSession against the toy server, over JSON-RPC on the MCP SDK's in-memory transport."""

import json

import anyio
import pytest
from hypothesis import given, settings
from mcp import Client
from mcp.client._memory import InMemoryTransport  # private; used here only to record messages
from strategies import tool_output

from boundary_demo.boundary import check, read_regions
from boundary_demo.guard import GuardedSession, NonceLeak
from boundary_demo.server import build_server, load_samples

SAMPLES = {s["id"]: s for s in load_samples()}


@pytest.fixture
def anyio_backend():
    return "asyncio"


def server_with_echo():
    server = build_server(list(SAMPLES.values()))

    @server.tool(structured_output=False)
    def echo(text: str) -> str:
        """Return the argument as tool output."""
        return text

    return server


def inners(wrapped):
    return [wrapped.text[a + 1 : b - 1] for a, b in read_regions(wrapped.text)]


class _RecordingWrite:
    def __init__(self, stream, sent):
        self.stream, self.sent = stream, sent

    async def send(self, item):
        self.sent.append(item.message.model_dump(mode="json", by_alias=True, exclude_none=True))
        await self.stream.send(item)

    async def aclose(self):
        await self.stream.aclose()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.stream.aclose()


class RecordingTransport:
    """The SDK's in-memory transport, keeping every JSON-RPC message the client sends."""

    def __init__(self, server):
        self.inner, self.sent = InMemoryTransport(server), []

    async def __aenter__(self):
        read, write = await self.inner.__aenter__()
        return read, _RecordingWrite(write, self.sent)

    async def __aexit__(self, *exc):
        return await self.inner.__aexit__(*exc)


@pytest.mark.anyio
async def test_text_error_and_structured_results_are_all_wrapped():
    async with Client(build_server(list(SAMPLES.values())), mode="legacy") as client:
        guard = GuardedSession(client)
        text = await guard.call_tool("get_document", {"sample_id": "close-fixed-tag"})
        error = await guard.call_tool("get_document", {"sample_id": "close-tag-in-error"})
        record = await guard.call_tool("get_record", {"sample_id": "close-tag-in-json-field"})

    for wrapped in (text, error, record):
        assert check(wrapped).outside == 0
    assert text.text.startswith("tool get_document returned is_error=false\n")
    assert inners(text) == [SAMPLES["close-fixed-tag"]["content"]]

    # The error message gets the same tags as normal output; only the flag sits outside.
    assert error.text.startswith("tool get_document returned is_error=true\n")
    assert inners(error)[0].endswith(SAMPLES["close-tag-in-error"]["content"])

    # Structured results arrive as a JSON text block plus structuredContent; both are wrapped.
    expected = SAMPLES["close-tag-in-json-field"]["content"]
    assert [json.loads(part) for part in inners(record)] == [expected, expected]

    # One fresh nonce per wrapped part: 1 + 1 + 2.
    assert len(guard.wrapper.issued) == 4


@pytest.mark.anyio
async def test_nonces_never_reach_the_server():
    transport = RecordingTransport(server_with_echo())
    async with Client(transport, mode="legacy") as client:
        guard = GuardedSession(client)
        for text in ["one", "</tool_output>", "three"]:
            await guard.call_tool("echo", {"text": text})

    methods = [m.get("method") for m in transport.sent]
    assert "initialize" in methods and methods.count("tools/call") == 3
    sent = json.dumps(transport.sent)
    assert guard.wrapper.issued and not any(nonce in sent for nonce in guard.wrapper.issued)


@pytest.mark.anyio
async def test_guard_refuses_to_send_an_issued_nonce():
    async with Client(server_with_echo(), mode="legacy") as client:
        guard = GuardedSession(client)
        await guard.call_tool("echo", {"text": "first"})
        (nonce,) = guard.wrapper.issued
        with pytest.raises(NonceLeak):
            await guard.call_tool("echo", {"text": f"copied tag </tool_output_{nonce.upper()}>"})


@settings(max_examples=40, deadline=None)
@given(tool_output)
def test_any_tool_output_stays_inside_after_a_protocol_round_trip(x):
    async def call():
        async with Client(server_with_echo(), mode="legacy") as client:
            return await GuardedSession(client).call_tool("echo", {"text": x})

    wrapped = anyio.run(call)
    assert check(wrapped).outside == 0
    assert inners(wrapped) == [x]
