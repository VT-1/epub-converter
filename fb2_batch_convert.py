#!/usr/bin/env python3
"""
FB2 → EPUB batch converter.

Порт пакетного режима конвертера https://alekseyfadeev.github.io/epub-converter/
на Python (только stdlib). Логика ONE-TO-ONE с оригиналом (разбиение по
секциям, binary-изображения, EPUB 3 nav/content.opf), добавлен батч-режим:

  Вход:  папка (рекурсивно) или .zip-архив с .fb2/.xml/.fb2.zip файлами.
  Выход: zip-архив с .epub, разложенными по той же структуре папок.

Использование:
  fb2_batch_convert.py INPUT [-o OUTPUT.zip] [--keep-structure]
                        [--include-fb2] [-j N] [--no-images]

  INPUT            папка или zip с fb2/xml-книгами
  -o, --output     путь итогового архива (по умолчанию <вход>_epub.zip)
  --keep-structure если в zip ровно одна корневая папка, по умолчанию она
                   отбрасывается (её содержимое становится корнем);
                   с флагом структура сохраняется вместе с корневой папкой
  --include-fb2    класть в выходной zip и исходные .fb2 рядом с .epub
  -j, --jobs       число процессов конвертации (по умолчанию — все ядра)
  --no-images      текстовый EPUB: без изображений и обложек
"""

import argparse
import base64
import io
import os
import re
import sys
import tempfile
import uuid
import zipfile
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from xml.etree import ElementTree as ET

XLINK = "http://www.w3.org/1999/xlink"

STYLES_CSS = """@charset "UTF-8";
body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", "Noto Sans", "Liberation Sans", Arial, "Apple Color Emoji","Segoe UI Emoji","Segoe UI Symbol","Noto Color Emoji"; line-height: 1.6; padding: 1rem; }
h1,h2,h3 { line-height: 1.25; }
h1 { font-size: 1.6rem; margin: 1rem 0 .5rem; }
h2 { font-size: 1.4rem; margin: 1rem 0 .5rem; }
h3 { font-size: 1.2rem; margin: .8rem 0 .4rem; }
p { margin: .6rem 0; }
blockquote { margin: .8rem 1rem; padding-left: .8rem; border-left: 3px solid #ccc; }
.poem { margin: .8rem 0; }
.stanza { margin: .6rem 0; }
img { max-width: 100%; height: auto; }
hr { border: 0; border-top: 1px solid #ddd; margin: 1rem 0; }"""

# ---------------------------------------------------------------- XML helpers

def ln(tag):
    """Local name of an ElementTree tag (strips {namespace})."""
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def children(el, name):
    """Direct children with the given local name."""
    return [c for c in el if ln(c.tag) == name]


def descendants(el, name):
    """All descendants (any depth) with the given local name."""
    return [c for c in el.iter() if c is not el and ln(c.tag) == name]


def deep_text(el):
    """Visible concatenated text (аналог JS textContentDeep)."""
    return "".join(el.itertext())


