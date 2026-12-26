"""The mark a cold read (cold_read.py) leaves in a page: one `<meta name="cold-read">` line that names the content it
was made on, so a page changed since carries none that holds, and one copied to another host keeps its own.
Only the standard library, since the session page's hooks read it."""

import hashlib
import re

META = re.compile(r'<meta name="cold-read" content="([0-9a-f]{16}) ([^"]*)">\n?')
# What opens a page, up to its head: a mark before the doctype would put the page in quirks mode.
OPENING = re.compile(r"\s*(<!doctype[^>]*>)?(\s|<!--.*?-->)*(<html(\s[^>]*)?>)?\s*(<head(\s[^>]*)?>)?", re.I | re.S)


def digest(page: str) -> str:
    """The page's content, short of the mark."""
    return hashlib.sha256(META.sub("", page).encode()).hexdigest()[:16]


def read_as(page: str) -> str | None:
    """What the mark says of the page as it stands: `read`, or `unread: <why>`. None where no cold read was made of it."""
    mark = META.search(page)
    return mark[2] if mark and mark[1] == digest(page) else None


def marked(page: str, verdict: str) -> str:
    """The page with its mark, in place of any it had."""
    bare = META.sub("", page)
    line = f'<meta name="cold-read" content="{digest(bare)} {re.sub(r"[^\w .,:;()/-]", " ", verdict)}">\n'
    at = OPENING.match(bare).end()
    return bare[:at] + line + bare[at:]
