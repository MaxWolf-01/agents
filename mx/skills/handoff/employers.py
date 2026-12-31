"""What is of the user's work for an employer, by what the user declares and not by a model's reading.

`~/.config/container-hub/profiles.json`, the profiles `container-hub --help` describes, is where it is declared: a profile that
owns directories (`paths`) is an employer's, unless it is the default, which is the user's own. What is run in one of its
directories is the employer's, and so is a text that names a path in one of them or holds one of its `words`, which
are its name alone where it lists none.
Its account says less, since the user's own work may run there too: `ran_at` counts it, and a caller that has more to go by asks `owns`.
A user whose employer's profile has an everyday name, such as "work", therefore lists the words themselves.
"""

import json
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

PROFILES = Path.home() / ".config" / "container-hub" / "profiles.json"
WORK = Path.home() / "work"  # an employer's whether a profile owns it or not


@dataclass(frozen=True)
class Employer:
    account: Path
    places: tuple[Path, ...]
    words: tuple[str, ...]


def employers() -> list[Employer]:
    """Raises ValueError where the profiles cannot be read, since nothing can then be told to be nobody's."""
    try:
        declared = json.loads(PROFILES.read_text())
        return [Employer(at(p["dir"]), tuple(map(at, p["paths"])), tuple(p.get("words", [name])))
                for name, p in declared["profiles"].items() if p.get("paths") and name != declared.get("default")]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise ValueError(f"{PROFILES} does not say which profiles are an employer's: {e!r}") from e


def owns(them: list[Employer], path: str | Path) -> bool:
    """Whether the path is in a directory of an employer's."""
    return any(at(path).is_relative_to(place) for place in (at(WORK), *(place for one in them for place in one.places)))


def ran_at(them: list[Employer], account: Path, opened: str) -> str:
    """What says that a session on `account` that opened in the directory `opened`, empty where none is known, ran at an
    employer's; empty where nothing does."""
    if any(at(account) == one.account for one in them):
        return "its session ran on the employer's account"
    return f"its session ran in {opened}" if opened and owns(them, opened) else ""


def named(them: list[Employer], paths: Iterable[str], texts: list[str]) -> str:
    """What of an employer's the texts, which name `paths`, hold; empty where nothing is."""
    if inside := next((path for path in paths if owns(them, path)), ""):
        return f"it names {inside}"
    said = (word for one in them for word in one.words if any(re.search(rf"(?<![^\W_]){re.escape(word)}", text, re.I) for text in texts))
    return f"it says \"{word}\"" if (word := next(said, "")) else ""


def at(path: str | Path) -> Path:
    """The path without its links, whatever it holds."""
    try:
        return Path(os.path.realpath(os.path.expanduser(path)))
    except ValueError:  # it holds what no path can
        return Path(path)
