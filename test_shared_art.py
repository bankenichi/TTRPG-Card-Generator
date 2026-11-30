"""Sheet files hold each repeated drawing and background once (deck_output.share_art); loaded, every page is
exactly the page the engine wrote."""
import json
import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH', str(ROOT / 'pdf-browser'))


class SharedArtTest(unittest.TestCase):
    def deck(self):
        import card_engine
        catalog = json.loads((ROOT / 'datasets.json').read_text(encoding='utf-8'))
        part = {'datasets': [{'name': 'Spells', 'file': catalog['Spells']['file'], 'filters': {}}], 'customAssets': {}, 'selectedAssets': {}}
        return card_engine.generate_html(part, document_only=True)['document']

    def test_sheets_carry_each_drawing_once_and_load_as_written(self):
        from deck_output import share_art, split_document, write_batches
        from playwright.sync_api import sync_playwright
        document = self.deck()
        head, sheets, tail = split_document(document)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp, 'Custom_Deck_Cards.html')
            manifest = write_batches(path, text=document)
            written = [Path(temp, name).read_text(encoding='utf-8') for name in manifest['files']]
            self.assertEqual(len(written), len(sheets))
            full = sum(len(head + sheet + tail) for sheet in sheets)
            self.assertLess(sum(map(len, written)), full * 0.5)
            first = split_document(written[0])[1][0]
            self.assertEqual(first.count('<svg class="divider-art"'), 1)
            self.assertEqual(share_art(first), first)          # nothing left to share
            snap = ("document.addEventListener('DOMContentLoaded',()=>{window.__pages=[...document.querySelectorAll('.page')]"
                    ".map(p=>p.outerHTML);window.__templates=document.querySelectorAll('template').length;});")
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel='chromium', headless=True)
                page = browser.new_context().new_page()
                page.add_init_script(snap)
                page.route('**/*', lambda route: route.continue_() if route.request.url.startswith('file:') else route.abort())
                original = Path(temp, 'original.html')
                for index in range(min(4, len(sheets))):
                    original.write_text(head + sheets[index] + tail, encoding='utf-8')
                    page.goto(original.as_uri(), wait_until='domcontentloaded')
                    expected = page.evaluate('window.__pages')
                    page.goto(Path(temp, manifest['files'][index]).as_uri(), wait_until='domcontentloaded')
                    self.assertEqual(page.evaluate('window.__pages'), expected)
                    self.assertEqual(page.evaluate('window.__templates'), 0)
                browser.close()


class SharedBackArtTest(unittest.TestCase):
    def test_a_sheet_of_backs_loads_with_its_art(self):
        # A sheet of card backs has no script of its own: it gets one that puts its art back.
        import card_engine
        from deck_output import write_batches
        from playwright.sync_api import sync_playwright
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp, 'Custom_Deck_Backs.html')
            card_engine.generate_backs_html({}, str(path))
            original = path.read_text(encoding='utf-8')
            manifest = write_batches(path)
            sheet = Path(temp, manifest['files'][0])
            self.assertLess(len(sheet.read_text(encoding='utf-8')), len(original) * 0.5)
            snap = '() => [...document.querySelectorAll(".page")].map(p => p.outerHTML)'
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel='chromium', headless=True)
                page = browser.new_context().new_page()
                page.route('**/*', lambda route: route.continue_() if route.request.url.startswith('file:') else route.abort())
                Path(temp, 'original.html').write_text(original, encoding='utf-8')
                page.goto(Path(temp, 'original.html').as_uri(), wait_until='load')
                expected = page.evaluate(snap)
                page.goto(sheet.as_uri(), wait_until='load')
                self.assertEqual(page.evaluate(snap), expected)
                self.assertEqual(page.evaluate('document.querySelectorAll("template").length'), 0)
                browser.close()


class ExportFitsOnceTest(unittest.TestCase):
    def test_the_export_page_does_not_fit_its_cards_on_load(self):
        # The exporter fits every sheet itself (FIT_CARDS); the deck's own fit on load would be done twice.
        import card_engine
        from pdf_export import _without_fit_on_load
        catalog = json.loads((ROOT / 'datasets.json').read_text(encoding='utf-8'))
        part = {'datasets': [{'name': 'Feats', 'file': catalog['Feats']['file'], 'filters': {}}], 'customAssets': {}, 'selectedAssets': {}}
        document = card_engine.generate_html(part, document_only=True)['document']
        self.assertEqual(document.count('window.onload = async function()'), 1)
        quiet = _without_fit_on_load(document)
        self.assertNotIn('window.onload', quiet)
        self.assertEqual(quiet.count('window.fitCards = async function()'), 1)


if __name__ == '__main__':
    unittest.main()
