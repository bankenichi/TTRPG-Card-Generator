"""What keeps a deck and its PDF the same on Windows and on Android.

The end-to-end proof is the parity check in docs/reviews/2026-11-29-pdf-export.md, which
needs an Android device. These tests hold the pieces it rests on.
"""
import io
import json
import math
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'tools'))

import card_controller
import deck_build
import pdf_export
import pdf_layout
import render_assets
from card_engine import generate_html, load_svg_as_data_uri


def fixture(root, name, count):
    path = Path(root, name + '.json')
    path.write_text(json.dumps({'item': [{'name': f'{name} {n}', 'entries': ['The affable officer offers fine coffee.']}
                                         for n in range(count)]}), encoding='utf-8')
    return {'name': name, 'file': str(path), 'filters': {}}


class DeckFileTest(unittest.TestCase):
    def test_deck_has_the_same_line_ends_on_every_platform(self):
        with tempfile.TemporaryDirectory() as folder:
            for datasets in ([fixture(folder, 'Wand', 3)], [fixture(folder, 'Wand', 3), fixture(folder, 'Rod', 12)]):
                target = Path(folder, 'deck.html')
                with patch('source_labels.load_source_labels', return_value={}):
                    result = card_controller.generate_html_isolated({'datasets': datasets}, str(target))
                data = target.read_bytes()
                self.assertGreater(result['card_count'], 0)
                self.assertNotIn(b'\r', data)
                self.assertIn(b'\n', data)

    def test_categories_are_joined_behind_one_head_and_one_fit_script(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder, 'deck.html')
            with patch('source_labels.load_source_labels', return_value={}):
                result = deck_build.generate_deck({'datasets': [fixture(folder, 'Wand', 3), fixture(folder, 'Rod', 12)]},
                                                  str(target), generate_html, folder)
            text = target.read_text(encoding='utf-8')
            self.assertEqual((result['card_count'], result['item_count']), (15, 15))
            self.assertEqual((text.count('<head>'), text.count('<script>'), text.count('<div class="page">')), (1, 1, 3))
            self.assertLess(text.index('Wand 2'), text.index('Rod 0'))
            self.assertEqual(list(Path(folder).glob('.deck-*')), [])       # the working folder is gone

    def test_a_request_that_matches_nothing_gives_an_empty_deck(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder, 'deck.html')
            empty = [fixture(folder, 'Wand', 0), fixture(folder, 'Rod', 0)]
            self.assertEqual(deck_build.generate_deck({'datasets': empty}, str(target), generate_html, folder)['card_count'], 0)
            self.assertEqual(target.read_text(encoding='utf-8'), deck_build.EMPTY_DECK)


