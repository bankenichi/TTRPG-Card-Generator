"""PDF parts from what pdf_draw.js wrote: its page content, with the fonts, background bitmaps and shared
drawings it names added. Shared by the desktop and Android exporters.

Chromium's own print of a sheet costs a desktop about 40 ms and the Android phones this app
runs on about 450 ms, nearly all of it Chromium repainting what the page has already laid out.
pdf_draw.js reads the fitted page instead and writes each sheet's PDF content as Chromium's
print does (the same glyph runs at the same positions, the same paths, the same bitmaps), so the
pages match its output to within anti-aliasing (TOLERANCE). This module wraps that content
into a part file the exporters merge as before: a standalone PDF with classic cross-references
(pdf_pages.merge_parts, pdf_assembly.Merger). Fonts are embedded whole, with every glyph's width
and every character mapping, so a font is the same object in every part and is written once in
the merged file; so are the bitmaps and the shared drawings, which pdf_draw.js names after
what they hold.
"""
import base64
import json
import math
import re
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FONTS = ROOT / 'fonts'
DRAW_SCRIPT = ROOT / 'pdf_draw.js'
# Deflate level of page and drawing content: what Chromium's print uses.
LEVEL = 6
_NAME = re.compile(r'/([GXP][0-9a-f]{16}|F\d+)\b')


def decimal(value):
    """A number as Skia's PDF writer prints it: SkFloatToDecimal of its float32 value (pdf_draw.js has the same)."""
    import struct
    value = struct.unpack('<f', struct.pack('<f', value))[0]
    if value == 0 or not math.isfinite(value): return '0'
    sign = ''
    if value < 0: sign = '-'; value = -value
    _, binary_exponent = math.frexp(value)
    decimal_exponent = math.floor(0.3010299956639812 * binary_exponent)
    shift = decimal_exponent - 8
    power = 10.0 ** (-shift)
    d = int(value * power + 0.5)
    if d > 167772159:
        shift = decimal_exponent - 7
        d = int(value * (power * 0.1) + 0.5)
    while d % 10 == 0: d //= 10; shift += 1
    digits = str(d)
    if shift >= 0: return sign + digits + '0' * shift
    point = len(digits) + shift
    return sign + (digits[:point] + '.' + digits[point:] if point > 0 else '.' + '0' * (-point) + digits)


_font_data = None


def font_data():
    """fonts/fontdata.json: per bundled font file, what pdf_draw.js needs to place its glyphs."""
    global _font_data
    if _font_data is None:
        _font_data = json.loads((FONTS / 'fontdata.json').read_text(encoding='utf-8'))
    return _font_data


def draw_script():
    """pdf_draw.js, installed once in a page with the font tables: window.__pdfDraw() then writes its sheets."""
    return ('(()=>{window.__pdfDraw=((draw,fonts)=>()=>draw(fonts))(' + DRAW_SCRIPT.read_text(encoding='utf-8') + ',' +
            (FONTS / 'fontdata.json').read_text(encoding='utf-8') + ');return true;})()')


# Runs the installed writer; the string 'install' when the page has none yet (a new page).
RUN_SCRIPT = "(()=>window.__pdfDraw?window.__pdfDraw():'install')()"


def _font_objects(file):
    """The five objects of a Type0 font for a bundled file, as (key, body) with references by key."""
    info = font_data()[file]
    data = (FONTS / file).read_bytes()
    widths = ' '.join(decimal(w * 1000 / info['upem']) for w in info['widths'])
    mapping = {}
    for code, gid in sorted(info['cmap'].items(), key=lambda item: int(item[0]), reverse=True):
        mapping[gid] = chr(int(code))     # a glyph's lowest code wins
    for text, gid in info['ligatures'].items():
        mapping[gid] = text
    lines = ['/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def',
             '/CMapName /Adobe-Identity-UCS def /CMapType 2 def 1 begincodespacerange <0000> <FFFF> endcodespacerange']
    items = sorted(mapping.items())
    for start in range(0, len(items), 100):
        chunk = items[start:start + 100]
        lines.append(f'{len(chunk)} beginbfchar')
        lines += [f'<{gid:04X}> <{"".join(f"{ord(c):04X}" for c in text)}>' for gid, text in chunk]
        lines.append('endbfchar')
    lines.append('endcmap CMapName currentdict /CMap defineresource pop end end')
    tounicode = zlib.compress('\n'.join(lines).encode('ascii'), LEVEL)
    name = info['name']
    d = info['descriptor']
    return [
        ('file', (f'<< /Length {len(data)} /Length1 {len(data)} >>', data)),
        ('descriptor', f"<< /Type /FontDescriptor /FontName /{name} /Flags {d['flags']} /FontBBox [{' '.join(map(str, d['bbox']))}] "
                       f"/ItalicAngle {decimal(d['italic_angle'])} /Ascent {d['ascent']} /Descent {d['descent']} /CapHeight {d['cap_height']} /StemV {d['stem_v']} /FontFile2 @file@ >>"),
        ('cid', f'<< /Type /Font /Subtype /CIDFontType2 /BaseFont /{name} /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> '
                f'/FontDescriptor @descriptor@ /CIDToGIDMap /Identity /DW 0 /W [0 [{widths}]] >>'),
        ('tounicode', (f'<< /Filter /FlateDecode /Length {len(tounicode)} >>', tounicode)),
        ('font', f'<< /Type /Font /Subtype /Type0 /BaseFont /{name} /Encoding /Identity-H /DescendantFonts [@cid@] /ToUnicode @tounicode@ >>'),
    ]


