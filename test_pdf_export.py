"""The PDF exporter: worker runs, final checks, speed-ups and cleanup."""
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from pypdf import PdfReader, PdfWriter

import pdf_export
import pdf_layout
from pdf_layout import text_signature
from test_compact_pdf import text_pdf


def deck(path, sheets):
    path.write_text('<html><body>' + ''.join(f'<div class="page">sheet {n}</div>' for n in range(1, sheets + 1))
                    + '<script></script></body></html>', encoding='utf-8')
    return path


def fake_workers(root, fail=None, never_finish=False):
    """Stand in for the worker processes: print text pages, run the real final check."""
    def launch(mode, job_path):
        job = json.loads(job_path.read_text(encoding='utf-8'))
        if never_finish:
            return Mock(poll=Mock(return_value=None), wait=Mock(return_value=0))
        if fail:
            Path(job['result']).write_text(json.dumps({'state': 'failed', 'error': fail}), encoding='utf-8')
            return Mock(poll=Mock(return_value=1), wait=Mock(return_value=1))
        if mode == '--sheets':
            writer, records = PdfWriter(), []
            for offset, _ in enumerate(job['sources']):
                sheet = job['first_sheet'] + offset
                single = root / f'sheet-{sheet}.pdf'
                text_pdf(single, f'Sheet {sheet}')
                page = PdfReader(single).pages[0]
                record = {'sheet': sheet, 'text_signature': text_signature(f'Sheet {sheet}')}
                pdf_export._verify_page(page, record)
                records.append(record); writer.add_page(page)
            writer.write(job['pdf'])
            Path(job['progress']).write_text(str(len(records)), encoding='ascii')
            result = {'state': 'complete', 'chromium': 'test', 'sheets': records}
        else:
            result = pdf_export._check_pages(job)
        Path(job['result']).write_text(json.dumps(result), encoding='utf-8')
        return Mock(poll=Mock(return_value=0), wait=Mock(return_value=0))
    return launch


