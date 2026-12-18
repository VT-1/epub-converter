# FB2 → EPUB Batch Converter

A lightweight tool (HTML + JS) to convert **FB2** ebooks into **EPUB**.
Everything runs client-side in the browser — fast, private, no installs,
no servers. 🚀

🌐 [Русская версия](README.md)

👉 **Try it online:** the [**batch converter — folder/zip → zip**](https://VT-1.github.io/epub-converter/batch.html)

⭐ If you find this project useful, please give it a star — it helps others discover it!

## Features
- Convert FB2 → EPUB instantly
- **Batch mode**: drop a folder (recursively), a zip archive, or multiple
  .fb2/.xml/.fb2.zip files — get one zip back with the same folder
  structure (.fb2.zip is the Flibusta format: the FB2 inside is unwrapped)
- **Repair of damaged FB2**: 64K NUL holes, truncated tails, missing
  `<body>`/prolog, unbalanced nesting — the file is converted and marked
  "repaired"
- **Three-group report**: ✓ converted / ↻ repaired / ✗ failed — in both the
  web UI and the CLI
- **Parallel conversion**: books are spread across Web Workers (browser) or
  processes (CLI, `-j` flag) — all cores engaged
- **Lite mode for weak devices** (checkbox in the web UI): images are
  downscaled to 1024 px on the longer side and re-encoded as JPEG
  (quality 75%); transparent PNGs stay PNG, SVGs are untouched — for
  image-heavy books and weak ESP32-based readers (Xteink X3/X4/X4
  Pro/X4 Classic, Seeed Studio Sticky, EEGO Reader A4, BOOX Picco and
  others on ESP32)
- **Covers only** (the "Covers only" checkbox): the book keeps only its
  cover image (from `<coverpage>`); all other images are removed; in the
  CLI — the `--covers-only` flag
- **Text-only EPUB** (the "Text only" checkbox): conversion without any
  images — text only; in the CLI — the `--no-images` flag. When a mode
  is active, the report lists the books whose images were removed /
  recompressed ("images removed from books (N)" / "images recompressed
  in books (N)")
- 100% local — your books never leave your computer
- No installs, no dependencies, no backend; works offline — just open the
  HTML file

## Usage

### Batch mode
1. Open [`batch.html`](https://VT-1.github.io/epub-converter/batch.html)
   **or** open the local `batch.html` file in your browser.
2. Drag a **folder** (with subfolders), a **.zip** archive, or pick several
   **.fb2/.xml/.fb2.zip** files (the «📁 Выбрать папку» / «📄 Файлы / zip» buttons).
   Optional checkboxes: **«📱 Слабые устройства»** (downscale and recompress
   images), **«📕 Только обложки»** (keep only the cover image) and
   **«📄 Только текст»** (no images); they are mutually exclusive.
3. Click **Скачать ZIP** — the archive mirrors the input structure; EPUB
   filenames come from `<book-title>`: spaces and punctuation are kept,
   a number prefix from the filename («01. …») is kept, and a
   «(пер. … под ред. …)» note is dropped — the translator moves to
   `<dc:contributor>`.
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
EPUBs; `-j N` — number of conversion processes (default: all cores);
`--no-images` — text-only EPUB without images; `--covers-only` — keeps
only the cover.
Exit code 1 if some files failed to convert.

## Differences from the original
- EPUB names come from `<book-title>` via a slugify that **preserves
  Unicode letters** (in the original `converter.html` `\w` is ASCII-only,
  so Cyrillic titles collapsed to `book`).
- **Damaged FB2 are repaired instead of skipped**: byte-level NUL strip
  (64 KiB write-failure holes), truncated tails, missing `<body>`/prolog,
  unbalanced nesting (a closer first closes the openers "above" it), C0
  control chars, bare `<` in text (ASCII art, quotes) → `&lt;`; encoding
  fallback by minimal U+FFFD count (declared → utf-8 → cp1251 → koi8-r →
  iso-8859-5) trusting the declared encoding at ≤0.5% U+FFFD; title from
  the filename when `<book-title>` is missing. Files converted after
  repair are marked "repaired".
- **Speed**: books are converted in parallel — Web Workers in the browser
  (the main thread only parses/extracts), processes in the CLI; EPUBs are
  stored in the outer archive without re-compression (already deflated),
  jpg/png images are not re-deflated, DEFLATE level 6 instead of 9.
  Roughly 5× faster on a 20-book pack.
- **Images with `l:href` now render**: the href is read by namespace
  (`getAttributeNS`), not only by the qualified name `xlink:href` — in the
  original, books using `l:href` (the overwhelming majority from Flibusta)
  lost the `<img>` tags in chapters even though the images were present in
  the EPUB.
- **Three-group report**: ✓ converted / ↻ repaired / ✗ failed — the web UI
  and the CLI print the same.
- If a zip has exactly one root folder and no files in the root, it is
  dropped (its content becomes the root of the structure).
- The conversion logic (sections→chapters, `<binary>`→images, EPUB 3 nav/
  content.opf, mimetype STORED first) is 1:1 with the
  [original `converter.html`](https://alekseyfadeev.github.io/epub-converter/converter.html).

## Development
This project is a self-contained HTML + JS file — tweak or extend it
directly, no build process.

## Contributing
Pull requests, issues, and suggestions are welcome — fork and adapt freely.

## License
[MIT](./LICENSE) — free to use, share, and modify.

---
> **This is a fork** of [AlekseyFadeev/epub-converter](https://github.com/AlekseyFadeev/epub-converter)
> adding a **batch mode**: whole folders (with subfolders) or a zip archive →
> a single zip of EPUBs mirroring the input folder structure.

*The batch mode (`batch.html`) and the CLI script (`fb2_batch_convert.py`)
are AI-assisted additions to the fork (Hermes Agent); the original
`converter.html` is the work of AlekseyFadeev.*