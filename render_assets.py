"""The deck's fonts and assets, served from the app itself so previews and exports work offline."""
import base64
import hashlib
import json
import math
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FONT_STYLESHEET_HOST = 'https://fonts.googleapis.com/'
# Font sizes the fit script may give an element: quarter pixels from 4px to 12px.
PINNED_SIZES = tuple(quarter / 4 for quarter in range(16, 49))
_faces = None
_fallbacks = None


def _vertical_metrics(data):
    """(ascent, descent) of a TrueType font as fractions of its size, from its hhea table."""
    tables = {}
    for index in range(struct.unpack('>H', data[4:6])[0]):
        tag, _, offset, length = struct.unpack('>4sIII', data[12 + index * 16:28 + index * 16])
        tables[tag] = data[offset:offset + length]
    ascent, descent = struct.unpack('>hh', tables[b'hhea'][4:8])
    units = struct.unpack('>H', tables[b'head'][18:20])[0]
    return ascent / units, -descent / units


def font_faces():
    """The bundled faces: style, weight, the address a page asks for, the file's bytes and its metrics."""
    global _faces
    if _faces is None:
        loaded = []
        for face in json.loads((ROOT / 'fonts' / 'manifest.json').read_text(encoding='utf-8')):
            if face.get('fallback'):
                continue
            data = (ROOT / 'fonts' / face['file']).read_bytes()
            loaded.append({'style': face['style'], 'weight': face['weight'], 'url': face['url'], 'data': data,
                           'metrics': _vertical_metrics(data)})
        _faces = loaded
    return _faces


def fallback_faces():
    """Bundled fonts for characters Open Sans lacks: the address, the bytes and the unicode-range they serve.

    Without them each browser draws such a character with a font of its own system (the card
    suits come out as small black symbols on Windows and as colour emoji, wider, on Android),
    so the same sheet lays out differently.
    """
    global _fallbacks
    if _fallbacks is None:
        _fallbacks = [{'url': face['url'], 'range': face['fallback'], 'data': (ROOT / 'fonts' / face['file']).read_bytes()}
                      for face in json.loads((ROOT / 'fonts' / 'manifest.json').read_text(encoding='utf-8'))
                      if face.get('fallback')]
    return _fallbacks


def pinned_family(size):
    """Name of the Open Sans family whose vertical metrics are fixed for one font size (see font_css)."""
    return 'Open Sans %gpx' % size


def font_css():
    """The stylesheet a deck gets in place of the one it asks Google Fonts for.

    Besides 'Open Sans' itself it defines one family per font size the fit
    script can choose ('Open Sans 9.5px'), with the font's ascent and descent
    fixed to the whole pixels Chromium on Windows rounds them to at that size.
    Left to itself, Chromium on Android moves one pixel from the ascent to the
    descent whenever the descent rounded down (7px to 8.5px text, for one),
    and every baseline at those sizes sits a pixel higher than on Windows.
    With the metrics given, both compute the same line boxes. The descent is
    written a quarter pixel short of its whole number so that it always rounds
    up to it, which is what keeps Android from making its adjustment.
    """
    rules = []
    for face in font_faces():
        source = "font-style:%s;font-weight:%s;src:url(%s) format('truetype');font-display:block;" % (
            face['style'], face['weight'], face['url'])
        rules.append("@font-face{font-family:'Open Sans';%s}" % source)
        ascent, descent = face['metrics']
        # The fallback fonts join each family for their own characters only, with the Open Sans
        # face's line metrics, so a line holding one of them is as tall as any other line.
        extras = ["font-style:%s;font-weight:%s;src:url(%s) format('truetype');unicode-range:%s;font-display:block;" % (
            face['style'], face['weight'], fallback['url'], fallback['range']) for fallback in fallback_faces()]
        for extra in extras:
            rules.append("@font-face{font-family:'Open Sans';%sascent-override:%.6f%%;descent-override:%.6f%%;line-gap-override:0%%;}" % (
                extra, ascent * 100, descent * 100))
        for size in PINNED_SIZES:
            whole_ascent, whole_descent = math.floor(ascent * size + 0.5), math.floor(descent * size + 0.5)
            overrides = "ascent-override:%.6f%%;descent-override:%.6f%%;line-gap-override:0%%;" % (
                whole_ascent / size * 100, (whole_descent - 0.25) / size * 100)
            rules.append("@font-face{font-family:'%s';%s%s}" % (pinned_family(size), source, overrides))
            for extra in extras:
                rules.append("@font-face{font-family:'%s';%s%s}" % (pinned_family(size), extra, overrides))
    return '\n'.join(rules)


def font_response(url):
    """What to answer a page's request for the deck's fonts with: (content type, body), or None for any other address."""
    if url.startswith(FONT_STYLESHEET_HOST):
        return 'text/css', font_css().encode('utf-8')
    for face in font_faces() + fallback_faces():
        if url == face['url']:
            return 'font/ttf', face['data']
    return None


def font_files():
    """{address: bytes} of the bundled font files, for a WebView that answers its own requests."""
    return {face['url']: face['data'] for face in font_faces() + fallback_faces()}


def asset_class(definitions, property_name, uri):
    identity = property_name + '\0' + uri
    name = 'asset-' + hashlib.sha256(identity.encode()).hexdigest()[:20]
    definitions[name] = f".{name}{{--{property_name}:url('{uri}');}}"
    return name


UPLOAD_TYPES = ('data:image/svg+xml;base64,', 'data:image/png;base64,')
PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'


def validate_custom_assets(assets):
    """Uploads are base64 SVG or PNG images, at most 6 MB, and a PNG must really be one."""
    for key, uri in assets.items():
        if not isinstance(uri, str) or not uri.startswith(UPLOAD_TYPES):
            raise ValueError(f'Custom {key} must be a base64 SVG or PNG image')
        if len(uri) > 8 * 1024 * 1024:
            raise ValueError('Custom image exceeds 6 MB')
        data = base64.b64decode(uri.split(',', 1)[1], validate=True)
        if uri.startswith('data:image/png;') and not data.startswith(PNG_SIGNATURE):
            raise ValueError(f'Custom {key} is not a PNG image')