class WorkerRunTest(unittest.TestCase):
    def test_sheets_are_shared_out_in_contiguous_runs(self):
        self.assertEqual(pdf_export._ranges(10, 4), [(0, 3), (3, 6), (6, 8), (8, 10)])
        self.assertEqual(pdf_export._ranges(2, 8), [(0, 1), (1, 2)])
        self.assertEqual(sum(last - first for first, last in pdf_export._ranges(1862, 8)), 1862)

    def test_parts_from_several_workers_keep_sheet_order(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); source = deck(root / 'deck.html', 11)
            seen = []
            with patch('pdf_export._launch_worker', side_effect=fake_workers(root)):
                result = pdf_export.render_pdf([source], root / 'deck.pdf', progress=seen.append, max_workers=3)
            self.assertEqual((result['total_sheets'], result['render_workers']), (11, 3))
            self.assertEqual([page.extract_text() for page in PdfReader(root / 'deck.pdf').pages],
                             [f'Sheet {n}' for n in range(1, 12)])
            self.assertEqual([record['sheet'] for record in result['sheets']], list(range(1, 12)))
            self.assertIn('assembling', [update.get('phase') for update in seen])
            self.assertEqual(seen[-1]['state'], 'complete')
            for key in ('render_seconds', 'merge_seconds', 'check_seconds'):
                self.assertIn(key, result)

    def test_final_check_reads_every_page_of_the_merged_file(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); paths = []
            for number in (1, 2, 3):
                text_pdf(root / f'{number}.pdf', f'Sheet {number}'); paths.append(root / f'{number}.pdf')
            merged = root / 'merged.pdf'
            pdf_export._merge_parts(paths, merged)
            records = [{'sheet': n, 'text_signature': text_signature(f'Sheet {n}')} for n in (1, 2, 3)]
            job = {'pdf': str(merged), 'total': 3, 'first_index': 0, 'last_index': 3, 'records': records}
            self.assertEqual(pdf_export._check_pages(job)['pages'], 3)
            records[1]['text_signature'] = text_signature('Sheet 9')
            with self.assertRaisesRegex(ValueError, 'sheet 2'):
                pdf_export._check_pages(job)
            with self.assertRaisesRegex(ValueError, 'sheet count'):
                pdf_export._check_pages(dict(job, total=4))

    def test_sheets_are_printed_in_groups(self):
        # A print call costs the same whatever it holds; see PRINT_GROUP_SHEETS for what makes grouping safe.
        self.assertEqual(pdf_export.PRINT_GROUP_SHEETS, 16)
        self.assertIn('.page{contain:strict!important}', pdf_layout.PRINT_SHEET_CSS)
        self.assertIn('__decodedImages', pdf_layout.DECODE_MASKS)
        page = lambda head, *sheets: f'<html><head>{head}</head><body>' + ''.join(f'<div class="page">{n}</div>' for n in sheets) + '</body></html>'
        job = {'documents': [page('a', 1, 2), page('a', 3), page('b', 4)]}
        groups = [count for count, _ in pdf_export._sheet_groups(job, 2)]
        self.assertEqual(groups, [2, 1, 1])     # at most two per call, and only sheets with the same head together

    def test_sheets_are_laid_out_at_print_scale(self):
        # One device pixel per CSS pixel is what every Chromium prints at and what the
        # Android exporter fits at; any other scale gives another PDF.
        self.assertEqual(pdf_export.LAYOUT_ZOOM, 1)
        layout = [{'width': 816, 'height': 1056, 'cards': [{'bounds': [48, 24, 240, 336], 'elements': [[1, 2, 3, 4]], 'lines': []}]}]
        self.assertIs(pdf_export._unzoomed(layout), layout)

    def test_zoomed_layout_is_reported_in_sheet_pixels(self):
        # The fallback for a machine that rounds glyphs to whole pixels (Windows font smoothing off).
        zoom = pdf_export.ROUNDED_LAYOUT_ZOOM
        self.assertGreaterEqual(zoom, 8)  # 4x leaves letter pairs up to 0.09pt off
        layout = [{'width': 816 * zoom, 'height': 1056 * zoom, 'cards': [
            {'bounds': [48 * zoom, 24 * zoom, 240 * zoom, 336 * zoom], 'elements': [[zoom, 2 * zoom, 3 * zoom, 4 * zoom]],
             'characters': [['A', 10 * zoom, 20 * zoom, 5 * zoom, 7 * zoom]]}]}]
        from pdf_layout import validate_layout
        normal = pdf_export._unzoomed(layout, zoom)
        validate_layout(normal)
        self.assertEqual(normal[0]['cards'][0]['elements'], [[1, 2, 3, 4]])
        self.assertEqual(normal[0]['cards'][0]['characters'], [['A', 10, 20, 5, 7]])


