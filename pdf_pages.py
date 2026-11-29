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


# Printing lays a sheet out a second time, and nothing makes a browser break
# lines and columns the way it did on screen. The fitted HTML reports a box for
# every line of text; the PDF gives the origin of every glyph it draws. Every
# glyph has to start inside a line box and every line box has to hold a glyph,
# so a line that moved to another column, a paragraph pushed down, or a word
# that wrapped differently fails the export. Chromium positions each glyph
# with Tm and Td inside nested cm frames, which a short interpreter follows;
# anything else in the stream means the positions cannot be checked, and that
# fails too.
DRAWING = re.compile(rb'<[0-9A-Fa-f]*>|\[[^\]]*\]|/[^\s/\[\]<>()]+|[-+]?(?:\d+\.?\d*|\.\d+)|[A-Za-z\'"*]+')
UNFOLLOWED = {b'TD', b'T*', b'TL', b'Tc', b'Tw', b'Tz', b'Ts', b"'", b'"'}
TOLERANCE = 0.6        # sheet pixels: rounding in the capture and in the PDF's numbers
# The glyph after a ligature follows by the ligature's own width, which only
# the font knows; it is left out and its neighbours speak for its line. A page
# with more than this share of such glyphs is not written the way described.
UNPLACED_SHARE = 0.05


def _times(m, n):
    """The frame m placed inside the frame n."""
    return (m[0] * n[0] + m[1] * n[2], m[0] * n[1] + m[1] * n[3], m[2] * n[0] + m[3] * n[2], m[2] * n[1] + m[3] * n[3],
            m[4] * n[0] + m[5] * n[2] + n[4], m[4] * n[1] + m[5] * n[3] + n[5])


def _origins(data, resources, frame, depth, out, unplaced):
    data = LIGATURE.sub(b' ', data)
    if UNREADABLE.search(data) or depth > 8:
        return False
    forms = resources.get('/XObject', {}) if resources is not None else {}
    stack, operands, text, placed = [], [], None, False
    for token in DRAWING.findall(data):
        first = token[:1]
        if first in b'<[/' or first in b'+-.0123456789':
            operands.append(token)
            continue
        if token == b'q':
            stack.append(frame)
        elif token == b'Q':
            if not stack:
                return False
            frame = stack.pop()
        elif token == b'cm':
            if len(operands) != 6:
                return False
            frame = _times(tuple(map(float, operands)), frame)
        elif token == b'BT':
            text, placed = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), False
        elif token == b'ET':
            text = None
        elif token == b'Tm':
            if text is None or len(operands) != 6:
                return False
            text, placed = tuple(map(float, operands)), True
        elif token == b'Td':
            if text is None or len(operands) != 2:
                return False
            text, placed = _times((1.0, 0.0, 0.0, 1.0, float(operands[0]), float(operands[1])), text), True
        elif token in (b'Tj', b'TJ'):
            # Only the first glyph of a string starts where the operators say;
            # whatever follows without a new position depends on glyph widths.
            if text is None:
                return False
            if not placed:
                unplaced.append(1)
            else:
                placed = False
                x, y = _times(text, frame)[4:]
                out.append((x / 0.75, (LETTER[3] - y) / 0.75))
        elif token == b'Do':
            name = operands[-1].decode('latin-1') if operands else ''
            if name not in forms:
                return False
            item = forms[name].get_object()
            if item.get('/Subtype') == '/Form':
                inner = _times(tuple(map(float, item['/Matrix'])), frame) if '/Matrix' in item else frame
                if not _origins(item.get_data(), item.get('/Resources', resources), inner, depth + 1, out, unplaced):
                    return False
        elif token in UNFOLLOWED:
            return False
        operands = []
    return True


def glyph_origins(page):
    """Where each drawn string starts, in sheet pixels from the top left; None when it cannot be followed."""
    contents = page.get_contents()
    if contents is None:
        return []
    out, unplaced = [], []
    try:
        if not _origins(contents.get_data(), page.get('/Resources'), (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), 0, out, unplaced):
            return None
    except (ValueError, KeyError, AttributeError, TypeError, IndexError):
        return None
    if len(unplaced) > UNPLACED_SHARE * (len(out) + len(unplaced)):
        return None
    return out


def verify_positions(page, layout, sheet):
    """Every glyph starts on a fitted line of text, and every fitted line has a glyph."""
    origins = glyph_origins(page)
    if origins is None:
        raise ValueError(f'Text positions on sheet {sheet} cannot be checked')
    lines = [line for card in layout['cards'] for line in card['lines']]
    cell = 24.0
    grid = {}
    for index, (x, y, width, height) in enumerate(lines):
        for column in range(int((x - TOLERANCE) // cell), int((x + width + TOLERANCE) // cell) + 1):
            for row in range(int((y - TOLERANCE) // cell), int((y + height + TOLERANCE) // cell) + 1):
                grid.setdefault((column, row), []).append(index)
    filled, astray = set(), 0
    for x, y in origins:
        found = False
        for index in grid.get((int(x // cell), int(y // cell)), ()):
            left, top, width, height = lines[index]
            if left - TOLERANCE <= x <= left + width + TOLERANCE and top - TOLERANCE <= y <= top + height + TOLERANCE:
                filled.add(index); found = True
        astray += not found
    empty = len(lines) - len(filled)
    if astray or empty:
        raise ValueError(f'Printed text is not where the fitted HTML put it on sheet {sheet}: '
                         f'{astray} glyph{"" if astray == 1 else "s"} outside every line, '
                         f'{empty} line{"" if empty == 1 else "s"} without a glyph')
