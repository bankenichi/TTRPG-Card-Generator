"""Checks every exported page goes through, shared by the desktop and Android exporters."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

import pdf_pages
from pdf_layout import text_signature

CMAP = b'''/CIDInit /ProcSet findresource begin
12 dict begin
begincmap
1 begincodespacerange
<0000> <FFFF>
endcodespacerange
2 beginbfchar
<0003> <0020>
<0387> <00660066>
endbfchar
2 beginbfrange
<0024> <0026> <0041>
<0044> <0045> [<0061> <0062>]
endbfrange
endcmap
'''
NARROW = CMAP.replace(b'<0000> <FFFF>', b'<00> <FF>').replace(b'<0003> <0020>', b'<03> <0020>').replace(
    b'<0387> <00660066>', b'<10> <0078>').replace(b'<0024> <0026> <0041>', b'<24> <26> <0058>').replace(
    b'<0044> <0045> [<0061> <0062>]', b'<44> <45> [<0079> <007A>]')


def stream(data, **entries):
    item = DecodedStreamObject(); item.set_data(data)
    for name, value in entries.items():
        item[NameObject('/' + name)] = value
    return item


def page_with(content, fonts=None, forms=None):
    """A one-page PDF, written and read back, with the given drawing commands."""
    writer = PdfWriter(); page = writer.add_blank_page(width=612, height=792)
    resources = DictionaryObject()
    font_table = DictionaryObject()
    for name, cmap in (fonts if fonts is not None else {'F1': CMAP}).items():
        font = DictionaryObject({NameObject('/Type'): NameObject('/Font'), NameObject('/Subtype'): NameObject('/Type0')})
        if cmap is not None:
            font[NameObject('/ToUnicode')] = writer._add_object(stream(cmap))
        font_table[NameObject('/' + name)] = writer._add_object(font)
    resources[NameObject('/Font')] = font_table
    if forms:
        table = DictionaryObject()
        for name, data in forms.items():
            form = stream(data, Type=NameObject('/XObject'), Subtype=NameObject('/Form'))
            form[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'): font_table})
            table[NameObject('/' + name)] = writer._add_object(form)
        resources[NameObject('/XObject')] = table
    page[NameObject('/Resources')] = resources
    page[NameObject('/Contents')] = writer._add_object(stream(content))
    buffer = io.BytesIO(); writer.write(buffer)
    return PdfReader(io.BytesIO(buffer.getvalue())).pages[0]


class PageTextTest(unittest.TestCase):
    def test_glyphs_are_read_through_each_fonts_own_table(self):
        page = page_with(b'BT\n/F1 9 Tf\n<002400250026> Tj\n[<0003>-20 <00440045>] TJ\n/F2 7 Tf\n<2425260344451003> Tj\nET\n',
                         {'F1': CMAP, 'F2': NARROW})
        self.assertEqual(pdf_pages.page_text(page), 'ABC abXYZ yzx ')

    def test_ligature_is_read_once(self):
        # The glyph's own table entry gives its letters; the annotation repeats them.
        page = page_with(b'BT\n/F1 9 Tf\n<0024> Tj\n/Span<</ActualText (ff) >> BDC\n<0387> Tj\nEMC\n<0025> Tj\nET\n')
        self.assertEqual(pdf_pages.page_text(page), 'AffB')

    def test_text_drawn_inside_a_form_is_included(self):
        page = page_with(b'BT\n/F1 9 Tf\n<0024> Tj\nET\nq\n/X1 Do\nQ\n', forms={'X1': b'BT\n/F1 9 Tf\n<00250026> Tj\nET\n'})
        self.assertEqual(pdf_pages.page_text(page), 'ABC')

    def test_anything_it_cannot_be_sure_of_is_left_to_the_full_reader(self):
        for content, fonts in [(b'BT\n/F1 9 Tf\n(ABC) Tj\nET\n', None),                  # literal string
                               (b'BT\n/F1 9 Tf\n<0024> Tj\nET\n', {'F1': None}),         # font without a table
                               (b'BT\n/F1 9 Tf\n<0099> Tj\nET\n', None),                 # glyph missing from the table
                               (b'BT\n<0024> Tj\nET\n', None),                           # text before any font
                               (b'BT\n/F1 9 Tf\n<00240> Tj\nET\n', None),                # odd number of digits
                               (b'/P <</MCID 0>> BDC\nBT\n/F1 9 Tf\n<0024> Tj\nET\nEMC\n', None)]:
            with self.subTest(content=content):
                self.assertIsNone(pdf_pages.page_text(page_with(content, fonts)))


class VerifyPageTest(unittest.TestCase):
    def record(self, text, sheet=3):
        return {'sheet': sheet, 'text_signature': text_signature(text)}

    def test_matching_page_passes_without_the_slow_reader(self):
        page = page_with(b'BT\n/F1 9 Tf\n<002400250026> Tj\nET\n')
        record = self.record('C B A')
        with mock.patch.object(type(page), 'extract_text', side_effect=AssertionError('slow reader used')):
            pdf_pages.verify_page(page, record)
        self.assertEqual(record['pdf_content_sha256'], pdf_pages.content_hash(page))

    def test_slow_reader_decides_when_the_fast_one_cannot(self):
        page = page_with(b'BT\n/F1 9 Tf\n(ABC) Tj\nET\n')
        with mock.patch.object(type(page), 'extract_text', return_value='ABC') as slow:
            pdf_pages.verify_page(page, self.record('ABC'))
        self.assertEqual(slow.call_count, 1)

    def test_missing_or_extra_text_fails(self):
        page = page_with(b'BT\n/F1 9 Tf\n<00240025> Tj\nET\n')
        for expected in ('ABC', 'A'):
            # Both readers see "AB"; the test font is too bare for pypdf's own reader.
            with self.subTest(expected=expected), mock.patch.object(type(page), 'extract_text', return_value='AB'), \
                    self.assertRaisesRegex(ValueError, 'text differs from the fitted HTML on sheet 3'):
                pdf_pages.verify_page(page, self.record(expected))

    def test_wrong_paper_or_changed_drawing_fails(self):
        page = page_with(b'BT\n/F1 9 Tf\n<0024> Tj\nET\n')
        record = self.record('A'); record['pdf_content_sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'drawing commands or sheet order changed'):
            pdf_pages.verify_page(page, record)
        writer = PdfWriter(); other = writer.add_blank_page(width=595, height=842)
        with self.assertRaisesRegex(ValueError, 'Letter paper'):
            pdf_pages.verify_page(other, self.record(''))


class GlyphPositionTest(unittest.TestCase):
    """The PDF must draw its text where the fitted HTML laid out its lines."""
    # Chromium's frame: 0.24 pt per unit, y downwards from the top of the Letter page.
    FRAME = b'.24 0 0 -.24 0 792 cm\n'

    def test_origins_follow_nested_transforms_and_line_moves(self):
        page = page_with(self.FRAME + b'q\n3.125 0 0 3.125 150 75 cm\nBT\n/F1 9 Tf\n1 0 0 -1 16 20 Tm\n<0024> Tj\n5 0 Td <0025> Tj\n4 0 Td <0026> Tj\nET\nQ\n'
                         b'q\n0 -3.125 3.125 0 300 1125 cm\nBT\n/F1 9 Tf\n1 0 0 -1 10 20 Tm\n<0024> Tj\n6 0 Td <0025> Tj\nET\nQ\n')
        # Sheet pixels: (150 + 3.125 * x) * 0.24 / 0.75, and the same for y.
        self.assertEqual([(round(x, 3), round(y, 3)) for x, y in pdf_pages.glyph_origins(page)],
                         [(64.0, 44.0), (69.0, 44.0), (73.0, 44.0), (116.0, 350.0), (116.0, 344.0)])

    def test_text_drawn_inside_a_form_is_placed_through_the_forms_frame(self):
        page = page_with(self.FRAME + b'q\n3.125 0 0 3.125 0 0 cm\n/X1 Do\nQ\n', forms={'X1': b'BT\n/F1 9 Tf\n1 0 0 -1 16 20 Tm\n<0024> Tj\nET\n'})
        self.assertEqual([(round(x, 3), round(y, 3)) for x, y in pdf_pages.glyph_origins(page)], [(16.0, 20.0)])

    def test_positions_it_cannot_follow_are_not_guessed(self):
        for content in (b'BT\n/F1 9 Tf\n1 0 0 -1 16 20 Tm\n(A) Tj\nET\n',                    # literal string
                        b'BT\n/F1 9 Tf\n1 0 0 -1 16 20 Tm\n<0024> Tj\n<0025> Tj\nET\n',       # second glyph placed by the font's width
                        b'BT\n/F1 9 Tf\n1 0 0 -1 16 20 Tm\n[<0024> -20 <0025>] TJ\n<0026> Tj\nET\n',
                        b'BT\n/F1 9 Tf\n2 Tc\n1 0 0 -1 16 20 Tm\n<0024> Tj\nET\n',             # spacing operators
                        b'BT\n/F1 9 Tf\n<0024> Tj\nET\n'):                                    # no position given
            with self.subTest(content=content):
                self.assertIsNone(pdf_pages.glyph_origins(page_with(self.FRAME + content)))

    def test_glyph_after_a_ligature_rides_on_the_positions_around_it(self):
        # Chromium lets the glyph after a ligature follow by the ligature's width. Its place
        # cannot be known without the font, so it is left out; the rest of its line is still checked.
        run = b''.join(b'%d 0 Td <0024> Tj\n' % 5 for _ in range(30))
        page = page_with(self.FRAME + b'BT\n/F1 9 Tf\n1 0 0 -1 16 20 Tm\n<0024> Tj\n' + run +
                         b'/Span<</ActualText (ff) >> BDC\n5 0 Td <0387> Tj\nEMC\n<0025> Tj\n9 0 Td <0026> Tj\nET\n')
        self.assertEqual(len(pdf_pages.glyph_origins(page)), 33)
        # More than an occasional unplaced glyph means the page is not written the way this check understands.
        loose = b''.join(b'5 0 Td <0024> Tj\n<0025> Tj\n' for _ in range(6))
        self.assertIsNone(pdf_pages.glyph_origins(page_with(self.FRAME + b'BT\n/F1 9 Tf\n1 0 0 -1 16 20 Tm\n' + loose + b'ET\n')))

    def sheet(self, lines):
        return {'width': 816, 'height': 1056, 'cards': [{'lines': lines}]}

    def test_glyphs_inside_their_lines_pass(self):
        page = page_with(self.FRAME + b'q\n3.125 0 0 3.125 150 75 cm\nBT\n/F1 9 Tf\n1 0 0 -1 16 20 Tm\n<0024> Tj\n5 0 Td <0025> Tj\n4 0 Td <0026> Tj\nET\nQ\n')
        pdf_pages.verify_positions(page, self.sheet([[64, 35, 14, 12]]), 7)

    def test_line_that_moved_fails_both_ways(self):
        page = page_with(self.FRAME + b'q\n3.125 0 0 3.125 150 75 cm\nBT\n/F1 9 Tf\n1 0 0 -1 16 20 Tm\n<0024> Tj\n5 0 Td <0025> Tj\nET\n'
                         b'BT\n/F1 9 Tf\n1 0 0 -1 16 32 Tm\n<0026> Tj\nET\nQ\n')
        pdf_pages.verify_positions(page, self.sheet([[64, 35, 14, 12], [64, 47, 6, 12]]), 7)
        # The HTML had the third letter on the first line: a glyph with no line, and a line with no glyph.
        with self.assertRaisesRegex(ValueError, 'sheet 7.*1 glyph'):
            pdf_pages.verify_positions(page, self.sheet([[64, 35, 14, 12]]), 7)
        with self.assertRaisesRegex(ValueError, 'sheet 7.*1 line'):
            pdf_pages.verify_positions(page, self.sheet([[64, 35, 14, 12], [64, 47, 6, 12], [64, 59, 20, 12]]), 7)
        # A word pushed along its own line ends up past the line's end.
        with self.assertRaisesRegex(ValueError, 'sheet 7'):
            pdf_pages.verify_positions(page, self.sheet([[64, 35, 3, 12], [64, 47, 6, 12]]), 7)

    def test_page_whose_positions_cannot_be_followed_fails(self):
        page = page_with(self.FRAME + b'BT\n/F1 9 Tf\n1 0 0 -1 16 20 Tm\n(A) Tj\nET\n')
        with self.assertRaisesRegex(ValueError, 'cannot be checked'):
            pdf_pages.verify_positions(page, self.sheet([[16, 10, 6, 12]]), 2)


class RealSheetTest(unittest.TestCase):
    """What Chromium really writes, tables, bold, italics and ligatures included."""
    def test_fast_reader_agrees_with_the_full_reader_on_a_printed_deck(self):
        from card_engine import generate_html
        import pdf_export
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            rows = [['Staff of office', '{@dice 2d6} fire'], ['Baffling effect', 'Difficult terrain']]
            items = [{'name': f'Officer {n}', 'entries': [f'The {{@b affable}} officer {n} offers {{@i fine coffee}}.',
                     {'type': 'table', 'colLabels': ['Effect', 'Result'], 'rows': rows}]} for n in range(10)]
            (root / 'fixture.json').write_text(json.dumps({'item': items}), encoding='utf-8')
            generate_html({'datasets': [{'file': str(root / 'fixture.json')}]}, str(root / 'deck.html'))
            result = pdf_export.render_pdf([root / 'deck.html'], root / 'deck.pdf', max_workers=1)
            reader = PdfReader(root / 'deck.pdf')
            self.assertEqual(len(reader.pages), 2)
            for page, record in zip(reader.pages, result['sheets']):
                fast = pdf_pages.page_text(page)
                self.assertIsNotNone(fast)
                self.assertEqual(text_signature(fast), text_signature(page.extract_text()))
                self.assertEqual(text_signature(fast), record['text_signature'])
            self.assertIn('OFFICER 9', pdf_pages.page_text(reader.pages[1]).upper())

    def test_printed_glyphs_sit_on_the_fitted_lines_and_a_moved_paragraph_is_caught(self):
        from card_engine import generate_html
        from deck_output import split_document
        from playwright.sync_api import sync_playwright
        from pdf_layout import CAPTURE_LAYOUT, FIT_CARDS, PRINT_SHEET_CSS
        from render_assets import font_css
        import pdf_export
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            long = 'The affable officer offers fine coffee to every visitor of the keep. ' * 9
            items = [{'name': f'Officer {n}', 'entries': [long, long, {'type': 'table', 'colLabels': ['Effect', 'Result'], 'rows': [['Staff', '2d6 fire']]}]}
                     for n in range(4)]
            (root / 'fixture.json').write_text(json.dumps({'item': items}), encoding='utf-8')
            generate_html({'datasets': [{'file': str(root / 'fixture.json')}]}, str(root / 'deck.html'))
            head, sheets, tail = split_document((root / 'deck.html').read_text(encoding='utf-8'))
            fonts = font_css()
            with sync_playwright() as driver:
                browser = driver.chromium.launch(channel='chromium', headless=True)
                try:
                    page = browser.new_context(viewport={'width': 816, 'height': 1056}).new_page()
                    page.route('**/*', lambda route: route.fulfill(status=200, content_type='text/css', body=fonts)
                               if route.request.url.startswith('https://fonts.googleapis.com/') else route.abort())
                    page.emulate_media(media='screen')
                    page.set_content(head + sheets[0] + tail, wait_until='load')
                    page.add_style_tag(content=PRINT_SHEET_CSS + 'html{zoom:%d}' % pdf_export.LAYOUT_ZOOM)
                    page.evaluate(FIT_CARDS)
                    fitted = pdf_export._unzoomed(page.evaluate(CAPTURE_LAYOUT, False))[0]
                    self.assertGreater(sum(len(card['lines']) for card in fitted['cards']), 40)
                    options = dict(format='Letter', print_background=True, prefer_css_page_size=True, scale=1 / pdf_export.LAYOUT_ZOOM,
                                   margin={'top': '0', 'right': '0', 'bottom': '0', 'left': '0'}, tagged=False, outline=False)
                    printed = PdfReader(io.BytesIO(page.pdf(**options))).pages[0]
                    pdf_pages.verify_positions(printed, fitted, 1)
                    # The same sheet printed after one paragraph moved down by a line no longer matches what was fitted.
                    page.evaluate("document.querySelector('.content-inner p').style.paddingTop = '1.3em'")
                    moved = PdfReader(io.BytesIO(page.pdf(**options))).pages[0]
                    with self.assertRaisesRegex(ValueError, 'not where the fitted HTML put it on sheet 1'):
                        pdf_pages.verify_positions(moved, fitted, 1)
                finally:
                    browser.close()


if __name__ == '__main__':
    unittest.main()