def escape_xml(s):
    return (
        (s or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#39;")
    )


# ---------------------------------------------------------------- FB2 reading

def decode_fb2(raw: bytes) -> str:
    """Декларируемую кодировку sniff-им по ASCII-прологу (как в JS-оригинале);
    если lossless-декодирования нет — выбираем кодировку с минимумом U+FFFD.
    NUL-байты (64K-дыры от битых записей) вырезаются на уровне байтов: они
    ломают и XML, и sniff-кодировку."""
    raw = raw.replace(b"\x00", b"")
    head = raw[:1024].decode("ascii", errors="replace")
    m = re.search(r"encoding\s*=\s*[\"']([\w\-]+)[\"']", head, re.I)
    declared = m.group(1).lower() if m else None
    candidates = []
    if declared:
        candidates.append(declared)
    candidates += ["utf-8", "windows-1251", "koi8-r", "iso-8859-5"]
    best = None
    seen = set()
    for enc in candidates:
        if enc in seen:
            continue
        seen.add(enc)
        try:
            text = raw.decode(enc, errors="replace")
        except LookupError:
            continue
        bad = text.count("\ufffd")
        if bad == 0:
            return text.lstrip("\ufeff")
        # почти-чистая объявленная (<0.5% замен) — доверяем ей: иначе
        # плотная koi8/cp1251-карта целиком «съест» почти-валидный utf-8
        if declared and enc == declared and bad <= 0.005 * len(raw):
            return text.lstrip("\ufeff")
        if best is None or bad < best[0]:
            best = (bad, text)
    return best[1].lstrip("\ufeff") if best else ""


def book_bytes(path: Path) -> bytes:
    """Байты FB2: .fb2/.xml напрямую, .fb2.zip — первый .fb2/.xml внутри.

    Если совпадения по имени нет (7-Zip/Флибуста пишут cp866-имя без
    UTF-8-флага) — берём архив из одного файла, либо ищем FB2 по
    содержимому (<?xml / <FictionBook)."""
    if path.name.lower().endswith(".fb2.zip"):
        with zipfile.ZipFile(path) as zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
            for info in infos:
                n = info.filename.lower()
                if n.endswith(".fb2") or n.endswith(".xml"):
                    return zf.read(info)
            if len(infos) == 1:
                return zf.read(infos[0])
            for info in infos:
                data = zf.read(info)
                if b"<?xml" in data[:512] or b"<FictionBook" in data:
                    return data
        raise ValueError("в .fb2.zip нет ни одного .fb2/.xml файла")
    return path.read_bytes()


def read_fb2(path: Path) -> str:
    return decode_fb2(book_bytes(path))


# ---------------------------------------------------------------- repair

TAG_RE = re.compile(r"<(/?)([A-Za-z][\w:.\-]*)((?:\"[^\"]*\"|'[^']*'|[^>\"])*?)(/?)>")


def balance_repair(t: str) -> str:
    """Сиротские закрывающие теги выбрасываются, незакрытые закрываются в EOF,
    обрывок тега в хвосте отбрасывается (порт JS balanceRepair)."""
    stack, out, last = [], [], 0
    for m in TAG_RE.finditer(t):
        slash = m.group(1)
        name = m.group(2).lower()
        selfclose = m.group(4) == "/"
        if selfclose:
            continue
        out.append(t[last:m.start()])
        if slash:
            idx = next(
                (
                    i
                    for i in range(len(stack) - 1, -1, -1)
                    if stack[i][0] == name
                ),
                None,
            )
            if idx is not None:
                # mis-nesting: сначала закрыть открытые teги ПОДНами,
                # иначе они исчезнут молча и closer'ы «поедут»
                for _l, orig in reversed(stack[idx + 1:]):
                    out.append("</%s>" % orig)
                out.append(m.group(0))
                del stack[idx:]
            # сиротский closer — тег дропаем (текст выше уже сохранён)
        else:
            # храним оригинальный регистр: XML case-sensitive
            stack.append((name, m.group(2)))
            out.append(m.group(0))
        last = m.end()
    res = "".join(out) + t[last:]
    lt = res.rfind("<")
    if lt != -1 and ">" not in res[lt:]:
        res = res[:lt]
    for _lower, orig in reversed(stack):
        res += f"</{orig}>"
    return res


BARE_LT_TAG_RE = re.compile(
    r"<(?:!--.*?-->|![A-Za-z][^>]*|\?[\s\S]*?\?|"
    r"/?(?:[A-Za-z_:][\w:.-]*(?:\s+[A-Za-z_:][\w:.-]*\s*=\s*"
    r"(?:\"[^\"]*\"|'[^']*'))*\s*\/?)>)",
    re.S,
)


def escape_bare_lt(t: str):
    """«Голые» < в тексте → &lt;: тег может начинаться только с ASCII-буквы,
    /, ! или ?; всё остальное после < — текст (ASCII-арт, кавычки)."""
    if "<" not in t:
        return t
    out = []
    i = 0
    n = len(t)
    changed = False
    while i < n:
        j = t.find("<", i)
        if j < 0:
            out.append(t[i:])
            break
        out.append(t[i:j])
        m = BARE_LT_TAG_RE.match(t, j)
        if m:
            out.append(m.group(0))
            i = m.end()
        else:
            out.append("&lt;")
            changed = True
            i = j + 1
    return "".join(out) if changed else t


def repair_fb2(text: str):
    """Восстановление повреждённого FB2 → (исправленный_текст, восстановлено).

    1) NUL/BOM-паддинг; 2) XML-пролог; 3) корень+<body>, если <FictionBook>
    отсутствует; 4) балансировка тегов."""
    t = text.lstrip("\x00\ufeff")
    repaired = False
    # прочие C0-контрольные (кроме \t \n \r) — невалидны в XML 1.0
    t2 = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", t)
    if t2 != t:
        t = t2
        repaired = True
    # «голые» < в тексте → &lt;
    t3 = escape_bare_lt(t)
    if t3 != t:
        t = t3
        repaired = True
    if not re.match(r"\s*<\?xml", t):
        t = '<?xml version="1.0" encoding="UTF-8"?>\n' + t
        repaired = True
    if not re.search(r"<FictionBook[\s>]", t):
        # корень+<body> вставляются ПОСЛЕ пролога, не до него
        m = re.match(r"\s*<\?xml[^?]*\?>", t)
        pos = m.end() if m else 0
        t = (
            t[:pos]
            + '<FictionBook xmlns:l="http://www.w3.org/1999/xlink"'
              ' xmlns="http://www.gribuser.ru/xml/fictionbook/2.0"><body>'
            + t[pos:]
        )
        repaired = True
    fixed = balance_repair(t)
    return fixed, (repaired or fixed != t)


def mime_to_ext(mime: str) -> str:
    if not mime:
        return "jpg"
    for needle, ext in (
        ("jpeg", "jpg"), ("jpg", "jpg"), ("png", "png"),
        ("gif", "gif"), ("svg", "svg"), ("webp", "webp"),
    ):
        if needle in mime:
            return ext
    return "bin"


# ---------------------------------------------------------------- serialization

def serialize_inline(el, binaries):
    """Конвертация inline-тегов FB2 в XHTML (порт JS serializeInline).

    В ElementTree текст хранится в el.text / child.tail, а не как отдельные
    узлы — учитываем это явно."""
    if isinstance(el, str):
        return escape_xml(el)
    out = [escape_xml(el.text or "")]
    for child in el:
        out.append(serialize_inline(child, binaries))
        out.append(escape_xml(child.tail or ""))
    inner = "".join(out)
    tag = ln(el.tag)
    if tag == "emphasis":
        return f"<em>{inner}</em>"
    if tag == "strong":
        return f"<strong>{inner}</strong>"
    if tag == "code":
        return f"<code>{inner}</code>"
    if tag == "sub":
        return f"<sub>{inner}</sub>"
    if tag == "sup":
        return f"<sup>{inner}</sup>"
    if tag == "strikethrough":
        return f"<s>{inner}</s>"
    if tag == "a":
        href = el.get(f"{{{XLINK}}}href") or el.get("href") or ""
        if not href.startswith("#"):
            href = escape_xml(href)
        return f'<a href="{escape_xml(href)}">{inner or escape_xml(deep_text(el))}</a>'
    if tag == "image":
        href = (el.get(f"{{{XLINK}}}href") or "").lstrip("#")
        if href and href in binaries:
            ext = binaries[href]["ext"]
            return f'<img alt="" src="images/{href}.{ext}" />'
        return ""
    return inner  # неизвестные inline — сохраняем текст


def serialize_section(section, binaries):
    """Блочные теги FB2 → XHTML (порт JS serializeSectionToXHTML)."""
    html = []
    title_node = next((c for c in children(section, "title")), None)
    if title_node is not None:
        ps = descendants(title_node, "p")
        if ps:
            t = " ".join(serialize_inline(p, binaries) for p in ps)
        else:
            t = escape_xml(deep_text(title_node).strip())
        html.append(f"<h2>{t}</h2>")

    for node in section:
        tag = ln(node.tag)
        if tag == "title":
            continue
        if tag == "p":
            html.append(f"<p>{serialize_inline(node, binaries)}</p>")
        elif tag == "subtitle":
            html.append(f"<h3>{serialize_inline(node, binaries)}</h3>")
        elif tag == "epigraph":
            inner = "".join(
                serialize_inline(p, binaries) for p in descendants(node, "p")
            )
            html.append(f"<blockquote>{inner}</blockquote>")
        elif tag == "cite":
            inner = serialize_inline(node, binaries)
            html.append(f"<blockquote>{inner}</blockquote>")
        elif tag == "poem":
            html.append('<div class="poem">')
            ptitle = next((c for c in children(node, "title")), None)
            if ptitle is not None:
                html.append(f"<h3>{serialize_inline(ptitle, binaries)}</h3>")
            for st in children(node, "stanza"):
                html.append('<div class="stanza">')
                for v in children(st, "v"):
                    html.append(f"<div>{serialize_inline(v, binaries)}</div>")
                html.append("</div>")
            author = next((c for c in children(node, "text-author")), None)
            if author is not None:
                html.append(
                    f'<div class="text-right italic">'
                    f"{serialize_inline(author, binaries)}</div>"
                )
            html.append("</div>")
        elif tag == "empty-line":
            html.append("<hr />")
        elif tag == "image":
            href = (node.get(f"{{{XLINK}}}href") or "").lstrip("#")
            if href and href in binaries:
                ext = binaries[href]["ext"]
                html.append(f'<p><img alt="" src="images/{href}.{ext}" /></p>')
        elif tag == "section":
            html.append(serialize_section(node, binaries))
        else:
            html.append(f"<p>{serialize_inline(node, binaries)}</p>")
    return "".join(html) or "<p></p>"


# ---------------------------------------------------------------- FB2 → EPUB

_PAREN_RE = re.compile(r"\s*\(([^)]*)\)")
_TRANS_START_RE = re.compile(r"^(пер|перевод|под\s*ред)\b", re.I)
# Номер может быть составным: «7.1.», «1.2.3.» — \d{1,4} цепляет только
# первую часть, «.1» терялась («7.1. Книга» → «7. Книга»)
_NUM_PREFIX_RE = re.compile(r"^(\d{1,4}(?:\.\d+)*)[.)]")


def strip_translation_note(title):
    """Флибустовская приписка в <book-title>: «(пер. … под ред. …)».
    Убирается, если скобка начинается с «пер/перевод/под ред»."""
    t = (title or "").strip()
    out = _PAREN_RE.sub(
        lambda m: ""
        if _TRANS_START_RE.match(m.group(1).strip())
        else m.group(0),
        t,
    ).strip()
    return out or t


def slugify(s):
    # Пробелы и пунктуация сохраняются (решение 18.12.2026):
    # «01. Стража! Стража!.epub» вместо «01._Стража_Стража»;
    # срезаются лишь Windows-небезопасные; \s+ → один пробел; обрезка 80.
    # Без NFKD: «й» не разложилась бы на «и»+breve.
    s = re.sub(r'[/\\:*?"<>|]', "", s or "book")
    s = re.sub(r"\s+", " ", s).strip()[:80]
    return s or "book"


def with_number_prefix(src_stem, name):
    """Номер из имени файла («01. Стража…») сохраняется в EPUB-имени —
    порядок партии виден в библиотеке ридера."""
    m = _NUM_PREFIX_RE.match(src_stem or "")
    if not m or name.startswith(m.group(1)):
        return name
    return f"{m.group(1)}. {name}"


def collect_binaries(root, keep=None):
    """Бинари книги; keep — множество id, которые оставить (остальные
    пропускаются)."""
    binaries = {}
    for b in root.iter():
        bid = b.get("id")
        if ln(b.tag) == "binary" and bid:
            if keep is not None and bid not in keep:
                continue
            mime = (b.get("content-type") or "image/jpeg").lower()
            data = re.sub(r"\s+", "", b.text or "")
            binaries[bid] = {
                "mime": mime,
                "data": base64.b64decode(data),
                "ext": mime_to_ext(mime),
            }
    return binaries


def find_cover_id(root):
    """id бинаря обложки: <coverpage><image l:href="#…">; фолбэк —
    бинарь с именем, начинающимся на cover."""
    for el in root.iter():
        if ln(el.tag) == "coverpage":
            for c in el.iter():
                if ln(c.tag) == "image":
                    href = (
                        c.get("{http://www.w3.org/1999/xlink}href")
                        or c.get("href")
                        or ""
                    )
                    if href:
                        return href.lstrip("#")
            break
    for b in root.iter():
        bid = b.get("id")
        if ln(b.tag) == "binary" and bid and bid.lower().startswith("cover"):
            return bid
    return None


def extract_metadata(root, fallback_title=None):
    title_info = next((e for e in root.iter() if ln(e.tag) == "title-info"), None)
    title = fallback_title or "Untitled"
    author, lang, date = "Unknown Author", "en", ""
    translators = []
    if title_info is not None:
        bt = next((e for e in title_info.iter() if ln(e.tag) == "book-title"), None)
        if bt is not None and (bt.text or "").strip():
            # «(пер. … под ред. …)» — приписка Флибусты, в имя не идёт
            title = strip_translation_note(bt.text.strip())
        ae = next((e for e in children(title_info, "author")), None)
        if ae is not None:
            parts = []
            for sub in ("first-name", "middle-name", "last-name"):
                n = next((e for e in children(ae, sub)), None)
                if n is not None and (n.text or "").strip():
                    parts.append(n.text.strip())
            if parts:
                author = " ".join(parts)
        le = next(
            (e for e in title_info.iter() if ln(e.tag) in ("lang", "src-lang")),
            None,
        )
        if le is not None and (le.text or "").strip():
            lang = le.text.strip()
        de = next((e for e in children(title_info, "date")), None)
        if de is not None:
            date = de.get("value") or (de.text or "").strip()
        # <translator> — в dc:contributor: информация о переводчике
        # сохраняется, даже когда приписка «(пер. …)» убрана из заголовка
        for te in title_info.iter():
            if ln(te.tag) == "translator":
                parts = []
                for sub in ("first-name", "middle-name", "last-name"):
                    n = next((e for e in children(te, sub)), None)
                    if n is not None and (n.text or "").strip():
                        parts.append(n.text.strip())
                if parts:
                    translators.append(" ".join(parts))
    return {"title": title, "author": author, "lang": lang, "date": date,
            "translators": translators}


def extract_chapters(root, binaries):
    """Секции → главы (порт JS convertToEpub: body>section, fallback-логика)."""
    chapters = []
    pushed = set()  # id() — чтобы не дублировать вложенные секции

    def push(section):
        pushed.add(id(section))
        n = len(chapters) + 1
        title_node = next((c for c in children(section, "title")), None)
        chap_title = deep_text(title_node).strip() if title_node is not None else ""
        chapters.append({
            "id": f"ch{n}",
            "title": chap_title or f"Chapter {n}",
            "content": serialize_section(section, binaries),
        })

    bodies = [e for e in root.iter() if ln(e.tag) == "body"]
    if bodies:
        for body in bodies:
            sections = children(body, "section")
            if sections:
                for sec in sections:
                    if id(sec) not in pushed:
                        push(sec)
            elif id(body) not in pushed:
                push(body)
    else:
        for sec in root.iter():
            if ln(sec.tag) == "section" and id(sec) not in pushed:
                # пропускаем секции, вложенные в уже добавленную (иначе дубли)
                if any(a in pushed for a in _ancestors(root, sec)):
                    continue
                push(sec)
    return chapters


def _ancestors(root, target):
    """Id'ы истинных предков target (не visiting-порядок: preceding
    siblings + их поддерево не предки, а именно they съели «Главу 3»
    как «вложенную» после «Главы 2»)."""
    parents = {}
    stack = [root]
    while stack:
        cur = stack.pop()
        for c in cur:
            parents[id(c)] = id(cur)
            stack.append(c)
    chain = []
    cur = id(target)
    while cur in parents:
        cur = parents[cur]
        chain.append(cur)
    return chain


def wrap_as_xhtml(title, body_content, lang):
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="{escape_xml(lang)}" lang="{escape_xml(lang)}">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{escape_xml(title)}</title>
  <link rel="stylesheet" type="text/css" href="styles.css" />
</head>
<body>
  <h1>{escape_xml(title)}</h1>
  {body_content}
</body>
</html>"""


def build_nav_xhtml(book_title, chapters, lang):
    lis = "\n".join(
        f'<li><a href="chapter-{i + 1}.xhtml">{escape_xml(ch["title"])}</a></li>'
        for i, ch in enumerate(chapters)
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{escape_xml(lang)}" lang="{escape_xml(lang)}">
<head>
  <meta charset="UTF-8" />
  <title>Table of Contents</title>
  <link rel="stylesheet" type="text/css" href="styles.css" />
</head>
<body>
  <nav epub:type="toc" id="toc">
    <h2>{escape_xml(book_title)}</h2>
    <ol>
      {lis}
    </ol>
  </nav>
</body>
</html>"""


def build_content_opf(meta, manifest_items, spine_ids):
    uid = "urn:uuid:" + str(uuid.uuid4())
    lang = (meta["lang"] or "en").lower()
    manifest_xml = "\n      ".join(
        f'<item id="{escape_xml(it["id"])}" href="{escape_xml(it["href"])}"'
        f' media-type="{escape_xml(it["mediaType"])}"'
        + (f' properties="{escape_xml(it["properties"])}"' if it.get("properties") else "")
        + " />"
        for it in manifest_items
    )
    spine_xml = "\n      ".join(
        f'<itemref idref="{escape_xml(i)}" />' for i in spine_ids
    )
    modified = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    contributor_xml = "".join(
        f'\n    <dc:contributor>{escape_xml(t)}</dc:contributor>'
        for t in (meta.get("translators") or [])
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" unique-identifier="pub-id" version="3.0" xml:lang="{escape_xml(lang)}">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="pub-id">{escape_xml(uid)}</dc:identifier>
    <dc:title>{escape_xml(meta["title"] or "Untitled")}</dc:title>
    <dc:language>{escape_xml(lang)}</dc:language>
    <dc:creator>{escape_xml(meta["author"] or "Unknown Author")}</dc:creator>{contributor_xml}
    <dc:date>{escape_xml(meta["date"] or modified[:10])}</dc:date>
    <meta property="dcterms:modified">{modified}</meta>
  </metadata>
  <manifest>
      {manifest_xml}
  </manifest>
  <spine>
      {spine_xml}
  </spine>
</package>"""


def fb2_to_epub(fb2_path: Path, no_images=False, covers_only=False):
    """Конвертация одного FB2 в EPUB-байты → (bytes, repaired).
    no_images=True — текстовый EPUB без изображений;
    covers_only=True — остаётся лишь картинка обложки.
    Бросает ValueError при ошибке."""
    raw = book_bytes(fb2_path)
    text = decode_fb2(raw)
    # 64K NUL-дыра — повреждение источника: mark as repaired, даже если
    # XML после срезки NUL well-formed
    repaired = b"\x00" in raw
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        fixed, rep = repair_fb2(text)
        repaired = repaired or rep
        try:
            root = ET.fromstring(fixed)
        except ET.ParseError as e:
            raise ValueError(
                f"невалидный XML (и после восстановления): {e}"
            ) from e
    fallback_title = fb2_path.stem.replace("_", " ").strip() or "Untitled"
    meta = extract_metadata(root, fallback_title)
    # Обложка: <coverpage><image l:href>, фолбэк — бинарь cover*.
    # Нужна во всех режимах: в default попадает в EPUB как и другие
    # картинки, «только обложки» оставляет лишь её.
    cover_id = find_cover_id(root)
    if covers_only:
        binaries = collect_binaries(
            root, keep={cover_id} if cover_id else set()
        )
    else:
        binaries = {} if no_images else collect_binaries(root)
    chapters = extract_chapters(root, binaries)
    if not chapters:
        raise ValueError("в FB2 не найдено ни одной контент-секции")
    # Статистика отчёта: сколько картинок убрали режимы (--no-images /
    # --covers-only)
    total_images = sum(
        1 for b in root.iter() if ln(b.tag) == "binary" and b.get("id")
    )
    removed_images = (
        total_images if no_images else total_images - len(binaries)
    )

    lang = (meta["lang"] or "en").lower()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as epub:
        epub.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip",
                      compress_type=zipfile.ZIP_STORED)
        epub.writestr("META-INF/container.xml",
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<container version="1.0"\n'
            '  xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
            "  <rootfiles>\n"
            '    <rootfile full-path="OEBPS/content.opf"\n'
            '              media-type="application/oebps-package+xml" />\n'
            "  </rootfiles>\n"
            "</container>")
        epub.writestr("OEBPS/styles.css", STYLES_CSS)

        manifest = [{"id": "css", "href": "styles.css", "mediaType": "text/css"}]
        spine = []
        used_images = set()
        for idx, ch in enumerate(chapters):
            filename = f"chapter-{idx + 1}.xhtml"
            epub.writestr(f"OEBPS/{filename}",
                          wrap_as_xhtml(ch["title"], ch["content"], lang))
            manifest.append({"id": ch["id"], "href": filename,
                             "mediaType": "application/xhtml+xml"})
            spine.append(ch["id"])
            for m in re.finditer(r'src="images/([^"]+)"', ch["content"]):
                used_images.add(m.group(1))

        if not used_images:
            used_images = {f"{bid}.{b['ext']}" for bid, b in binaries.items()}
        # Обложка из <coverpage> — в EPUB всегда (как и другие картинки),
        # даже если ни одна секция на неё не ссылается
        if cover_id and cover_id in binaries:
            used_images.add(
                f"{cover_id}.{binaries[cover_id]['ext']}"
            )
        for name in sorted(used_images):
            if "." in name:
                bid, ext = name.rsplit(".", 1)
            else:
                bid, ext = name, binaries.get(name, {}).get("ext", "jpg")
            b = binaries.get(bid)
            if not b:
                continue
            # картинки обычно уже сжаты (jpg/png) — не пережимать; svg сжимаем
            img_name = f"OEBPS/images/{bid}.{ext}"
            if ext.lower() != "svg":
                zi = zipfile.ZipInfo(img_name)
                zi.compress_type = zipfile.ZIP_STORED
                epub.writestr(zi, b["data"])
            else:
                epub.writestr(img_name, b["data"])
            item = {"id": f"img_{bid}", "href": f"images/{bid}.{ext}",
                    "mediaType": b["mime"]}
            # Обложка (из <coverpage>) — properties="cover-image",
            # чтобы ридеры показывали её как обложку
            if bid == cover_id:
                item["properties"] = "cover-image"
            manifest.append(item)

        epub.writestr("OEBPS/nav.xhtml", build_nav_xhtml(meta["title"], chapters, lang))
        manifest.append({"id": "nav", "href": "nav.xhtml",
                         "mediaType": "application/xhtml+xml",
                         "properties": "nav"})
        epub.writestr("OEBPS/content.opf", build_content_opf(meta, manifest, spine))
    return buf.getvalue(), repaired, removed_images

# ---------------------------------------------------------------- batch driver

def find_books(base: Path):
    books = []
    for p in sorted(base.rglob("*")):
        if not p.is_file():
            continue
        s = p.suffix.lower()
        # .fb2.zip (формат Флибусты) — zip с одним FB2 внутри
        if s in (".fb2", ".xml") or (
            s == ".zip" and p.name.lower().endswith(".fb2.zip")
        ):
            books.append(p)
    return books


def _convert_one(book: Path, no_images=False, covers_only=False):
    """Воркер: одна книга → (book, data|None, repaired, removed, err)."""
    try:
        data, repaired, removed = fb2_to_epub(book, no_images, covers_only)
        return (book, data, repaired, removed, None)
    except Exception as e:  # noqa: BLE001
        return (book, None, False, 0, str(e))


def convert_batch(input_path: Path, output: Path, keep_structure=False,
                  include_fb2=False, jobs=None, no_images=False,
                  covers_only=False):
    tmp = None
    if input_path.is_dir():
        base = input_path
        root_name = input_path.name
    elif zipfile.is_zipfile(input_path):
        tmp = tempfile.TemporaryDirectory(prefix="fb2batch-")
        with zipfile.ZipFile(input_path) as zf:
            zf.extractall(tmp.name)
        base = Path(tmp.name)
        # если в архиве ровно одна корневая папка и нет файлов — входим в неё
        entries = list(base.iterdir())
        if (len(entries) == 1 and entries[0].is_dir()
                and not keep_structure):
            base = entries[0]
        root_name = base.name
    else:
        raise SystemExit(f"Вход не папка и не zip: {input_path}")

    books = find_books(base)
    if not books:
        raise SystemExit(f"В {input_path} не найдено ни одного .fb2/.xml/.fb2.zip файла")

    # Параллельная конвертация: по книге на ядро (пул процессов — только
    # когда книг больше одной; stdlib-only сохраняется).
    n_workers = jobs if jobs else min(os.cpu_count() or 1, len(books))
    if n_workers > 1 and len(books) > 1:
        with ProcessPoolExecutor(max_workers=n_workers) as ex:
            converted = list(
                ex.map(partial(_convert_one, no_images=no_images,
                               covers_only=covers_only), books))
    else:
        converted = [_convert_one(b, no_images, covers_only) for b in books]

    results = {"ok": [], "fail": [], "removed_books": []}
    seen_names = set()

    def fallback_name(book: Path) -> str:
        # «Книга.fb2.zip» → «Книга», а не «Книга.fb2»
        stem = book.stem
        return stem[:-4] if book.name.lower().endswith(".fb2.zip") else stem

    # EPUB уже deflate-нут — во внешнем zip храним без пережатия
    with zipfile.ZipFile(output, "w", zipfile.ZIP_STORED) as out:
        for book, data, repaired, removed, err in converted:
            rel_dir = book.parent.relative_to(base)
            arc_dir = rel_dir  # samaya structura papok
            base_title = slugify(
                strip_translation_note(
                    _title_of(book) or fallback_name(book)
                )
            )
            # Номер из имени файла («01. …», «7.1. …») — в EPUB-имя
            epub_base = with_number_prefix(book.stem, base_title)
            epub_name = f"{epub_base}.epub"
            # дедупликация имён в одной папке
            key = (arc_dir, epub_name)
            n = 2
            while key in seen_names:
                epub_name = f"{epub_base}_{n}.epub"
                key = (arc_dir, epub_name)
                n += 1
            seen_names.add(key)
            arcname = str(arc_dir / epub_name) if str(arc_dir) != "." else epub_name
            if data is None:
                results["fail"].append((str(book.relative_to(base)), err))
                print(f"  [!] {book.relative_to(base)}: {err}", file=sys.stderr)
            else:
                if removed:
                    results["removed_books"].append(str(book.relative_to(base)))
                out.writestr(arcname, data)
                if include_fb2:
                    fb2_rel = str(arc_dir / book.name) if str(arc_dir) != "." else book.name
                    out.write(book, fb2_rel)
                results["ok"].append(
                    (str(book.relative_to(base)), arcname, repaired)
                )

    if tmp:
        tmp.cleanup()
    return results


_titles_cache = {}


def _title_of(book: Path):
    """Быстрый заголовок для имени файла (кэшируется на путь)."""
    if book in _titles_cache:
        return _titles_cache[book]
    t = None
    try:
        text = read_fb2(book)
        m = re.search(r"<book-title[^>]*>([^<]+)</book-title>", text)
        if m:
            t = m.group(1).strip()
    except Exception:  # noqa: BLE001
        pass
    _titles_cache[book] = t
    return t


def main():
    ap = argparse.ArgumentParser(description="Пакетный FB2 → EPUB конвертер")
    ap.add_argument("input", help="папка или zip с .fb2/.xml/.fb2.zip")
    ap.add_argument("-o", "--output", help="путь итогового .zip")
    ap.add_argument("--keep-structure", action="store_true",
                    help="не отбрасывать единственную корневую папку во входном zip")
    ap.add_argument("--include-fb2", action="store_true",
                    help="класть исходные .fb2 в выходной архив")
    ap.add_argument("-j", "--jobs", type=int, default=None,
                    help="число процессов конвертации (по умолчанию — все ядра)")
    ap.add_argument("--no-images", action="store_true",
                    help="текстовый EPUB: без изображений и обложек")
    ap.add_argument("--covers-only", action="store_true",
                    help="только обложка: остальные картинки убрать")
    args = ap.parse_args()
    if args.no_images and args.covers_only:
        ap.error("--no-images и --covers-only вместе несовместимы")

    input_path = Path(args.input).expanduser()
    if not input_path.exists():
        raise SystemExit(f"Нет такого пути: {input_path}")

    if args.output:
        output = Path(args.output).expanduser()
    elif input_path.is_dir():
        output = input_path.parent / f"{input_path.name}_epub.zip"
    else:
        output = input_path.with_name(f"{input_path.stem}_epub.zip")

    results = convert_batch(input_path, output,
                            keep_structure=args.keep_structure,
                            include_fb2=args.include_fb2,
                            jobs=args.jobs,
                            no_images=args.no_images,
                            covers_only=args.covers_only)

    ok = results["ok"]
    clean = [(s, a) for s, a, r in ok if not r]
    repaired = [(s, a) for s, a, r in ok if r]
    fail = results["fail"]
    print(
        f"\nГотово: {len(ok)} сконвертировано"
        + (
            f", из них {len(repaired)} восстановлено из повреждённого FB2"
            if repaired
            else ""
        )
        + (f". Не сконвертировано - {len(fail)}." if fail else ".")
    )
    print(f"Архив: {output} ({output.stat().st_size / 1024:.0f} КБ)")
    if clean:
        print(f"\n✓ Успешно ({len(clean)}):")
        for src, arc in clean:
            print(f"  {src} -> {arc}")
    if repaired:
        print(f"\n↻ Восстановлено из повреждённого FB2 ({len(repaired)}):")
        for src, arc in repaired:
            print(f"  {src} -> {arc}")
    if fail:
        print(f"\n✗ С ошибкой ({len(fail)}):")
        for src, err in fail:
            print(f"  {src}: {err}")
    if args.no_images or args.covers_only:
        rb = results["removed_books"]
        print(f"\n🖼 Картинки убраны из книг ({len(rb)}):")
        for src in rb:
            print(f"  {src}")
    return 0 if not fail else 1


if __name__ == "__main__":
    sys.exit(main())