class CleanupTest(unittest.TestCase):
    def test_failed_export_leaves_no_working_folder(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); source = deck(root / 'deck.html', 3)
            with patch('pdf_export._launch_worker', side_effect=fake_workers(root, fail='Missing source glyph')), \
                    self.assertRaisesRegex(ValueError, 'Missing source glyph'):
                pdf_export.render_pdf([source], root / 'deck.pdf')
            self.assertEqual(list(root.glob('.render-*')), [])
            self.assertFalse((root / 'deck.pdf').exists())

    def test_stalled_worker_is_stopped_and_cleaned_up(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); source = deck(root / 'deck.html', 1)
            launched = []
            def launch(mode, path):
                launched.append(Mock(poll=Mock(return_value=None), wait=Mock(return_value=0))); return launched[-1]
            clock = iter([0, 0, 0, 0] + [600] * 20)
            with patch('pdf_export._launch_worker', side_effect=launch), \
                    patch('pdf_export.time.monotonic', side_effect=lambda: next(clock)), self.assertRaises(TimeoutError):
                pdf_export.render_pdf([source], root / 'deck.pdf', batch_timeout_seconds=300)
            launched[0].terminate.assert_called_once()
            self.assertEqual(list(root.glob('.render-*')), [])

    def test_successful_export_leaves_only_the_pdf_and_its_report(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); source = deck(root / 'deck.html', 4)
            with patch('pdf_export._launch_worker', side_effect=fake_workers(root)):
                pdf_export.render_pdf([source], root / 'deck.pdf', max_workers=2)
            self.assertEqual(list(root.glob('.render-*')), [])
            self.assertTrue((root / 'deck.verification.json').exists())

    def test_stale_working_folders_are_removed_but_a_running_export_is_left_alone(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            crashed, unknown, running = root / '.render-crashed', root / '.render-unknown', root / '.render-running'
            for folder in (crashed, unknown, running):
                folder.mkdir(); (folder / 'part-00.pdf').write_bytes(b'x' * 100)
            (crashed / 'pid').write_text('999999', encoding='ascii')
            (running / 'pid').write_text(str(os.getpid()), encoding='ascii')
            with patch('pdf_export._pid_running', side_effect=lambda pid: pid == os.getpid()):
                self.assertEqual(pdf_export.remove_stale_work(root), 2)
            self.assertEqual([p.name for p in root.glob('.render-*')], ['.render-running'])

    def test_next_export_clears_crashed_runs_and_the_previous_pdf_of_that_kind(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); jobs = root / '.pdf-jobs'
            (root / 'Custom_Deck_Cards.html').write_text('deck', encoding='utf-8')
            (root / '.render-old').mkdir()
            old_cards, old_backs = 'a' * 32, 'b' * 32
            for name, kind in ((old_cards, 'Cards'), (old_backs, 'Backs')):
                (jobs / name).mkdir(parents=True)
                (jobs / name / 'status.json').write_text(json.dumps({'state': 'complete'}), encoding='utf-8')
                (jobs / name / 'snapshot.html').write_text('x', encoding='utf-8')
                (root / f'Custom_Deck_{kind}_{name}.pdf').write_bytes(b'%PDF')
                (root / f'Custom_Deck_{kind}_{name}.verification.json').write_text('{}', encoding='utf-8')
            with patch.object(pdf_export, 'ROOT', root), patch.object(pdf_export, 'JOBS', jobs), \
                    patch.object(pdf_export.subprocess, 'Popen', return_value=Mock(pid=999999)):
                new = pdf_export.start_export('Cards')
            self.assertFalse((root / '.render-old').exists())
            self.assertFalse((root / f'Custom_Deck_Cards_{old_cards}.pdf').exists())
            self.assertFalse((root / f'Custom_Deck_Cards_{old_cards}.verification.json').exists())
            self.assertFalse((jobs / old_cards).exists())
            self.assertTrue((root / f'Custom_Deck_Backs_{old_backs}.pdf').exists())  # the other kind stays on offer
            self.assertTrue((jobs / new / 'status.json').exists())

    def test_deck_snapshot_is_deleted_when_the_job_ends(self):
        for outcome in ('complete', 'failed'):
            with self.subTest(outcome=outcome), tempfile.TemporaryDirectory() as temp:
                root = Path(temp); snapshot = deck(root / 'snapshot.html', 1)
                job = root / 'job.json'
                job.write_text(json.dumps({'files': [str(snapshot)], 'output': str(root / 'deck.pdf'), 'status': str(root / 'status.json')}), encoding='utf-8')
                effect = None if outcome == 'complete' else ValueError('Card content overflows')
                with patch('pdf_export.render_pdf', side_effect=effect, return_value={}):
                    if effect:
                        with self.assertRaises(ValueError):
                            pdf_export._run_job(job)
                        self.assertEqual(json.loads((root / 'status.json').read_text())['state'], 'failed')
                    else:
                        pdf_export._run_job(job)
                self.assertFalse(snapshot.exists())


class RealFailureTest(unittest.TestCase):
    def test_refused_sheet_stops_the_other_workers_and_leaves_no_folder(self):
        # A stopped worker's Chromium outlives it for a moment and still holds
        # the worker's log file open; the working folder has to go all the same.
        from card_engine import generate_html
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            items = [{'name': f'Focus {n}', 'entries': [f'Rule {n} lets the bearer successfully cast instantaneous spells. ' * 4]} for n in range(70)]
            (root / 'fixture.json').write_text(json.dumps({'item': items}), encoding='utf-8')
            generate_html({'datasets': [{'file': str(root / 'fixture.json')}]}, str(root / 'deck.html'))
            deck = (root / 'deck.html').read_text(encoding='utf-8')
            # The first card's text can no longer wrap, so it is wider than its card at any size.
            spoiled = deck.replace('<p>', '<p style="white-space:nowrap">', 1)
            self.assertNotEqual(spoiled, deck)
            (root / 'deck.html').write_text(spoiled, encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'overflows its rendered bounds: Focus 0'):
                pdf_export.render_pdf([root / 'deck.html'], root / 'deck.pdf', max_workers=4)
            self.assertEqual([path.name for path in root.iterdir() if path.name.startswith('.render-') or path.suffix == '.pdf'], [])


class RealBrowserTest(unittest.TestCase):
    """End to end with the bundled Chromium, on a deck from the real engine."""
    @classmethod
    def setUpClass(cls):
        from card_engine import generate_html
        cls.folder = tempfile.TemporaryDirectory()
        root = Path(cls.folder.name)
        items = [{'name': f'Focus {n}', 'entries': [f'Rule {n} lets the bearer successfully cast instantaneous spells.']} for n in range(12)]
        (root / 'fixture.json').write_text(json.dumps({'item': items}), encoding='utf-8')
        generate_html({'datasets': [{'file': str(root / 'fixture.json')}]}, str(root / 'deck.html'))
        cls.root = root
        cls.progress = []
        cls.result = pdf_export.render_pdf([root / 'deck.html'], root / 'deck.pdf', max_workers=2, progress=cls.progress.append)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_every_sheet_is_one_letter_page_with_its_text(self):
        reader = PdfReader(self.root / 'deck.pdf')
        self.assertEqual((len(reader.pages), self.result['total_sheets']), (2, 2))
        for page in reader.pages:
            self.assertEqual(tuple(map(float, page.mediabox)), (0.0, 0.0, 612.0, 792.0))
        first, second = (page.extract_text().upper() for page in reader.pages)
        self.assertIn('FOCUS 0', first); self.assertIn('FOCUS 8', first); self.assertIn('FOCUS 11', second)
        self.assertEqual(list(self.root.glob('.render-*')), [])

    def test_an_export_checks_its_first_sheet_in_full_and_the_rest_cheaply(self):
        # Production keeps the guards a user needs; the full proof is VERIFY's (tests, parity runs).
        first, second = self.result['sheets']
        self.assertTrue(first['layout_unchanged'])
        self.assertIn('text_signature', first)
        self.assertEqual(set(second) - {'pdf_background_fill_joins'}, {'sheet'})
        self.assertEqual((self.result['layout_verified'], self.result['text_verified']), (False, False))

    def test_verify_checks_every_sheet_and_every_page(self):
        with tempfile.TemporaryDirectory() as folder:
            result = pdf_export.render_pdf([self.root / 'deck.html'], Path(folder) / 'deck.pdf', max_workers=2, verify=True)
        self.assertTrue(all(sheet['layout_unchanged'] and 'text_signature' in sheet for sheet in result['sheets']))
        self.assertEqual((result['layout_verified'], result['text_verified']), (True, True))

    def test_progress_tells_the_workbench_what_it_shows(self):
        # ui/workbench.js reads these fields while it polls /export-status.
        self.assertEqual(self.progress[0], {'state': 'rendering', 'phase': 'rendering', 'completed_sheets': 0, 'total_sheets': 2})
        counts = [step['completed_sheets'] for step in self.progress]
        self.assertEqual(counts, sorted(counts))
        phases = [step.get('phase') for step in self.progress if step['state'] == 'rendering']
        self.assertEqual(phases, sorted(phases, reverse=True))  # rendering, then assembling
        self.assertIn('assembling', phases)
        last = self.progress[-1]
        self.assertEqual((last['state'], last['completed_sheets'], last['download']), ('complete', 2, '/deck.pdf'))
        self.assertEqual(last['bytes'], (self.root / 'deck.pdf').stat().st_size)
        self.assertNotIn('sheets', last)

    def test_filtered_background_is_drawn_once_not_once_per_card(self):
        reader = PdfReader(self.root / 'deck.pdf')
        images = set()
        for page in reader.pages:
            for name, item in page['/Resources'].get('/XObject', {}).items():
                item = item.get_object()
                if item.get('/Subtype') == '/Image':
                    images.add(item.indirect_reference.idnum)
        # Nine cards per sheet used to bring nine rasterized copies each.
        self.assertGreaterEqual(len(images), 1)
        self.assertLessEqual(len(images), 4)

    def test_opaque_background_goes_into_the_pdf_as_jpeg(self):
        # Chromium compresses a bitmap again for every print call (about 0.4 s
        # for a card background at 300 DPI) but copies JPEG data as it is.
        reader = PdfReader(self.root / 'deck.pdf')
        filters = set()
        for page in reader.pages:
            for name, item in page['/Resources'].get('/XObject', {}).items():
                item = item.get_object()
                if item.get('/Subtype') == '/Image' and int(item['/Width']) > 500:
                    filters.add(str(item.get('/Filter')))
        self.assertEqual(filters, {'/DCTDecode'})

    def test_background_bitmaps_keep_transparency_and_are_shared_between_cards(self):
        from playwright.sync_api import sync_playwright
        from pdf_layout import RASTER_BACKGROUNDS
        import base64
        def uri(body):
            svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 336" preserveAspectRatio="none">'
                   '<filter id="n"><feTurbulence baseFrequency="0.04"/></filter>' + body + '</svg>')
            return 'data:image/svg+xml;base64,' + base64.b64encode(svg.encode()).decode()
        solid = uri('<rect width="240" height="336" fill="#d8c08a"/><rect width="240" height="336" filter="url(#n)" opacity="0.2"/>')
        holed = uri('<circle cx="120" cy="168" r="100" fill="#d8c08a" filter="url(#n)"/>')
        plain = 'data:image/svg+xml;base64,' + base64.b64encode(
            b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 336"><rect width="240" height="336" fill="#d8c08a"/></svg>').decode()
        card = '<div class="card" style="--bg-uri:url(\'%s\')"></div>'
        cards = ''.join(card % value for value in (solid, solid, holed, plain))
        cards += card.replace('style="', 'style="background-color:#d8c08a;') % holed
        style = ('<style>.card{position:relative;width:240px;height:336px}.card::before{content:"";position:absolute;inset:0;'
                 'background-image:var(--bg-uri);background-size:100% 100%}.card-back{width:240px;height:336px;background-size:100% 100%}</style>')
        back = '<div class="card-back" style="background-image:url(\'%s\')"></div>' % solid
        shown = "getComputedStyle(document.querySelectorAll('.card')[%d], '::before').backgroundImage.slice(0, 20)"
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel='chromium', headless=True)
            try:
                page = browser.new_page()
                page.set_content(style + cards + back)
                made = page.evaluate(RASTER_BACKGROUNDS, [{}, []])
                # Plain vector artwork is left alone. A background with holes keeps them,
                # unless the card paints an opaque colour underneath, which is then drawn in.
                self.assertEqual(sorted(value[:15] for value in made.values()),
                                 ['', 'data:image/jpeg', 'data:image/jpeg', 'data:image/png;'])
                self.assertEqual([page.evaluate(shown % index) for index in range(5)],
                                 ['url("data:image/jpeg', 'url("data:image/jpeg', 'url("data:image/png;', 'url("data:image/svg+', 'url("data:image/jpeg'])
                self.assertEqual(page.evaluate("getComputedStyle(document.querySelector('.card-back')).backgroundImage.slice(0, 20)"),
                                 'url("data:image/jpeg')
                # The long bitmap address is written once in a style rule, not into every card.
                lengths = page.evaluate("[...document.querySelectorAll('.card')].map(card => card.getAttribute('style').length)")
                self.assertTrue(all(length < 2000 for length in lengths), lengths)
                # A second sheet on the same page reuses what the first one drew.
                page.evaluate("html => document.body.insertAdjacentHTML('beforeend', html)", card % solid)
                self.assertEqual(page.evaluate(RASTER_BACKGROUNDS, [{}, []]), {})
                self.assertEqual(page.evaluate(shown % 5), 'url("data:image/jpeg')
                # A fresh page is given the bitmaps another page made.
                page.set_content(style + cards)
                self.assertEqual(page.evaluate(RASTER_BACKGROUNDS, [made, []]), {})
                self.assertEqual(page.evaluate(shown % 0), 'url("data:image/jpeg')
                self.assertEqual(page.evaluate(shown % 2), 'url("data:image/png;')
            finally:
                browser.close()

    def test_overflow_tolerance_follows_the_layout_zoom(self):
        # The exporter lays sheets out zoomed. The 1.5px allowance for borders
        # and rounding is 1.5 sheet pixels at any zoom; real overflow still fails.
        from playwright.sync_api import sync_playwright
        from pdf_layout import CHECK_OVERFLOW
        card = '''<div class="card"><div class="title">Test</div>
            <div class="content-wrapper" style="height:60px;width:200px;overflow:hidden;position:relative">
            <div class="content-inner"><p style="margin:0;position:relative;left:%spx;width:200px">Rules text.</p></div></div></div>'''
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel='chromium', headless=True)
            try:
                page = browser.new_page()
                for zoom in (pdf_export.LAYOUT_ZOOM, pdf_export.ROUNDED_LAYOUT_ZOOM):
                    for shift, flagged in ((1, []), (3, ['Test'])):
                        page.set_content('<style>html{zoom:%d}</style>' % zoom + card % shift)
                        self.assertEqual(page.evaluate(CHECK_OVERFLOW), flagged, (zoom, shift))
            finally:
                browser.close()

    def test_letters_are_spaced_as_the_font_spaces_them(self):
        # Where Chromium measures text exactly (Windows font smoothing on, the default) the sheet
        # is printed at its real size and a run of text is written as one string, which a PDF
        # reader spaces by the font's own widths. Where Chromium rounds every glyph to a whole
        # pixel, the sheet is laid out eight times larger, so each glyph is written on its own
        # at a step of an eighth of a pixel.
        import re
        raw = PdfReader(self.root / 'deck.pdf').pages[0].get_contents().get_data().decode('latin-1')
        sizes = [float(size) for size in re.findall(r'/F\d+ ([0-9.]+) Tf', raw)]
        self.assertGreater(len(sizes), 9)
        if self.result['exact_text_metrics']:
            self.assertGreaterEqual(min(sizes), 6)
            self.assertLessEqual(max(sizes), 11)
            strings = [len(glyphs) // 4 for glyphs in re.findall(r'<([0-9A-Fa-f]+)>\s*Tj', raw)]
            self.assertGreater(max(strings), 20)           # whole lines, not single letters
        else:
            zoom = pdf_export.ROUNDED_LAYOUT_ZOOM
            steps = [float(step) for step in re.findall(r'(-?[0-9.]+) 0 Td', raw)]
            self.assertGreaterEqual(min(sizes), 6 * zoom)
            self.assertTrue(all(step == int(step) for step in steps))
            self.assertGreater(sum(steps) / len(steps), 2.5 * zoom)

    def test_bundled_background_goes_into_the_pdf_exactly_as_shipped(self):
        # The parchment is not drawn by the exporting browser: the bitmap in plates/ is copied
        # into the PDF byte for byte, so every platform prints the same pixels.
        import hashlib
        manifest = json.loads((Path(pdf_export.__file__).with_name('plates') / 'manifest.json').read_text(encoding='utf-8'))
        shipped = {plate['sha256'] for entry in manifest['backgrounds'] for plate in entry['plates'].values()}
        found = set()
        for page in PdfReader(self.root / 'deck.pdf').pages:
            for name, item in page['/Resources'].get('/XObject', {}).items():
                item = item.get_object()
                if item.get('/Subtype') == '/Image' and int(item['/Width']) > 500:
                    found.add(hashlib.sha256(item._data).hexdigest())
        self.assertTrue(found)
        self.assertLessEqual(found, shipped)


if __name__ == '__main__':
    unittest.main()
