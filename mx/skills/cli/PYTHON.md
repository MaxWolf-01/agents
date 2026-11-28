# Python CLIs: tyro

All Python CLI scripts use tyro for argument parsing, never argparse, click, or fire.

Standalone scripts declare tyro and their other dependencies as PEP 723 inline metadata, so `uv run` runs them without project setup. A script inside a project whose pyproject.toml already depends on tyro needs none.

## PEP 723 Inline Dependencies

```python
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro"]
# ///
```

When converting an existing script, list every third-party package its imports need in `dependencies` and leave its code as it is: moving its parsing to tyro is a change of its own.

### Shebang for PEP 723 scripts

**Always use `--script`** when the shebang invokes `uv run` on a file with inline metadata:

```python
#!/usr/bin/env -S uv run --script --quiet
```

Without `--script`, uv ignores the inline metadata and falls back to project resolution; with no project, the shebang re-invokes `uv run` until it hits the 100-call recursion limit.

## Preferred Patterns

### Pattern 1: Simple Dataclass (default choice)

For scripts with a flat set of arguments (~5-30 flags).

```python
"""Process experiment data and generate reports.

Examples:

    uv run process.py --input data.csv --output report.html
    uv run process.py --input data.csv --format json --verbose
"""
from dataclasses import dataclass
from typing import Literal
import tyro

@dataclass
class Args:
    input: str
    """Path to the input data file."""
    output: str = "report.html"
    """Path to the output report."""
    format: Literal["html", "json", "csv"] = "html"
    """Output format."""
    verbose: bool = False
    """Enable verbose logging."""

if __name__ == "__main__":
    args = tyro.cli(Args, description=__doc__)
```

### Subcommands and nested configs

Subcommands, nested configs, positional or repeated args, a flag whose value is optional (`--image` or `--image FILE`), short aliases, the rest of `tyro.conf`: [PYTHON-PATTERNS.md](PYTHON-PATTERNS.md).

### Output flags

`--plain` and `--json` ([SKILL.md](SKILL.md)) are bool fields with defaults:

```python
plain: bool = False
"""Terse output: no bars, no unicode, no color. For piping to LLMs or scripts."""
json: bool = False
"""Emit JSON to stdout. Pipe to jq for filtering."""
```

A `--json` command's schema goes in the module docstring, before `Examples:`.

## Documenting --help

### Module Docstring → Program Description

The module docstring, passed as `description=__doc__`, becomes the top-level help text: a one-line summary, a blank line, details if needed, then an `Examples:` section of concrete invocations. Write `Examples:` with one colon; tyro prints reST's `::` literally.

```python
"""Stress test for the TTS synthesis pipeline.

Simulates concurrent users with realistic playback patterns.
Auth: set PROD_TEST_EMAIL/PROD_TEST_PASSWORD in .env, or pass --token.

Examples:

    uv run stress_test.py --users 5
    uv run stress_test.py --token TOKEN --users 10 --speed 2
"""
```

### Field Docstrings → Argument Help

Triple-quoted strings immediately after a dataclass field become its `--help` text.

```python
@dataclass
class Args:
    learning_rate: float = 3e-4
    """Learning rate for the optimizer. Values between 1e-5 and 1e-2 are typical."""
```

### Function-Based CLIs

For function signatures, use Google-style docstrings with an `Args:` section:

```python
def main(input_path: str, verbose: bool = False) -> None:
    """Process files.

    Args:
        input_path: Path to the input file.
        verbose: Enable verbose logging.
    """
```

## Gotchas

### Newlines in Docstrings

tyro collapses a single newline to a space. A blank line keeps a paragraph break, and a line starting with a non-alphabetic character (`-`, `*`, a digit) keeps its own line.

```python
# WRONG: renders as one line in --help
"""First line.
Second line."""

# RIGHT: preserved as separate lines
"""First line.

Second line."""

# RIGHT: bullet list preserved (lines start with -)
"""Choose a mode:
- fast: skip validation
- safe: full validation"""
```

### Booleans Need Defaults

A `bool` field without a default takes `--flag True` or `--flag False`, not a bare `--flag`. Give it a default to get the `--flag`/`--no-flag` toggle:

```python
# BAD: requires --verbose True / --verbose False
verbose: bool

# GOOD: --verbose enables, --no-verbose disables
verbose: bool = False
```

### Optional Args Display

`str | None = None` shows as `{None}|STR` in help. Override it with `tyro.conf.arg(metavar="VALUE")`, or give a string default instead of None where one makes sense.

### Comment Help Text Propagation

A comment block above consecutive fields becomes the help of all of them, not just the first. Separate field groups with blank lines, or use field docstrings.

```python
# BAD: this comment applies to BOTH fields
# Controls the learning rate
lr: float = 3e-4
weight_decay: float = 1e-2  # unintentionally gets "Controls the learning rate"

# GOOD: use field docstrings
lr: float = 3e-4
"""Controls the learning rate."""
weight_decay: float = 1e-2
"""L2 regularization coefficient."""
```

### `__post_init__` with `default=`

With `default=Config(...)` passed to `tyro.cli()`, `__post_init__` runs twice, once for the default and once for the parsed result. Keep it free of side effects, and compute derived fields as `@property`.

## Anti-Patterns

**String choices instead of Literal.** Type a choice as `Literal["a", "b"]`, not as `str` with the choices in its docstring: Literal gives type safety and completion, and tyro lists `{a,b}` in help.

**Multiple `tyro.cli()` calls with `return_unknown_args`.** Handing one call's leftovers to a second is fragile; parse once, into one nested dataclass.
