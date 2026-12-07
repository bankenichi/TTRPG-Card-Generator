"""Checks and clean-up applied to every exported PDF page, on desktop and Android.

Only pypdf is needed, so the Android app runs the same code on the sheets its
WebView prints as the desktop exporter runs on Chromium's.
"""
import hashlib
import re

from pdf_layout import text_signature

LETTER = (0.0, 0.0, 612.0, 792.0)
# Paper a finished PDF can be given (set_paper): width and height in points.
PAPERS = {'Letter': (612.0, 792.0), 'A4': (595.2756, 841.8898)}


def set_paper(path, paper):
    """The finished PDF at `path`, made for `paper` and marked to print at actual size.

    Cards must stay 2.5 x 3.5 inches for standard sleeves, so nothing here ever scales. Sheets are always
    made and checked on Letter. Every export asks printing apps for 100% (PrintScaling None), which
    Android's print system and Acrobat honour instead of fitting the page to the paper. A page on other
    paper gets a box that size starting at 0,0 and its drawing moved (never scaled) so the cards sit
    centred where they were on Letter; a back lines up with its front as on Letter. The box starts at 0,0
    because Android's print system assumes it does and otherwise changes the page size and shrinks the
    cards. The nine cards (7.5 x 10.5 inches) fit on A4; only Letter's white margin is cut. Written as an
    incremental update: the checked pages' bytes are kept as they were, followed by the changes."""
    if paper not in PAPERS:
        raise ValueError('Choose Letter or A4 paper')
    import os
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject, RectangleObject, StreamObject
    width, height = PAPERS[paper]
    temporary = str(path) + '.paper'
    with open(path, 'rb') as source:
        writer = PdfWriter(PdfReader(source), incremental=True,       # a full deck can hold millions of objects
                           incremental_clone_object_count_limit=None, incremental_clone_object_id_limit=None)
        writer.root_object[NameObject('/ViewerPreferences')] = DictionaryObject(
            {NameObject('/PrintScaling'): NameObject('/None')})
        if paper != 'Letter':
            def stream(data):
                created = StreamObject()
                created.set_data(data)
                return writer._add_object(created)
            dx, dy = (width - LETTER[2]) / 2, (height - LETTER[3]) / 2
            moved, restored = stream(b'q 1 0 0 1 %.4f %.4f cm\n' % (dx, dy)), stream(b'\nQ\n')
            box = RectangleObject([0, 0, round(width, 4), round(height, 4)])
            for page in writer.pages:
                contents = page.get(NameObject('/Contents'))
                drawn = contents.get_object() if contents is not None else None
                parts = list(drawn) if isinstance(drawn, ArrayObject) else [contents] if contents is not None else []
                page[NameObject('/Contents')] = ArrayObject([moved, *parts, restored])
                for name in ('/MediaBox', '/CropBox', '/BleedBox', '/TrimBox', '/ArtBox'):
                    if name == '/MediaBox' or name in page:
                        page[NameObject(name)] = box
        with open(temporary, 'wb') as output:
            writer.write(output)
    os.replace(temporary, path)


def paper_of(path):
    """'A4' or 'Letter': the paper of a finished export (its first page's box)."""
    from pypdf import PdfReader
    with open(path, 'rb') as source:
        box = PdfReader(source).pages[0].mediabox
        size = (float(box.width), float(box.height))
    return next((name for name, (w, h) in PAPERS.items() if abs(size[0] - w) < 1 and abs(size[1] - h) < 1), 'Letter')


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
# so a line that moved to another column or a paragraph pushed down fails the
# export. Chromium places text with Tm and Td inside nested cm frames, which a
# short interpreter follows. Desktop Chromium places every glyph that way, so
# there a word that wrapped differently fails as well. The Android WebView
# writes a run of text as one string: its start is checked, and strings that
# follow in the same text object (after a ligature, say) ride on it, because
# where they start depends on glyph widths only the font knows. A text object
# whose first string has no position, or any other way of placing text, means
# the positions cannot be checked, and that fails too.
DRAWING = re.compile(rb'<[0-9A-Fa-f]*>|\[[^\]]*\]|/[^\s/\[\]<>()]+|[-+]?(?:\d+\.?\d*|\.\d+)|[A-Za-z\'"*]+')
UNFOLLOWED = {b'TD', b'T*', b'TL', b'Tc', b'Tw', b'Tz', b'Ts', b"'", b'"'}
TOLERANCE = 0.6        # sheet pixels: rounding in the capture and in the PDF's numbers


