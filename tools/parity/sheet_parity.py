"""Print one sheet in desktop Chromium and in the app's export WebView and compare fit state and pixels.

    python -X utf8 tools\\parity\\sheet_parity.py <sheet.html> <out dir> [--css "<extra css>"] [--no-backgrounds] [--dpi 300]

Both sides do what the exporters do to a sheet (print stylesheet, fit, background bitmaps, print),
using the shared scripts from the desktop working tree. Needs PyMuPDF and Pillow, the Android
app and its test APK installed on a running emulator or device, and adb.
"""
import argparse
import io
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ADB = os.path.expandvars(r'%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe')
PACKAGE = 'ttrpg.card.generator'
os.environ['PLAYWRIGHT_BROWSERS_PATH'] = str(ROOT / 'pdf-browser')
sys.path.insert(0, str(ROOT))

parser = argparse.ArgumentParser()
parser.add_argument('sheet', type=Path); parser.add_argument('out', type=Path)
parser.add_argument('--css', default=''); parser.add_argument('--no-backgrounds', action='store_true')
parser.add_argument('--dpi', type=int, default=300); parser.add_argument('--zoom', type=int, default=1)
args = parser.parse_args()
args.out.mkdir(parents=True, exist_ok=True)

import pdf_layout
from render_assets import font_response
from playwright.sync_api import sync_playwright

html = args.sheet.read_bytes().replace(b'\r\n', b'\n').decode('utf-8')
css = pdf_layout.PRINT_SHEET_CSS + args.css
script = ("(async () => { const s = document.createElement('style'); s.textContent = %s; document.head.append(s);"
          " await (%s)(); const overflow = (%s)(); %s return {dpr: devicePixelRatio, overflow, layout: (%s)(false)}; })()"
          % (json.dumps(css), pdf_layout.FIT_CARDS, pdf_layout.CHECK_OVERFLOW,
             '' if args.no_backgrounds else 'await (%s)([{}, %s]);' % (pdf_layout.RASTER_BACKGROUNDS, json.dumps(pdf_layout.background_plates(html))), pdf_layout.CAPTURE_LAYOUT))
(args.out / 'page.html').write_text(html, encoding='utf-8', newline='\n')
(args.out / 'script.js').write_text(script, encoding='utf-8', newline='\n')

# Desktop.
with sync_playwright() as p:
    browser = p.chromium.launch(channel='chromium', headless=True)
    page = browser.new_context(viewport={'width': 816, 'height': 1056}, device_scale_factor=1).new_page()
    def fonts(route):
        answer = font_response(route.request.url)
        if answer:
            route.fulfill(status=200, content_type=answer[0], body=answer[1], headers={'Access-Control-Allow-Origin': '*'})
        else:
            route.abort()
    page.route('**/*', fonts)
    page.emulate_media(media='screen')
    page.set_content(html, wait_until='load', timeout=120000)
    if args.zoom != 1:
        page.add_style_tag(content='html{zoom:%d}' % args.zoom)
    desktop = page.evaluate(script)
    data = page.pdf(format='Letter', print_background=True, prefer_css_page_size=True, scale=1 / args.zoom,
                    margin={'top': '0', 'right': '0', 'bottom': '0', 'left': '0'}, tagged=False, outline=False)
    browser.close()
(args.out / 'desktop.pdf').write_bytes(data)
(args.out / 'desktop.json').write_text(json.dumps(desktop), encoding='utf-8')

# Android: the SheetProbeTest loads page.html in the export WebView, evaluates script.js and prints.
def adb(*arguments, **options):
    return subprocess.run([ADB, *arguments], capture_output=True, **options)
adb('push', str(args.out / 'page.html'), '/data/local/tmp/probe-page.html', check=True)
adb('push', str(args.out / 'script.js'), '/data/local/tmp/probe-script.js', check=True)
adb('shell', f"run-as {PACKAGE} sh -c 'mkdir -p files/probe && rm -f files/probe/* && cp /data/local/tmp/probe-page.html files/probe/page.html"
             " && cp /data/local/tmp/probe-script.js files/probe/script.js'", check=True)
run = adb('shell', 'am', 'instrument', '-w', '-e', 'class', f'{PACKAGE}.SheetProbeTest', '-e', 'probe', 'true', '-e', 'print', 'true',
          f'{PACKAGE}.test/androidx.test.runner.AndroidJUnitRunner')
if b'OK (1 test)' not in run.stdout:
    sys.exit(run.stdout.decode('utf-8', 'replace')[-1500:])
for name, target in (('page.pdf', 'android.pdf'), ('result.json', 'android.json')):
    (args.out / target).write_bytes(adb('exec-out', 'run-as', PACKAGE, 'cat', f'files/probe/{name}', check=True).stdout)
android = json.loads((args.out / 'android.json').read_text(encoding='utf-8'))

# Fit state.
print('dpr', desktop['dpr'], android['dpr'], 'overflow', desktop['overflow'], android['overflow'])
print('layout identical:', desktop['layout'] == android['layout'])
if desktop['layout'] != android['layout']:
    for index, (a, b) in enumerate(zip(desktop['layout'][0]['cards'], android['layout'][0]['cards'])):
        if a != b:
            keys = [k for k in a if a[k] != b.get(k)]
            detail = ''
            if 'lines' in keys:
                detail = f"lines {len(a['lines'])}/{len(b['lines'])}"
                if len(a['lines']) == len(b['lines']):
                    worst = max(max(abs(x - y) for x, y in zip(la, lb)) for la, lb in zip(a['lines'], b['lines']))
                    detail += f' worst box difference {worst:.4f}px'
            print(f"  card {index + 1} {a['title']!r}: differs in {keys} {detail}")

# Pixels.
import fitz
from PIL import Image, ImageChops
pages = []
for name in ('desktop.pdf', 'android.pdf'):
    document = fitz.open(args.out / name)
    pix = document[0].get_pixmap(dpi=args.dpi, colorspace=fitz.csRGB, alpha=False)
    pages.append(Image.frombytes('RGB', (pix.width, pix.height), bytes(pix.samples)))
    print(name, len(document), 'page(s)', pix.width, 'x', pix.height, (args.out / name).stat().st_size, 'bytes')
if pages[0].size != pages[1].size:
    sys.exit('page sizes differ')
difference = ImageChops.difference(*pages)
bands = difference.split()
mask = ImageChops.lighter(ImageChops.lighter(bands[0], bands[1]), bands[2])
histogram = mask.histogram()
count = sum(histogram[1:])
print('differing pixels:', count, 'of', pages[0].width * pages[0].height,
      'largest difference', max((i for i, v in enumerate(histogram) if v), default=0), 'bounds', mask.getbbox())
if count:
    difference.point(lambda v: min(255, v * 32)).save(args.out / 'difference-x32.png')
    box = mask.getbbox()
    pad = 20
    crop = (max(0, box[0] - pad), max(0, box[1] - pad), min(pages[0].width, box[0] + 900), min(pages[0].height, box[1] + 500))
    strip = Image.new('RGB', ((crop[2] - crop[0]) * 3 + 8, crop[3] - crop[1]), 'white')
    for index, piece in enumerate((pages[0].crop(crop), pages[1].crop(crop), difference.crop(crop).point(lambda v: min(255, v * 32)))):
        strip.paste(piece, (index * (crop[2] - crop[0] + 4), 0))
    strip.save(args.out / 'first-difference.png')
