"""Keep the assistant's chat replies plain.

Job links live on the job cards under the reply, so the reply itself carries no
URLs, and no bold or heading markup that makes it look noisy.
"""

from __future__ import annotations

import re

_MD_LINK = re.compile(r"\[([^\]]+)\]\((?:https?://|www\.)[^)]*\)")
_BARE_URL = re.compile(r"\(?<?(?:https?://|www\.)[^\s<>()]+>?\)?")
_EMPHASIS = re.compile(r"(\*\*|__)(.+?)\1")
_HEADING = re.compile(r"(?m)^\s{0,3}#{1,6}\s+")
_RULE = re.compile(r"(?m)^\s*([-*_])(\s*\1){2,}\s*$")
_EMPTY_BULLET = re.compile(r"(?m)^\s*[-*]\s*[:,.]?\s*$")
_SPACES = re.compile(r"[ \t]{2,}")
_BLANKS = re.compile(r"\n{3,}")


def plain_reply(text: str) -> str:
    """The reply without links, URLs, bold markers, headings or rules."""
    if not text:
        return text
    out = _MD_LINK.sub(r"\1", text)
    out = _BARE_URL.sub("", out)
    out = _EMPHASIS.sub(r"\2", out)
    out = _HEADING.sub("", out)
    out = _RULE.sub("", out)
    out = _EMPTY_BULLET.sub("", out)
    out = re.sub(r"\s+([.,;:])", r"\1", out)  # "see job ." -> "see job."
    out = "\n".join(_SPACES.sub(" ", line).rstrip() for line in out.splitlines())
    return _BLANKS.sub("\n\n", out).strip()
