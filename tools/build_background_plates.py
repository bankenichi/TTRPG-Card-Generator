"""Render the bundled card backgrounds once, for every platform to print.

    python tools/build_background_plates.py            # rewrite plates/
    python tools/build_background_plates.py --check    # fail if a bundled background has no current plate

The bundled parchment and card-back artwork is drawn through an SVG noise filter. No two
browser builds rasterize that filter to the same pixels (Chromium 148 on Windows and the
Android WebView 124 differ in 86% of the pixels of one card on their default canvas, and
still in 3.6% on a software canvas), so a PDF whose backgrounds were drawn by the exporting
browser can never be the same on desktop and Android. This tool draws each background once,
with the desktop exporter's Chromium, at the 300 DPI the exporters used, and stores it as a
JPEG. Both exporters hand that file to the browser, which copies JPEG data into the PDF
unchanged.

A plate is opaque. The bundled parchment is square: the card's rounded frame clips it, so the
parchment reaches the frame all the way round. (Rounded parchment left a pale sliver of the
card's own colour between its corners and the frame's tighter inner curve.) Artwork that is a
rounded rectangle still gets its corner (`radius`): the exporters clip the plate to it, so the
card's own colour shows outside it as it does on screen. Before the artwork is drawn the plate
is filled with its base colour (`matte`), so a clipped edge carries no foreign colour.

Development tool: needs the pinned Chromium (pdf-browser) and Playwright.
"""
import base64
import hashlib
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLATES = ROOT / 'plates'
SCALE = 300 / 96
QUALITY = 0.95
# CSS pixel sizes the artwork is shown at: a card's inside (portrait, landscape), and a card back's inside
# (a back is a portrait card whose emblem is drawn over its background, as a front's watermark is).
FRONT_SIZES, BACK_SIZES = ((234, 330), (330, 234)), ((234, 330),)

# A front's artwork is drawn larger than the card's inside, as the stylesheet shows it (card_layout.BACKGROUND_GROW:
# its frame line 2px inside the trim), and the plate is what falls inside the card.
RENDER = """async ([uri, width, height, matte, quality, growX, growY]) => {
  const image = new Image(); image.src = uri; await image.decode();
  const canvas = document.createElement('canvas'); canvas.width = width; canvas.height = height;
  const context = canvas.getContext('2d');
  context.fillStyle = matte; context.fillRect(0, 0, width, height);
  context.drawImage(image, -growX, -growY, width + 2 * growX, height + 2 * growY);
  return canvas.toDataURL('image/jpeg', quality);
}"""


def bundled():
    """(file name, sizes) of every bundled background drawn through a filter."""
    for path in sorted((ROOT / 'icons').glob('*.svg')):
        if not re.search(r'<filter[\s>]', path.read_text(encoding='utf-8')):
            continue
        if 'parchment-background' in path.name:
            yield path, FRONT_SIZES
        elif 'card-back' in path.name:
            yield path, BACK_SIZES


def shape(svg):
    """(matte colour, radius as percentages of width and height) of the artwork's base rectangle."""
    box = re.search(r'viewBox="0 0 ([0-9.]+) ([0-9.]+)"', svg)
    base = re.search(r'<rect width="([0-9.]+)" height="([0-9.]+)" rx="([0-9.]+)" fill="(#[0-9a-fA-F]{6})"\s*/>', svg)
    if not box or not base or (base[1], base[2]) != (box[1], box[2]):
        raise ValueError('Background artwork must start with a full-size rounded rectangle in a plain colour')
    radius = float(base[3])
    if not radius:
        return base[4], None    # square artwork: the card's own rounded frame is its only clip
    return base[4], [f'{round(radius / float(box[1]) * 100, 6)}%', f'{round(radius / float(box[2]) * 100, 6)}%']


def grow(path, width, height):
    """[vertical, horizontal] px the artwork reaches past a card's inside of this size: fronts only."""
    from card_layout import BACKGROUND_GROW
    if 'parchment-background' not in path.name:
        return [0, 0]
    return list(BACKGROUND_GROW['portrait' if height > width else 'landscape'])


def expected():
    sys.path.insert(0, str(ROOT))
    from card_engine import load_svg_as_data_uri
    entries = []
    for path, sizes in bundled():
        matte, radius = shape(path.read_text(encoding='utf-8'))
        entries.append({'svg': path.name, 'svg_sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'matte': matte,
                        'radius': radius, 'sizes': sizes, 'grow': {f'{w}x{h}': grow(path, w, h) for w, h in sizes},
                        'uri': load_svg_as_data_uri(path.name, force_stretch=True)})
    return entries


def build():
    os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH', str(ROOT / 'pdf-browser'))
    from playwright.sync_api import sync_playwright
    PLATES.mkdir(exist_ok=True)
    for old in PLATES.glob('*.jpg'):
        old.unlink()
    manifest = {'scale': '300/96', 'jpeg_quality': QUALITY, 'backgrounds': []}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chromium', headless=True)
        manifest['renderer'] = 'Chromium ' + browser.version
        page = browser.new_context(viewport={'width': 816, 'height': 1056}, device_scale_factor=1).new_page()
        for entry in expected():
            plates = {}
            for width, height in entry['sizes']:
                grow_y, grow_x = entry['grow'][f'{width}x{height}']
                data = base64.b64decode(page.evaluate(RENDER, [entry['uri'], round(width * SCALE), round(height * SCALE),
                                                               entry['matte'], QUALITY, grow_x * SCALE, grow_y * SCALE]).split(',', 1)[1])
                name = f"{Path(entry['svg']).stem}-{width}x{height}.jpg"
                (PLATES / name).write_bytes(data)
                plates[f'{width}x{height}'] = {'file': name, 'sha256': hashlib.sha256(data).hexdigest(),
                                               'grow': [grow_y, grow_x]}
            manifest['backgrounds'].append({'svg': entry['svg'], 'svg_sha256': entry['svg_sha256'], 'matte': entry['matte'],
                                            'radius': entry['radius'], 'plates': plates})
        browser.close()
    (PLATES / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8', newline='\n')
    return manifest


def check():
    manifest = json.loads((PLATES / 'manifest.json').read_text(encoding='utf-8'))
    known = {entry['svg']: entry for entry in manifest['backgrounds']}
    for entry in expected():
        plate = known.get(entry['svg'])
        if not plate or plate['svg_sha256'] != entry['svg_sha256'] or plate['radius'] != entry['radius']:
            return f"plates/ is out of date for {entry['svg']}"
        for size, item in plate['plates'].items():
            if item.get('grow', [0, 0]) != entry['grow'].get(size):
                return f"plates/{item['file']} is drawn for another background size"
            if hashlib.sha256((PLATES / item['file']).read_bytes()).hexdigest() != item['sha256']:
                return f"plates/{item['file']} does not match its manifest"
    return 0


if __name__ == '__main__':
    if '--check' in sys.argv:
        sys.exit(check())
    built = build()
    print(built['renderer'], sum(len(b['plates']) for b in built['backgrounds']), 'plates,',
          sum(f.stat().st_size for f in PLATES.glob('*.jpg')), 'bytes')