class FontTest(unittest.TestCase):
    def test_fonts_are_served_by_address_and_nothing_else_is(self):
        kind, css = render_assets.font_response('https://fonts.googleapis.com/css2?family=Open+Sans')
        self.assertEqual(kind, 'text/css')
        addresses = set(re.findall(r'url\((https://fonts\.gstatic\.com/[^)]+)\)', css.decode('utf-8')))
        self.assertEqual(len(addresses), 5)                                # regular, bold, italic, bold italic, card suits
        for address in addresses:
            kind, data = render_assets.font_response(address)
            self.assertEqual((kind, data[:4]), ('font/ttf', b'\x00\x01\x00\x00'))
        self.assertEqual(set(render_assets.font_files()), addresses)
        self.assertIsNone(render_assets.font_response('https://example.com/font.ttf'))
        self.assertNotIn('base64', css.decode('utf-8'))                    # 272 faces share five files

    def test_card_suits_come_from_a_bundled_font_in_every_family(self):
        # Open Sans has no suits; left to the system, Windows draws black symbols and Android wider
        # colour emoji, and the deck's tables wrap differently (Deck of Many Things, Deck of Miscellany).
        css = render_assets.font_css()
        (suits,) = [face for face in render_assets.fallback_faces() if face['range'] == 'U+2660-2667']
        self.assertEqual(suits['data'][:4], b'\x00\x01\x00\x00')
        families = ['Open Sans'] + [render_assets.pinned_family(size) for size in render_assets.PINNED_SIZES]
        for family in families:
            for style, weight in (('normal', '400'), ('normal', '700'), ('italic', '400'), ('italic', '700')):
                rule = "@font-face{font-family:'%s';font-style:%s;font-weight:%s;src:url(%s) format('truetype');unicode-range:U+2660-2667;" % (
                    family, style, weight, suits['url'])
                self.assertIn(rule, css, (family, style, weight))

    def test_bold_italic_is_a_real_face(self):
        # Without one, each browser build fakes it its own way (a slanted bold or an emboldened italic).
        self.assertIn(('italic', '700'), {(face['style'], face['weight']) for face in render_assets.font_faces()})

    def test_every_size_has_a_family_with_whole_pixel_metrics_that_android_leaves_alone(self):
        css = render_assets.font_css()
        rule = re.compile(r"@font-face\{font-family:'Open Sans ([0-9.]+)px';font-style:(\w+);font-weight:(\d+);.*?"
                          r"ascent-override:([0-9.]+)%;descent-override:([0-9.]+)%;line-gap-override:0%;\}")
        found = rule.findall(css)
        # Open Sans and each fallback font, all with the same whole-pixel metrics.
        self.assertEqual(len(found), len(render_assets.PINNED_SIZES) * 4 * (1 + len(render_assets.fallback_faces())))
        metrics = {(face['style'], face['weight']): face['metrics'] for face in render_assets.font_faces()}
        for size, style, weight, ascent, descent in found:
            size, ascent, descent = float(size), float(ascent) / 100 * float(size), float(descent) / 100 * float(size)
            real_ascent, real_descent = metrics[(style, weight)]
            # What Chromium on Windows rounds the font's own metrics to at this size.
            self.assertEqual(math.floor(ascent + 0.5), math.floor(real_ascent * size + 0.5), (size, style, weight))
            self.assertEqual(math.floor(descent + 0.5), math.floor(real_descent * size + 0.5), (size, style, weight))
            # Chromium on Android takes a pixel from the ascent when the descent rounds down. This one never does.
            self.assertGreater(descent, math.floor(descent + 0.5) - 0.5)
            self.assertLess(descent, math.floor(descent + 0.5))
        self.assertEqual(render_assets.pinned_family(9.5), 'Open Sans 9.5px')
        self.assertEqual(render_assets.pinned_family(10.0), 'Open Sans 10px')
        self.assertEqual((render_assets.PINNED_SIZES[0], render_assets.PINNED_SIZES[-1]), (4.0, 12.0))

    def test_fit_script_gives_each_size_its_family_and_only_quarter_pixel_sizes(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder, 'deck.html')
            generate_html({'datasets': [fixture(folder, 'Wand', 1)]}, str(target))
            script = target.read_text(encoding='utf-8')
        self.assertIn("""const face = (size) => "'Open Sans " + size + "px', 'Open Sans', sans-serif";""", script)
        self.assertIn('const snap = (size) => Math.floor(size * 4 + 1e-6) / 4;', script)
        for line in ("inner.style.setProperty('font-family', face(size));", "inner.style.setProperty('--cell-size', snap(size * 0.9) + 'px');",
                     "inner.style.setProperty('--cell-font', face(snap(size * 0.9)));", "title.style.setProperty('font-family', face(snap(Math.max(size * 1.04, 7))));",
                     "meta.style.setProperty('font-family', face(small));", "footer.style.setProperty('font-family', face(small));"):
            self.assertIn(line, script)
        self.assertIn('font-size: var(--cell-size, 0.9em) !important; font-family: var(--cell-font, inherit);', script)
        # The table columns are set by the script wherever a CSS pixel is a device pixel.
        self.assertIn('const exactPixels = window.devicePixelRatio === 1', script)
        self.assertIn("group.className = 'fitted-columns'", script)
        self.assertNotIn('<meta name="viewport"', script)


