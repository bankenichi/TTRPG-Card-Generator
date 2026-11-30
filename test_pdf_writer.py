"""pdf_writer: the font tables match the bundled fonts, numbers print as Skia prints them, and parts merge."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import pdf_writer
from pdf_pages import merge_parts


class PdfWriterTest(unittest.TestCase):
    def test_font_tables_describe_the_bundled_fonts(self):
        # After changing a font: tools/make_fontdata.py (it needs fontTools).
        data = pdf_writer.font_data()
        files = sorted(path.name for path in pdf_writer.FONTS.glob('*.ttf'))
        self.assertEqual(sorted(data), files)
        for name, entry in data.items():
            with self.subTest(font=name):
                self.assertEqual(hashlib.sha256((pdf_writer.FONTS / name).read_bytes()).hexdigest(), entry['sha256'])
                self.assertGreater(len(entry['widths']), max(entry['cmap'].values()))   # an advance for every glyph a character maps to
        # The ligatures Chromium forms (HarfBuzz 'liga') in the regular face.
        self.assertEqual(set(data['OpenSans-normal-400.ttf']['ligatures']), {'ff', 'fi', 'fl', 'ffi', 'ffl'})

    def test_numbers_print_as_in_chromium_pdfs(self):
        # Values and their text taken from PDFs desktop Chromium printed (SkFloatToDecimal of the float32 value).
        for value, text in ((0.24, '.23999999'), (26.8125 / 80 * 3.125, '1.04736328'), (49.624897, '49.624897'), (2.4365234375, '2.4365234'),
                            (3.125, '3.125'), (1031.25, '1031.25'), (-46200, '-46200'), (0, '0')):
            self.assertEqual(pdf_writer.decimal(value), text, value)

    def test_parts_merge_with_their_fonts_and_drawings_written_once(self):
        state = 'G' + '0' * 16
        drawing = 'X' + '1' * 16
        result = {'pages': [f'q\n/{state} gs\n/{drawing} Do\nQ\nBT\n/F2 9 Tf\n1 0 0 -1 10 20 Tm\n<0024> Tj\nET'],
                  'forms': {drawing: ['0 0 1 RG 0 0 1 rg\n0 0 10 10 re\nf', False]}, 'states': {state: '/ca 1'}, 'plates': {}, 'unsupported': []}
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            drawings = pdf_writer.Drawings()
            self.assertEqual(pdf_writer.write_part(result, drawings, folder / 'a.pdf'), 1)
            self.assertEqual(pdf_writer.write_part({**result, 'forms': {}, 'states': {}}, drawings, folder / 'b.pdf'), 1)
            self.assertEqual(merge_parts([folder / 'a.pdf', folder / 'b.pdf'], folder / 'merged.pdf'), 2)
            part, merged = (folder / 'a.pdf').stat().st_size, (folder / 'merged.pdf').stat().st_size
            # The second page adds its few hundred bytes; the font file (over 100 KB) is there once.
            self.assertLess(merged - part, 2000)
            from pypdf import PdfReader
            self.assertEqual(PdfReader(folder / 'merged.pdf').pages[1].extract_text().strip(), 'A')


if __name__ == '__main__':
    unittest.main()
