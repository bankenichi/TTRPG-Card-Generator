"""Checks and clean-up applied to every exported PDF page, on desktop and Android.

Only pypdf is needed, so the Android app runs the same code on the sheets its
WebView prints as the desktop exporter runs on Chromium's.
"""
import hashlib
import re

from pdf_layout import text_signature

LETTER = (0.0, 0.0, 612.0, 792.0)


def compact_pdf(writer):
    """Deduplicate nested masks, images, forms, and fonts to a fixed point.

    One pass only merges leaf resources. Their parents become identical in the
    next pass; stopping after one pass leaves thousands of duplicate textures.
    Pinned pypdf exposes its object table, so count live objects to convergence.
    """
    while True:
        before = sum(obj is not None for obj in writer._objects)
        writer.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
        if sum(obj is not None for obj in writer._objects) == before:
            return writer


def content_hash(page):
    contents = page.get_contents()
    return hashlib.sha256(contents.get_data() if contents is not None else b'').hexdigest()


# Reading a page's text with pypdf means parsing all of its drawing commands in
# Python: 0.1 s a page on a desktop, several times that on a phone. Chromium
# writes text as hex strings of glyph numbers and gives every font a table from
# glyph to characters, so the same characters can be read with two regular
# expressions. page_text() answers only when the page holds nothing else that
# could carry or hide text; otherwise it returns None and the caller reads the
# page with pypdf. A page is never accepted on weaker evidence than before:
# either route has to produce exactly the characters of the fitted HTML.
LIGATURE = re.compile(rb'/Span<</ActualText (?:\((?:[^()\\\s]|\\[()\\])*\)|<[0-9A-Fa-f]*>) >> BDC(?![^\s\[<])')
UNREADABLE = re.compile(rb'[()%{}]|<(?![0-9A-Fa-f]*>)|(?<![^\s\]>])BI(?![^\s\[<])')
TOKEN = re.compile(rb'/(\S+)\s+[-+0-9.]+\s+Tf(?![^\s\[<])|<([0-9A-Fa-f]*)>|/(\S+)\s+Do(?![^\s\[<])')
CODE_WIDTH = re.compile(rb'begincodespacerange\s*<([0-9A-Fa-f]+)>')
SINGLE = re.compile(rb'beginbfchar(.*?)endbfchar', re.S)
RANGES = re.compile(rb'beginbfrange(.*?)endbfrange', re.S)
PAIR = re.compile(rb'<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]*)>')
SPAN = re.compile(rb'<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(?:<([0-9A-Fa-f]*)>|\[((?:\s*<[0-9A-Fa-f]*>)*)\s*\])')


def _characters(digits):
    return bytes.fromhex(digits.decode('ascii')).decode('utf-16-be')


def _glyph_table(font):
    """(hex digits per glyph, {glyph number: characters}) from a font's ToUnicode table."""
    if '/ToUnicode' not in font:
        return None
    data = font['/ToUnicode'].get_object().get_data()
    width = CODE_WIDTH.search(data)
    if not width:
        return None
    table = {}
    for block in SINGLE.findall(data):
        for code, target in PAIR.findall(block):
            table[int(code, 16)] = _characters(target)
    for block in RANGES.findall(data):
        for first, last, start, listed in SPAN.findall(block):
            first, last = int(first, 16), int(last, 16)
            if listed:
                for offset, target in enumerate(re.findall(rb'<([0-9A-Fa-f]*)>', listed)):
                    table[first + offset] = _characters(target)
            else:
                base = _characters(start)
                for offset in range(last - first + 1):
                    table[first + offset] = base[:-1] + chr(ord(base[-1]) + offset)
    return len(width.group(1)), table


def _stream_text(data, resources, tables, depth, out):
    data = LIGATURE.sub(b' ', data)
    if UNREADABLE.search(data) or depth > 8:
        return False
    fonts = resources.get('/Font', {}) if resources is not None else {}
    forms = resources.get('/XObject', {}) if resources is not None else {}
    current = None
    for font, digits, drawn in TOKEN.findall(data):
        if font:
            name = '/' + font.decode('latin-1')
            if name not in fonts:
                return False
            reference = fonts.raw_get(name)
            key = getattr(reference, 'idnum', None) or id(fonts[name])
            if key not in tables:
                tables[key] = _glyph_table(fonts[name].get_object())
            current = tables[key]
            if current is None:
                return False
        elif drawn:
            name = '/' + drawn.decode('latin-1')
            if name not in forms:
                return False
            item = forms[name].get_object()
            if item.get('/Subtype') == '/Form':
                if not _stream_text(item.get_data(), item.get('/Resources', resources), tables, depth + 1, out):
                    return False
        else:
            if current is None:
                return False
            width, table = current
            if len(digits) % width:
                return False
            try:
                out.extend(table[int(digits[index:index + width], 16)] for index in range(0, len(digits), width))
            except KeyError:
                return False
    return True


def page_text(page):
    """The characters a Chromium-printed page shows, or None when pypdf must read it."""
    contents = page.get_contents()
    if contents is None:
        return ''
    out = []
    try:
        if not _stream_text(contents.get_data(), page.get('/Resources'), {}, 0, out):
            return None
    except (ValueError, UnicodeDecodeError, AttributeError, TypeError):
        return None
    return ''.join(out)


def verify_page(page, record):
    """Letter paper, exactly the fitted HTML's characters, and unchanged drawing commands."""
    if tuple(map(float, page.mediabox)) != LETTER:
        raise ValueError('PDF sheet dimensions differ from Letter paper')
    text = page_text(page)
    if text is None or text_signature(text) != record['text_signature']:
        if text_signature(page.extract_text()) != record['text_signature']:
            raise ValueError(f"PDF text differs from the fitted HTML on sheet {record['sheet']}")
    digest = content_hash(page)
    if record.get('pdf_content_sha256', digest) != digest:
        raise ValueError('PDF drawing commands or sheet order changed during assembly')
    record['pdf_content_sha256'] = digest
