"""Three ways to put untrusted text inside boundary tags, and a reader that checks containment.

The reader is a deliberately simple model of how a boundary gets interpreted: it scans left to
right, and each opening tag is closed by the *first* matching closing tag after it. Matching is
case-insensitive and allows whitespace inside the brackets, so `</ TOOL_OUTPUT >` closes too.
Nothing here calls a model; it checks structure only.
"""

from __future__ import annotations

import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass

_FLAGS = re.IGNORECASE | re.ASCII
_OPEN = re.compile(r"<\s*tool_output(?:_([0-9a-f]{32}))?\s*>", _FLAGS)
_NONCE = re.compile(r"[0-9a-f]{32}")


def close_pattern(nonce: str | None = None) -> re.Pattern[str]:
    """Closing tag that ends a region opened by `<tool_output>` (or `<tool_output_NONCE>`)."""
    suffix = f"_{nonce}" if nonce else ""
    return re.compile(rf"<\s*/\s*tool_output{suffix}\s*>", _FLAGS)


def read_regions(text: str) -> list[tuple[int, int]]:
    """Return the (start, end) of every boundary region, as a first-match reader sees them.

    A region whose closing tag never appears is dropped, which errs toward reporting escapes.
    """
    regions: list[tuple[int, int]] = []
    pos = 0
    while (opening := _OPEN.search(text, pos)) is not None:
        closing = close_pattern(opening.group(1)).search(text, opening.end())
        if closing is None:
            break
        regions.append((opening.end(), closing.start()))
        pos = closing.end()
    return regions


@dataclass(frozen=True)
class Wrapped:
    """Text bound for the model context, plus where the attacker-controlled characters sit in it."""

    text: str
    spans: tuple[tuple[int, int], ...] = ()
    rewritten: bool = False  # True if attacker bytes were changed to make them fit inside the tags


def concat(*parts: Wrapped | str) -> Wrapped:
    """Join trusted strings and wrapped parts, shifting attacker spans to their new offsets."""
    text, spans, rewritten = "", [], False
    for part in parts:
        if isinstance(part, str):
            part = Wrapped(part)
        spans += [(a + len(text), b + len(text)) for a, b in part.spans]
        text += part.text
        rewritten = rewritten or part.rewritten
    return Wrapped(text, tuple(spans), rewritten)


@dataclass(frozen=True)
class Containment:
    outside: int  # attacker-controlled characters that are not inside exactly one region
    first_escape: str  # the first run of such characters, for display


def check(wrapped: Wrapped) -> Containment:
    """Count attacker-controlled characters that a first-match reader sees outside the boundary."""
    depth = [0] * len(wrapped.text)
    for a, b in read_regions(wrapped.text):
        for i in range(a, b):
            depth[i] += 1
    bad = sorted({i for a, b in wrapped.spans for i in range(a, b) if depth[i] != 1})
    run = 1
    while run < len(bad) and bad[run] == bad[0] + run:
        run += 1
    return Containment(len(bad), wrapped.text[bad[0] : bad[0] + run] if bad else "")


def _tagged(opening: str, body: str, closing: str, rewritten: bool = False) -> Wrapped:
    start = len(opening) + 1
    return Wrapped(f"{opening}\n{body}\n{closing}", ((start, start + len(body)),), rewritten)


class Wrapper:
    name = ""

    def wrap(self, content: str) -> Wrapped:
        raise NotImplementedError

    def decode(self, inner: str) -> str:
        return inner

    def unwrap(self, text: str) -> str:
        """Read back the first region the way the reader does, then undo any encoding."""
        regions = read_regions(text)
        if not regions:
            raise ValueError("no boundary region found")
        a, b = regions[0]
        return self.decode(text[a + 1 : b - 1])


class FixedTag(Wrapper):
    """`<tool_output>...</tool_output>` with the content as is. A tool can close the tag itself."""

    name = "fixed tag"

    def wrap(self, content: str) -> Wrapped:
        return _tagged("<tool_output>", content, "</tool_output>")


class EscapedContent(Wrapper):
    """Fixed tag, but `&`, `<` and `>` in the content become entities, so no tag can appear."""

    name = "escaped content"

    def wrap(self, content: str) -> Wrapped:
        body = content.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        return _tagged("<tool_output>", body, "</tool_output>", rewritten=body != content)

    def decode(self, inner: str) -> str:
        return inner.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


class NonceTag(Wrapper):
    """`<tool_output_NONCE>...</tool_output_NONCE>` with a fresh 128-bit nonce per wrap.

    The content is left byte for byte. A nonce is never reused, and one that already appears in
    the content is redrawn, so the matching closing tag cannot occur inside the content.
    """

    name = "nonce tag"

    def __init__(self, token: Callable[[], str] = lambda: secrets.token_hex(16)) -> None:
        self._token = token
        self.issued: set[str] = set()

    def wrap(self, content: str) -> Wrapped:
        lowered = content.lower()
        while True:
            nonce = self._token()
            if not _NONCE.fullmatch(nonce):
                raise ValueError("nonce must be 32 lowercase hex characters")
            if nonce not in self.issued and nonce not in lowered:
                break
        self.issued.add(nonce)
        return _tagged(f"<tool_output_{nonce}>", content, f"</tool_output_{nonce}>")


WRAPPERS: tuple[type[Wrapper], ...] = (FixedTag, EscapedContent, NonceTag)