class BackgroundPlateTest(unittest.TestCase):
    def test_every_bundled_filtered_background_has_a_current_plate(self):
        import build_background_plates
        self.assertEqual(build_background_plates.check(), 0)
        names = [path.name for path, _ in build_background_plates.bundled()]
        self.assertIn('parchment-background.svg', names)
        self.assertIn('card-back.svg', names)
        self.assertEqual([plate['name'] for plate in pdf_layout.background_plates()], names)

    def test_plates_are_named_by_the_address_the_engine_gives_the_artwork(self):
        plates = {plate['name']: plate for plate in pdf_layout.background_plates()}
        front, back = plates['parchment-background.svg'], plates['card-back.svg']
        self.assertEqual(front['uri'], load_svg_as_data_uri('parchment-background.svg', force_stretch=True))
        self.assertEqual(sorted(front['sizes']), ['234x330', '330x234'])    # inside a portrait and a landscape card
        self.assertEqual(sorted(back['sizes']), ['234x330'])     # a back is a portrait card's inside too
        self.assertTrue(all(value.startswith('data:image/jpeg;base64,/9j/') for value in front['sizes'].values()))
        # The parchment and the backs are square: the card's rounded frame is their only clip, so no pale corner shows.
        self.assertIsNone(front['radius'])
        self.assertIsNone(back['radius'])
        document = "<div style=\"--bg-uri: url('%s')\"></div>" % front['uri']
        self.assertEqual([plate['name'] for plate in pdf_layout.background_plates(document)], ['parchment-background.svg'])
        self.assertEqual(pdf_layout.background_plates('<div></div>'), [])

    def test_plate_replaces_the_artwork_and_square_artwork_is_not_clipped(self):
        from playwright.sync_api import sync_playwright
        plate = next(item for item in pdf_layout.background_plates() if item['name'] == 'parchment-background.svg')
        style = ('<style>.card{position:relative;width:234px;height:330px;background-color:#f1f8e9}.card::before{content:"";position:absolute;'
                 'inset:0;background-image:var(--bg-uri);background-size:100% 100%}</style>')
        cards = "<div class=\"card\" style=\"--bg-uri:url('%s')\"></div>" % plate['uri'] * 2
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel='chromium', headless=True)
            try:
                page = browser.new_page()
                page.set_content(style + cards)
                # Nothing is drawn by the browser: no bitmap comes back.
                self.assertEqual(page.evaluate(pdf_layout.RASTER_BACKGROUNDS, [{}, [plate]]), {})
                shown = page.evaluate("[...document.querySelectorAll('.card')].map(card => { const s = getComputedStyle(card, '::before');"
                                      " return [s.backgroundImage.slice(0, 27), s.borderTopLeftRadius]; })")
                self.assertEqual(shown, [['url("data:image/jpeg;base64', '0px']] * 2)
                self.assertEqual(page.evaluate("getComputedStyle(document.querySelector('.card'), '::before').backgroundImage"),
                                 'url("%s")' % plate['sizes']['234x330'])
                self.assertEqual(page.evaluate('document.querySelectorAll("style").length'), 2)   # one shared rule set
            finally:
                browser.close()


class TextMeasurementTest(unittest.TestCase):
    def test_a_machine_that_rounds_glyphs_gets_the_zoomed_layout_and_says_so(self):
        # Chromium on Windows rounds every glyph to a whole pixel when font smoothing is off.
        from pypdf import PdfReader
        with tempfile.TemporaryDirectory() as folder:
            deck = Path(folder, 'deck.html')
            generate_html({'datasets': [fixture(folder, 'Wand', 2)]}, str(deck))
            for exact, zoom in ((True, 1), (False, pdf_export.ROUNDED_LAYOUT_ZOOM)):
                with self.subTest(exact=exact), patch.object(pdf_export, '_exact_text_metrics', return_value=exact):
                    result = pdf_export._render_sheets({'documents': [deck.read_text(encoding='utf-8')], 'first_sheet': 1,
                                                        'pdf': str(Path(folder, f'{zoom}.pdf'))})
                    self.assertEqual(result['exact_text_metrics'], exact)
                    page = PdfReader(Path(folder, f'{zoom}.pdf')).pages[0]
                    self.assertEqual(tuple(map(float, page.mediabox)), (0.0, 0.0, 612.0, 792.0))
                    sizes = [float(size) for size in re.findall(r'/F\d+ ([0-9.]+) Tf', page.get_contents().get_data().decode('latin-1'))]
                    self.assertGreaterEqual(min(sizes), 6 * zoom)
                    self.assertLessEqual(max(sizes), 11 * zoom)

    def test_this_machine_is_measured_not_assumed(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel='chromium', headless=True)
            try:
                page = browser.new_page()
                page.route('**/*', pdf_export._answer_fonts)
                exact = pdf_export._exact_text_metrics(page)
                width = page.evaluate(pdf_export.MEASURE_TEXT, ['Open Sans', 7, 'Instantaneous'])
            finally:
                browser.close()
        import font_metrics
        expected = sum(font_metrics.REGULAR[letter] for letter in 'Instantaneous') * 7 / font_metrics.UNITS_PER_EM
        # Exact: the font's own width to 1/64 px. Rounded: every glyph on a whole pixel.
        self.assertEqual(exact, abs(width - expected) < 0.05)
        if not exact:
            self.assertEqual(width, round(width))


if __name__ == '__main__':
    unittest.main()
