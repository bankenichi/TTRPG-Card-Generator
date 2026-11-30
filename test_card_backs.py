"""A card back is a card built from layers: a background (bundled or uploaded) and an emblem drawn over it."""
import base64
import os
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

import card_engine
from card_engine import back_layers, generate_backs_html, load_svg_as_data_uri
from deck_output import split_document
from render_assets import validate_custom_assets

ROOT = Path(__file__).resolve().parent
os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH', str(ROOT / 'pdf-browser'))


def png(width=4, height=4, alpha=128):
    """A small valid PNG: one colour, partly transparent."""
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    rows = b''.join(b'\x00' + bytes((90, 74, 47, alpha)) * width for _ in range(height))
    data = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))
    return 'data:image/png;base64,' + base64.b64encode(data).decode()


def svg_uri(text):
    return 'data:image/svg+xml;base64,' + base64.b64encode(text.encode()).decode()


PLAIN_EMBLEM = svg_uri('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><circle cx="5" cy="5" r="4" fill="#123456"/></svg>')
GRADIENT_EMBLEM = svg_uri('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><defs><linearGradient id="g"/></defs>'
                          '<circle cx="5" cy="5" r="4" fill="url(#g)"/></svg>')


class BackLayersTest(unittest.TestCase):
    def test_default_back_is_the_tan_base_with_the_default_emblem_drawn(self):
        background, colours, drawn, mask = back_layers({})
        self.assertEqual(background, load_svg_as_data_uri('card-back.svg', force_stretch=True))
        self.assertEqual(colours, card_engine.BACK_COLOURS['card-back.svg'])
        self.assertEqual(drawn, card_engine.inline_svg('watermark-emblem.svg', 'watermark'))
        self.assertEqual(mask, '')

    def test_background_and_emblem_are_chosen_separately(self):
        background, colours, drawn, mask = back_layers({'selectedAssets': {'cardBack': 'card-back-3.svg', 'emblem': 'watermark-emblem-4.svg'}})
        self.assertEqual(background, load_svg_as_data_uri('card-back-3.svg', force_stretch=True))
        self.assertEqual(colours, card_engine.BACK_COLOURS['card-back-3.svg'])
        self.assertEqual(drawn, card_engine.inline_svg('watermark-emblem-4.svg', 'watermark'))
        self.assertEqual(mask, '')

    def test_no_emblem(self):
        _, _, drawn, mask = back_layers({'selectedAssets': {'emblem': 'None'}})
        self.assertEqual((drawn, mask), ('', ''))

    def test_a_back_that_no_longer_exists_falls_back_to_the_default(self):
        # The six fixed backs of before (card-back-4.svg and on) were replaced by three backgrounds and the emblems.
        background, colours, _, _ = back_layers({'selectedAssets': {'cardBack': 'card-back-4.svg', 'emblem': 'missing.svg'}})
        self.assertEqual(background, load_svg_as_data_uri('card-back.svg', force_stretch=True))
        self.assertEqual(colours, card_engine.BACK_COLOURS['card-back.svg'])

    def test_uploads(self):
        upload = png()
        background, colours, drawn, mask = back_layers({'customAssets': {'cardBack': upload, 'emblem': upload}})
        self.assertEqual(background, upload)                 # a bitmap is shown as it is
        self.assertEqual(colours, card_engine.UPLOADED_BACK_COLOURS)
        self.assertEqual((drawn, mask), ('', upload))         # a bitmap emblem stays a mask in the emblem's ink
        _, _, drawn, mask = back_layers({'customAssets': {'emblem': PLAIN_EMBLEM}})
        self.assertIn('class="watermark"', drawn)             # plain shapes are drawn inline
        self.assertEqual(mask, '')
        _, _, drawn, mask = back_layers({'customAssets': {'emblem': GRADIENT_EMBLEM}})
        self.assertEqual((drawn, mask), ('', GRADIENT_EMBLEM))
        background, _, _, _ = back_layers({'customAssets': {'cardBack': PLAIN_EMBLEM}})
        self.assertIn('preserveAspectRatio="none"', base64.b64decode(background.split(',', 1)[1]).decode())

    def test_backs_document(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp, 'backs.html')
            generate_backs_html({'customAssets': {'emblem': png()}}, str(path))
            _, sheets, _ = split_document(path.read_text(encoding='utf-8'))
            self.assertEqual(sheets[0].count('class="card portrait back"'), 9)     # a masked emblem keeps ::after
            self.assertEqual(sheets[0].count("--watermark-uri: url('data:image/png;base64,"), 9)


class UploadValidationTest(unittest.TestCase):
    def test_svg_and_png_uploads_are_accepted(self):
        validate_custom_assets({'background': PLAIN_EMBLEM, 'emblem': png()})

    def test_other_uploads_are_refused(self):
        for uri, message in (('data:image/jpeg;base64,AAAA', 'must be a base64 SVG or PNG image'),
                             ('data:image/png;base64,' + base64.b64encode(b'GIF89a').decode(), 'is not a PNG image'),
                             ('data:image/png;base64,***', 'base64')):
            with self.subTest(uri=uri[:24]), self.assertRaisesRegex(Exception, message):
                validate_custom_assets({'emblem': uri})


class BacksPdfDrawingTest(unittest.TestCase):
    """The PDF drawer draws a back as it draws a front: the background's plate, then the emblem as art."""

    def draw(self, payload):
        from playwright.sync_api import sync_playwright
        import pdf_layout
        from pdf_export import _draw_sheets
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp, 'Custom_Deck_Backs.html')
            generate_backs_html(payload, str(path))
            head, sheets, tail = split_document(path.read_text(encoding='utf-8'))
            document = head + sheets[0] + tail
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel='chromium', headless=True)
            try:
                page = browser.new_page(viewport={'width': 816, 'height': 1056})
                page.route('**/*', lambda route: route.abort() if route.request.url.startswith('http') else route.continue_())
                page.set_content(document)
                page.evaluate(pdf_layout.FIT_CARDS)
                self.assertEqual(page.evaluate(pdf_layout.CHECK_OVERFLOW), [])
                page.evaluate(pdf_layout.RASTER_BACKGROUNDS, [{}, pdf_layout.background_plates(document)])
                return _draw_sheets(page, 1)
            finally:
                browser.close()

    def test_bundled_back_is_drawn_with_its_plate_and_emblem(self):
        drawn = self.draw({'selectedAssets': {'cardBack': 'card-back-2.svg', 'emblem': 'watermark-emblem-5.svg'}})
        self.assertIsNotNone(drawn)
        self.assertEqual(sorted(drawn['plates'].values()), ['plate:card-back-2.svg:234x330'])
        self.assertEqual(len(drawn['pages']), 1)
        self.assertTrue(drawn['forms'])                       # the cards' frames and the emblem's drawing

    def test_masked_emblem_is_left_to_chromium(self):
        self.assertIsNone(self.draw({'customAssets': {'emblem': png()}}))


if __name__ == '__main__':
    unittest.main()
