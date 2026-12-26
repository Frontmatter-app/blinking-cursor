<p align="center">
  <img src="assets/icons/blinking-cursor-128.png" alt="Blinking Cursor" width="96" />
</p>

<h1 align="center">Blinking Cursor</h1>

<p align="center">
  <em>Every great book starts from a blinking cursor…</em>
</p>

<p align="center">
  <img src="docs/images/front.png" alt="Blinking Cursor open book" width="840" />
</p>

Go from staring at a blinking cursor to writing in seconds—and to a finished book with print-ready layouts in minutes.

## Features

- **Physical Bookshelf & Book Designer**: Wooden shelves, hover-to-front covers, drag-and-drop shelf ordering, named shelf collections, shelf search, book duplication, and custom Front, Back, Spine, and Interior typography design.

<p align="center">
  <img src="docs/images/shelf.png" alt="Blinking Cursor wooden bookshelf" width="840" />
</p>

- **No AI**: No AI now, not ever—just you, your keyboard, and your ideas.
- **Tactile Writing Tools**: Flipping two-page spreads, side-by-side Story Bible reference cards, outline & page sorter, snapshots with diff & restore, offline spellcheck that knows your character names, writing goals & sprint timer, and gentle foley soundscapes.
- **Import & Publishing Exports**: Import `.md`, `.txt`, and `.docx` books; export to **EPUB 3**, **print-ready PDF** (with mirrored binding gutters and automatic pagination), **wraparound print cover PDF**, **Word (`.docx`)**, **HTML**, and **Markdown**.
- **Multilingual**: Full UI and typographic support for English, Français, Español, Deutsch, Português, 日本語, and العربية (RTL).
- **Sync-Friendly**: Atomic plain-file storage with a configurable Library Folder (iCloud, Dropbox, Syncthing, or Git).

## Development

```bash
uv run blinking-cursor      # Launch the app
uv run blinking-cursor-dev  # Launch with live hot-reload
uv run pytest               # Run the test suite
uv run ruff check .         # Lint
uv run --extra build python scripts/build_release.py  # Build native app bundle
```

## Contributing & License

See [CONTRIBUTING.md](CONTRIBUTING.md) and [CHANGELOG.md](CHANGELOG.md). Licensed under the [MIT License](LICENSE).