def _times(m, n):
    """The frame m placed inside the frame n."""
    return (m[0] * n[0] + m[1] * n[2], m[0] * n[1] + m[1] * n[3], m[2] * n[0] + m[3] * n[2], m[2] * n[1] + m[3] * n[3],
            m[4] * n[0] + m[5] * n[2] + n[4], m[4] * n[1] + m[5] * n[3] + n[5])


def _origins(data, resources, frame, depth, out, plain=None):
    plain = set() if plain is None else plain   # forms already seen to draw no text: skipped
    data = LIGATURE.sub(b' ', data)
    if UNREADABLE.search(data) or depth > 8:
        return False
    forms = resources.get('/XObject', {}) if resources is not None else {}
    stack, operands, text, placed, started = [], [], None, False, False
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
            text, placed, started = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), False, False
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
            if text is None or not (placed or started):
                return False
            if placed:
                placed, started = False, True
                x, y = _times(text, frame)[4:]
                out.append((x / 0.75, (LETTER[3] - y) / 0.75))
        elif token == b'Do':
            name = operands[-1].decode('latin-1') if operands else ''
            if name not in forms:
                return False
            reference = forms[name]
            key = getattr(reference, 'idnum', None)
            item = reference.get_object()
            if item.get('/Subtype') == '/Form' and (key is None or key not in plain):
                inner = _times(tuple(map(float, item['/Matrix'])), frame) if '/Matrix' in item else frame
                content = item.get_data()
                if b'BT' not in content and b'Do' not in content:
                    if key is not None: plain.add(key)
                elif not _origins(content, item.get('/Resources', resources), inner, depth + 1, out, plain):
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
    out = []
    try:
        if not _origins(contents.get_data(), page.get('/Resources'), (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), 0, out):
            return None
    except (ValueError, KeyError, AttributeError, TypeError, IndexError):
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


# Merging the parts of an export. pypdf would read every object of every part
# back into Python, copy it, and then search the whole result for duplicates
# again and again until none are left: 70 s for a 1,595-sheet deck on a
# desktop, longer on a phone. The parts are pypdf's own output (a classic
# cross-reference table, every object written out in full), so they can be
# joined as bytes. Objects are renumbered, and an object is written once however
# many parts hold it: two objects are the same when their bytes are the same
# once every reference in them is replaced by what it points to (a hash of the
# object and of everything it reaches). That is the duplicate search pypdf ran,
# done in one pass. The pages keep their order; each part's page tree is
# replaced by one for the whole file. Callers check every page of the result.
_XREF_HEAD = re.compile(rb'\s*(\d+) (\d+)\s*\r?\n')
_OBJ_HEAD = re.compile(rb'(\d+) (\d+) obj\s*')
_PIECE = re.compile(rb'\((?:\\.|[^\\()])*\)|<(?!<)[0-9A-Fa-f\s]*>|(?<![\d.+-])(\d+) (\d+) R(?![A-Za-z0-9])', re.S)
_STREAM = re.compile(rb'\s*stream\r?\n')


_DELIMITER = re.compile(rb'[()<>\[\]]')


def _value_end(data, start):
    """Index just past the dictionary or array that opens at data[start]."""
    depth, index = 0, start
    while True:
        # Only delimiters change the depth; everything between them is skipped at once.
        found = _DELIMITER.search(data, index)
        index = found.start() if found else len(data)
        character = data[index:index + 1]
        if character == b'(':
            index = _PIECE.match(data, index).end()
        elif data.startswith(b'<<', index):
            depth += 1; index += 2
        elif data.startswith(b'>>', index):
            depth -= 1; index += 2
        elif character == b'[':
            depth += 1; index += 1
        elif character == b']':
            depth -= 1; index += 1
        elif character == b'<':
            index = data.index(b'>', index) + 1
        elif not character:
            raise ValueError('PDF part ends inside an object')
        else:
            index += 1
        if not depth:
            return index