_fonts = {}


class Drawings:
    """What pdf_draw.js has defined in this process: it sends each form, state and plate once in a page's life."""
    def __init__(self, plates=None):
        self.forms, self.states, self.plates = {}, {}, {}
        self._plate_data = plates
        self._packed = {}

    def learn(self, result):
        self.forms.update(result.get('forms', {}))
        self.states.update(result.get('states', {}))
        self.plates.update(result.get('plates', {}))

    def packed(self, name):
        """A form's bounding box, group entry and compressed content: the same in every part (a form is named after
        what it holds), so they are made once in the process."""
        found = self._packed.get(name)
        if found is None:
            body, group, box = (self.forms[name] + [None])[:3]
            found = self._packed[name] = (' '.join(decimal(v) for v in box) if box else '-100000 -100000 100000 100000',
                                          ' /Group << /Type /Group /S /Transparency /I true >>' if group else '',
                                          zlib.compress(body.encode('latin-1'), LEVEL))
        return found

    def bitmap(self, key):
        if self._plate_data is None:
            from pdf_layout import background_plates
            self._plate_data = {f"plate:{entry['name']}:{size}": uri for entry in background_plates() for size, uri in entry['sizes'].items()}
        uri = self._plate_data.get(key)
        if uri is None:
            raise ValueError('A card background has no bundled bitmap: ' + str(key))
        return base64.b64decode(uri.split('base64,', 1)[1])


def write_part(result, drawings, output):
    """A PDF at output holding result['pages'] (one page each), everything they name included. Returns the page count."""
    drawings.learn(result)
    font_files = list(font_data())
    objects = []

    def add(body):
        objects.append(body)
        return len(objects)

    done = {}

    def resource(name):
        """The object number of a named resource, writing it (and what it names) the first time."""
        if name in done:
            return done[name]
        kind = name[0]
        if kind == 'F':
            file = font_files[int(name[1:])]
            refs = {}
            if file not in _fonts:
                _fonts[file] = _font_objects(file)
            for key, body in _fonts[file]:
                if isinstance(body, tuple):
                    refs[key] = add(body)
                else:
                    refs[key] = add(re.sub(r'@(\w+)@', lambda m: f'{refs[m[1]]} 0 R', body))
            number = refs['font']
        elif kind == 'P':
            data = drawings.bitmap(drawings.plates[name])
            width, height = _jpeg_size(data)
            number = add((f'<< /Type /XObject /Subtype /Image /Width {width} /Height {height} /ColorSpace /DeviceRGB '
                          f'/BitsPerComponent 8 /Filter /DCTDecode /Length {len(data)} >>', data))
        elif kind == 'G':
            number = add(f'<< {drawings.states[name]} >>')
        else:
            body = drawings.forms[name][0]
            resources = resources_for(body)
            box, group, stream = drawings.packed(name)
            number = add((f'<< /Type /XObject /Subtype /Form /BBox [{box}]{group} /Resources {resources} '
                          f'/Filter /FlateDecode /Length {len(stream)} >>', stream))
        done[name] = number
        return number

    def resources_for(content):
        names = sorted(set(_NAME.findall(content)))
        tables = {'F': [], 'X': [], 'G': []}
        for name in names:
            tables['X' if name[0] == 'P' else name[0]].append(f'/{name} {resource(name)} 0 R')
        parts = [f'/{label} << {" ".join(entries)} >>' for label, entries in (('Font', tables['F']), ('XObject', tables['X']), ('ExtGState', tables['G'])) if entries]
        return '<< ' + ' '.join(parts) + ' >>'

    contents = []
    for content in result['pages']:
        stream = zlib.compress(content.encode('latin-1'), LEVEL)
        contents.append((resources_for(content), add((f'<< /Filter /FlateDecode /Length {len(stream)} >>', stream))))
    pages_ref = len(objects) + len(contents) + 1
    kids = [add(f'<< /Type /Page /Parent {pages_ref} 0 R /MediaBox [0 0 612 792] /Contents {content} 0 R /Resources {resources} >>')
            for resources, content in contents]
    assert add(f'<< /Type /Pages /Kids [{" ".join(f"{kid} 0 R" for kid in kids)}] /Count {len(kids)} >>') == pages_ref
    catalog = add(f'<< /Type /Catalog /Pages {pages_ref} 0 R >>')
    body = bytearray(b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n')
    offsets = []
    for number, item in enumerate(objects, 1):
        offsets.append(len(body))
        if isinstance(item, tuple):
            body += f'{number} 0 obj\n{item[0]}\nstream\n'.encode('latin-1') + item[1] + b'\nendstream\nendobj\n'
        else:
            body += f'{number} 0 obj\n{item}\nendobj\n'.encode('latin-1')
    xref = len(body)
    body += f'xref\n0 {len(objects) + 1}\n0000000000 65535 f \n'.encode() + b''.join(f'{o:010d} 00000 n \n'.encode() for o in offsets)
    body += f'trailer\n<< /Size {len(objects) + 1} /Root {catalog} 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode()
    Path(output).write_bytes(body)
    return len(kids)


def _jpeg_size(data):
    i = 2
    while i < len(data):
        marker, length = data[i + 1], int.from_bytes(data[i + 2:i + 4], 'big')
        if marker in (0xC0, 0xC1, 0xC2):
            return int.from_bytes(data[i + 7:i + 9], 'big'), int.from_bytes(data[i + 5:i + 7], 'big')
        i += 2 + length
    raise ValueError('A card background bitmap is not a JPEG')
