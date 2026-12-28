"""The hub tab's script: `page/*.ts` as one JavaScript module, which bun translates them to where it is, and which a release carries."""

import hashlib
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path

PAGE = Path(__file__).resolve().parent / "page"
RELEASED = "released.js"
"""In PAGE, the script as the last release translated it, its first line naming the sources it is of. A release commit alone writes it."""


class Script:
    def __init__(self, page: Path = PAGE, *, translate: Callable[[Path], bytes] | None = None):
        self.page, self.translate = page, translate or translated
        self.lock = threading.Lock()
        self.last: tuple[str, bytes] | None = None
        """The sources last asked for, by their digest, and the script served for them."""

    def read(self) -> bytes:
        """The script of the sources as they stand. Where they do not translate, said on stderr once, it is the one served last, else the
        last release's; with neither, OSError."""
        with self.lock:
            of = digest(self.page)
            if not self.last or self.last[0] != of:
                self.last = of, self.made(of)
            return self.last[1]

    def made(self, of: str) -> bytes:
        kept = self.page / RELEASED
        named, _, released = (kept.read_bytes() if kept.exists() else b"").partition(b"\n")
        if named == header(of):
            return released
        try:
            return self.translate(self.page)
        except OSError as e:
            instead = self.last[1] if self.last else released
            if not instead:
                raise
            print(f"the hub tab runs {'its script as last served' if self.last else 'the last release of its script'}: {e}", file=sys.stderr, flush=True)
            return instead


def sources(page: Path = PAGE) -> list[Path]:
    return sorted(p for p in page.glob("*.ts") if not p.name.endswith((".test.ts", ".d.ts")))


def digest(page: Path) -> str:
    of = hashlib.sha256()
    for path in sources(page):
        body = path.read_bytes()
        of.update(f"{path.name} {len(body)}\n".encode() + body)
    return of.hexdigest()


def header(of: str) -> bytes:
    return f"// translated from {of}".encode()


def found_bun(which: Callable[[str], str | None] = shutil.which, checkout: Path = PAGE.parents[2]) -> str | None:
    """bun on PATH, else the one a checkout installs for its tests."""
    own = checkout / "node_modules" / ".bin" / "bun"
    return which("bun") or (str(own) if own.exists() else None)


def translated(page: Path, find: Callable[[], str | None] = found_bun, run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> bytes:
    """OSError where there is no bun, or a source it cannot translate."""
    bun = find()
    if not bun:
        raise FileNotFoundError("no bun on PATH to translate mx/hub/page with; https://bun.sh installs it")
    ran = run([bun, "build", str(page / "main.ts"), "--target=browser", "--external=__TRELLIS__*"], capture_output=True, check=False)
    if ran.returncode:
        raise OSError(f"bun does not translate {page}: {ran.stderr.decode(errors='replace').strip()}")
    return ran.stdout


def release(page: Path = PAGE, translate: Callable[[Path], bytes] = translated) -> None:
    (page / RELEASED).write_bytes(header(digest(page)) + b"\n" + translate(page))
