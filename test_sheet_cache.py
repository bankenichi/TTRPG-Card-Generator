"""A sheet kept fitted (ui/sheet_cache.js, filled as soon as a deck is made) shows as the sheet fitted live: the viewer
shows the kept copy instead of fitting the sheet again. Every line of text breaks where it did and sits where it did.
Not to the pixel: Chromium lays a table out afresh up to 1/64 px off from a table laid out again and again while its
cards were fitted, which moves the shading at the edges of some letters (approved, 2026-12-06)."""
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH', str(ROOT / 'pdf-browser'))
ORIGIN = 'http://127.0.0.1:51998'

# Every run of text on the sheet: its lines (count and boxes).
LINES = """(id) => { const d = document.getElementById(id).contentDocument, range = d.createRange(), out = [];
  const walk = d.createTreeWalker(d.body, NodeFilter.SHOW_TEXT); let node;
  while ((node = walk.nextNode())) { if (!node.data.trim() || /^(SCRIPT|STYLE)$/.test(node.parentNode.nodeName)) continue;
    range.selectNodeContents(node); out.push([node.data, [...range.getClientRects()].map(b => [b.x, b.y, b.width, b.height])]); }
  return out; }"""

# The viewer's sheet frame: one Letter sheet at 96 dpi, with its margin.
SHOW = """async ([name, source, kept]) => {
  const frame = document.createElement('iframe'); frame.id = name;
  frame.style.cssText = 'display:block;width:856px;height:1096px;border:0';
  const loaded = new Promise(resolve => frame.addEventListener('load', resolve, {once: true}));
  if (kept) frame.srcdoc = source; else frame.src = source;
  document.body.append(frame); await loaded;
  const root = frame.contentDocument.documentElement;
  if (!kept) await new Promise(resolve => { if (root.dataset.fitted) return resolve();
    new MutationObserver((_, watch) => { if (root.dataset.fitted) { watch.disconnect(); resolve(); } })
      .observe(root, {attributes: true, attributeFilter: ['data-fitted']}); });
  await frame.contentDocument.fonts.ready;
  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  return kept ? null : SheetCache.capture(frame);
}"""


class SheetCacheTest(unittest.TestCase):
    def test_a_kept_sheet_shows_exactly_as_the_sheet_fitted_live(self):
        from card_engine import generate_html
        from deck_output import write_batches
        from playwright.sync_api import sync_playwright
        from PIL import Image, ImageChops
        from render_assets import font_response
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            long = 'The affable officer offers {@b fine coffee} to every {@i visitor} of the keep, and asks nothing back. '
            rows = [['Staff of office', '{@dice 2d6} fire'], ['Baffling effect', 'Difficult terrain']]
            items = [{'name': f'Officer {n}', 'rarity': 'rare', 'entries': [long * (1 + n % 4),
                      {'type': 'table', 'colLabels': ['Effect', 'Result'], 'rows': rows}, {'type': 'list', 'items': [long, 'Short.']}]}
                     for n in range(14)]
            (root / 'fixture.json').write_text(json.dumps({'item': items}), encoding='utf-8')
            generate_html({'datasets': [{'file': str(root / 'fixture.json')}]}, str(root / 'Custom_Deck_Cards.html'))
            files = write_batches(root / 'Custom_Deck_Cards.html')['files']
            self.assertGreaterEqual(len(files), 2)
            host = '<!DOCTYPE html><html><body style="margin:0"><script>%s</script></body></html>' % (ROOT / 'ui' / 'sheet_cache.js').read_text(encoding='utf-8')

            def answer(route):
                path = urlsplit(route.request.url).path
                font = font_response(route.request.url)
                if font:
                    route.fulfill(status=200, content_type=font[0], body=font[1])
                elif path == '/':
                    route.fulfill(body=host, content_type='text/html')
                elif (root / path[1:]).is_file():
                    route.fulfill(path=str(root / path[1:]))
                else:
                    route.abort()

            with sync_playwright() as driver:
                browser = driver.chromium.launch(channel='chromium', headless=True)
                try:
                    for name in files:
                        page = browser.new_context(viewport={'width': 900, 'height': 1200}).new_page()
                        errors = []
                        page.on('pageerror', lambda error: errors.append(str(error)))
                        page.route('**/*', answer)
                        page.goto(ORIGIN + '/')
                        html = page.evaluate(SHOW, ['live', f'{ORIGIN}/{name}', False])
                        self.assertNotIn('<script', html)
                        live = Image.open(io.BytesIO(page.locator('#live').screenshot())).convert('RGB')
                        live_lines = page.evaluate(LINES, 'live')
                        page.evaluate("document.getElementById('live').remove()")
                        page.evaluate(SHOW, ['kept', html, True])
                        kept = Image.open(io.BytesIO(page.locator('#kept').screenshot())).convert('RGB')
                        kept_lines = page.evaluate(LINES, 'kept')
                        self.assertEqual([text for text, _ in live_lines], [text for text, _ in kept_lines], f'{name}: text differs')
                        for (text, a), (_, b) in zip(live_lines, kept_lines):
                            self.assertEqual(len(a), len(b), f'{name}: {text[:40]!r} breaks into other lines')
                            for box_a, box_b in zip(a, b):
                                self.assertLessEqual(max(abs(x - y) for x, y in zip(box_a, box_b)), 2 / 64, f'{name}: {text[:40]!r} moved')
                        # The sheet as a whole: the same size, and any difference only the shading at letters' edges.
                        self.assertEqual(live.size, kept.size)
                        changed = sum(1 for pixel in ImageChops.difference(live, kept).getdata() if pixel != (0, 0, 0))
                        self.assertLess(changed, live.size[0] * live.size[1] // 200, f'{name}: {changed} pixels differ')
                        self.assertEqual(errors, [])
                        page.context.close()
                finally:
                    browser.close()


if __name__ == '__main__':
    unittest.main()
