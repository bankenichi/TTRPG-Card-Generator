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


if __name__ == '__main__':
    unittest.main()
