"""The fit's first guess (fit_guess.js) is installed by the exporters, names sensible sizes, and never changes a layout."""
import json
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH', str(ROOT / 'pdf-browser'))


class FitGuessTest(unittest.TestCase):
    def test_the_model_is_complete(self):
        model = json.loads((ROOT / 'fit_guess.json').read_text(encoding='utf-8'))
        self.assertEqual(len(model['regular']), 224); self.assertEqual(len(model['bold']), 224)
        for orientation in ('false', 'true'):
            self.assertEqual(len(model['need'][orientation]), 7)
            # one row of room weights for every size the fit can choose (card_layout.MAX_FONT down to 4.5 px)
            self.assertTrue(all(len(row) == 5 for row in model['room'][orientation]))
        import pdf_layout
        self.assertIn('window.fitGuess=', pdf_layout.FIT_CARDS)

    def test_a_guess_starts_the_search_and_the_sizes_found_are_the_same(self):
        import card_engine
        from pdf_export import _answer_fonts
        from pdf_layout import FIT_CARDS, PRINT_SHEET_CSS
        from playwright.sync_api import sync_playwright
        catalog = json.loads((ROOT / 'datasets.json').read_text(encoding='utf-8'))
        part = {'datasets': [{'name': 'Items', 'file': catalog['Items']['file'], 'filters': {}}], 'customAssets': {}, 'selectedAssets': {}}
        document = card_engine.generate_html(part, document_only=True)['document']
        sizes = '() => [...document.querySelectorAll(".content-inner")].map(e => e.style.fontSize)'
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='chromium', headless=True)
            found = {}
            for with_guess in (True, False):
                page = browser.new_context(viewport={'width': 816, 'height': 1056}, device_scale_factor=1).new_page()
                page.route('**/*', _answer_fonts)
                page.set_content(document, wait_until='load')
                page.add_style_tag(content=PRINT_SHEET_CSS)
                fit = FIT_CARDS if with_guess else FIT_CARDS.replace('if(!window.fitGuess)window.fitGuess=', 'if(false)window.fitGuess=')
                page.evaluate(fit)
                if with_guess:
                    guesses = page.evaluate('() => { '
                                            'return [...document.querySelectorAll(".card")].slice(0, 30).map(c => window.fitGuess(c, [10, 9.75, 9.5, 9.25, 9, 8.75, 8.5, 8.25, 8, 7.75, 7.5, 7.25, 7, 6.75, 6.5, 6.25, 6, 5.75, 5.5, 5.25, 5, 4.75, 4.5])); }')
                    self.assertTrue(all(0 <= g < 23 for g in guesses), guesses)
                found[with_guess] = page.evaluate(sizes)
                page.close()
            browser.close()
        self.assertGreater(len(found[True]), 100)
        self.assertEqual(found[True], found[False])


if __name__ == '__main__':
    unittest.main()
