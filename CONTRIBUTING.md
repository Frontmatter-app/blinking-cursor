# Contributing to Blinking Cursor

Thank you for your interest in contributing to Blinking Cursor!

## Setup

Requires Python 3.11+ and [`uv`](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/Frontmatter-app/blinking-cursor.git
cd blinking-cursor
uv sync --dev
uv run blinking-cursor-dev
```

## Architecture

Blinking Cursor keeps core book storage (`blinking_cursor/core/`) and UI (`blinking_cursor/ui/`) minimal and decoupled. Every optional capability lives in `blinking_cursor/features/<name>/` as a removable `FeaturePlugin` communicating over `EventBus`.

## Guidelines

- Keep the interface quiet, tactile, and free of permanent chrome or AI features.
- Add or update unit/UI tests in `tests/` for every change.
- Keep all 7 locale catalogs in `blinking_cursor/locales/` at 100% key parity.
- Run checks before opening a pull request:

```bash
uv run pytest
uv run ruff check blinking_cursor tests scripts
```
