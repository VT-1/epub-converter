# FB2 → EPUB Batch Converter

A lightweight tool (HTML + JS) to convert **FB2** ebooks into **EPUB**.
Everything runs client-side in the browser — fast, private, no installs,
no servers. 🚀

> **This is a fork** of [AlekseyFadeev/epub-converter](https://github.com/AlekseyFadeev/epub-converter)
> adding a **batch mode**: whole folders (with subfolders) or a zip archive →
> a single zip of EPUBs mirroring the input folder structure.

🌐 [Русская версия](README.md)

👉 **Try it online:**
- [**Batch converter — folder/zip → zip**](https://VT-1.github.io/epub-converter/batch.html) ← the new page of this fork
- [Original single-file converter](https://AlekseyFadeev.github.io/epub-converter/converter.html)
- [Single-file converter (fork)](https://VT-1.github.io/epub-converter/converter.html)

⭐ If you find this project useful, please give it a star — it helps others discover it!

## Features
- Convert FB2 → EPUB instantly
- **Batch mode**: drop a folder (recursively), a zip archive, or multiple
  .fb2/.xml files — get one zip back with the same folder structure
- **Repair of damaged FB2**: 64K NUL holes, truncated tails, missing
  `<body>`/prolog, unbalanced nesting — the file is converted and marked
  "repaired"
- **Three-group report**: ✓ converted / ↻ repaired / ✗ failed — in both the
  web UI and the CLI
- 100% local — your books never leave your computer
- No installs, no dependencies, no backend; works offline — just open the
  HTML file

## Usage

### Single file
1. Open the [GitHub Pages version](https://AlekseyFadeev.github.io/epub-converter/converter.html)
   **or** download `converter.html` and open it in your browser.
2. Drop an FB2 file, click **Convert to EPUB** — that's it!

### Batch mode
1. Open [`batch.html`](https://VT-1.github.io/epub-converter/batch.html)
   **or** open the local `batch.html` file in your browser.
2. Drag a **folder** (with subfolders), a **.zip** archive, or pick several
   **.fb2/.xml** files (the «📁 Выбрать папку» / «📄 Файлы / zip» buttons).
3. Click **Скачать ZIP** — the archive mirrors the input structure; EPUB
   filenames come from `<book-title>` (Cyrillic preserved).
4. Damaged files are repaired and marked "repaired"; hopeless ones land in
   "failed" — the batch never aborts.

### CLI (no browser)
`fb2_batch_convert.py` — Python 3, stdlib only, no dependencies:

```bash
# folder (recursively) → <name>_epub.zip next to it
python3 fb2_batch_convert.py ~/books

# zip archive, explicit output
python3 fb2_batch_convert.py books.zip -o result.zip
```

Options: `-o` — output path; `--keep-structure` — keep a single root folder
of the input zip; `--include-fb2` — also include the sources next to the
EPUBs. Exit code 1 if some files failed to convert.

## Batch version: differences from the original
- EPUB names come from `<book-title>` via a slugify that **preserves
  Unicode letters** (in `converter.html` `\w` is ASCII-only, so Cyrillic
  titles collapsed to `book`).
- **Damaged FB2 are repaired instead of skipped**: byte-level NUL strip
  (64 KiB write-failure holes), truncated tails, missing `<body>`/prolog,
  unbalanced nesting (a closer first closes the openers "above" it), C0
  control chars; encoding fallback by minimal U+FFFD count (declared →
  utf-8 → cp1251 → koi8-r → iso-8859-5) trusting the declared encoding at
  ≤0.5% U+FFFD; title from the filename when `<book-title>` is missing.
  Files converted after repair are marked "repaired".
- **Three-group report**: ✓ converted / ↻ repaired / ✗ failed — the web UI
  and the CLI print the same.
- If a zip has exactly one root folder and no files in the root, it is
  dropped (its content becomes the root of the structure).
- The conversion logic (sections→chapters, `<binary>`→images, EPUB 3 nav/
  content.opf, mimetype STORED first) is 1:1 with `converter.html`.

## Development
This project is a self-contained HTML + JS file — tweak or extend it
directly, no build process.

## Contributing
Pull requests, issues, and suggestions are welcome — fork and adapt freely.

## License
[MIT](./LICENSE) — free to use, share, and modify.

---
*The batch mode (`batch.html`) and the CLI script (`fb2_batch_convert.py`)
are AI-assisted additions to the fork (Hermes Agent); the original
`converter.html` is the work of AlekseyFadeev.*