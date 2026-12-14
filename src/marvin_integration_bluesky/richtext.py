"""Text handling for Bluesky posts: grapheme counting and rich-text facets.

Bluesky limits a post to 300 *graphemes* (what a person sees as one character: a flag, a family emoji and an "e" plus an
accent are one each), and addresses a link or mention inside the text by **UTF-8 byte offsets**, not character positions.
Both are easy to get wrong with Python's code-point indexing, so they live here, small and tested.
"""

from __future__ import annotations

import re
from collections.abc import Callable

import regex  # implements UAX #29 extended grapheme clusters (\X)

LINK_FEATURE = "app.bsky.richtext.facet#link"
MENTION_FEATURE = "app.bsky.richtext.facet#mention"


def grapheme_count(text: str) -> int:
    """How many characters Bluesky counts in ``text``."""
    return len(regex.findall(r"\X", text))


_URL = re.compile(r"(?<![\w@])https?://[^\s<>]+", re.IGNORECASE)
_CLOSERS = {")": "(", "]": "[", "}": "{"}
_TRAILING = ".,;:!?'\"…"
_MENTION = re.compile(r"(?<![\w@/.:\-])@((?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)")


def _trim_url(url: str) -> str:
    """Drop the sentence punctuation a URL picks up at the end of a sentence, and a closing bracket that has no opener in it."""
    while url:
        last = url[-1]
        if last in _TRAILING or (last in _CLOSERS and url.count(last) > url.count(_CLOSERS[last])):
            url = url[:-1]
        else:
            break
    return url


def find_links(text: str) -> list[tuple[int, int, str]]:
    """``(start, end, url)`` in character offsets for each http(s) link in ``text`` that has a host with a dot."""
    found = []
    for m in _URL.finditer(text):
        url = _trim_url(m.group(0))
        host = re.sub(r"^https?://", "", url, flags=re.IGNORECASE).split("/", 1)[0].split("?", 1)[0].split("#", 1)[0].rsplit("@", 1)[-1]
        if "." in host.split(":", 1)[0].strip("."):
            found.append((m.start(), m.start() + len(url), url))
    return found


def find_mentions(text: str, taken: list[tuple[int, int, str]] | None = None) -> list[tuple[int, int, str]]:
    """``(start, end, handle)`` for each ``@handle.example`` in ``text``, skipping anything inside a link (``https://x.com/@a.b``)."""
    spans = [(s, e) for s, e, _ in (taken or [])]
    return [(m.start(), m.end(), m.group(1).lower()) for m in _MENTION.finditer(text) if not any(s <= m.start() < e for s, e in spans)]


def build_facets(text: str, resolve_handle: Callable[[str], str | None] | None = None) -> tuple[list[dict], list[str]]:
    """The ``app.bsky.richtext.facet`` list for ``text`` and notes about what was skipped.

    Links become ``#link`` facets. Mentions become ``#mention`` facets only when ``resolve_handle`` maps the handle to a DID;
    otherwise the text stays as typed and a note says so. Offsets are UTF-8 byte offsets, as the lexicon requires.
    """
    links = find_links(text)
    facets: list[tuple[int, dict]] = []
    notes: list[str] = []

    def span(start: int, end: int) -> dict:
        return {"byteStart": len(text[:start].encode("utf-8")), "byteEnd": len(text[:end].encode("utf-8"))}

    for start, end, url in links:
        facets.append((start, {"index": span(start, end), "features": [{"$type": LINK_FEATURE, "uri": url}]}))
    for start, end, handle in find_mentions(text, links):
        did = resolve_handle(handle) if resolve_handle else None
        if did:
            facets.append((start, {"index": span(start, end), "features": [{"$type": MENTION_FEATURE, "did": did}]}))
        else:
            notes.append(f"@{handle} was left as plain text: the handle could not be resolved to an account.")
    return [f for _, f in sorted(facets, key=lambda p: p[0])], notes