class _Part:
    """One part file: where each object is, and its value and stream bytes on demand."""
    def __init__(self, path):
        with open(path, 'rb') as source:
            self.data = data = source.read()
        self.version = data[5:8]
        start = int(re.search(rb'startxref\s+(\d+)', data[-1024:]).group(1))
        if not data.startswith(b'xref', start):
            raise ValueError('PDF part has no classic cross-reference table')
        self.offsets, position = {}, start + 4
        while True:
            head = _XREF_HEAD.match(data, position)
            if not head:
                break
            first, count = int(head[1]), int(head[2]); position = head.end()
            for index in range(count):
                entry = data[position:position + 20]; position += 20
                if entry[17:18] == b'n':
                    self.offsets[first + index] = int(entry[:10])
        trailer = data[data.index(b'trailer', position):]
        self.root = int(re.search(rb'/Root (\d+) 0 R', trailer)[1])
        self._objects = {}

    def get(self, number):
        """(the object's value as bytes, its stream bytes or None)."""
        if number not in self._objects:
            data = self.data
            head = _OBJ_HEAD.match(data, self.offsets[number])
            if not head or int(head[1]) != number:
                raise ValueError(f'PDF part object {number} is not where its table says')
            start = head.end()
            if data.startswith(b'<<', start) or data.startswith(b'[', start):
                end = _value_end(data, start)
            else:
                end = data.index(b'endobj', start)
            value, stream = data[start:end].rstrip(), None
            opening = _STREAM.match(data, end)
            if opening:
                length = re.search(rb'/Length (\d+)( 0 R)?', value)
                size = int(self.get(int(length[1]))[0]) if length[2] else int(length[1])
                stream = data[opening.end():opening.end() + size]
            self._objects[number] = (value, stream)
        return self._objects[number]

    def references(self, number):
        return [int(found[1]) for found in _PIECE.finditer(self.get(number)[0]) if found[1]]

    def pages(self):
        """Page object numbers in order, and the numbers of the catalog and page tree nodes."""
        pages, nodes = [], {self.root}
        def walk(number):
            nodes.add(number)
            kids = re.search(rb'/Kids\s*\[(.*?)\]', self.get(number)[0], re.S)
            for kid in re.findall(rb'(\d+) 0 R', kids[1]):
                kid = int(kid)
                if re.search(rb'/Type\s*/Pages\b', self.get(kid)[0]):
                    walk(kid)
                else:
                    pages.append(kid)
        walk(int(re.search(rb'/Pages (\d+) 0 R', self.get(self.root)[0])[1]))
        return pages, nodes


def _rewrite(value, numbers):
    """value with every reference renumbered through numbers ({old: new})."""
    return _PIECE.sub(lambda found: b'%d 0 R' % numbers[int(found[1])] if found[1] else found[0], value)


def merge_parts(paths, output):
    """Join pypdf-written part files into one PDF at output; returns its page count."""
    pages_number = 2
    kept, kids, plans, version, following = {}, [], [], b'1.4', 3
    for path in paths:
        part = _Part(path)
        version = max(version, part.version)
        pages, nodes = part.pages()
        page_set = set(pages)
        digests, numbers, order = {}, {node: pages_number for node in nodes}, []

        def digest(number, trail=()):
            if number not in digests:
                if number in trail:
                    raise ValueError('PDF part has a reference cycle outside its page tree')
                value, stream = part.get(number)
                def token(found):
                    if not found[1]:
                        return found[0]
                    child = int(found[1])
                    return b'@P@' if child in nodes else b'@' + digest(child, trail + (number,)) + b'@'
                hashed = hashlib.sha256(_PIECE.sub(token, value))
                if stream is not None:
                    hashed.update(b'\0stream\0' + stream)
                digests[number] = hashed.digest()
            return digests[number]

        def place(number):
            nonlocal following
            if number in numbers:
                return
            shared = number not in page_set               # a page is never written twice
            if shared and digest(number) in kept:
                numbers[number] = kept[digest(number)]
                return
            numbers[number] = following; following += 1
            if shared:
                kept[digest(number)] = numbers[number]
            order.append(number)
            for child in part.references(number):
                place(child)

        for page in pages:
            place(page)
            kids.append(numbers[page])
        plans.append((path, numbers, order))

    with open(output, 'wb') as target:
        offsets = {}
        target.write(b'%PDF-' + version + b'\n%\xe2\xe3\xcf\xd3\n')
        def write(number, value, stream=None):
            offsets[number] = target.tell()
            target.write(b'%d 0 obj\n' % number + value)
            if stream is not None:
                target.write(b'\nstream\n' + stream + b'\nendstream')
            target.write(b'\nendobj\n')
        write(1, b'<< /Type /Catalog /Pages 2 0 R >>')
        write(pages_number, b'<< /Type /Pages /Count %d /Kids [ %s ] >>' % (
            len(kids), b' '.join(b'%d 0 R' % kid for kid in kids)))
        for path, numbers, order in plans:
            part = _Part(path)
            for number in order:
                value, stream = part.get(number)
                write(numbers[number], _rewrite(value, numbers), stream)
        start = target.tell()
        target.write(b'xref\n0 %d\n0000000000 65535 f \n' % following)
        target.write(b''.join(b'%010d 00000 n \n' % offsets[number] for number in range(1, following)))
        target.write(b'trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n' % (following, start))
    return len(kids)
