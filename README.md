# FB2 -> EPUB Converter

A lightweight, single-file (HTML + JS) tool to convert **FB2** ebooks into **EPUB** format.
Runs fully client-side in your browser — fast, private, and easy to use. 🚀

> **Это форк** [AlekseyFadeev/epub-converter](https://github.com/AlekseyFadeev/epub-converter),
> добавлен **пакетный режим**: целые папки (с подпапками) или zip-архив → один
> zip-архив с EPUB, разложенными по той же структуре папок.
>
> **This is a fork** adding a **batch mode**: whole folders (with subfolders)
> or a zip archive → a single zip of EPUBs mirroring the input structure.

👉 **Try it online:**
- [Single-file converter (оригинал)](https://AlekseyFadeev.github.io/epub-converter/converter.html)
- [**Batch converter — folder/zip → zip**](https://VT-1.github.io/epub-converter/batch.html) ← новая страница этого форка
- [Single-file converter (форк)](https://VT-1.github.io/epub-converter/converter.html)

⭐ If you find this project useful, please give it a star — it helps others discover it!


## Features
- Convert FB2 → EPUB instantly
- Clean, simple UI in a single HTML file
- No installs, no dependencies, no backend
- 100% local — your books never leave your computer
- Use directly from [GitHub Pages](https://AlekseyFadeev.github.io/epub-converter/converter.html) or offline by opening the file locally
- **Batch mode**: drop a folder (recursively), a zip archive, or multiple
  .fb2/.xml files — get one zip back with the same folder structure
- **Repair of damaged FB2**: 64K NUL-дыры, обрезанные хвосты, потерянный
  `<body>`/пролог, mis-nesting — файл конвертируется и помечается
  «восстановлено»
- **Отчёт из трёх групп**: ✓ успешно / ↻ восстановлено / ✗ с ошибкой —
  в web-интерфейсе и CLI

## Usage

### Single file
1. Open the [GitHub Pages version](https://AlekseyFadeev.github.io/epub-converter/converter.html)
   **or** download and open `converter.html` in your browser.
2. Drop an FB2 file, click **Convert to EPUB**.That's it!

### Batch (пакетный режим)
1. Open [`batch.html`](https://VT-1.github.io/epub-converter/batch.html)
   **or** open the local `batch.html` file in your browser.
2. Drag a **folder** (with subfolders), a **.zip** archive, or select several
   **.fb2/.xml** files.
3. Click **Скачать ZIP** — the archive mirrors the input structure, EPUB
   filenames come from `<book-title>` (Cyrillic preserved).
4. Повреждённые файлы восстанавливаются и помечаются «восстановлено»;
   безнадёжные попадают в «с ошибкой» — партия не прерывается.

### CLI (без браузера)
`fb2_batch_convert.py` — Python 3, stdlib only, no dependencies:

```bash
# папка (рекурсивно) → <имя>_epub.zip рядом с ней
python3 fb2_batch_convert.py ~/books

# zip-архив, явный выход
python3 fb2_batch_convert.py books.zip -o result.zip
```

Опции: `-o` — путь архива; `--keep-structure` — не отбрасывать единственную
корневую папку входного зипа; `--include-fb2` — класть исходники рядом с EPUB.
Exit code 1, если часть файлов не сконвертировалась.

## Batch-версия: отличия от оригинала
- Имена EPUB строятся из `<book-title>` через slugify, **сохраняющим
  Unicode-буквы** (в `converter.html` `\w` — ASCII-only, и кириллические
  названия схлопывались в `book`).
- **Повреждённые FB2 чинятся (repair-пайплайн) вместо «пропустить»**:
  byte-level NUL-strip (дыры от сбоя записи 64 KiB), обрезанные хвосты,
  отсутствующие `<body>`/пролог, mis-nesting closers (закрывают открытые
  теги «сверху»), C0-контрольные; fallback кодировок по min-U+FFFD
  (declared → utf-8 → cp1251 → koi8-r → iso-8859-5) с доверием declared
  при ≤0.5% U+FFFD; заголовок из имени файла, если `<book-title>`
  отсутствует. Конвертированные после repair помечаются «восстановлено».
- **Отчёт из трёх групп**: ✓ успешно / ↻ восстановлено / ✗ с ошибкой —
  web и CLI печатают одинаково.
- Если в zip ровно одна корневая папка и файлов в корне нет — она
  отбрасывается (её содержимое становится корнем структуры).
- Логика конвертации (секции→главы, `<binary>`→изображения, EPUB 3 nav/
  content.opf, mimetype STORED первым) — 1:1 с `converter.html`.

## Development
This project is just one self-contained HTML + JS file.
You can tweak or extend it directly without a build process.

## Contributing
Pull requests, issues, and suggestions are welcome!
Feel free to fork and adapt.

## License
[MIT](./LICENSE) — free to use, share, and modify.

---
*Пакетный режим (`batch.html`) и CLI-скрипт (`fb2_batch_convert.py`) —
результат ИИ-доработки форка (Hermes Agent); оригинальный `converter.html` —
работа AlekseyFadeev.*