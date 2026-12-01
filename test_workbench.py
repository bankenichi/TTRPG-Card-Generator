"""Exercise selection contracts and the bounded viewer in an actual JS engine."""
import base64
import json
import os
from pathlib import Path
import tempfile
import unittest

from deck_output import split_document, write_batches
from workbench_ui import render_workbench, render_viewer, render_setup, render_installer, render_about

ROOT = Path(__file__).resolve().parent
# The bundled browser, as the app uses it (and as other test modules set it when the whole suite runs).
os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH', str(ROOT / 'pdf-browser'))


class WorkbenchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        cls.driver = sync_playwright().start()
        cls.browser = cls.driver.chromium.launch(channel='chromium', headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.driver.stop()

    def setUp(self):
        self.context = self.browser.new_context(viewport={'width': 1280, 'height': 900})
        self.page = self.context.new_page()
        self.errors = []
        self.page.on('pageerror', lambda error: self.errors.append(str(error)))
        self.catalog = {'Items': {'file': 'items.json', 'playtestFile': ['pt.json'],
                                 'filters': {'rarity': ['common', 'rare'], 'playtest': ['Official', 'Playtest']}},
                        'Skills': {'file': 'skills.json', 'filters': {'ability': ['str', 'dex']}}}
        self.html = render_workbench(json.dumps(self.catalog), json.dumps({
            'backgrounds': ['parchment-background.svg'], 'watermarks': ['watermark-emblem.svg'], 'cardBacks': ['card-back.svg']}))
        self.replies = {}
        self.context.route('**/*', self.route)

    def tearDown(self):
        self.context.close()
        self.assertEqual(self.errors, [])

    def route(self, route):
        from urllib.parse import urlsplit
        path = urlsplit(route.request.url).path
        if path == '/':
            route.fulfill(body=self.html, content_type='text/html')
        elif path == '/about':
            route.fulfill(body=render_about(), content_type='text/html')
        elif path.startswith(('/icons/', '/fonts/')) and (ROOT / path[1:]).is_file():
            route.fulfill(path=str(ROOT / path[1:]))
        elif path in self.replies:
            route.fulfill(body=json.dumps(self.replies[path]), content_type='application/json')
        elif path.endswith('.html'):
            route.fulfill(body='<html><body style="margin:0"><p>Original sheet</p></body></html>', content_type='text/html')
        else:
            route.fulfill(status=404, body='Not found')

    def open(self):
        self.page.goto('http://127.0.0.1:51999/')

    def payload(self):
        return self.page.evaluate('WorkbenchTools.buildPayload()')

    def test_srd_attribution_is_once_on_about_and_absent_from_card_viewer(self):
        phrase='This work includes material from the System Reference Document 5.2.1'
        expected=('This work includes material from the System Reference Document 5.2.1 (“SRD 5.2.1”) '
                  'by Wizards of the Coast LLC, available at https://www.dndbeyond.com/srd. '
                  'The SRD 5.2.1 is licensed under the Creative Commons Attribution 4.0 International License, '
                  'available at https://creativecommons.org/licenses/by/4.0/legalcode.')
        self.assertEqual(render_about().count(phrase),1)
        for html in (self.html,render_setup(False),render_viewer({'files':[],'sheet_count':0,'kind':'Cards'})):
            self.assertNotIn(phrase,html)
        self.open()
        self.page.get_by_role('link',name='About & licenses').click()
        self.page.get_by_role('heading',name='About & licenses').wait_for()
        self.assertEqual(self.page.get_by_text(phrase,exact=False).count(),1)
        self.assertEqual(self.page.locator('section[aria-labelledby="srd-attribution"] p').first.inner_text(),expected)
        # CC BY 4.0 asks for an indication of changes; it sits under the attribution, apart from it.
        self.assertIn('Changes:',self.page.locator('section[aria-labelledby="srd-attribution"] p.help').inner_text())
        self.assertEqual(self.page.get_by_role('link',name='https://creativecommons.org/licenses/by/4.0/legalcode').get_attribute('href'),'https://creativecommons.org/licenses/by/4.0/legalcode')
        self.page.set_viewport_size({'width':390,'height':844})
        self.assertFalse(self.page.evaluate('document.documentElement.scrollWidth>innerWidth'))

    def test_empty_filters_keep_both_origins_and_all_selection_is_unrestricted(self):
        self.open()
        self.page.get_by_role('checkbox', name='Include Items in deck', exact=True).check()
        self.assertEqual(self.payload()['datasets'], [
            {'name': 'Items', 'file': 'items.json', 'filters': {}},
            {'name': 'Items', 'file': ['pt.json'], 'filters': {}}])
        self.page.locator('[data-filter-key="rarity"]').first.check()
        self.assertEqual(self.payload()['datasets'][0]['filters'], {'rarity': ['common']})
        self.page.locator('[data-filter-key="rarity"]').last.check()
        self.assertEqual(self.payload()['datasets'][0]['filters'], {})
        self.page.get_by_role('checkbox', name='Playtest', exact=True).check()
        self.assertEqual(self.payload()['datasets'], [{'name': 'Items', 'file': ['pt.json'], 'filters': {}}])
        self.page.get_by_role('checkbox', name='Official', exact=True).check()
        self.assertEqual(len(self.payload()['datasets']), 2)

    def test_select_all_and_the_generated_deck_replaces_the_generate_button(self):
        self.replies = {'/generate': {'card_count': 1883, 'item_count': 1488, 'sheet_count': 214,
                                      'preview': '/Custom_Deck_Cards.html', 'type_counts': {'Spell': 339}},
                        '/export-pdf': {'id': 'job'},
                        '/export-status': {'state': 'complete', 'total_sheets': 214, 'completed_sheets': 214,
                                           'bytes': 3264660, 'download': '/exports/cards.pdf'}}
        self.open()
        select_all = self.page.locator('#select-all')
        self.assertEqual(select_all.inner_text(), 'Select all')
        select_all.click()
        self.assertEqual(self.page.locator('#selected-count').inner_text(), '2 selected')
        self.assertEqual(select_all.inner_text(), 'Clear all')
        select_all.click()
        self.assertEqual(self.page.locator('#selected-count').inner_text(), '0 selected')
        select_all.click()
        # Generating: the floating note reports the result, and the sticky panel now offers the deck.
        self.page.locator('#generateBtn').click()
        self.page.wait_for_selector('#deck-actions:not([hidden])')
        self.assertTrue(self.page.locator('#generateBtn').is_hidden())
        self.assertEqual(self.page.locator('#activity').inner_text(), '1,883 cards ready · 214 sheets')
        self.assertEqual(self.page.locator('#summary-open').get_attribute('href'), '/Custom_Deck_Cards.html')
        # Exporting from that panel ends with the size of the PDF.
        self.page.locator('#summary-export').click()
        self.page.wait_for_function("document.getElementById('activity').textContent.startsWith('PDF ready')")
        self.assertEqual(self.page.locator('#activity').inner_text(), 'PDF ready · 3.3 MB')
        self.assertTrue(self.page.locator('#pdf-download').is_visible())
        # A changed selection is a different deck: the panel asks to generate again, and changing it back restores it.
        self.page.get_by_role('checkbox', name='Include Skills in deck', exact=True).uncheck()
        self.assertTrue(self.page.locator('#deck-actions').is_hidden())
        self.assertTrue(self.page.locator('#generateBtn').is_visible())
        self.page.get_by_role('checkbox', name='Include Skills in deck', exact=True).check()
        self.assertTrue(self.page.locator('#deck-actions').is_visible())

    def test_countdowns_read_plainly_and_scale_to_the_deck(self):
        self.catalog['Items']['count'] = 300; self.catalog['Skills']['count'] = 20
        self.html = render_workbench(json.dumps(self.catalog), json.dumps({
            'backgrounds': ['parchment-background.svg'], 'watermarks': ['watermark-emblem.svg'], 'cardBacks': ['card-back.svg']}))
        self.open()
        left = lambda seconds: self.page.evaluate(f'WorkbenchTools.timeLeft({seconds})')
        self.assertEqual([left(0.5), left(12.2), left(47), left(95), left(120)],
                         ['almost done', 'about 13 s left', 'about 45 s left', 'about 1 min 35 s left', 'about 2 min left'])
        # Entries a deck asks for: the catalog's counts, a filter keeping its share of the values.
        entries = lambda datasets: self.page.evaluate('(d) => WorkbenchTools.expectedEntries({datasets: d})', datasets)
        self.assertEqual(entries([{'name': 'Items', 'filters': {}}, {'name': 'Skills', 'filters': {}}]), 320)
        self.assertEqual(entries([{'name': 'Skills', 'filters': {'ability': ['str']}}]), 10)
        # A rate learned on a small deck predicts a big one at its own size; each run adds to it by its size (a full
        # library outweighs a small deck), up to a cap so the device's present pace counts most.
        self.page.evaluate("WorkbenchTools.learn('secondsPerEntry', 10, 1000)")
        self.page.reload()
        self.assertAlmostEqual(self.page.evaluate("WorkbenchTools.timing().secondsPerEntry * 14000"), 140)
        self.page.evaluate("WorkbenchTools.learn('secondsPerEntry', 40, 2000)")
        self.assertAlmostEqual(self.page.evaluate("WorkbenchTools.timing().secondsPerEntry"), 50 / 3000)
        self.page.evaluate("WorkbenchTools.learn('secondsPerEntry', 400, 40000)")
        self.assertAlmostEqual(self.page.evaluate("WorkbenchTools.timing().secondsPerEntry"), (50 + 400) / 43000)
        self.page.evaluate("WorkbenchTools.learn('secondsPerEntry', 20, 1000)")           # weighed against the cap, 40,000
        self.assertAlmostEqual(self.page.evaluate("WorkbenchTools.timing().secondsPerEntry"), (450 / 43000 * 40000 + 20) / 41000)

    def test_estimates_follow_a_real_phone_export(self):
        # Galaxy A14, SRD export (212 pages, 58 s): the first 40 pages arrive at 32 s (starting the printers), the rest
        # fast. Pace counted from the start said "2 min" at 32 s. With this device's seconds per sheet the countdown is
        # steady; with none, the pace from the first report.
        self.open()
        steps = [(0, 4), (40 / 212, 32), (144 / 212, 46), (160 / 212, 50), (196 / 212, 54)]
        known = self.page.evaluate("(steps) => { const e = WorkbenchTools.estimator(59, true); return steps.map(([f, s]) => e(f, s)); }", steps)
        # The prediction counted down, handing over to the measured pace as pages are done (in reality 54, 26, 12, 8, 4 s).
        self.assertEqual([round(v) for v in known], [55, 27, 10, 8, 2])
        first = self.page.evaluate("(steps) => { const e = WorkbenchTools.estimator(null); return steps.map(([f, s]) => e(f, s)); }", steps)
        self.assertEqual(first[:2], [None, None])                                    # no pace until 10% and a second report
        self.assertEqual([round(v) for v in first[2:]], [9, 8, 2])                    # in reality 12, 8 and 4 s were left
        # Galaxy S26 Ultra, full library (1,840 pages, 23 s) predicted from an SRD run (26.8 s): the prediction alone
        # stayed 4 s high to the end (startup counts for more on 214 sheets); with the pace it ends near the truth.
        s26 = [(0, 3), (240 / 1840, 6), (512 / 1840, 9), (768 / 1840, 12), (1008 / 1840, 16), (1376 / 1840, 19), (1808 / 1840, 23)]
        full = self.page.evaluate("(steps) => { const e = WorkbenchTools.estimator(26.8, true); return steps.map(([f, s]) => e(f, s)); }", s26)
        self.assertEqual([round(v) for v in full], [24, 21, 17, 14, 11, 6, 0])
        # Without `follow`, the prediction alone.
        alone = self.page.evaluate("(steps) => { const e = WorkbenchTools.estimator(26.8); return steps.map(([f, s]) => e(f, s)); }", s26)
        self.assertEqual([round(v, 1) for v in alone], [23.8, 20.8, 17.8, 14.8, 10.8, 7.8, 3.8])

    def test_the_note_counts_down_steadily_whatever_the_estimate_does(self):
        self.open()
        # Each second the shown time falls by three quarters of a second to two (three and a half while far above the
        # estimate), never climbs: an estimate 12 s lower all at once (the S26 export fell 5 s in one step) is caught up
        # over the seconds that follow.
        shown = self.page.evaluate("""() => { const s = WorkbenchTools.steady();
            return [[30, 0], [29, 1], [17, 2], [16, 3], [15, 4], [14, 5], [13, 6], [30, 7], [30, 8], [null, 9]].map(([left, t]) => s(left, t * 1000)); }""")
        self.assertEqual([round(v, 3) for v in shown], [30, 29, 25.9, 23.01, 20.309, 17.778, 15.4, 14.65, 13.9, 13.9])
        steps = [round(a - b, 3) for a, b in zip(shown, shown[1:])]
        self.assertTrue(all(0 <= step <= 3.5 for step in steps), steps)
        # A rate learned on a deck a tenth the size is believed a tenth as much once there is a pace: the S26's full
        # library predicted from an SRD run (29 s for 18) follows the pace it is seen to go at.
        # (Until half the work, generation has no pace: the prediction alone, either way.)
        trusted = self.page.evaluate("() => { const e = WorkbenchTools.estimator(29, true, 0.5, 1); return [e(0.2, 2), e(0.5, 6), e(0.8, 12)]; }")
        doubted = self.page.evaluate("() => { const e = WorkbenchTools.estimator(29, true, 0.5, 0.08); return [e(0.2, 2), e(0.5, 6), e(0.8, 12)]; }")
        self.assertEqual([round(v) for v in trusted], [27, 15, 7])
        self.assertEqual([round(v) for v in doubted], [27, 7, 4])

    def test_restore_reset_and_custom_artwork_payloads(self):
        self.open()
        self.page.get_by_role('checkbox', name='Include Skills in deck', exact=True).check()
        self.page.reload()
        self.assertEqual(self.payload()['datasets'][0]['name'], 'Skills')
        self.page.get_by_role('tab', name='Appearance', exact=True).click()
        self.page.locator('#upload-background').set_input_files({'name': 'custom.svg', 'mimeType': 'image/svg+xml',
            'buffer': b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 80 80"><circle r="3"/></svg>'})
        self.page.wait_for_function('!!WorkbenchTools.buildPayload().customAssets.background')
        self.assertTrue(self.payload()['customAssets']['background'].startswith('data:image/svg+xml;base64,'))
        self.assertEqual(self.page.evaluate("WorkbenchTools.buildPayload('Backs').customAssets"), {})
        # A back's background and emblem are chosen apart; the emblem may be none, and uploads may be PNG.
        self.assertEqual(self.page.evaluate("WorkbenchTools.buildPayload('Backs').selectedAssets"),
                         {'cardBack': 'card-back.svg', 'emblem': 'watermark-emblem.svg'})
        self.page.locator('#asset-emblem').select_option('None')
        self.assertEqual(self.page.evaluate("WorkbenchTools.buildPayload('Backs').selectedAssets.emblem"), 'None')
        self.page.locator('#upload-emblem').set_input_files({'name': 'emblem.png', 'mimeType': 'image/png',
            'buffer': base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==')})
        self.page.wait_for_function("!!WorkbenchTools.buildPayload('Backs').customAssets.emblem")
        self.assertTrue(self.page.evaluate("WorkbenchTools.buildPayload('Backs').customAssets.emblem").startswith('data:image/png;base64,iVBORw0KGgo'))
        self.page.locator('#upload-cardBack').set_input_files({'name': 'back.gif', 'mimeType': 'image/gif', 'buffer': b'GIF89a'})
        self.page.wait_for_function("document.getElementById('status').classList.contains('error')")
        self.assertEqual(self.page.locator('#status').inner_text(), 'Choose an SVG or PNG file for custom artwork.')
        self.page.get_by_role('button', name='Reset deck', exact=True).click()
        self.assertEqual(self.payload()['datasets'], [])
        self.assertTrue(self.page.locator('#generateBtn').is_disabled())

    def test_phone_layout_shows_every_category_without_sideways_scrolling(self):
        # Mobile WebViews hide scrollbars, so a sideways-scrolling strip hides categories.
        catalog = json.loads((ROOT / 'datasets.json').read_text(encoding='utf-8'))
        self.assertGreaterEqual(len(catalog), 17)
        self.html = render_workbench(json.dumps(catalog), json.dumps({
            'backgrounds': ['parchment-background.svg'], 'watermarks': ['watermark-emblem.svg'], 'cardBacks': ['card-back.svg']}))
        self.open()
        self.page.set_viewport_size({'width': 390, 'height': 844})
        hidden = self.page.evaluate("""() => { const list = document.getElementById('category-list');
            const box = list.getBoundingClientRect();
            return [...list.querySelectorAll('.category-row')].filter(row => { const r = row.getBoundingClientRect();
                return r.left < box.left - 1 || r.right > box.right + 1; }).map(row => row.textContent.trim()); }""")
        self.assertEqual(hidden, [])
        self.assertFalse(self.page.evaluate("(() => { const l = document.getElementById('category-list'); return l.scrollWidth > l.clientWidth + 1; })()"))

    def test_templates_phone_layout_and_keyboard_tabs(self):
        self.open()
        self.page.get_by_role('tab', name='Content', exact=True).focus()
        self.page.keyboard.press('ArrowRight')
        self.assertEqual(self.page.locator('#appearance-tab').get_attribute('aria-selected'), 'true')
        self.page.set_viewport_size({'width': 390, 'height': 844})
        self.assertFalse(self.page.evaluate('document.documentElement.scrollWidth > innerWidth'))
        self.page.get_by_role('tab', name='Content', exact=True).click()
        self.assertFalse(self.page.evaluate('document.documentElement.scrollWidth > innerWidth'))
        for html in (render_setup(False), render_setup(True, in_generator=True), render_installer()):
            self.html = html
            self.page.reload()
            self.assertNotIn('__BOOTSTRAP__', self.page.content())
            self.assertFalse(self.page.evaluate('document.documentElement.scrollWidth > innerWidth'))

    def test_viewer_bounds_live_frames_and_keeps_full_deck_navigation(self):
        self.html = render_viewer({'files': [f'Custom_Deck_Cards_sheet_{i:04d}.html' for i in range(1,266)],
                                  'sheet_count':265, 'kind':'Cards', 'platform':'desktop'})
        self.open()
        self.page.wait_for_selector('.sheet-frame')
        self.assertEqual(self.page.locator('.sheet-placeholder').count(), 265)
        self.assertLessEqual(self.page.locator('iframe').count(), 4)
        self.page.locator('#jump-sheet').fill('265')
        self.page.locator('#jump-sheet').press('Enter')
        self.page.locator('#jump-sheet').blur()
        self.page.wait_for_selector('#sheet-265 iframe')
        self.assertLessEqual(self.page.locator('iframe').count(), 4)
        self.assertEqual(self.page.locator('#sheet-265 iframe').evaluate('(el)=>[el.offsetWidth,el.offsetHeight]'), [856,1096])
        self.page.set_viewport_size({'width':390, 'height':844})
        self.page.wait_for_function('document.documentElement.scrollWidth === innerWidth')
        self.assertFalse(self.page.evaluate('document.documentElement.scrollWidth > innerWidth'))

    def test_sheet_packaging_preserves_every_original_byte_of_each_document(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'Custom_Deck_Cards.html')
            head = '<html><head><style>body{padding:20px}</style></head><body>'
            sheets = ['<div class="page"><b>Sheet %s</b></div>\n' % i for i in range(43)]
            tail = '<script>window.onload=()=>{originalFit();}</script></body></html>'
            path.write_text(head + ''.join(sheets) + tail, encoding='utf-8')
            manifest = write_batches(path)
            self.assertEqual(len(manifest['files']), 43)
            # Byte for byte, but for the deck script's first lines, which put shared artwork back as the page
            # loads (deck_output.share_art; these sheets have none, so they are as they were).
            from deck_output import ART_SCRIPT
            for name, sheet in zip(manifest['files'], sheets):
                self.assertEqual(Path(folder, name).read_text(encoding='utf-8'),
                                 head + sheet + tail.replace('<script>', '<script>' + ART_SCRIPT, 1))
            self.assertIn('window.DECK_VIEWER=', path.read_text(encoding='utf-8'))
            self.assertNotIn('Previous batch', path.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
