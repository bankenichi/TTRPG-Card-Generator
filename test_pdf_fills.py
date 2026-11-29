from pathlib import Path
import tempfile
import unittest

from pypdf import PdfReader,PdfWriter
from pypdf.generic import DictionaryObject,FloatObject,IndirectObject,NameObject

from pdf_fills import normalize_raw,coalesce_native_fills


PREFIX=b'.5451 0 0 rg\n/G1 gs\n'
FILLS=b'19 96 35 11 re\nf\n54 96 30 11 re\nf\n84 96 37 11 re\nf\n121 96 37 11 re\nf\n'
STATES={'/G1':DictionaryObject({NameObject('/ca'):FloatObject('.1'),NameObject('/BM'):NameObject('/Normal')})}


class PdfFillTest(unittest.TestCase):
    def test_native_rgb_stroke_and_fill_on_one_line(self):
        raw=b'.5451 0 0 RG '+PREFIX+FILLS
        result,count=normalize_raw(raw,STATES)
        self.assertEqual((result,count),(b'.5451 0 0 RG '+PREFIX+b'19 96 139 11 re\nf\n',3))

    def test_adjacent_cells_preserve_other_native_bytes_exactly(self):
        before=b'q\n.153717726 1 2 3 4 5 c\nn\n'
        after=b'0.333333333 1 2 3 4 5 cm\nBT\n<000100020003> Tj\nET\nQ\n'
        raw=before+PREFIX+FILLS+after
        result,count=normalize_raw(raw,STATES)
        self.assertEqual(count,3)
        self.assertEqual(result,before+PREFIX+b'19 96 139 11 re\nf\n'+after)
        self.assertEqual(normalize_raw(result,STATES),(result,0))

    def test_raw_decimal_adjacency_has_no_float_rounding_tolerance(self):
        raw=PREFIX+b'0 0 1.00000000000000000001 2 re\nf\n1.00000000000000000002 0 1 2 re\nf\n'
        self.assertEqual(normalize_raw(raw,STATES),(raw,0))
        exact=PREFIX+b'0 0 1.00000000000000000001 2 re\nf\n1.00000000000000000001 0 1 2 re\nf\n'
        self.assertEqual(normalize_raw(exact,STATES),(PREFIX+b'0 0 2.00000000000000000001 2 re\nf\n',1))

    def test_gaps_overlap_different_rows_and_degenerate_dimensions_unchanged(self):
        for second in (b'2 0 1 2',b'.5 0 1 2',b'1 1 1 2',b'1 0 1 3',b'1 0 0 2',b'1 0 -1 2'):
            with self.subTest(second=second):
                raw=PREFIX+b'0 0 1 2 re\nf\n'+second+b' re\nf\n'
                self.assertEqual(normalize_raw(raw,STATES),(raw,0))

    def test_no_join_across_text_graphics_state_or_clipping_operations(self):
        for intervening in (b'BT\n(x) Tj\nET\n',b'0 0 0 rg\n',b'q\n',b'0 0 10 10 re\nW\nn\n'):
            with self.subTest(intervening=intervening):
                raw=PREFIX+b'0 0 1 2 re\nf\n'+intervening+b'1 0 1 2 re\nf\n'
                self.assertEqual(normalize_raw(raw,STATES),(raw,0))

    def test_open_paths_comments_and_unreviewed_states_are_not_rewritten(self):
        for raw,states in [(b'0 0 m\n'+PREFIX+FILLS,STATES),
                           (PREFIX+FILLS.replace(b're\nf',b're\n% comment\nf'),STATES),
                           (PREFIX+FILLS,{}),
                           (PREFIX+FILLS,{'/G1':DictionaryObject({NameObject('/ca'):FloatObject('1'),NameObject('/BM'):NameObject('/Normal')})}),
                           (PREFIX+FILLS,{'/G1':DictionaryObject({**STATES['/G1'],NameObject('/SMask'):NameObject('/None')})})]:
            with self.subTest(raw=raw,states=states):self.assertEqual(normalize_raw(raw,states),(raw,0))

    def test_source_text_that_looks_like_fill_commands_is_preserved(self):
        raw=b'BT\n(Example\n'+PREFIX+FILLS+b') Tj\nET\n'
        self.assertEqual(normalize_raw(raw,STATES),(raw,0))
        with self.assertRaisesRegex(ValueError,'changed other drawing commands'):
            normalize_raw(raw+PREFIX+FILLS,STATES)

    def test_inline_image_false_match_cannot_change_image_bytes(self):
        data=b'x\n'+PREFIX+FILLS
        raw=b'BI\n/W '+str(len(data)).encode()+b' /H 1 /CS /G /BPC 8\nID '+data+b'\nEI\n'+PREFIX+FILLS
        with self.assertRaisesRegex(ValueError,'changed other drawing commands'):
            normalize_raw(raw,STATES)

    def test_normalized_content_is_a_valid_compressed_indirect_stream(self):
        from pypdf.generic import DecodedStreamObject
        writer=PdfWriter();page=writer.add_blank_page(width=612,height=792)
        page[NameObject('/Resources')]=DictionaryObject({NameObject('/ExtGState'):DictionaryObject({NameObject('/G1'):STATES['/G1']})})
        stream=DecodedStreamObject();stream.set_data(PREFIX+FILLS)
        page[NameObject('/Contents')]=writer._add_object(stream)
        self.assertEqual(coalesce_native_fills(page,writer),3)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'fills.pdf';writer.write(path)
            reader=PdfReader(path,strict=True);contents=reader.pages[0]['/Contents']
            self.assertIsInstance(reader.pages[0].raw_get('/Contents'),IndirectObject)
            self.assertEqual(contents['/Filter'],'/FlateDecode')
            self.assertEqual(contents.get_data(),PREFIX+b'19 96 139 11 re\nf\n')
            self.assertEqual([op for _,op in reader.pages[0].get_contents().operations],[b'rg',b'gs',b're',b'f'])

    def test_sheet_without_adjacent_fills_is_not_parsed(self):
        # Parsing a sheet's drawing commands takes a tenth of a second and most
        # sheets have nothing to join: no fill colour followed by two rectangles.
        from unittest import mock
        import pdf_fills
        raw=b'BT /F1 9 Tf <0041> Tj ET\n'+PREFIX+b'19 96 35 11 re\nf\n'+b'1 0 0 RG 0 0 m 5 5 l S\n'
        with mock.patch.object(pdf_fills,'parse',side_effect=AssertionError('parsed')):
            self.assertEqual(normalize_raw(raw,STATES),(raw,0))

    def test_plain_stream_is_joined_without_the_full_parse(self):
        # Chromium's streams are numbers, names, hex strings and operators only.
        # In such a stream a match at a token boundary is a run of real
        # operations, so where it sits is known without parsing 200 KB twice.
        from unittest import mock
        import pdf_fills
        before=b'q\n1 0 0 1 0 0 cm\nBT\n/F1 9 Tf\n[<0041>-12 <0042>]TJ\nET\n0 0 5 5 re\nf\n'
        after=b'Q\nBT\n<000100020003> Tj\nET\n'
        with mock.patch.object(pdf_fills,'parse',side_effect=AssertionError('parsed')):
            self.assertEqual(normalize_raw(before+PREFIX+FILLS+after,STATES),(before+PREFIX+b'19 96 139 11 re\nf\n'+after,3))
            # A state that was not reviewed is passed over, as before.
            other=PREFIX.replace(b'/G1',b'/G9')
            self.assertEqual(normalize_raw(before+other+FILLS+PREFIX+FILLS,STATES),(before+other+FILLS+PREFIX+b'19 96 139 11 re\nf\n',3))

    def test_anything_unusual_goes_through_the_full_parse(self):
        from unittest import mock
        import pdf_fills
        unusual=[b'BT\n(text) Tj\nET\n'+PREFIX+FILLS,             # literal string
                 b'% note\n'+PREFIX+FILLS,                        # comment
                 b'/P <</MCID 0>> BDC\n'+PREFIX+FILLS,            # dictionary
                 b'[<00 41>] TJ\n'+PREFIX+FILLS,                  # white space inside a hex string
                 b'[1 f 2] TJ\n'+PREFIX+FILLS,                    # array with something else in it
                 b'true '+PREFIX+FILLS,                           # keyword operand
                 b'0 0 m\n'+PREFIX+FILLS,                         # open path
                 b'7 '+PREFIX+FILLS,                              # extra operand before the colour
                 PREFIX+FILLS+b'158 96 10 11 re f\n']             # the run goes on in another spelling
        for raw in unusual:
            with self.subTest(raw=raw):
                self.assertIsNone(pdf_fills.positional(raw,STATES))
                with mock.patch.object(pdf_fills,'parse',side_effect=AssertionError('parsed')):
                    with self.assertRaises(AssertionError):normalize_raw(raw,STATES)

    def test_ligature_annotations_do_not_force_the_full_parse(self):
        # Chromium marks a ligature glyph with the letters it stands for. That one
        # fixed form holds a short string with no white space, where no fill block fits.
        from unittest import mock
        import pdf_fills
        for letters in (b'(ff)',b'(f\\))',b'<FEFF00660066>'):
            ligature=b'BT\n/Span<</ActualText '+letters+b' >> BDC\n<0387> Tj\nEMC\nET\n'
            raw=ligature+PREFIX+FILLS+ligature
            with self.subTest(letters=letters):
                self.assertEqual(pdf_fills.positional(raw,STATES),pdf_fills.parsed(raw,STATES))
                with mock.patch.object(pdf_fills,'parse',side_effect=AssertionError('parsed')):
                    self.assertEqual(normalize_raw(raw,STATES),(ligature+PREFIX+b'19 96 139 11 re\nf\n'+ligature,3))
        for odd in (b'/Span<</ActualText (f f) >> BDC\n',b'/Span<</ActualText (f(f)) >> BDC\n',b'/Span<</Lang (en) >> BDC\n'):
            with self.subTest(odd=odd):self.assertIsNone(pdf_fills.positional(odd+PREFIX+FILLS,STATES))

    def test_both_routes_agree(self):
        import pdf_fills
        clean=[PREFIX+FILLS,b'q\n'+PREFIX+FILLS+b'Q\n'+PREFIX+FILLS,PREFIX+b'0 0 1 2 re\nf\n2 0 1 2 re\nf\n',
               b'0 0 5 5 re\nW\nn\n'+PREFIX+FILLS,PREFIX+FILLS+PREFIX.replace(b'/G1',b'/G9')+FILLS,
               b'.5451 0 0 RG '+PREFIX+FILLS+b'BT\n<0041> Tj\nET\n']
        for raw in clean:
            with self.subTest(raw=raw):
                self.assertEqual(pdf_fills.positional(raw,STATES),pdf_fills.parsed(raw,STATES))


if __name__=='__main__':unittest.main()
